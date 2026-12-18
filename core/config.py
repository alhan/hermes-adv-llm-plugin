"""Plugin ayarlarına canlı erişim (`ctx.get_config`) ve bütçe varsayılanı.

`plugins.entries.adv-llm.settings.clarify_autoanswer` altındaki sözlük okunur.
Ayar yoksa kod varsayılanları geçerlidir: özellik AÇIK, oturum tavanı $2.
"""

from __future__ import annotations

DEFAULT_BUDGET_USD = 2.0
CONFIG_KEY = "clarify_autoanswer"

_CTX = None


def set_ctx(ctx) -> None:
    global _CTX
    _CTX = ctx


def plugin_config() -> dict:
    """Ayarları her çağrıda okur (config değişikliği restart gerektirmez)."""
    if _CTX is None:
        return {}
    try:
        cfg = _CTX.get_config(CONFIG_KEY, {})
    except Exception:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def plugin_state():
    """Kayıt anındaki PluginState (pack/bütçe/denetim kayıtları buraya yazılır)."""
    return _CTX.state if _CTX is not None else None


def session_cwd() -> str:
    """Oturumun kayıtlı cwd'si (proje klasörü); alınamazsa boş string."""
    if _CTX is None:
        return ""
    try:
        return str(_CTX.session_cwd() or "")
    except Exception:
        return ""


def budget_usd() -> float:
    try:
        value = float(plugin_config().get("budget_usd", DEFAULT_BUDGET_USD))
    except (TypeError, ValueError):
        return DEFAULT_BUDGET_USD
    return value if value > 0 else DEFAULT_BUDGET_USD
