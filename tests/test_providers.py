"""Sağlayıcı seçimi testleri (ağsız): model → doğru URL/auth/gövde (HTTP mock)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm.core.registry import CatalogError, Registry
from adv_llm.providers import ProviderError, invoke

CATALOG = {
    "providers": {
        "segmind": {
            "base_url": "https://api.segmind.com",
            "api_format": "openai",
            "auth": {"header": "x-api-key", "env": "SEGMIND_API_KEY"},
            "llm_path": "/v1/{model}",
            "gemini_wrapper": "messages",
        },
        "deepseek": {
            "base_url": "https://api.deepseek.com/v1",
            "api_format": "openai",
            "auth": {"header": "Authorization", "scheme": "Bearer", "env": "DEEPSEEK_API_KEY"},
            "llm_path": "/chat/completions",
        },
        "openai": {
            "base_url": "https://api.openai.com/v1",
            "api_format": "openai",
            "auth": {"header": "Authorization", "scheme": "Bearer", "env": "OPENAI_API_KEY"},
            "llm_path": "/chat/completions",
        },
        "anthropic": {
            "base_url": "https://api.anthropic.com/v1",
            "api_format": "anthropic",
            "auth": {"header": "x-api-key", "env": "ANTHROPIC_API_KEY"},
            "llm_path": "/messages",
            "system_key": "system",
            "headers": {"anthropic-version": "2023-06-01"},
        },
        "google": {
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "api_format": "gemini",
            "auth": {"header": "x-goog-api-key", "env": "GOOGLE_API_KEY"},
            "llm_path": "/models/{model}:generateContent",
        },
        "openrouter": {
            "base_url": "https://openrouter.ai/api/v1",
            "api_format": "openai",
            "auth": {"header": "Authorization", "scheme": "Bearer", "env": "OPENROUTER_API_KEY"},
            "llm_path": "/chat/completions",
        },
        "llama-swap": {
            "base_url": "http://localhost:11435",
            "base_url_env": "LLAMA_SWAP_BASE_URL",
            "api_format": "openai",
            "llm_path": "/v1/chat/completions",
        },
    },
    "models": [
        {"id": "local/medgemma-2-26b", "provider": "llama-swap",
         "api_model": "MedGemma2-26B-A4B-q8-262k", "api_format": "openai"},
        {"id": "segmind/gpt-5.5", "provider": "segmind", "api_model": "gpt-5.5",
         "api_format": "openai", "effort": {"values": ["low", "high"], "default": "low"}},
        {"id": "segmind/gemini-4-neon", "provider": "segmind", "api_model": "gemini-4-neon",
         "api_format": "gemini"},
        {"id": "deepseek/deepseek-flash", "provider": "deepseek", "api_model": "deepseek-flash",
         "api_format": "openai"},
        {"id": "openai/gpt-4.1", "provider": "openai", "api_model": "gpt-4.1", "api_format": "openai"},
        {"id": "anthropic/claude-sonnet-4", "provider": "anthropic", "api_model": "claude-sonnet-4",
         "api_format": "anthropic"},
        {"id": "google/gemini-2.5-flash", "provider": "google", "api_model": "gemini-2.5-flash",
         "api_format": "gemini"},
        {"id": "openrouter/claude-opus-5.5", "provider": "openrouter",
         "api_model": "anthropic/claude-opus-5.5", "api_format": "openai"},
    ],
}


class FakeResp:
    def __init__(self):
        self.headers = {}


def _registry():
    fd, name = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(CATALOG, f)
    return Registry(catalog_path=Path(name))


def _body(api_format):
    if api_format == "anthropic":
        return {"content": [{"type": "text", "text": "x"}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1}}
    if api_format == "gemini":
        return {"candidates": [{"content": {"parts": [{"text": "x"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}
    return {"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}}


def _get_secret(name, default=""):
    return "test-key"


def _call(model_id, **kw):
    reg = _registry()
    api_format = reg.api_format(model_id)
    with mock.patch(
        "adv_llm.core.http.post_json", return_value=(FakeResp(), _body(api_format))
    ) as m:
        invoke(
            reg, model_id, system="SYS", blocks=[{"label": "c", "text": "x"}],
            get_secret=_get_secret, **kw
        )
    return {
        "url": m.call_args.args[0],
        "headers": m.call_args.kwargs["headers"],
        "json_body": m.call_args.kwargs["json_body"],
    }


class SelectionTest(unittest.TestCase):
    def test_segmind_url_auth_body(self):
        k = _call("segmind/gpt-5.5", effort="high")
        self.assertEqual(k["url"], "https://api.segmind.com/v1/gpt-5.5")
        self.assertEqual(k["headers"]["x-api-key"], "test-key")
        self.assertNotIn("model", k["json_body"])
        self.assertEqual(k["json_body"]["effort"], "high")

    def test_segmind_gemini_wrapper(self):
        k = _call("segmind/gemini-4-neon", effort="high")
        inner = k["json_body"]["messages"]
        self.assertEqual(inner["system_instruction"]["parts"]["text"], "SYS")
        self.assertEqual(inner["contents"][0]["role"], "user")
        self.assertNotIn("system_instruction", k["json_body"])
        self.assertEqual(k["json_body"]["effort"], "high")

    def test_deepseek_model_in_body(self):
        k = _call("deepseek/deepseek-flash")
        self.assertEqual(k["url"], "https://api.deepseek.com/v1/chat/completions")
        self.assertEqual(k["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(k["json_body"]["model"], "deepseek-flash")
        self.assertNotIn("effort", k["json_body"])

    def test_openai_bearer(self):
        k = _call("openai/gpt-4.1")
        self.assertEqual(k["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(k["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(k["json_body"]["model"], "gpt-4.1")

    def test_anthropic_native_system_key_and_headers(self):
        k = _call("anthropic/claude-sonnet-4")
        self.assertEqual(k["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(k["headers"]["x-api-key"], "test-key")
        self.assertEqual(k["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(k["json_body"]["system"], "SYS")  # system_key
        self.assertNotIn("instruction", k["json_body"])
        self.assertEqual(k["json_body"]["model"], "claude-sonnet-4")

    def test_google_generate_content(self):
        k = _call("google/gemini-2.5-flash")
        self.assertEqual(
            k["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
        )
        self.assertEqual(k["headers"]["x-goog-api-key"], "test-key")
        self.assertNotIn("model", k["json_body"])

    def test_openrouter_bearer_and_slash_model(self):
        k = _call("openrouter/claude-opus-5.5")
        self.assertEqual(k["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(k["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(k["json_body"]["model"], "anthropic/claude-opus-5.5")
        self.assertNotIn("effort", k["json_body"])

    def test_llama_swap_base_url_env_and_no_auth(self):
        reg = _registry()
        for env_value, expected in (
            ("", "http://localhost:11435/v1/chat/completions"),
            ("http://llama-host:11435", "http://llama-host:11435/v1/chat/completions"),
        ):
            secret = (lambda v: (lambda name, default="": v if name == "LLAMA_SWAP_BASE_URL" else default))(env_value)
            with mock.patch("adv_llm.core.http.post_json", return_value=(FakeResp(), _body("openai"))) as m:
                invoke(
                    reg, "local/medgemma-2-26b", system="SYS",
                    blocks=[{"label": "c", "text": "x"}], get_secret=secret,
                )
            self.assertEqual(m.call_args.args[0], expected)
            self.assertNotIn("Authorization", m.call_args.kwargs["headers"])
            self.assertEqual(m.call_args.kwargs["json_body"]["model"], "MedGemma2-26B-A4B-q8-262k")


class FailClosedTest(unittest.TestCase):
    def test_missing_key_raises(self):
        reg = _registry()
        with mock.patch("adv_llm.core.http.post_json") as m:
            with self.assertRaises(ProviderError):
                invoke(
                    reg, "segmind/gpt-5.5", system="SYS", blocks=[],
                    get_secret=lambda name, default="": "",
                )
        m.assert_not_called()

    def test_unknown_model_raises(self):
        reg = _registry()
        with self.assertRaises(CatalogError):
            invoke(reg, "segmind/nope", system="SYS", blocks=[], get_secret=_get_secret)


if __name__ == "__main__":
    unittest.main()
