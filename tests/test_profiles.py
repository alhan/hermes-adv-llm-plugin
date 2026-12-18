"""Profil testleri (ağsız): kayıt, doğrulama, çıktı modu, şema, sınır aşımı."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm.core.registry import CatalogError, Registry
from adv_llm.tools import (
    _check_input_size,
    _finalize_output,
    _resolve_effort,
    _response_format,
)

REAL_CATALOG = _ROOT / "catalog" / "models.json"
REAL_PROFILES = _ROOT / "profiles" / "profiles.json"

_SECURITY = {
    "system": "sys",
    "output": {
        "mode": "json",
        "schema": {
            "type": "object",
            "properties": {"findings": {"type": "array", "items": {"type": "object"}}},
            "required": ["findings"],
        },
    },
    "defaults": {"model": "segmind/gpt-5.5", "effort": "high", "max_input_chars": 1000},
}
_TEXT_PROFILE = {"system": "sys", "output": {"mode": "text"}}


def _write_profiles(data) -> str:
    fd, name = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return name


class RealProfilesTest(unittest.TestCase):
    def test_real_profiles_load(self):
        r = Registry(catalog_path=REAL_CATALOG, profiles_path=REAL_PROFILES)
        names = set(r.profiles().keys())
        self.assertEqual(
            names,
            {
                "security_audit",
                "prompt_refine",
                "research_synthesis",
                "compliance_check",
                "test_repair",
                "code_authoring",
                "code_patch",
                "decision",
                "clarify_answer",
                "project_review",
                "medical_consult",
            },
        )
        self.assertEqual(r.profile("security_audit")["output"]["mode"], "json")
        self.assertEqual(r.profile("prompt_refine")["output"]["mode"], "text")
        self.assertEqual(r.profile("test_repair")["output"]["mode"], "json")
        for name in ("code_authoring", "code_patch", "decision", "clarify_answer", "project_review"):
            self.assertEqual(r.profile(name)["output"]["mode"], "json")

    def test_default_models_exist_in_catalog(self):
        r = Registry(catalog_path=REAL_CATALOG, profiles_path=REAL_PROFILES)
        for name, prof in r.profiles().items():
            model = (prof.get("defaults") or {}).get("model")
            self.assertIsNotNone(model, f"{name}: varsayılan model yok")
            r.require_model(model)  # katalogda olmalı (CatalogError raise eder)

    def test_all_profiles_default_effort_medium(self):
        # kullanıcı kararı (2026-10-08): her profil varsayılan effort=medium
        r = Registry(catalog_path=REAL_CATALOG, profiles_path=REAL_PROFILES)
        for name, prof in r.profiles().items():
            self.assertEqual(
                (prof.get("defaults") or {}).get("effort"), "medium", f"{name}: effort medium değil"
            )

    def test_unknown_profile_raises(self):
        r = Registry(catalog_path=REAL_CATALOG, profiles_path=REAL_PROFILES)
        with self.assertRaises(CatalogError):
            r.require_profile("nope")


class TestRepairProfileTest(unittest.TestCase):
    """test_repair profili sözleşmesi: çıktı şeması, kabul/red davranışı."""

    def setUp(self):
        self.reg = Registry(catalog_path=REAL_CATALOG, profiles_path=REAL_PROFILES)
        self.profile = self.reg.require_profile("test_repair")

    def test_defaults_and_required_keys(self):
        model = self.profile["defaults"]["model"]
        self.assertEqual(model, "deepseek/deepseek-v4-pro")
        self.assertEqual(self.profile["defaults"]["effort"], "medium")
        # Model effort destekliyorsa effort kümede; desteklemiyorsa sessizce atılır (None).
        resolved = _resolve_effort(self.reg, model, self.profile["defaults"]["effort"])
        self.assertIn(resolved, (None, "medium"))
        required = self.profile["output"]["schema"]["required"]
        self.assertEqual(
            set(required), {"corrected_test", "changes", "rationale", "selfcheck"}
        )

    def _payload(self, **over):
        data = {
            "corrected_test": {
                "id": "K1.0",
                "user": "u",
                "checker": {"type": "strict_json"},
                "selftest_response": "x",
            },
            "changes": [
                {
                    "field": "customer_sentiment",
                    "cause": "test_kurgusu",
                    "what": "prompt'a ölçüt eklendi",
                    "why": "expected türetilemiyordu",
                }
            ],
            "rationale": "kök neden",
            "selfcheck": "tek doğru cevap kontrolü",
        }
        data.update(over)
        return data

    def test_valid_output_accepted(self):
        out = _finalize_output(json.dumps(self._payload()), self.profile, None)
        self.assertIn("output", out)
        self.assertNotIn("validation_errors", out)

    def test_missing_top_level_key_rejected(self):
        bad = self._payload()
        bad.pop("selfcheck")
        out = _finalize_output(json.dumps(bad), self.profile, None)
        self.assertIn("text", out)
        self.assertIn("validation_errors", out)

    def test_enum_cause_enforced(self):
        bad = self._payload()
        bad["changes"][0]["cause"] = "uydurma"
        out = _finalize_output(json.dumps(bad), self.profile, None)
        self.assertIn("validation_errors", out)

    def test_not_json_falls_back_to_text(self):
        out = _finalize_output("düz metin", self.profile, None)
        self.assertEqual(out, {"text": "düz metin"})


class ProfileValidationTest(unittest.TestCase):
    def _reg(self, data):
        return Registry(
            catalog_path=REAL_CATALOG, profiles_path=Path(_write_profiles(data))
        )

    def test_missing_system_rejected(self):
        p = {"output": {"mode": "text"}}
        with self.assertRaises(CatalogError):
            self._reg({"x": p}).profiles()

    def test_invalid_mode_rejected(self):
        p = {"system": "sys", "output": {"mode": "yaml"}}
        with self.assertRaises(CatalogError):
            self._reg({"x": p}).profiles()


class FinalizeOutputTest(unittest.TestCase):
    def test_text_mode(self):
        out = _finalize_output("hello world", _TEXT_PROFILE, None)
        self.assertEqual(out, {"output": "hello world"})

    def test_text_mode_max_output(self):
        out = _finalize_output("hello world", _TEXT_PROFILE, 5)
        self.assertEqual(out, {"output": "hello"})

    def test_json_mode_valid(self):
        text = json.dumps({"findings": [{"title": "x"}]})
        out = _finalize_output(text, _SECURITY, None)
        self.assertEqual(out["output"]["findings"], [{"title": "x"}])

    def test_json_mode_schema_invalid_falls_back_to_text(self):
        text = json.dumps({"wrong": []})  # "findings" zorunlu eksik
        out = _finalize_output(text, _SECURITY, None)
        self.assertIn("text", out)
        self.assertNotIn("output", out)
        self.assertIn("validation_errors", out)

    def test_json_mode_not_parseable(self):
        text = "not json at all"
        out = _finalize_output(text, _SECURITY, None)
        self.assertEqual(out, {"text": "not json at all"})


class InputSizeTest(unittest.TestCase):
    def test_within_limit(self):
        _check_input_size([{"text": "a" * 100}], 1000)  # raise etmez

    def test_exceed_limit_raises(self):
        with self.assertRaises(CatalogError):
            _check_input_size([{"text": "a" * 1001}], 1000)

    def test_no_limit_ok(self):
        _check_input_size([{"text": "a" * 999999}], None)  # raise etmez


class EffortResolveTest(unittest.TestCase):
    def setUp(self):
        self.reg = Registry(catalog_path=REAL_CATALOG, profiles_path=REAL_PROFILES)

    def test_valid_effort(self):
        self.assertEqual(
            _resolve_effort(self.reg, "segmind/gpt-5.5", "high"), "high"
        )

    def test_invalid_effort_raises(self):
        with self.assertRaises(CatalogError):
            _resolve_effort(self.reg, "segmind/gpt-5.5", "supermax")

    def test_effort_dropped_when_model_has_no_effort(self):
        # deepseek-v4-pro katalogda effort kümesi olmayan model
        self.assertIsNone(_resolve_effort(self.reg, "deepseek/deepseek-v4-pro", "high"))

    def test_none_effort(self):
        self.assertIsNone(_resolve_effort(self.reg, "segmind/gpt-5.5", None))


class ResponseFormatTest(unittest.TestCase):
    def test_json_openai(self):
        self.assertEqual(
            _response_format("openai", {"mode": "json"}), {"type": "json_object"}
        )

    def test_json_anthropic_none(self):
        self.assertIsNone(_response_format("anthropic", {"mode": "json"}))

    def test_text_mode_none(self):
        self.assertIsNone(_response_format("openai", {"mode": "text"}))


if __name__ == "__main__":
    unittest.main()
