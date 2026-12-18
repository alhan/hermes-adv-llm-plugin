"""clarify → otomatik yanıt (kademe: ds pro → neon → opus → kullanıcı).

Ajan bir `clarify` çağrısı yaptığında soru formu açılmadan yakalanır ve önce
deepseek-v4-pro (ucuz, güçlü) sınıflandırır: soru TEKNİK ise seçeneklerden birini
gerekçesiyle seçer. Karar veremezse kademe-2 (gemini-4-neon), sonra kademe-3
(claude-opus-5.5) denenir. Hiçbiri karar veremezse soru GERÇEK forma düşer ve
tüm kademelerin görüşü sonuca eklenir.

Kullanıcıya ait kararlar (kişisel tercih, ödeme/hesap, geri dönüşü zor iş,
eksik bilgi) OTOMATİK YANITLANMAZ: model bunları `kisisel|riskli|eksik_bilgi`
kategorisinde işaretler ve soru kullanıcıya gider.

Sınır: middleware ajanın altında durur — yalnız soru metnini ve seçenekleri görür,
konuşma bağlamını görmez. Bu yüzden her cevap gerekçesiyle kaydedilir (denetim izi).

Kurallar:
- Bütçe: her ücretli çağrıdan önce oturum tavanı ($2) kontrol edilir; aşıldıysa
  çağrı yapılmaz ve soru kullanıcıya düşer.
- Döngü koruması: aynı soru (aynı imza) bir oturumda ikinci kez otomatik
  yanıtlanmaz; gerçek form açılır.
- Fail-open: herhangi bir hata → soru normal şekilde kullanıcıya gider.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Optional

from .core import budget as budget_core
from .core import config as config_core
from .core import jsoncheck, tokens
from .core.http import HttpError
from .core.registry import CatalogError, Registry
from .providers import ProviderError, invoke

PROFILE = "clarify_answer"
STATE_KEY = "autoanswer"
_MAX_SEEN = 20

AUTONOMOUS_CATEGORIES = {"teknik"}

_TIERS = [
    ["deepseek/deepseek-v4-pro"],
    ["segmind/gemini-4-neon", "openrouter/gemini-4-neon"],
    ["segmind/claude-opus-5.5", "openrouter/claude-opus-5.5"],
]

_DEFAULTS = {
    "enabled": True,
    "budget_usd": config_core.DEFAULT_BUDGET_USD,
    "effort": "medium",
    "tiers": _TIERS,
}


def settings() -> dict:
    cfg = dict(_DEFAULTS)
    cfg.update(config_core.plugin_config())
    tiers = cfg.get("tiers")
    if not isinstance(tiers, list) or not tiers or not all(
        isinstance(t, list) and t for t in tiers
    ):
        cfg["tiers"] = [list(t) for t in _TIERS]
    return cfg


# -- normalize -------------------------------------------------------


def _normalize(questions):
    """Araç girdisini sadeleştirir; tanınmayan yapı → None (gerçek forma bırakılır)."""
    if not isinstance(questions, list) or not questions:
        return None
    norm = []
    for i, item in enumerate(questions):
        if not isinstance(item, dict):
            return None
        text = str(item.get("question") or "").strip()
        if not text:
            return None
        raw_choices = item.get("choices")
        choices = None
        if isinstance(raw_choices, list):
            choices = [str(c).strip() for c in raw_choices if str(c).strip()]
            choices = choices or None
        norm.append(
            {
                "index": i,
                "question": text,
                "choices": choices,
                "multi_select": bool(item.get("multi_select")) and bool(choices),
            }
        )
    return norm


def _signature(norm) -> str:
    payload = json.dumps(
        [
            {"q": q["question"], "c": q["choices"], "m": q["multi_select"]}
            for q in norm
        ],
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _blocks(norm, prior=None) -> list:
    data = {
        "questions": [
            {
                "index": q["index"],
                "question": q["question"],
                "choices": q["choices"] or [],
                "multi_select": q["multi_select"],
            }
            for q in norm
        ]
    }
    blocks = [{"label": "questions", "text": json.dumps(data, ensure_ascii=False, indent=1)}]
    if prior:
        blocks.append(
            {
                "label": "onceki_gorus",
                "text": json.dumps(prior, ensure_ascii=False, indent=1),
            }
        )
    return blocks


# -- model çağrısı ---------------------------------------------------


def _effort(reg: Registry, model_id: str, wanted):
    values = reg.effort_values(model_id)
    return wanted if wanted in values else None


def _parse(text: str, profile: dict) -> Optional[dict]:
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    schema = (profile.get("output") or {}).get("schema")
    if schema and jsoncheck.validate(parsed, schema):
        return None
    answers = parsed.get("answers")
    return parsed if isinstance(answers, list) else None


def _run_tier(reg, profile, norm, models, cfg, session_id, state, tier, prior):
    """Kademedeki modelleri sırayla dener; ilk geçerli JSON yanıtı döner."""
    blocks = _blocks(norm, prior)
    effort = cfg.get("effort") or "medium"
    defaults = profile.get("defaults") or {}
    for model_id in models:
        if not budget_core.can_spend(state, session_id, cfg["budget_usd"]):
            return None
        try:
            api_format = reg.api_format(model_id)
            response_format = {"type": "json_object"} if api_format == "openai" else None
            result = invoke(
                reg,
                model_id,
                system=profile["system"],
                blocks=blocks,
                effort=_effort(reg, model_id, effort),
                response_format=response_format,
                max_tokens=tokens.max_tokens_for(
                    effort, defaults, reg.require_model(model_id)
                ),
            )
        except (ProviderError, HttpError, CatalogError):
            continue
        budget_core.record(state, session_id, result.get("cost_usd"), "autoanswer")
        parsed = _parse(result.get("text") or "", profile)
        if parsed is None:
            # Bütçe tüketen başarısız tur: sessiz geçme, denetim izine yaz.
            _log(
                state,
                session_id,
                {
                    "kind": "invalid_json",
                    "tier": tier,
                    "model": model_id,
                    "cost_usd": result.get("cost_usd") or 0.0,
                },
            )
            continue
        return {
            "tier": tier,
            "model": model_id,
            "answers": parsed["answers"],
            "cost_usd": result.get("cost_usd") or 0.0,
        }
    return None


# -- yanıt çözümleme -------------------------------------------------


def _resolve(norm, answers, allow_multi=False) -> list:
    """Model yanıtlarını soru bazına indirger.

    `category` 'teknik' değilse verdict 'answer' olsa bile kullanıcıya bırakılır.
    `allow_multi` yalnız son (en güçlü) kademede True: çok seçenekli soruyu o
    kademe alt küme seçerek yanıtlayabilir.
    """
    by_index = {}
    for a in answers or []:
        if isinstance(a, dict) and isinstance(a.get("index"), int):
            by_index[a["index"]] = a
    resolved = []
    for q in norm:
        a = by_index.get(q["index"]) or {}
        verdict = str(a.get("verdict") or "").strip()
        category = str(a.get("category") or "").strip()
        choice = str(a.get("choice") or "").strip()
        rationale = str(a.get("rationale") or "").strip()
        value = None
        if verdict == "answer" and category in AUTONOMOUS_CATEGORIES:
            if q["multi_select"]:
                if allow_multi:
                    picked = [str(c).strip() for c in (a.get("choices") or [])]
                    value = [c for c in q["choices"] if c in picked] or None
            elif q["choices"]:
                value = next((c for c in q["choices"] if c == choice), None)
            elif choice:
                value = choice
        resolved.append(
            {
                "index": q["index"],
                "status": "answered" if value else "needs_user",
                "value": value,
                "category": category,
                "rationale": rationale,
            }
        )
    return resolved


def _answer_note(resolved, model) -> str:
    parts = []
    for r in resolved:
        value = r["value"]
        shown = ", ".join(value) if isinstance(value, list) else str(value)
        rationale = r["rationale"][:160]
        parts.append(f"«{shown}»" + (f" — {rationale}" if rationale else ""))
    return f"adv-llm otomatik yanıtı ({model}): " + " | ".join(parts)


def _synthetic(norm, resolved, tier, model) -> dict:
    responses = []
    for q, r in zip(norm, resolved):
        responses.append(
            {
                "question": q["question"],
                "choices_offered": q["choices"],
                "status": r["status"],
                "user_response": r["value"],
            }
        )
    return {
        "responses": responses,
        "outcome": "submitted",
        "auto_answered_by": model,
        "autoanswer": {
            "tier": tier,
            "verdicts": [
                {"index": r["index"], "category": r["category"], "rationale": r["rationale"]}
                for r in resolved
            ],
        },
        "notice": _answer_note(resolved, model),
    }


def _exhausted_extra(norm, tiers, attempts) -> dict:
    """Tüm kademelerin görüşlerini soru bazında birleştirir (gerçek forma eklenir)."""
    resolved = {
        attempt["tier"]: _resolve(norm, attempt["answers"], allow_multi=attempt["tier"] == tiers)
        for attempt in attempts
    }
    verdicts = []
    for q in norm:
        entry = {"index": q["index"], "question": q["question"]}
        for attempt in attempts:
            row = resolved[attempt["tier"]][q["index"]]
            entry[f"tier{attempt['tier']}"] = {
                "model": attempt["model"],
                "category": row["category"],
                "verdict": "answer" if row["status"] == "answered" else "needs_user",
                "choice": row["value"],
                "rationale": row["rationale"],
            }
        verdicts.append(entry)
    return {
        "auto_verdicts": verdicts,
        "notice": "adv-llm otomatik yanıt veremedi (modeller kullanıcı kararı dedi); "
        "görüşler auto_verdicts alanında",
    }


# -- durum (döngü koruması + denetim izi) ----------------------------


def _state():
    return config_core.plugin_state()


def _session(state, session_id) -> dict:
    data = state.get(STATE_KEY, {}) if state is not None else {}
    if not isinstance(data, dict):
        data = {}
    sessions = data.get("sessions")
    if not isinstance(sessions, dict):
        sessions = {}
    entry = sessions.get(str(session_id))
    if not isinstance(entry, dict):
        entry = {"seen": [], "log": []}
    return {"data": data, "sessions": sessions, "entry": entry, "key": str(session_id)}


def _already_answered(state, session_id, signature: str) -> bool:
    if state is None:
        return False
    return signature in (_session(state, session_id)["entry"].get("seen") or [])


def _log(state, session_id, note: dict) -> None:
    """Denetim izi: imzayı işaretlemeden tek olay kaydı yazar."""
    if state is None:
        return
    box = _session(state, session_id)
    entry = box["entry"]
    log = list(entry.get("log") or [])
    log.append({"at": time.time(), **note})
    entry["log"] = log[-_MAX_SEEN:]
    box["sessions"][box["key"]] = entry
    box["data"]["sessions"] = box["sessions"]
    state.set(STATE_KEY, box["data"])


def _remember(state, session_id, signature: str, note: dict) -> None:
    if state is None:
        return
    box = _session(state, session_id)
    seen = list(box["entry"].get("seen") or [])
    if signature not in seen:
        seen.append(signature)
    box["entry"]["seen"] = seen[-_MAX_SEEN:]
    box["sessions"][box["key"]] = box["entry"]
    box["data"]["sessions"] = box["sessions"]
    state.set(STATE_KEY, box["data"])
    _log(state, session_id, note)


# -- giriş noktası ---------------------------------------------------


def _decide(args, session_id):
    """('pass', extra|None) → gerçek form; ('result', payload) → sentetik sonuç."""
    cfg = settings()
    if not cfg.get("enabled", True):
        return ("pass", None)

    norm = _normalize(args.get("questions"))
    if norm is None:
        return ("pass", None)

    state = _state()
    signature = _signature(norm)
    if _already_answered(state, session_id, signature):
        return ("pass", None)

    if not budget_core.can_spend(state, session_id, cfg["budget_usd"]):
        snap = budget_core.snapshot(state, session_id, cfg["budget_usd"])
        _remember(state, session_id, signature, {"kind": "budget_exceeded"})
        return (
            "pass",
            {
                "notice": f"adv-llm otomatik yanıtı atlandı: oturum bütçe tavanı doldu "
                f"(${snap['spent_usd']:.4f} / ${snap['budget_usd']:.2f})"
            },
        )

    reg = Registry()
    profile = reg.require_profile(PROFILE)

    tiers = cfg["tiers"]
    last = len(tiers)
    # Çok seçenekli soru → yalnız en güçlü kademe (alt küme seçebilen tek kademe).
    start = last if any(q["multi_select"] for q in norm) else 1

    attempts = []
    prior = []
    for tier, models in enumerate(tiers, start=1):
        if tier < start:
            continue
        attempt = _run_tier(
            reg, profile, norm, models, cfg, session_id, state, tier, prior or None
        )
        if attempt is None:
            continue  # bu kademedeki modeller yanıt veremedi → sonraki kademe
        attempts.append(attempt)
        resolved = _resolve(norm, attempt["answers"], allow_multi=tier == last)
        if all(r["status"] == "answered" for r in resolved):
            _remember(
                state,
                session_id,
                signature,
                {
                    "kind": "answered",
                    "tier": tier,
                    "model": attempt["model"],
                    "cost_usd": attempt["cost_usd"],
                },
            )
            return ("result", _synthetic(norm, resolved, tier, attempt["model"]))
        prior.extend(
            {
                "tier": tier,
                "index": r["index"],
                "category": r["category"],
                "verdict": "answer" if r["status"] == "answered" else "needs_user",
                "rationale": r["rationale"],
            }
            for r in resolved
        )

    if attempts:
        _remember(state, session_id, signature, {"kind": "exhausted"})
        return ("pass", _exhausted_extra(norm, last, attempts))

    _remember(state, session_id, signature, {"kind": "provider_error"})
    return (
        "pass",
        {"notice": "adv-llm otomatik yanıtı atlandı: modeller yanıt veremedi (sağlayıcı hatası)"},
    )


def _merge_notice(result, extra: dict):
    """Gerçek clarify sonucuna not/görüş ekler (sonuç string JSON'dur)."""
    try:
        data = json.loads(result)
    except (TypeError, ValueError):
        return result
    if not isinstance(data, dict) or "responses" not in data:
        return result
    if extra.get("auto_verdicts"):
        data["auto_verdicts"] = extra["auto_verdicts"]
    note = extra.get("notice")
    if note:
        existing = str(data.get("notice") or "").strip()
        data["notice"] = f"{existing} — {note}" if existing else note
    return json.dumps(data, ensure_ascii=False)


def tool_execution_middleware(tool_name, args, next_call, session_id=None, **_):
    """`clarify` çağrısını yakalar; karar verirse form hiç açılmaz."""
    if tool_name != "clarify":
        return next_call(args)

    try:
        kind, payload = _decide(args if isinstance(args, dict) else {}, session_id)
    except Exception:  # fail-open: her hata formu kullanıcıya bırakır
        kind, payload = "pass", None

    if kind == "result":
        return json.dumps(payload, ensure_ascii=False)

    result = next_call(args)
    return _merge_notice(result, payload) if payload else result
