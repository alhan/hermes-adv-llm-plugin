"""Minimal JSON-schema doğrulayıcı (stdlib; jsonschema bağımlılığı yok).

Profil şemalarının kullandığı alt küme desteklenir: type (object|array|string|
integer|number|boolean), properties, required, items, enum. Amaç: json modunda
model çıktısını şemaya karşı kontrol edip 'sessiz kabul' olmadan reddetmek.
"""

from __future__ import annotations


def _type_ok(inst, t: str) -> bool:
    if t == "string":
        return isinstance(inst, str)
    if t == "integer":
        return isinstance(inst, int) and not isinstance(inst, bool)
    if t == "number":
        return isinstance(inst, (int, float)) and not isinstance(inst, bool)
    if t == "boolean":
        return isinstance(inst, bool)
    if t == "object":
        return isinstance(inst, dict)
    if t == "array":
        return isinstance(inst, list)
    return True


def validate(instance, schema) -> list:
    """Şemaya göre doğrular; hata mesajları listesi döner (boş = geçerli)."""
    errors: list = []
    _validate(instance, schema, "$", errors)
    return errors


def _validate(inst, schema, path: str, errors: list) -> None:
    if not isinstance(schema, dict):
        return

    t = schema.get("type")
    if t and not _type_ok(inst, t):
        errors.append(f"{path}: {t} bekleniyordu")
        return

    if "enum" in schema and isinstance(schema["enum"], list):
        if inst not in schema["enum"]:
            errors.append(f"{path}: enum dışı değer: {inst!r}")

    if isinstance(inst, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            for key, subschema in props.items():
                if key in inst:
                    _validate(inst[key], subschema, f"{path}.{key}", errors)
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if key not in inst:
                    errors.append(f"{path}: zorunlu alan eksik: {key}")
    elif isinstance(inst, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for i, item in enumerate(inst):
                _validate(item, items, f"{path}[{i}]", errors)
