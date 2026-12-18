"""Katalog + registry testleri (ağsız)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from adv_llm.core import registry as reg
from adv_llm.core.registry import CatalogError, Registry

REAL_CATALOG = _ROOT / "catalog" / "models.json"


def _write(data) -> str:
    fd, name = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return name


def _base_catalog() -> dict:
    return {
        "providers": {
            "segmind": {
                "base_url": "https://api.segmind.com",
                "api_format": "openai",
                "auth": {"header": "x-api-key", "env": "SEGMIND_API_KEY"},
                "llm_path": "/v1/{model}",
            }
        },
        "models": [
            {
                "id": "segmind/gpt-5.5",
                "provider": "segmind",
                "api_model": "gpt-5.5",
                "api_format": "openai",
                "effort": {"values": ["none", "low", "medium"], "default": "none"},
            }
        ],
    }


class RealCatalogTest(unittest.TestCase):
    def test_real_catalog_loads_and_resolves(self):
        r = Registry(catalog_path=REAL_CATALOG)
        ids = {m["id"] for m in r.models()}
        # her profil varsayılanı katalogda çözülebilmeli; her model provider'ına bağlanabilmeli
        for mid in ids:
            r.api_format(mid)
            r.api_model(mid)
        self.assertIn("segmind/gpt-5.5", ids)
        self.assertIn("segmind/claude-opus-5.5", ids)
        self.assertEqual(r.api_format("segmind/gpt-5.5"), "openai")
        self.assertEqual(r.api_format("segmind/claude-opus-5.5"), "anthropic")
        self.assertEqual(r.api_format("segmind/gemini-3.8-flash"), "gemini")
        self.assertEqual(r.api_format("deepseek/deepseek-v4-pro"), "openai")
        self.assertEqual(r.api_model("segmind/gpt-5.5"), "gpt-5.5")
        self.assertEqual(r.pricing("segmind/gpt-5.5")["in_per_m"], 6.25)


class ValidationTest(unittest.TestCase):
    def _registry(self, data):
        return Registry(catalog_path=Path(_write(data)))

    def test_missing_id_rejected(self):
        cat = _base_catalog()
        del cat["models"][0]["id"]
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_missing_provider_rejected(self):
        cat = _base_catalog()
        del cat["models"][0]["provider"]
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_unknown_provider_rejected(self):
        cat = _base_catalog()
        cat["models"][0]["provider"] = "nope"
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_invalid_api_format_rejected(self):
        cat = _base_catalog()
        cat["models"][0]["api_format"] = "soap"
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_invalid_provider_api_format_rejected(self):
        cat = _base_catalog()
        cat["providers"]["segmind"]["api_format"] = "soap"
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_effort_default_outside_values_rejected(self):
        cat = _base_catalog()
        cat["models"][0]["effort"]["default"] = "xhigh"
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_effort_empty_values_rejected(self):
        cat = _base_catalog()
        cat["models"][0]["effort"]["values"] = []
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()

    def test_duplicate_id_rejected(self):
        cat = _base_catalog()
        cat["models"].append(dict(cat["models"][0]))
        with self.assertRaises(CatalogError):
            self._registry(cat).catalog()


class ResolutionTest(unittest.TestCase):
    def _registry(self, data):
        return Registry(catalog_path=Path(_write(data)))

    def test_api_format_defaults_to_provider(self):
        cat = _base_catalog()
        del cat["models"][0]["api_format"]  # model api_format yok → provider default
        r = self._registry(cat)
        self.assertEqual(r.api_format("segmind/gpt-5.5"), "openai")

    def test_api_model_derived_from_id(self):
        cat = _base_catalog()
        del cat["models"][0]["api_model"]
        r = self._registry(cat)
        self.assertEqual(r.api_model("segmind/gpt-5.5"), "gpt-5.5")

    def test_unknown_model_raises(self):
        r = self._registry(_base_catalog())
        with self.assertRaises(CatalogError):
            r.require_model("segmind/nope")

    def test_effort_values_and_default(self):
        r = self._registry(_base_catalog())
        self.assertEqual(r.effort_values("segmind/gpt-5.5"), ["none", "low", "medium"])
        self.assertEqual(r.default_effort("segmind/gpt-5.5"), "none")


class MtimeCacheTest(unittest.TestCase):
    def test_cache_invalidated_on_mtime_change(self):
        name = _write(_base_catalog())
        r = Registry(catalog_path=Path(name))
        first = r.catalog()
        second = r.catalog()
        self.assertIs(first, second)  # aynı mtime → cache

        # dosyaya dokun (mtime değişsin)
        time.sleep(0.01)
        os.utime(name, None)
        third = r.catalog()
        self.assertIsNot(first, third)

        os.unlink(name)


if __name__ == "__main__":
    unittest.main()
