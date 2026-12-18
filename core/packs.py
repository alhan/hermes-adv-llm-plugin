"""Pack yönetimi: oluştur/kaydet/yükle (ctx.state), tur geçmişi, boyut sınırı.

Pack'ler `ctx.state` (PluginState) üzerinde tek bir `packs` anahtarı altında
tutulur; `state` argümanı bir `.get(key, default)` / `.set(key, value)` facade'ıdır
(gerçekte PluginState; testlerde in-memory fake).
"""

from __future__ import annotations

import time
import uuid
from typing import Optional

_PACKS_KEY = "packs"
MAX_PACKS = 50


def new_pack_id() -> str:
    return uuid.uuid4().hex[:12]


def create_pack(pack_id: str, blocks, profile: str, model: str) -> dict:
    return {
        "pack_id": pack_id,
        "profile": profile,
        "model": model,
        "blocks": blocks,
        "created_at": time.time(),
        "turns": [],
    }


def load_packs(state) -> dict:
    if state is None:
        return {}
    packs = state.get(_PACKS_KEY, {})
    return packs if isinstance(packs, dict) else {}


def save_packs(state, packs: dict) -> None:
    if state is None:
        return
    state.set(_PACKS_KEY, packs)


def get_pack(state, pack_id: str) -> Optional[dict]:
    return load_packs(state).get(pack_id)


def _evict(packs: dict) -> None:
    if len(packs) <= MAX_PACKS:
        return
    oldest = sorted(packs, key=lambda p: packs[p].get("created_at", 0.0))[
        : len(packs) - MAX_PACKS
    ]
    for pid in oldest:
        packs.pop(pid, None)


def store_pack(state, pack: dict) -> None:
    packs = load_packs(state)
    packs[pack["pack_id"]] = pack
    _evict(packs)
    save_packs(state, packs)


def append_turn(pack: dict, question, text: str, usage: dict) -> dict:
    pack.setdefault("turns", []).append(
        {"question": question, "text": text, "usage": usage}
    )
    return pack


def render_turns(turns) -> str:
    parts = []
    for i, t in enumerate(turns or [], start=1):
        parts.append(f"--- önceki tur {i} ---")
        if t.get("question"):
            parts.append(f"Soru: {t['question']}")
        parts.append(str(t.get("text") or ""))
    return "\n".join(parts)


def refine_blocks(pack: dict, question) -> list:
    """refine için blok listesi: orijinal bloklar + önceki tur çıktıları + soru."""
    blocks = list(pack.get("blocks") or [])
    history = render_turns(pack.get("turns") or [])
    if history:
        blocks.append({"label": "prior", "text": history})
    if question:
        blocks.append({"label": "question", "text": question})
    return blocks
