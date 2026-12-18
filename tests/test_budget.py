"""Oturum bütçesi + consult/refine bütçe kapısı testleri (ağsız)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm import tools
from adv_llm.core import budget


class FakeState:
    def __init__(self):
        self._d = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value):
        self._d[key] = value


class FakeCtx:
    def __init__(self, cfg=None, state=None):
        self._cfg = cfg or {}
        self.state = state or FakeState()

    def get_config(self, key, default=None):
        return self._cfg.get(key, default)


def _result(model="segmind/gemini-4-neon", text='{"ok": true}', cost=0.01):
    return {
        "provider": "segmind",
        "model": model,
        "text": text,
        "finish_reason": "stop",
        "input_tokens": 100,
        "output_tokens": 20,
        "cost_usd": cost,
        "cost_microusd": int(cost * 1_000_000),
        "tariff": None,
    }


class BudgetCoreTest(unittest.TestCase):
    def test_record_and_spend(self):
        st = FakeState()
        self.assertEqual(budget.spent_usd(st, "s1"), 0.0)
        budget.record(st, "s1", 0.25, "consult")
        budget.record(st, "s1", 0.5, "autoanswer")
        self.assertAlmostEqual(budget.spent_usd(st, "s1"), 0.75)
        self.assertAlmostEqual(budget.remaining_usd(st, "s1", 2.0), 1.25)
        self.assertTrue(budget.can_spend(st, "s1", 2.0))

    def test_cap_blocks_at_exact_budget(self):
        st = FakeState()
        budget.record(st, "s1", 2.0, "consult")
        self.assertFalse(budget.can_spend(st, "s1", 2.0))
        self.assertAlmostEqual(budget.remaining_usd(st, "s1", 2.0), 0.0)

    def test_sessions_are_isolated(self):
        st = FakeState()
        budget.record(st, "s1", 2.0, "consult")
        self.assertTrue(budget.can_spend(st, "s2", 2.0))

    def test_microusd_accumulation_is_exact(self):
        st = FakeState()
        for _ in range(3):
            budget.record(st, "s1", 0.000001, "autoanswer")
        self.assertEqual(budget.spent_usd(st, "s1"), 0.000003)

    def test_old_sessions_pruned(self):
        st = FakeState()
        for i in range(60):
            budget.record(st, f"s{i}", 0.01, "consult")
        data = st.get(budget.BUDGET_KEY)
        self.assertEqual(len(data), budget._MAX_SESSIONS)

    def test_snapshot_shape(self):
        st = FakeState()
        budget.record(st, "s1", 0.5, "consult")
        snap = budget.snapshot(st, "s1", 2.0)
        self.assertEqual(snap["session_id"], "s1")
        self.assertAlmostEqual(snap["spent_usd"], 0.5)
        self.assertAlmostEqual(snap["remaining_usd"], 1.5)


class BudgetGateTest(unittest.TestCase):
    """consult/refine tavan dolduğunda çağrı YAPMAZ ve JSON hata döner."""

    def setUp(self):
        self.state = FakeState()
        tools.set_state(self.state)
        from adv_llm.core import config

        config.set_ctx(FakeCtx({"clarify_autoanswer": {"budget_usd": 2.0}}, self.state))

    def tearDown(self):
        from adv_llm.core import config

        config.set_ctx(None)

    def test_consult_blocked_when_budget_exhausted(self):
        budget.record(self.state, "s1", 2.0, "consult")
        with mock.patch.object(tools, "invoke") as inv:
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"}, session_id="s1"
                )
            )
        inv.assert_not_called()
        self.assertIn("bütçe tavanı", out["error"])
        self.assertEqual(out["budget"]["session_id"], "s1")

    def test_refine_blocked_when_budget_exhausted(self):
        budget.record(self.state, "s1", 2.0, "consult")
        with mock.patch.object(tools, "invoke") as inv:
            out = json.loads(tools.refine({"pack_id": "abc", "question": "?"}, session_id="s1"))
        inv.assert_not_called()
        self.assertIn("bütçe tavanı", out["error"])

    def test_consult_records_spend_and_budget(self):
        with mock.patch.object(tools, "invoke", return_value=_result()):
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"}, session_id="s1"
                )
            )
        self.assertAlmostEqual(budget.spent_usd(self.state, "s1"), 0.01)
        self.assertAlmostEqual(out["budget"]["spent_usd"], 0.01)

    def test_max_tokens_sent_to_provider(self):
        with mock.patch.object(tools, "invoke", return_value=_result()) as inv:
            tools.consult({"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"}, session_id="s1")
        self.assertEqual(inv.call_args.kwargs["max_tokens"], 8192)

    def test_target_tokens_raises_output_budget(self):
        with mock.patch.object(tools, "invoke", return_value=_result()) as inv:
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine", "target_tokens": 6000},
                    session_id="s1",
                )
            )
        self.assertEqual(inv.call_args.kwargs["max_tokens"], 24000)
        self.assertEqual(out["max_tokens"], 24000)

    def test_profile_default_target_used(self):
        # code_authoring profili output_target_tokens=4000 → 16000
        with mock.patch.object(tools, "invoke", return_value=_result()) as inv:
            tools.consult({"payload_blocks": [{"text": "x"}], "profile": "code_authoring"}, session_id="s1")
        self.assertEqual(inv.call_args.kwargs["max_tokens"], 16000)

    def test_bad_target_tokens_rejected(self):
        for bad in (0, -100, "6000", 1.5, 300000):
            with mock.patch.object(tools, "invoke") as inv:
                out = json.loads(
                    tools.consult(
                        {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine", "target_tokens": bad},
                        session_id="s1",
                    )
                )
            inv.assert_not_called()
            self.assertIn("target_tokens", out["error"], bad)

    def test_bad_max_output_rejected(self):
        for bad in (-5, "abc", 2.5, True):
            with mock.patch.object(tools, "invoke") as inv:
                out = json.loads(
                    tools.consult(
                        {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine", "max_output": bad},
                        session_id="s1",
                    )
                )
            inv.assert_not_called()
            self.assertIn("max_output", out["error"], bad)

    def test_refine_validates_args_before_pack_lookup(self):
        with mock.patch.object(tools, "invoke") as inv:
            out = json.loads(tools.refine({"pack_id": "yok", "question": "?", "target_tokens": 0}))
        inv.assert_not_called()
        self.assertIn("target_tokens", out["error"])

    def test_truncation_signal_in_payload(self):
        cut = _result(text="", cost=0.02)
        cut["finish_reason"] = "length"
        with mock.patch.object(tools, "invoke", return_value=cut):
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"}, session_id="s1"
                )
            )
        self.assertTrue(out["truncated"])
        self.assertIn("çıktı bütçesi", out["notice"])


if __name__ == "__main__":
    unittest.main()
