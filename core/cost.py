"""Maliyet çıkarma ve saklama (µUSD).

Sıra: sağlayıcı yanıtı (x-cost header / metrics.cost gövdesi) → katalog fiyat
tablosu (katmanlı) → 0. Alt-kuruş değerler µUSD (USD × 1e6) saklanır ki
yuvarlanıp kaybolmasın.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

# Bilimsel gösterim desteklenmeli: segmind x-cost "5.609e-05" biçiminde gelir;
# üssüz regex mantıyı 100.000x şişirir (5.609 $ raporlanır).
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _parse_number(value) -> Optional[float]:
    """Değerden ilk sayıyı çıkarır; `0.00015`, `$0.00015`, `0.00015 USD`."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = _NUM_RE.search(str(value))
    return float(m.group()) if m else None


def _normalize_headers(headers) -> dict:
    out = {}
    for k, v in (headers or {}).items():
        out[str(k).lower()] = v
    return out


def _find_cost_in_body(node):
    """Gövdede adında 'cost' geçen ilk anahtarın değerini bulur (recursive)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if "cost" in str(k).lower():
                n = _parse_number(v)
                if n is not None:
                    return n
        for v in node.values():
            n = _find_cost_in_body(v)
            if n is not None:
                return n
    elif isinstance(node, list):
        for item in node:
            n = _find_cost_in_body(item)
            if n is not None:
                return n
    return None


def extract_response_cost(headers=None, body=None) -> Optional[float]:
    """Yanıttan gerçek maliyeti çıkarır; yoksa None.

    Öncelik: tam `x-cost` header → adında 'cost' geçen header → gövdede
    adında 'cost' geçen anahtar (örn. `metrics.cost`). `remaining_credits`
    adında 'cost' yoktur, eşleşmez.
    """
    norm = _normalize_headers(headers)

    val = norm.get("x-cost")
    if val is not None:
        n = _parse_number(val)
        if n is not None:
            return n

    for k, v in norm.items():
        if "cost" in k:
            n = _parse_number(v)
            if n is not None:
                return n

    return _find_cost_in_body(body)


def usd_to_microusd(usd: float) -> int:
    """USD → microUSD (0.00015 USD → 150)."""
    return int(round(usd * 1_000_000))


def microusd_to_usd(microusd: int) -> float:
    return microusd / 1_000_000


def catalog_cost_usd(pricing, input_tokens: int, output_tokens: int) -> float:
    """Katalog fiyat tablosundan (katmanlı) maliyeti hesaplar; yoksa 0."""
    if not pricing:
        return 0.0
    in_per_m = pricing.get("in_per_m") or 0.0
    out_per_m = pricing.get("out_per_m") or 0.0
    tier_tokens = pricing.get("tier_tokens") or 0
    in_per_m_gt = pricing.get("in_per_m_gt") if pricing.get("in_per_m_gt") is not None else in_per_m
    out_per_m_gt = pricing.get("out_per_m_gt") if pricing.get("out_per_m_gt") is not None else out_per_m

    input_tokens = max(0, input_tokens or 0)
    output_tokens = max(0, output_tokens or 0)

    if tier_tokens > 0:
        base_in = min(input_tokens, tier_tokens)
        gt_in = max(0, input_tokens - tier_tokens)
        base_out = min(output_tokens, tier_tokens)
        gt_out = max(0, output_tokens - tier_tokens)
        in_cost = (base_in / 1e6) * in_per_m + (gt_in / 1e6) * in_per_m_gt
        out_cost = (base_out / 1e6) * out_per_m + (gt_out / 1e6) * out_per_m_gt
    else:
        in_cost = (input_tokens / 1e6) * in_per_m
        out_cost = (output_tokens / 1e6) * out_per_m

    return in_cost + out_cost


def resolve_cost_usd(response_cost, pricing, input_tokens: int, output_tokens: int) -> float:
    """Gerçek maliyet (yanıt) → katalog tablosu → 0 sırasıyla çözümler."""
    if response_cost is not None:
        return response_cost
    return catalog_cost_usd(pricing, input_tokens, output_tokens)


def active_pricing(pricing, windows=None, holidays=None, now=None):
    """Tarife seçimi: (geçerli fiyat tablosu, 'peak' | 'off_peak' | None).

    `pricing.peak` doluysa ve `windows` (UTC, "HH:MM-HH:MM", hafta içi) verilmişse
    şu anki saate göre zirve/normal tarife döner; `holidays` (ISO tarih listesi,
    Çin resmi tatilleri) günün tamamı off-peak sayılır."""
    if not pricing or not pricing.get("peak") or not windows:
        return pricing, None
    now = now or datetime.now(timezone.utc)
    if holidays and now.date().isoformat() in holidays:
        return pricing, "off_peak"
    hm = now.strftime("%H:%M")
    if now.weekday() < 5 and any(a <= hm < b for a, b in (w.split("-") for w in windows)):
        merged = {k: v for k, v in pricing.items() if k != "peak"}
        merged.update(pricing["peak"])
        return merged, "peak"
    return pricing, "off_peak"
