"""Oturum bazlı ücretli çağrı bütçesi.

Harcama µUSD (int) olarak tutulur — float birikimi kuruş kaydırmaz.
`state` bir `.get(key, default)` / `.set(key, value)` facade'ıdır (PluginState;
testlerde in-memory fake). Süreç yeniden başlarsa sayaç sıfırlanır (oturum bazlı).
"""

from __future__ import annotations

import time

BUDGET_KEY = "budget"
_MAX_SESSIONS = 50


def _key(session_id) -> str:
    return str(session_id or "_global")


def _load(state) -> dict:
    data = state.get(BUDGET_KEY, {}) if state is not None else {}
    return data if isinstance(data, dict) else {}


def _entry(data: dict, key: str) -> dict:
    entry = data.get(key)
    if not isinstance(entry, dict):
        entry = {"spent_microusd": 0, "calls": 0, "by_kind": {}}
    return entry


def spent_usd(state, session_id) -> float:
    entry = _entry(_load(state), _key(session_id))
    return (entry.get("spent_microusd") or 0) / 1_000_000


def remaining_usd(state, session_id, budget_usd) -> float:
    return max(0.0, float(budget_usd) - spent_usd(state, session_id))


def can_spend(state, session_id, budget_usd) -> bool:
    """Tavan aşılmadıysa True. Tavan == harcama → çağrı yapılmaz."""
    return spent_usd(state, session_id) < float(budget_usd)


def record(state, session_id, cost_usd, kind: str = "call") -> dict:
    """Bir çağrının maliyetini oturuma yazar; güncel girdiyi döner."""
    data = _load(state)
    key = _key(session_id)
    entry = _entry(data, key)
    micro = int(round(float(cost_usd or 0) * 1_000_000))
    entry["spent_microusd"] = int(entry.get("spent_microusd") or 0) + micro
    entry["calls"] = int(entry.get("calls") or 0) + 1
    existing = entry.get("by_kind")
    by_kind: dict = existing if isinstance(existing, dict) else {}
    by_kind[kind] = int(by_kind.get(kind) or 0) + micro
    entry["by_kind"] = by_kind
    entry["last_at"] = time.time()
    data[key] = entry
    _prune(data)
    if state is not None:
        state.set(BUDGET_KEY, data)
    return entry


def _prune(data: dict) -> None:
    if len(data) <= _MAX_SESSIONS:
        return
    oldest = sorted(data, key=lambda k: (data[k] or {}).get("last_at", 0.0))[
        : len(data) - _MAX_SESSIONS
    ]
    for key in oldest:
        data.pop(key, None)


def snapshot(state, session_id, budget_usd) -> dict:
    return {
        "session_id": _key(session_id),
        "budget_usd": round(float(budget_usd), 4),
        "spent_usd": round(spent_usd(state, session_id), 6),
        "remaining_usd": round(remaining_usd(state, session_id, budget_usd), 6),
    }
