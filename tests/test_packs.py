"""Pack testleri (ağsız): id üretimi, tur geçmişi, refine blokları, usage."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm import tools
from adv_llm.core import packs


class FakeState:
    """PluginState facadesının in-memory taklidi (get/set)."""

    def __init__(self):
        self._d = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value):
        self._d[key] = value


class PackIdTest(unittest.TestCase):
    def test_id_format(self):
        pid = packs.new_pack_id()
        self.assertEqual(len(pid), 12)
        self.assertTrue(all(c in "0123456789abcdef" for c in pid))

    def test_id_unique(self):
        ids = {packs.new_pack_id() for _ in range(1000)}
        self.assertEqual(len(ids), 1000)


class CreatePackTest(unittest.TestCase):
    def test_structure(self):
        p = packs.create_pack("abc", [{"label": "c", "text": "x"}], "security_audit", "m")
        self.assertEqual(p["pack_id"], "abc")
        self.assertEqual(p["profile"], "security_audit")
        self.assertEqual(p["model"], "m")
        self.assertEqual(p["turns"], [])


class StoreGetTest(unittest.TestCase):
    def test_roundtrip(self):
        state = FakeState()
        p = packs.create_pack("p1", [], "security_audit", "m")
        packs.store_pack(state, p)
        got = packs.get_pack(state, "p1")
        self.assertEqual(got["pack_id"], "p1")

    def test_missing_pack_none(self):
        self.assertIsNone(packs.get_pack(FakeState(), "nope"))

    def test_none_state_returns_empty(self):
        self.assertEqual(packs.load_packs(None), {})
        packs.store_pack(None, packs.create_pack("x", [], "p", "m"))  # raise etmez


class TurnHistoryTest(unittest.TestCase):
    def test_append_turn_accumulates(self):
        p = packs.create_pack("p", [], "p", "m")
        packs.append_turn(p, None, "ilk", {"cost_usd": 1})
        packs.append_turn(p, "soru?", "ikinci", {"cost_usd": 2})
        self.assertEqual(len(p["turns"]), 2)
        self.assertEqual(p["turns"][1]["question"], "soru?")
        self.assertEqual(p["turns"][1]["usage"]["cost_usd"], 2)


class RefineBlocksTest(unittest.TestCase):
    def test_includes_original_prior_question(self):
        p = packs.create_pack("p", [{"label": "content", "text": "KOD"}], "p", "m")
        packs.append_turn(p, None, "ilk çıktı", {})
        blocks = packs.refine_blocks(p, "yanlış pozitifleri ayıkla")
        labels = [b["label"] for b in blocks]
        self.assertEqual(labels, ["content", "prior", "question"])
        self.assertIn("ilk çıktı", blocks[1]["text"])
        self.assertEqual(blocks[2]["text"], "yanlış pozitifleri ayıkla")

    def test_no_question_no_prior(self):
        p = packs.create_pack("p", [{"label": "c", "text": "x"}], "p", "m")
        blocks = packs.refine_blocks(p, None)
        self.assertEqual([b["label"] for b in blocks], ["c"])


class EvictionTest(unittest.TestCase):
    def test_evicts_oldest(self):
        state = FakeState()
        for i in range(packs.MAX_PACKS + 5):
            p = packs.create_pack(f"p{i:03d}", [], "p", "m")
            p["created_at"] = float(i)
            packs.store_pack(state, p)
        loaded = packs.load_packs(state)
        self.assertEqual(len(loaded), packs.MAX_PACKS)
        # en eski (p000) atılmış olmalı
        self.assertNotIn("p000", loaded)
        self.assertIn(f"p{packs.MAX_PACKS + 4:03d}", loaded)


class RefineUsageFlowTest(unittest.TestCase):
    """Mock invoke ile consult→refine akışı; refine çıktısında usage doğrulanır."""

    def test_refine_returns_usage_and_same_pack(self):
        state = FakeState()
        tools.set_state(state)
        fake_result = {
            "provider": "segmind",
            "model": "segmind/gpt-5.5",
            "text": '{"findings": []}',
            "finish_reason": "stop",
            "input_tokens": 10,
            "output_tokens": 5,
            "cost_usd": 0.00015,
        }
        with mock.patch("adv_llm.tools.invoke", return_value=fake_result):
            d1 = json.loads(
                tools.consult(
                    {
                        "payload_blocks": [{"label": "content", "text": "x"}],
                        "profile": "security_audit",
                    }
                )
            )
            pack_id = d1["pack_id"]
            self.assertEqual(d1["usage"]["model"], "segmind/gpt-5.5")

            d2 = json.loads(
                tools.refine({"pack_id": pack_id, "question": "yanlış pozitifleri ayıkla"})
            )

        self.assertEqual(d2["pack_id"], pack_id)
        self.assertEqual(d2["usage"]["model"], "segmind/gpt-5.5")
        self.assertIn("usage", d2)


if __name__ == "__main__":
    unittest.main()
