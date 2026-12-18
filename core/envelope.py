"""Üç zarf için istek gövdesi kurma + yanıt çözme (openai | anthropic | gemini).

Zarf seçimi katalogdaki `api_format` alanından gelir — kod modele bakmaz.
`system`/`blocks` profil ve payload'dan gelir; `effort`/`response_format` yalnız
kabul eden sağlayıcılarda (Segmind) gönderilir; native sağlayıcılar bunları
göndermez (çağıran taraf `None` geçer).
"""

from __future__ import annotations

from typing import Optional

VALID_API_FORMATS = {"openai", "anthropic", "gemini"}


class EnvelopeError(ValueError):
    """Bilinmeyen zarf ya da çözülemeyen yanıt biçimi."""


def render_blocks(blocks) -> str:
    """Etiketli blokları tek veri metnine çevirir. Bloklar VERİDİR, talimat değildir."""
    parts = []
    for b in blocks:
        label = (b.get("label") or "").strip()
        text = b.get("text") or ""
        if label:
            parts.append(f"[{label}]\n{text}")
        else:
            parts.append(text)
    return "\n\n".join(parts)


def build_body(
    api_format: str,
    *,
    system: str,
    blocks,
    effort: Optional[str] = None,
    response_format: Optional[dict] = None,
    system_key: Optional[str] = None,
    gemini_wrapper: Optional[str] = None,
    max_tokens: Optional[int] = None,
) -> dict:
    """Üç zarftan biri için istek gövdesi kurar.

    `system_key`: anthropic zarfında sistem alanının adı. Segmind "instruction"
    kullanır; native Anthropic "system" ister (S8'de çağıran verir).
    `gemini_wrapper`: gemini gövdesini saran üst seviye anahtar — Segmind "messages"
    ister; native Google generateContent sarmalamaz.
    `max_tokens`: çıktı üst sınırı. openai/anthropic'te ve Segmind gemini zarfında ÜST DÜZEY
    alan olarak yazılır (Segmind gemini zarfı da `messages` sarmalının yanında okur — ai-shared
    sözleşmesi); native Google generateContent'ta `generationConfig.maxOutputTokens` olarak.
    """
    if api_format not in VALID_API_FORMATS:
        raise EnvelopeError(f"bilinmeyen api_format: {api_format!r}")

    user_text = render_blocks(blocks)

    body: dict
    if api_format == "openai":
        body = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_text},
            ]
        }
    elif api_format == "anthropic":
        key = system_key or "instruction"
        body = {
            key: system,
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": user_text}]}
            ],
        }
    else:  # gemini
        inner = {
            "system_instruction": {"parts": {"text": system}},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        }
        body = {gemini_wrapper: inner} if gemini_wrapper else inner

    extra: dict = {}
    if effort:
        extra["effort"] = effort
    if response_format is not None:
        extra["response_format"] = response_format
    if max_tokens:
        if api_format == "gemini" and not gemini_wrapper:
            body.setdefault("generationConfig", {})["maxOutputTokens"] = int(max_tokens)
        else:
            extra["max_tokens"] = int(max_tokens)
    body.update(extra)

    return body


def _first_text(parts) -> str:
    """Gemini `parts` listesinden tüm text parçalarını birleştirir."""
    chunks = []
    for p in parts:
        if isinstance(p, dict) and isinstance(p.get("text"), str):
            chunks.append(p["text"])
    return "".join(chunks)


def parse_response(api_format: str, response: dict) -> dict:
    """Yanıtı ortak biçime çözer: {text, input_tokens, output_tokens, finish_reason}."""
    if api_format not in VALID_API_FORMATS:
        raise EnvelopeError(f"bilinmeyen api_format: {api_format!r}")

    if api_format == "openai":
        choices = response.get("choices") or []
        if not choices:
            raise EnvelopeError("openai yanıtında choices yok")
        msg = choices[0].get("message") or {}
        usage = response.get("usage") or {}
        return {
            "text": msg.get("content") or "",
            "input_tokens": usage.get("prompt_tokens") or 0,
            "output_tokens": usage.get("completion_tokens") or 0,
            "finish_reason": choices[0].get("finish_reason"),
        }

    if api_format == "anthropic":
        content = response.get("content") or []
        text = "".join(
            c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"
        )
        usage = response.get("usage") or {}
        return {
            "text": text,
            "input_tokens": usage.get("input_tokens") or 0,
            "output_tokens": usage.get("output_tokens") or 0,
            "finish_reason": response.get("stop_reason"),
        }

    # gemini
    candidates = response.get("candidates") or []
    if not candidates:
        raise EnvelopeError("gemini yanıtında candidates yok")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    usage = response.get("usageMetadata") or {}
    return {
        "text": _first_text(parts),
        "input_tokens": usage.get("promptTokenCount") or 0,
        "output_tokens": usage.get("candidatesTokenCount") or 0,
        "finish_reason": candidates[0].get("finishReason"),
    }
