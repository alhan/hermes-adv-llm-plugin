"""Sağlayıcı katmanı: katalog-güdümlü tek çağrı akışı.

Modelin sağlayıcısı, URL'si, auth şeması, zarf biçimi ve `system` anahtarı
`catalog/models.json` içindeki `providers` kaydından okunur; kod modele değil
`api_format`'a bakar. Sağlayıcıya özgü ayrı dosya YOK — yeni sağlayıcı eklemek
katalog satırı eklemekle olur.

Maliyet tek sırayla çözülür: yanıt başlığı (`x-cost` vb.) → yanıt gövdesi
(adında `cost` geçen alan) → katalog fiyat tablosu (+ peak/off-peak tarife).
"""

from __future__ import annotations

from ..core import cost as _cost
from ..core import envelope as _envelope
from ..core import http as _http


class ProviderError(Exception):
    """Sağlayıcı çağrısı başarısız (eksik anahtar, HTTP/çözümleme hatası)."""


def _default_get_secret():
    try:
        from agent.secret_scope import get_secret

        return get_secret
    except Exception:
        return None


def invoke(registry, model_id, *, system, blocks, effort=None, response_format=None, max_tokens=None, get_secret=None):
    """Tek stateless sağlayıcı çağrısı. Başarıda sonuç dict döner; hatada ProviderError."""
    if get_secret is None:
        get_secret = _default_get_secret()

    m = registry.require_model(model_id)
    prov = registry.provider_for(model_id)
    api_model = registry.api_model(model_id)
    api_format = registry.api_format(model_id)

    base_url = (prov.get("base_url") or "").rstrip("/")
    base_env = prov.get("base_url_env")
    if base_env and get_secret is not None:
        base_url = (get_secret(base_env, "") or base_url).rstrip("/")
    llm_path = prov.get("llm_path") or ""
    if "{model}" in llm_path:
        url = base_url + llm_path.replace("{model}", api_model)
    else:
        url = base_url + llm_path

    body = _envelope.build_body(
        api_format,
        system=system,
        blocks=blocks,
        effort=effort,
        response_format=response_format,
        system_key=prov.get("system_key"),
        gemini_wrapper=prov.get("gemini_wrapper"),
        max_tokens=max_tokens,
    )

    # Model path'te yoksa gövdeye ekle (openai/deepseek/anthropic native).
    if "{model}" not in llm_path:
        body["model"] = api_model

    auth = prov.get("auth") or {}
    env_name = auth.get("env")
    key = ""
    if env_name and get_secret is not None:
        key = get_secret(env_name, "") or ""
    if env_name and not key:
        raise ProviderError(f"eksik API anahtarı: {env_name}")

    headers = {"Content-Type": "application/json"}
    headers.update(prov.get("headers") or {})
    if env_name:
        header = auth.get("header", "Authorization")
        scheme = auth.get("scheme")
        headers[header] = f"{scheme} {key}" if scheme else key

    resp, data = _http.post_json(url, headers=headers, json_body=body)

    parsed = _envelope.parse_response(api_format, data)
    response_cost = _cost.extract_response_cost(resp.headers, data)
    pricing, tariff = _cost.active_pricing(
        registry.pricing(model_id), prov.get("peak_windows_utc"), prov.get("holidays")
    )
    cost_usd = _cost.resolve_cost_usd(
        response_cost, pricing, parsed["input_tokens"], parsed["output_tokens"]
    )

    return {
        "provider": m["provider"],
        "model": model_id,
        "text": parsed["text"],
        "finish_reason": parsed["finish_reason"],
        "input_tokens": parsed["input_tokens"],
        "output_tokens": parsed["output_tokens"],
        "cost_usd": cost_usd,
        "cost_microusd": _cost.usd_to_microusd(cost_usd),
        "tariff": tariff,
    }
