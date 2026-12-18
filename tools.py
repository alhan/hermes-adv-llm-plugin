"""Tool handler'ları — her zaman JSON string döner, asla raise etmez."""

from __future__ import annotations

import json

from .core import archive as archive_core
from .core import budget as budget_core
from .core import config as config_core
from .core import jsoncheck, packs, tokens
from .core.http import HttpError
from .core.registry import CatalogError, Registry
from .providers import ProviderError, invoke

_DEFAULT_MODEL = "deepseek/deepseek-v4-pro"

# target_tokens üst sınırı: bunun üstü sağlayıcı çıktı tavanını aşan istek üretir.
_MAX_TARGET_TOKENS = 200000

# register(ctx) tarafından doldurulur; profil-scoped PluginState (get/set).
_STATE = None


def set_state(state) -> None:
    global _STATE
    _STATE = state


def _error(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


# -- saf yardımcılar (birim test edilebilir) -------------------------


def _resolve_effort(reg: Registry, model_id: str, effort):
    """Effort'u katalog kümesine göre süzer; geçersizse CatalogError raise eder."""
    values = reg.effort_values(model_id)
    if effort is None:
        return None
    if not values:
        return None  # model effort desteklemiyor → gönderilmez
    if effort not in values:
        raise CatalogError(f"geçersiz effort: {effort!r} (geçerli: {values})")
    return effort


def _input_chars(blocks) -> int:
    return sum(len(str((b.get("text") if isinstance(b, dict) else b) or "")) for b in blocks)


def _session_id(kwargs) -> str:
    return str((kwargs or {}).get("session_id") or "_global")


def _int_arg(args: dict, name: str, *, minimum: int, maximum=None):
    """Araç argümanı için tamsayı doğrulaması: (değer, hata)."""
    value = args.get(name)
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, int):
        return None, f"{name} tamsayı olmalı (verilen: {type(value).__name__})"
    if value < minimum or (maximum is not None and value > maximum):
        upper = "" if maximum is None else f"..{maximum}"
        return None, f"{name} {minimum}{upper} aralığında olmalı (verilen: {value})"
    return value, None


def _max_tokens(effort, defaults: dict, model_rec: dict, target=None) -> int:
    """`max_tokens = max(floor(effort), hedef×4)`, katalog çıktı tavanına clamp."""
    return tokens.max_tokens_for(effort, defaults, model_rec, target)


def _truncated(result: dict) -> bool:
    return tokens.is_truncated(result)


def _archive_reply(pack_id, profile, model, question, text, usage) -> dict:
    """Yanıtı oturum cwd'sinde docs/danisma/ altına MD yaz; sonucu payload'a ekleyecek sözlük döner.

    Fail-open: cwd yoksa sessizce atlanır, yazma hatası `archive_error` olarak döner —
    ücretli tur asla boşa gitmez.
    """
    cwd = config_core.session_cwd()
    if not cwd:
        return {}
    try:
        rel = archive_core.save_answer(cwd, profile, model, pack_id, question, text, usage)
        return {"archive": rel}
    except Exception as exc:
        return {"archive_error": f"{exc.__class__.__name__}: {exc}"}


def _budget_error(session_id: str) -> str:
    budget = config_core.budget_usd()
    return json.dumps(
        {
            "error": f"oturum bütçe tavanı aşıldı (${budget:.2f}); çağrı yapılmadı",
            "budget": budget_core.snapshot(_STATE, session_id, budget),
        },
        ensure_ascii=False,
    )


def _check_input_size(blocks, max_input_chars) -> None:
    if not max_input_chars:
        return
    total = _input_chars(blocks)
    if total > max_input_chars:
        raise CatalogError(f"girdi sınırı aşımı: {total} > {max_input_chars} karakter")


def _response_format(api_format: str, output: dict):
    """json modunda api_format'a uygun response_format üretir."""
    if (output or {}).get("mode") != "json":
        return None
    if api_format == "openai":
        return {"type": "json_object"}
    # anthropic/gemini: json_object yok; sistem yönergesi JSON ister, yerel şema doğrular.
    return None


def _finalize_output(text: str, profile: dict, max_output) -> dict:
    """Model çıktısını profil çıktı moduna göre işler (json doğrulama dahil)."""
    output = profile.get("output") or {}
    if output.get("mode") != "json":
        if max_output:
            text = text[:max_output]
        return {"output": text}

    schema = output.get("schema")
    try:
        parsed = json.loads(text)
    except ValueError:
        # JSON değil → sessiz kabul yok; ham metni text alanında döner.
        return {"text": text}

    if schema:
        errors = jsoncheck.validate(parsed, schema)
        if errors:
            return {"text": text, "validation_errors": errors}

    return {"output": parsed}


def _usage(result: dict) -> dict:
    return {
        "provider": result["provider"],
        "model": result["model"],
        "input_tokens": result["input_tokens"],
        "output_tokens": result["output_tokens"],
        "cost_usd": result["cost_usd"],
        "tariff": result.get("tariff"),
    }


def _run_once(reg: Registry, model_id: str, profile: dict, blocks, effort, max_tokens=None) -> dict:
    """Ortak tek çağrı akışı: çözümle → çağır → usage'lı sonuç döner."""
    api_format = reg.api_format(model_id)
    response_format = _response_format(api_format, profile.get("output"))
    result = invoke(
        reg,
        model_id,
        system=profile["system"],
        blocks=blocks,
        effort=effort,
        response_format=response_format,
        max_tokens=max_tokens,
    )
    return {"result": result, "usage": _usage(result)}


# -- handler'lar -----------------------------------------------------


def consult(args: dict, **kwargs) -> str:
    blocks = args.get("payload_blocks") or []
    profile_name = args.get("profile")
    session_id = _session_id(kwargs)

    max_output, err = _int_arg(args, "max_output", minimum=0)
    if err:
        return _error(err)
    target_tokens, err = _int_arg(args, "target_tokens", minimum=1, maximum=_MAX_TARGET_TOKENS)
    if err:
        return _error(err)

    if not budget_core.can_spend(_STATE, session_id, config_core.budget_usd()):
        return _budget_error(session_id)

    reg = Registry()
    try:
        profile = reg.require_profile(profile_name)
        defaults = profile.get("defaults") or {}
        model_id = args.get("model") or defaults.get("model") or _DEFAULT_MODEL
        model_rec = reg.require_model(model_id)
        effort = _resolve_effort(reg, model_id, args.get("effort") or defaults.get("effort"))
        _check_input_size(blocks, defaults.get("max_input_chars"))
        budget_tokens = _max_tokens(effort, defaults, model_rec, target_tokens)

        ran = _run_once(reg, model_id, profile, blocks, effort, budget_tokens)
    except CatalogError as exc:
        return _error(str(exc))
    except ProviderError as exc:
        return _error(str(exc))
    except HttpError as exc:
        return _error(str(exc))
    except Exception as exc:  # beklenmeyen hata → fail-closed, asla raise yok
        return _error(f"beklenmeyen hata: {exc.__class__.__name__}")

    result = ran["result"]
    budget_core.record(_STATE, session_id, ran["usage"].get("cost_usd"), "consult")
    pack_id = packs.new_pack_id()
    pack = packs.create_pack(pack_id, blocks, profile_name, model_id)
    packs.append_turn(pack, None, result["text"], ran["usage"])
    packs.store_pack(_STATE, pack)

    payload = _finalize_output(result["text"], profile, max_output)
    payload["pack_id"] = pack_id
    payload["profile"] = profile_name
    payload["usage"] = ran["usage"]
    payload["budget"] = budget_core.snapshot(_STATE, session_id, config_core.budget_usd())
    payload["max_tokens"] = budget_tokens
    payload.update(_archive_reply(pack_id, profile_name, model_id, None, result["text"], ran["usage"]))
    if _truncated(result):
        payload["truncated"] = True
        payload["notice"] = (
            f"çıktı bütçesi ({budget_tokens} token) doldu, sonuç eksik. Aynı pack ile refine'a "
            "daha büyük target_tokens vererek devam et."
        )
    return json.dumps(payload, ensure_ascii=False)


def refine(args: dict, **kwargs) -> str:
    pack_id = args.get("pack_id")
    question = args.get("question")
    session_id = _session_id(kwargs)

    max_output, err = _int_arg(args, "max_output", minimum=0)
    if err:
        return _error(err)
    target_tokens, err = _int_arg(args, "target_tokens", minimum=1, maximum=_MAX_TARGET_TOKENS)
    if err:
        return _error(err)

    if not pack_id:
        return _error("pack_id zorunlu")

    if not budget_core.can_spend(_STATE, session_id, config_core.budget_usd()):
        return _budget_error(session_id)

    reg = Registry()
    try:
        pack = packs.get_pack(_STATE, pack_id)
        if pack is None:
            return _error(f"pack bulunamadı: {pack_id}")

        profile_name = args.get("profile") or pack["profile"]
        model_id = args.get("model") or pack["model"]
        profile = reg.require_profile(profile_name)
        defaults = profile.get("defaults") or {}
        model_rec = reg.require_model(model_id)
        effort = _resolve_effort(reg, model_id, args.get("effort") or defaults.get("effort"))

        blocks = packs.refine_blocks(pack, question)
        _check_input_size(blocks, defaults.get("max_input_chars"))
        budget_tokens = _max_tokens(effort, defaults, model_rec, target_tokens)

        ran = _run_once(reg, model_id, profile, blocks, effort, budget_tokens)
    except CatalogError as exc:
        return _error(str(exc))
    except ProviderError as exc:
        return _error(str(exc))
    except HttpError as exc:
        return _error(str(exc))
    except Exception as exc:
        return _error(f"beklenmeyen hata: {exc.__class__.__name__}")

    result = ran["result"]
    budget_core.record(_STATE, session_id, ran["usage"].get("cost_usd"), "refine")
    packs.append_turn(pack, question, result["text"], ran["usage"])
    packs.store_pack(_STATE, pack)

    payload = _finalize_output(result["text"], profile, max_output)
    payload["pack_id"] = pack_id
    payload["usage"] = ran["usage"]
    payload["budget"] = budget_core.snapshot(_STATE, session_id, config_core.budget_usd())
    payload["max_tokens"] = budget_tokens
    payload.update(
        _archive_reply(pack_id, profile_name, model_id, question, result["text"], ran["usage"])
    )
    if _truncated(result):
        payload["truncated"] = True
        payload["notice"] = (
            f"çıktı bütçesi ({budget_tokens} token) doldu, sonuç eksik. Aynı pack ile refine'a "
            "daha büyük target_tokens vererek devam et."
        )
    return json.dumps(payload, ensure_ascii=False)
