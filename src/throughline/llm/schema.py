"""JSON parsing and a minimal schema check for structured replies."""

from __future__ import annotations

import json
import re
from typing import Any

from .types import JsonSchema

_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "boolean": (bool,),
    "integer": (int,),
    "number": (int, float),
    "null": (type(None),),
}


def strip_fences(text: str) -> str:
    text = text.strip()
    m = _FENCE.match(text)
    return m.group(1) if m else text


def _check(value: Any, schema: JsonSchema, path: str) -> str | None:
    expected = schema.get("type")
    if isinstance(expected, str) and expected in _TYPES:
        ok = isinstance(value, _TYPES[expected])
        if expected in ("integer", "number") and isinstance(value, bool):
            ok = False
        if not ok:
            return f"{path} should be {expected}"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                return f"{path}.{key} is required"
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                err = _check(value[key], sub, f"{path}.{key}")
                if err:
                    return err
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            err = _check(item, schema["items"], f"{path}[{i}]")
            if err:
                return err
    return None


def validate_json(text: str, schema: JsonSchema) -> tuple[str, str | None]:
    """Return (clean_text, error). `error` is None when the reply parses and fits the schema.

    Uses `jsonschema` when it is installed; otherwise a minimal check of type, required keys,
    properties and array items.
    """
    clean = strip_fences(text)
    try:
        value = json.loads(clean)
    except ValueError as exc:
        return clean, f"not valid JSON ({exc.__class__.__name__})"
    try:
        import jsonschema  # type: ignore[import-not-found]
    except ImportError:
        return clean, _check(value, schema, "$")
    try:
        jsonschema.validate(value, schema)
    except jsonschema.ValidationError as exc:
        return clean, f"schema mismatch at {exc.json_path}"
    except jsonschema.SchemaError:
        return clean, _check(value, schema, "$")
    return clean, None
