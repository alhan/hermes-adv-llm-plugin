"""Çıktı token bütçesi ve kırpılma sinyali (tek yer).

Eksik bütçe = faturalanıp boş/kırpık dönen sorgu; fazla bütçe yalnız üst sınır —
kullanılmayan token ücretlenmez. Kural: `max_tokens = max(floor(effort), hedef×4)`,
katalogda çıktı tavanı varsa ona clamp.
"""

from __future__ import annotations

TOKEN_FLOORS = {"low": 4096, "medium": 8192, "high": 16384, "xhigh": 32768, "max": 32768}
DEFAULT_TOKEN_FLOOR = 8192
TRUNCATED_REASONS = {"length", "max_tokens", "max_output_tokens"}


def max_tokens_for(effort, defaults: dict, model_rec: dict, target_tokens=None) -> int:
    """Çıktı bütçesi: `max(floor(effort), hedef×4)`, katalog çıktı tavanına clamp.

    `target_tokens` çağrı bazlı hedef (sorunun niteliğine göre ajan verir); verilmezse
    profil varsayılanı (`defaults.output_target_tokens`) kullanılır.
    """
    floor = TOKEN_FLOORS.get(effort or "medium", DEFAULT_TOKEN_FLOOR)
    target = target_tokens if isinstance(target_tokens, int) and target_tokens > 0 else (defaults or {}).get(
        "output_target_tokens"
    )
    budget = floor
    if isinstance(target, int) and target > 0:
        budget = max(floor, target * 4)
    cap = (model_rec or {}).get("max_output_tokens")
    if isinstance(cap, int) and cap > 0:
        budget = min(budget, cap)
    return budget


def is_truncated(result: dict) -> bool:
    """`finish_reason` kırpma diyorsa ya da içerik boşken çıktı token'ı harcandıysa."""
    reason = str((result or {}).get("finish_reason") or "").lower()
    if reason in TRUNCATED_REASONS:
        return True
    return (
        not str(result.get("text") or "").strip()
        and int(result.get("output_tokens") or 0) > 0
    )
