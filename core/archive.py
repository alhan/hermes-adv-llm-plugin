"""Danışma arşivi: consult/refine yanıtlarını oturum cwd'sinde docs/danisma/ altına MD kaydeder.

Arşiv yardımcı bir kayıttır; yazma hatası tool çağrısını bozmaz (tools.py yakalar).
"""

from __future__ import annotations

import os
import re
import time

DIRNAME = os.path.join("docs", "danisma")
_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _slug(text: str) -> str:
    return _UNSAFE.sub("-", str(text or "")).strip("-")[:40] or "danisma"


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{base}-{i}{ext}"):
        i += 1
    return f"{base}-{i}{ext}"


def save_answer(
    cwd: str,
    profile: str,
    model: str,
    pack_id: str,
    question,
    text: str,
    usage: dict | None = None,
) -> str:
    """Yanıt MD'sini yazar; cwd'ye göreli yolu döner. Yazma hatasında raise eder."""
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    name = f"{stamp}_{_slug(profile)}_{_slug(pack_id)}.md"
    target_dir = os.path.join(cwd, DIRNAME)
    os.makedirs(target_dir, exist_ok=True)
    path = _unique(os.path.join(target_dir, name))

    lines = [
        f"# adv-llm danışma — {profile}",
        "",
        f"- Tarih: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Profil: {profile}",
        f"- Model: {model}",
        f"- Pack: {pack_id}",
    ]
    if question:
        lines.append(f"- Soru: {question}")
    usage = usage or {}
    if usage:
        lines.append(
            f"- Kullanım: {usage.get('input_tokens')} girdi / "
            f"{usage.get('output_tokens')} çıktı token, ${usage.get('cost_usd')}"
        )
    lines += ["", "## Yanıt", "", str(text or ""), ""]

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return os.path.join(DIRNAME, os.path.basename(path))