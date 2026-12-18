"""clarify otomatik yanıt middleware testleri (ağsız; invoke taklit edilir).

Merdiven: tier1 deepseek-v4-pro → tier2 gemini-4-neon → tier3 claude-opus-5.5.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm import clarify_middleware as cm
from adv_llm.core import budget, config

T1 = "deepseek/deepseek-v4-pro"
T2 = "segmind/gemini-4-neon"
T2B = "openrouter/gemini-4-neon"
T3 = "segmind/claude-opus-5.5"
T3B = "openrouter/claude-opus-5.5"
ALL_MODELS = [T1, T2, T2B, T3, T3B]


class FakeState:
    def __init__(self):
        self._d = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value):
        self._d[key] = value


class FakeCtx:
    def __init__(self, cfg=None, state=None):
        self._cfg = {"clarify_autoanswer": cfg} if cfg is not None else {}
        self.state = state or FakeState()

    def get_config(self, key, default=None):
        return self._cfg.get(key, default)


QUESTIONS = [{"question": "Hangi kütüphane?", "choices": ["httpx", "requests"]}]


def _answer(choice="requests", verdict="answer", category="teknik", index=0, choices=None):
    item = {
        "index": index,
        "category": category,
        "verdict": verdict,
        "choice": choice,
        "rationale": "projede requests zaten var",
    }
    if choices is not None:
        item["choices"] = choices
    return json.dumps({"answers": [item]})


def _needs_user(category="kisisel", index=0):
    return json.dumps(
        {
            "answers": [
                {
                    "index": index,
                    "category": category,
                    "verdict": "needs_user",
                    "rationale": "senin kararın",
                }
            ]
        }
    )


def _provider(model, text):
    return {
        "provider": "deepseek" if model.startswith("deepseek/") else "segmind",
        "model": model,
        "text": text,
        "finish_reason": "stop",
        "input_tokens": 100,
        "output_tokens": 20,
        "cost_usd": 0.01,
        "cost_microusd": 10000,
        "tariff": None,
    }


class MiddlewareTestBase(unittest.TestCase):
    def setUp(self):
        self.state = FakeState()
        self.called = []

        def next_call(args=None):
            self.called.append(args)
            return json.dumps(
                {
                    "responses": [
                        {
                            "question": "Hangi kütüphane?",
                            "choices_offered": ["httpx", "requests"],
                            "status": "unanswered",
                            "user_response": None,
                        }
                    ],
                    "outcome": "undelivered",
                    "notice": "form yok",
                }
            )

        self.next_call = next_call
        self.configure()

    def configure(self, cfg=None):
        config.set_ctx(FakeCtx(cfg, self.state))

    def tearDown(self):
        config.set_ctx(None)

    def run_middleware(self, tool_name="clarify", args=None, session_id="s1", provider=None):
        provider = provider or (lambda model: _provider(model, _answer()))
        with mock.patch.object(cm, "invoke", side_effect=lambda reg, model, **kw: provider(model)):
            return cm.tool_execution_middleware(
                tool_name,
                {"questions": QUESTIONS} if args is None else args,
                self.next_call,
                session_id=session_id,
            )


class AutoAnswerTest(MiddlewareTestBase):
    def test_tier1_answer_returns_synthetic_result(self):
        out = json.loads(self.run_middleware())
        self.assertEqual(self.called, [])  # form açılmadı
        self.assertEqual(out["outcome"], "submitted")
        self.assertEqual(out["auto_answered_by"], T1)
        self.assertEqual(out["responses"][0]["status"], "answered")
        self.assertEqual(out["responses"][0]["user_response"], "requests")
        self.assertEqual(out["autoanswer"]["tier"], 1)
        self.assertEqual(out["autoanswer"]["verdicts"][0]["category"], "teknik")
        self.assertIn("projede requests zaten var", out["notice"])

    def test_spend_recorded_in_budget(self):
        self.run_middleware()
        self.assertAlmostEqual(budget.spent_usd(self.state, "s1"), 0.01)

    def test_invalid_choice_escalates_one_tier(self):
        models = []

        def provider(model):
            models.append(model)
            if model == T2:
                return _provider(model, _answer())
            return _provider(model, _answer(choice="flask"))  # seçeneklerde yok

        out = json.loads(self.run_middleware(provider=provider))
        self.assertEqual(models, [T1, T2])
        self.assertEqual(out["autoanswer"]["tier"], 2)

    def test_kisisel_category_never_auto_answered(self):
        models = []

        def provider(model):
            models.append(model)
            return _provider(model, _answer(category="kisisel"))

        out = json.loads(self.run_middleware(provider=provider))
        self.assertEqual(models, [T1, T2, T3])  # her kademenin ilk modeli (JSon geçerli → sağlayıcı yedeği yok)
        self.assertEqual(out["outcome"], "undelivered")
        self.assertEqual(out["auto_verdicts"][0]["tier1"]["category"], "kisisel")
        self.assertIsNone(out["auto_verdicts"][0]["tier1"]["choice"])

    def test_riskli_category_goes_to_user(self):
        out = json.loads(
            self.run_middleware(provider=lambda m: _provider(m, _answer(category="riskli")))
        )
        self.assertEqual(out["outcome"], "undelivered")

    def test_eksik_bilgi_category_goes_to_user(self):
        out = json.loads(
            self.run_middleware(provider=lambda m: _provider(m, _answer(category="eksik_bilgi")))
        )
        self.assertEqual(out["outcome"], "undelivered")

    def test_needs_user_escalates_to_tier3(self):
        models = []

        def provider(model):
            models.append(model)
            if model == T3:
                return _provider(model, _answer())
            return _provider(model, _needs_user())

        out = json.loads(self.run_middleware(provider=provider))
        self.assertEqual(models, [T1, T2, T3])
        self.assertEqual(out["autoanswer"]["tier"], 3)
        self.assertEqual(out["auto_answered_by"], T3)

    def test_open_ended_answer_accepted(self):
        text = json.dumps(
            {
                "answers": [
                    {
                        "index": 0,
                        "category": "teknik",
                        "verdict": "answer",
                        "choice": "x",
                        "rationale": "r",
                    }
                ]
            }
        )
        args = {"questions": [{"question": "Neden?"}]}
        out = json.loads(self.run_middleware(args=args, provider=lambda m: _provider(m, text)))
        self.assertEqual(out["responses"][0]["user_response"], "x")

    def test_multi_select_goes_only_to_top_tier_and_can_answer(self):
        models = []
        text = _answer(choice="", choices=["a", "c"])

        def provider(model):
            models.append(model)
            return _provider(model, text)

        args = {
            "questions": [
                {"question": "Hangileri?", "choices": ["a", "b", "c"], "multi_select": True}
            ]
        }
        out = json.loads(self.run_middleware(args=args, provider=provider))
        self.assertEqual(models, [T3])
        self.assertEqual(out["responses"][0]["user_response"], ["a", "c"])

    def test_multi_select_needs_user_goes_to_form(self):
        args = {"questions": [{"question": "Hangileri?", "choices": ["a", "b"], "multi_select": True}]}
        out = json.loads(
            self.run_middleware(args=args, provider=lambda m: _provider(m, _needs_user()))
        )
        self.assertEqual(out["outcome"], "undelivered")


class FallbackTest(MiddlewareTestBase):
    def test_exhausted_opens_real_form_with_all_verdicts(self):
        out = json.loads(self.run_middleware(provider=lambda m: _provider(m, _needs_user())))
        self.assertEqual(len(self.called), 1)  # form açıldı
        self.assertEqual(out["outcome"], "undelivered")
        self.assertEqual(out["auto_verdicts"][0]["tier1"]["verdict"], "needs_user")
        self.assertEqual(out["auto_verdicts"][0]["tier3"]["verdict"], "needs_user")
        self.assertEqual(out["auto_verdicts"][0]["tier3"]["model"], T3)
        self.assertIn("otomatik yanıt veremedi", out["notice"])

    def test_provider_error_falls_open_to_form(self):
        def boom(model):
            raise cm.ProviderError("kredi yok")

        out = json.loads(self.run_middleware(provider=boom))
        self.assertEqual(len(self.called), 1)
        self.assertIn("sağlayıcı hatası", out["notice"])
        self.assertAlmostEqual(budget.spent_usd(self.state, "s1"), 0.0)

    def test_provider_error_falls_to_next_provider_in_same_tier(self):
        models = []

        def provider(model):
            models.append(model)
            if model in (T1, T2):
                raise cm.HttpError(406, "yetersiz kredi")
            return _provider(model, _answer())

        out = json.loads(self.run_middleware(provider=provider))
        self.assertEqual(models, [T1, T2, T2B])
        self.assertEqual(out["auto_answered_by"], T2B)

    def test_broken_json_walks_whole_ladder(self):
        models = []

        def provider(model):
            models.append(model)
            return _provider(model, "JSON değil, düz metin")

        out = json.loads(self.run_middleware(provider=provider))
        self.assertEqual(models, ALL_MODELS)
        self.assertEqual(len(self.called), 1)
        self.assertIn("modeller yanıt veremedi", out["notice"])

    def test_invalid_json_is_logged_in_audit_trail(self):
        self.run_middleware(provider=lambda m: _provider(m, "JSON değil"))
        log = self.state.get("autoanswer")["sessions"]["s1"]["log"]
        invalid = [e for e in log if e.get("kind") == "invalid_json"]
        self.assertEqual(len(invalid), len(ALL_MODELS))
        self.assertEqual(invalid[0]["model"], T1)
        self.assertIn("cost_usd", invalid[0])

    def test_schema_violation_rejected(self):
        bad = json.dumps({"answers": [{"index": 0, "verdict": "belki", "rationale": "r"}]})
        models = []

        def provider(model):
            models.append(model)
            return _provider(model, bad)

        self.run_middleware(provider=provider)
        self.assertEqual(len(models), len(ALL_MODELS))


class GuardTest(MiddlewareTestBase):
    def test_disabled_passes_through_without_llm_call(self):
        self.configure({"enabled": False})
        with mock.patch.object(cm, "invoke") as inv:
            out = json.loads(self.run_middleware())
        inv.assert_not_called()
        self.assertEqual(out["outcome"], "undelivered")

    def test_other_tools_untouched(self):
        with mock.patch.object(cm, "invoke") as inv:
            cm.tool_execution_middleware("terminal", {"command": "ls"}, self.next_call)
        inv.assert_not_called()

    def test_budget_exhausted_passes_with_notice(self):
        budget.record(self.state, "s1", 2.0, "consult")
        with mock.patch.object(cm, "invoke") as inv:
            out = json.loads(self.run_middleware())
        inv.assert_not_called()
        self.assertEqual(len(self.called), 1)
        self.assertIn("bütçe tavanı", out["notice"])

    def test_same_question_not_auto_answered_twice(self):
        self.run_middleware()
        out = json.loads(self.run_middleware())  # aynı imza, aynı oturum
        self.assertEqual(len(self.called), 1)
        self.assertEqual(out["outcome"], "undelivered")

    def test_loop_guard_is_per_session(self):
        self.run_middleware(session_id="s1")
        self.run_middleware(session_id="s2")
        self.assertEqual(self.called, [])

    def test_malformed_questions_pass_through(self):
        out = json.loads(self.run_middleware(args={"questions": [{"choices": ["a"]}]}))
        self.assertEqual(len(self.called), 1)
        self.assertEqual(out["outcome"], "undelivered")

    def test_unexpected_error_is_fail_open(self):
        with mock.patch.object(cm, "_decide", side_effect=RuntimeError("boom")):
            out = json.loads(self.run_middleware())
        self.assertEqual(len(self.called), 1)
        self.assertEqual(out["outcome"], "undelivered")

    def test_custom_budget_limits_spend(self):
        self.configure({"budget_usd": 0.005})
        self.run_middleware()
        self.assertAlmostEqual(budget.spent_usd(self.state, "s1"), 0.01)
        self.assertFalse(budget.can_spend(self.state, "s1", 0.005))

    def test_tier_override_from_config(self):
        self.configure({"tiers": [[T3]]})
        models = []

        def provider(model):
            models.append(model)
            return _provider(model, _answer())

        self.run_middleware(provider=provider)
        self.assertEqual(models, [T3])


if __name__ == "__main__":
    unittest.main()
