"""Çıktı token bütçesi + kırpılma sinyali testleri (ağsız)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm.core.tokens import is_truncated, max_tokens_for


class MaxTokensTest(unittest.TestCase):
    def test_effort_floors(self):
        self.assertEqual(max_tokens_for("low", {}, {}), 4096)
        self.assertEqual(max_tokens_for("medium", {}, {}), 8192)
        self.assertEqual(max_tokens_for("high", {}, {}), 16384)
        self.assertEqual(max_tokens_for("xhigh", {}, {}), 32768)

    def test_none_effort_uses_medium_floor(self):
        self.assertEqual(max_tokens_for(None, {}, {}), 8192)

    def test_unknown_effort_uses_medium_floor(self):
        self.assertEqual(max_tokens_for("turbo", {}, {}), 8192)

    def test_target_quadrupled_when_higher(self):
        # hedef 5000 token → 20000 > medium tabanı
        self.assertEqual(max_tokens_for("medium", {"output_target_tokens": 5000}, {}), 20000)

    def test_explicit_target_overrides_profile_default(self):
        self.assertEqual(
            max_tokens_for("medium", {"output_target_tokens": 500}, {}, target_tokens=6000), 24000
        )

    def test_profile_default_used_without_explicit_target(self):
        self.assertEqual(max_tokens_for("low", {"output_target_tokens": 4000}, {}), 16000)

    def test_target_never_lowers_floor(self):
        self.assertEqual(max_tokens_for("high", {"output_target_tokens": 100}, {}), 16384)

    def test_catalog_cap_clamps(self):
        self.assertEqual(
            max_tokens_for("xhigh", {"output_target_tokens": 20000}, {"max_output_tokens": 16384}),
            16384,
        )

    def test_bad_target_ignored(self):
        self.assertEqual(max_tokens_for("medium", {"output_target_tokens": "çok"}, {}), 8192)


class TruncatedTest(unittest.TestCase):
    def test_finish_reason_length(self):
        self.assertTrue(is_truncated({"text": "yarım", "finish_reason": "length"}))

    def test_finish_reason_max_tokens(self):
        self.assertTrue(is_truncated({"text": "", "finish_reason": "MAX_TOKENS"}))

    def test_empty_content_with_reasoning_tokens(self):
        # reasoning çıktı bütçesini yedi → içerik boş, token harcanmış
        self.assertTrue(is_truncated({"text": "", "output_tokens": 4096}))

    def test_normal_response(self):
        self.assertFalse(is_truncated({"text": "tamam", "finish_reason": "stop", "output_tokens": 20}))

    def test_empty_without_tokens_is_not_truncated(self):
        self.assertFalse(is_truncated({"text": "", "output_tokens": 0}))


if __name__ == "__main__":
    unittest.main()
