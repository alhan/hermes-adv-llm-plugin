"""Model kataloğu + profil okuma (mtime cache) ve model→provider/api_format/effort çözümü.

Katalog ve profiller elle düzenlenen JSON dosyalarıdır. Bu modül onları okur,
geçerler ve çözümler; HTTP/zarf katmanına giren tek bilgi kaynağıdır.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

_PLUGIN_ROOT = Path(__file__).resolve().parent.parent

VALID_API_FORMATS = {"openai", "anthropic", "gemini"}


class CatalogError(ValueError):
    """Katalog/profil geçersiz ya da istenen kayıt yok."""


def _load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _plugin_dir() -> Path:
    return _PLUGIN_ROOT


def _validate_catalog(cat: dict) -> None:
    if not isinstance(cat, dict):
        raise CatalogError("katalog kökü nesne olmalı")
    providers = cat.get("providers")
    if not isinstance(providers, dict):
        raise CatalogError("katalog.providers eksik veya nesne değil")
    models = cat.get("models")
    if not isinstance(models, list):
        raise CatalogError("katalog.models eksik veya liste değil")

    for name, prov in providers.items():
        if not isinstance(prov, dict):
            raise CatalogError(f"provider kaydı nesne olmalı: {name}")
        af = prov.get("api_format")
        if af is not None and af not in VALID_API_FORMATS:
            raise CatalogError(f"geçersiz provider api_format: {af!r} ({name})")

    seen: set[str] = set()
    for m in models:
        if not isinstance(m, dict):
            raise CatalogError("model kaydı nesne olmalı")
        mid = m.get("id")
        if not mid:
            raise CatalogError("model.id zorunlu")
        if mid in seen:
            raise CatalogError(f"yinelenen model id: {mid}")
        seen.add(mid)
        prov_name = m.get("provider")
        if not prov_name:
            raise CatalogError(f"model.provider zorunlu: {mid}")
        if prov_name not in providers:
            raise CatalogError(f"bilinmeyen provider: {prov_name!r} ({mid})")

        af = m.get("api_format")
        if af is not None and af not in VALID_API_FORMATS:
            raise CatalogError(f"geçersiz api_format: {af!r} ({mid})")

        eff = m.get("effort")
        if eff is not None:
            if not isinstance(eff, dict):
                raise CatalogError(f"model.effort nesne olmalı: {mid}")
            values = eff.get("values")
            if not isinstance(values, list) or not values:
                raise CatalogError(f"model.effort.values boş olamaz: {mid}")
            default = eff.get("default")
            if default is not None and default not in values:
                raise CatalogError(f"effort.default ({default!r}) values içinde değil: {mid}")


def _validate_profiles(profiles: dict) -> None:
    if not isinstance(profiles, dict):
        raise CatalogError("profil kökü nesne olmalı")
    for name, prof in profiles.items():
        if not isinstance(prof, dict):
            raise CatalogError(f"profil kaydı nesne olmalı: {name}")
        if not prof.get("system"):
            raise CatalogError(f"profil.system zorunlu: {name}")
        out = prof.get("output")
        if not isinstance(out, dict) or out.get("mode") not in ("text", "json"):
            raise CatalogError(f"profil.output.mode text|json olmalı: {name}")
        if out.get("mode") == "json":
            schema = out.get("schema")
            if schema is not None and not isinstance(schema, dict):
                raise CatalogError(f"profil.output.schema nesne olmalı: {name}")


class Registry:
    """Katalog/profil dosyalarını mtime cache ile okur; model çözümü yapar."""

    def __init__(self, catalog_path: Optional[Path] = None, profiles_path: Optional[Path] = None):
        self._catalog_path = (
            Path(catalog_path) if catalog_path else _plugin_dir() / "catalog" / "models.json"
        )
        self._profiles_path = (
            Path(profiles_path) if profiles_path else _plugin_dir() / "profiles" / "profiles.json"
        )
        self._catalog: Optional[dict] = None
        self._catalog_mtime: Optional[float] = None
        self._profiles: Optional[dict] = None
        self._profiles_mtime: Optional[float] = None

    # -- catalog -----------------------------------------------------

    def catalog(self) -> dict:
        path = self._catalog_path
        mtime = path.stat().st_mtime
        if self._catalog is None or mtime != self._catalog_mtime:
            self._catalog = _load_json(path)
            self._catalog_mtime = mtime
            _validate_catalog(self._catalog)
        return self._catalog

    def providers(self) -> dict:
        return self.catalog().get("providers", {})

    def models(self) -> list:
        return self.catalog().get("models", [])

    def provider(self, name: str) -> Optional[dict]:
        return self.providers().get(name)

    def model(self, model_id: str) -> Optional[dict]:
        for m in self.models():
            if m.get("id") == model_id:
                return m
        return None

    def require_model(self, model_id: str) -> dict:
        m = self.model(model_id)
        if m is None:
            raise CatalogError(f"katalogda olmayan model: {model_id}")
        return m

    def api_model(self, model_id: str) -> str:
        m = self.require_model(model_id)
        return m.get("api_model") or model_id.split("/", 1)[-1]

    def api_format(self, model_id: str) -> str:
        m = self.require_model(model_id)
        if m.get("api_format"):
            return m["api_format"]
        prov = self.provider(m["provider"])
        if prov is None:
            raise CatalogError(f"modelin provider'ı yok: {m['provider']!r}")
        return prov.get("api_format", "openai")

    def effort(self, model_id: str) -> dict:
        return self.require_model(model_id).get("effort") or {}

    def effort_values(self, model_id: str) -> list:
        return self.effort(model_id).get("values", [])

    def default_effort(self, model_id: str) -> Optional[str]:
        return self.effort(model_id).get("default")

    def pricing(self, model_id: str) -> dict:
        return self.require_model(model_id).get("pricing") or {}

    def provider_for(self, model_id: str) -> dict:
        m = self.require_model(model_id)
        prov = self.provider(m["provider"])
        if prov is None:
            raise CatalogError(f"modelin provider'ı yok: {m['provider']!r}")
        return prov

    # -- profiles ----------------------------------------------------

    def profiles(self) -> dict:
        path = self._profiles_path
        mtime = path.stat().st_mtime
        if self._profiles is None or mtime != self._profiles_mtime:
            self._profiles = _load_json(path)
            self._profiles_mtime = mtime
            _validate_profiles(self._profiles)
        return self._profiles

    def profile(self, name: str) -> Optional[dict]:
        return self.profiles().get(name)

    def require_profile(self, name: str) -> dict:
        p = self.profile(name)
        if p is None:
            raise CatalogError(f"tanımsız profil: {name}")
        return p
