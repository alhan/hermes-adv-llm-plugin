"""Zarf testleri (ağsız): 3 format için gövde kurma + yanıt çözme."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm.core.envelope import (
    EnvelopeError,
    build_body,
    parse_response,
    render_blocks,
)

SYS = "Kıdemli güvenlik mühendisisin."
BLOCKS = [
    {"label": "content", "text": "def f(x):\n    return eval(x)"},
    {"label": "rules", "text": "OWASP Top 10"},
]


class RenderBlocksTest(unittest.TestCase):
    def test_labeled_blocks(self):
        out = render_blocks(BLOCKS)
        self.assertIn("[content]", out)
        self.assertIn("[rules]", out)
        self.assertIn("def f(x):", out)

    def test_unlabeled_block_kept_raw(self):
        out = render_blocks([{"text": "raw text"}])
        self.assertEqual(out, "raw text")


class BuildBodyTest(unittest.TestCase):
    def test_openai_body(self):
        body = build_body("openai", system=SYS, blocks=BLOCKS, effort="high")
        msgs = body["messages"]
        self.assertEqual(msgs[0], {"role": "system", "content": SYS})
        self.assertEqual(msgs[1]["role"], "user")
        self.assertIn("[content]", msgs[1]["content"])
        self.assertEqual(body["effort"], "high")
        self.assertNotIn("response_format", body)

    def test_openai_no_effort(self):
        body = build_body("openai", system=SYS, blocks=BLOCKS)
        self.assertNotIn("effort", body)

    def test_anthropic_body(self):
        body = build_body("anthropic", system=SYS, blocks=BLOCKS)
        self.assertEqual(body["instruction"], SYS)  # Segmind zarfı
        user = body["messages"][0]
        self.assertEqual(user["role"], "user")
        self.assertEqual(user["content"][0]["type"], "text")
        self.assertIn("[content]", user["content"][0]["text"])

    def test_anthropic_system_key_override(self):
        body = build_body("anthropic", system=SYS, blocks=BLOCKS, system_key="system")
        self.assertEqual(body["system"], SYS)
        self.assertNotIn("instruction", body)

    def test_gemini_body(self):
        body = build_body("gemini", system=SYS, blocks=BLOCKS)
        self.assertEqual(body["system_instruction"]["parts"]["text"], SYS)
        c = body["contents"][0]
        self.assertEqual(c["role"], "user")
        self.assertIn("[content]", c["parts"][0]["text"])

    def test_gemini_body_segmind_wrapper(self):
        body = build_body("gemini", system=SYS, blocks=BLOCKS, gemini_wrapper="messages")
        inner = body["messages"]
        self.assertEqual(inner["system_instruction"]["parts"]["text"], SYS)
        self.assertEqual(inner["contents"][0]["role"], "user")
        self.assertNotIn("system_instruction", body)

    def test_response_format_placed(self):
        rf = {"type": "json_object"}
        body = build_body("openai", system=SYS, blocks=BLOCKS, response_format=rf)
        self.assertEqual(body["response_format"], rf)

    def test_unknown_format_raises(self):
        with self.assertRaises(EnvelopeError):
            build_body("soap", system=SYS, blocks=BLOCKS)


class ParseResponseTest(unittest.TestCase):
    def test_openai_response(self):
        resp = {
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "bulgu listesi"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        }
        out = parse_response("openai", resp)
        self.assertEqual(out["text"], "bulgu listesi")
        self.assertEqual(out["input_tokens"], 100)
        self.assertEqual(out["output_tokens"], 50)
        self.assertEqual(out["finish_reason"], "stop")

    def test_anthropic_response(self):
        resp = {
            "content": [{"type": "text", "text": "birinci "}, {"type": "text", "text": "ikinci"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 50},
        }
        out = parse_response("anthropic", resp)
        self.assertEqual(out["text"], "birinci ikinci")
        self.assertEqual(out["input_tokens"], 100)
        self.assertEqual(out["output_tokens"], 50)
        self.assertEqual(out["finish_reason"], "end_turn")

    def test_gemini_response(self):
        resp = {
            "candidates": [
                {
                    "content": {"parts": [{"text": "özet "}, {"text": "sonuç"}], "role": "model"},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 100,
                "candidatesTokenCount": 50,
                "totalTokenCount": 150,
            },
        }
        out = parse_response("gemini", resp)
        self.assertEqual(out["text"], "özet sonuç")
        self.assertEqual(out["input_tokens"], 100)
        self.assertEqual(out["output_tokens"], 50)
        self.assertEqual(out["finish_reason"], "STOP")

    def test_openai_missing_choices_raises(self):
        with self.assertRaises(EnvelopeError):
            parse_response("openai", {"usage": {}})

    def test_gemini_missing_candidates_raises(self):
        with self.assertRaises(EnvelopeError):
            parse_response("gemini", {})


class MaxTokensBodyTest(unittest.TestCase):
    def test_openai_max_tokens(self):
        body = build_body("openai", system=SYS, blocks=BLOCKS, max_tokens=8192)
        self.assertEqual(body["max_tokens"], 8192)

    def test_anthropic_max_tokens(self):
        body = build_body("anthropic", system=SYS, blocks=BLOCKS, max_tokens=16384)
        self.assertEqual(body["max_tokens"], 16384)

    def test_gemini_max_tokens_top_level(self):
        body = build_body("gemini", system=SYS, blocks=BLOCKS, gemini_wrapper="messages", max_tokens=8192)
        self.assertEqual(body["max_tokens"], 8192)
        self.assertIn("messages", body)

    def test_gemini_native_max_tokens_generation_config(self):
        body = build_body("gemini", system=SYS, blocks=BLOCKS, max_tokens=8192)
        self.assertNotIn("max_tokens", body)
        self.assertNotIn("messages", body)
        self.assertEqual(body["generationConfig"]["maxOutputTokens"], 8192)

    def test_absent_when_none(self):
        for fmt in ("openai", "anthropic", "gemini"):
            self.assertNotIn("max_tokens", build_body(fmt, system=SYS, blocks=BLOCKS))


if __name__ == "__main__":
    unittest.main()
