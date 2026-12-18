"""requests tabanlı tek POST yolu; timeout; hata sınıflandırma."""

from __future__ import annotations

import requests

DEFAULT_TIMEOUT = 600.0


class HttpError(Exception):
    """HTTP istek başarısız. status_code 0 = ağ/zaman aşımı (HTTP değil)."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(message)


def _classify(status_code: int) -> str:
    if status_code == 400:
        return "geçersiz parametre (400)"
    if status_code == 401:
        return "kimlik doğrulama başarısız (401)"
    if status_code == 403:
        return "yetki yok (403)"
    if status_code == 404:
        return "model/endpoint bulunamadı (404)"
    if status_code == 406:
        return "yetersiz kredi (406)"
    if status_code == 429:
        return "rate limit (429)"
    return f"sağlayıcı hatası ({status_code})"


def post_json(url, *, headers, json_body, timeout=DEFAULT_TIMEOUT):
    """Tek JSON POST. Başarıda (response, body) döner; hatada HttpError raise eder."""
    try:
        resp = requests.post(url, headers=headers, json=json_body, timeout=timeout)
    except requests.exceptions.Timeout:
        raise HttpError(0, "istek zaman aşımına uğradı") from None
    except requests.exceptions.RequestException as exc:
        raise HttpError(0, f"ağ hatası: {exc.__class__.__name__}") from None

    if resp.status_code >= 400:
        raise HttpError(resp.status_code, _classify(resp.status_code))

    try:
        return resp, resp.json()
    except ValueError:
        raise HttpError(resp.status_code, "geçersiz JSON yanıt") from None
