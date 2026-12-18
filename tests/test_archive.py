"""Danışma arşivi testleri (ağsız): MD yazımı, çakışma, fail-open davranış."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm import tools
from adv_llm.core import archive


class FakeState:
    def __init__(self):
        self._d = {}

    def get(self, key, default=None):
        return self._d.get(key, default)

    def set(self, key, value):
        self._d[key] = value


class FakeCtx:
    def __init__(self, cfg=None, state=None, cwd=None):
        self._cfg = cfg or {}
        self.state = state or FakeState()
        self._cwd = cwd

    def get_config(self, key, default=None):
        return self._cfg.get(key, default)

    def session_cwd(self):
        if self._cwd is None:
            raise AttributeError("no session_cwd")
        return self._cwd


def _result(text="analiz sonucu", cost=0.01):
    return {
        "provider": "deepseek",
        "model": "deepseek/deepseek-v4-pro",
        "text": text,
        "finish_reason": "stop",
        "input_tokens": 100,
        "output_tokens": 20,
        "cost_usd": cost,
        "cost_microusd": int(cost * 1_000_000),
        "tariff": None,
    }


class SaveAnswerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_file_created_under_docs_danisma(self):
        rel = archive.save_answer(self.cwd, "security_audit", "m1", "abc123", None, "yanıt", {"input_tokens": 5, "output_tokens": 2, "cost_usd": 0.01})
        self.assertTrue(rel.startswith("docs/danisma/") or rel.startswith("docs\\danisma\\"))
        path = Path(self.cwd) / rel
        self.assertTrue(path.exists())
        text = path.read_text(encoding="utf-8")
        self.assertIn("security_audit", text)
        self.assertIn("abc123", text)
        self.assertIn("yanıt", text)
        self.assertIn("## Yanıt", text)

    def test_question_included_for_refine(self):
        rel = archive.save_answer(self.cwd, "p", "m", "pid", "derinleştir", "yanıt2")
        text = (Path(self.cwd) / rel).read_text(encoding="utf-8")
        self.assertIn("derinleştir", text)

    def test_collision_gets_unique_name(self):
        with mock.patch("adv_llm.core.archive.time.strftime", return_value="FIXED"):
            rel1 = archive.save_answer(self.cwd, "p", "m", "same", None, "bir")
            rel2 = archive.save_answer(self.cwd, "p", "m", "same", None, "iki")
        self.assertNotEqual(rel1, rel2)
        self.assertTrue(rel2.endswith("-2.md"))
        self.assertTrue((Path(self.cwd) / rel1).exists())
        self.assertTrue((Path(self.cwd) / rel2).exists())

    def test_unsafe_chars_slugified(self):
        rel = archive.save_answer(self.cwd, "güvenlik/audit x", "m", "p k", None, "y")
        base = Path(rel).name
        self.assertTrue(base.endswith(".md"))
        self.assertNotIn(" ", base)
        self.assertTrue((Path(self.cwd) / rel).exists())


class ArchiveIntegrationTest(unittest.TestCase):
    """consult/refine sonrası docs/danisma yazımı + fail-open."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = self.tmp.name
        self.state = FakeState()
        tools.set_state(self.state)
        from adv_llm.core import config

        self.config = config
        config.set_ctx(FakeCtx({"clarify_autoanswer": {"budget_usd": 2.0}}, self.state, self.cwd))

    def tearDown(self):
        self.config.set_ctx(None)
        self.tmp.cleanup()

    def test_consult_writes_archive(self):
        with mock.patch.object(tools, "invoke", return_value=_result()):
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"},
                    session_id="s1",
                )
            )
        self.assertIn("archive", out)
        path = Path(self.cwd) / out["archive"]
        self.assertTrue(path.exists())
        self.assertIn("analiz sonucu", path.read_text(encoding="utf-8"))

    def test_refine_writes_archive_with_question(self):
        with mock.patch.object(tools, "invoke", return_value=_result()):
            tools.consult(
                {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"},
                session_id="s1",
            )
            pack_id = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"},
                    session_id="s1",
                )
            )["pack_id"]
            out = json.loads(
                tools.refine({"pack_id": pack_id, "question": "ikinci tur"}, session_id="s1")
            )
        self.assertIn("archive", out)
        text = (Path(self.cwd) / out["archive"]).read_text(encoding="utf-8")
        self.assertIn("ikinci tur", text)

    def test_no_cwd_skips_silently(self):
        self.config.set_ctx(FakeCtx({"clarify_autoanswer": {"budget_usd": 2.0}}, self.state, None))
        with mock.patch.object(tools, "invoke", return_value=_result()):
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"},
                    session_id="s1",
                )
            )
        self.assertNotIn("archive", out)
        self.assertNotIn("archive_error", out)
        self.assertEqual(out.get("output"), "analiz sonucu")

    def test_write_error_is_fail_open(self):
        with mock.patch.object(tools, "invoke", return_value=_result()), mock.patch.object(
            tools.archive_core, "save_answer", side_effect=OSError("disk full")
        ):
            out = json.loads(
                tools.consult(
                    {"payload_blocks": [{"text": "x"}], "profile": "prompt_refine"},
                    session_id="s1",
                )
            )
        self.assertIn("archive_error", out)
        self.assertIn("disk full", out["archive_error"])
        # ücretli tur sonuçları yerinde
        self.assertEqual(out.get("output"), "analiz sonucu")
        self.assertIn("usage", out)


if __name__ == "__main__":
    unittest.main()