"""A small JSON-schema subset validator (no dependency).

Supports ``type``, ``enum``, ``const``, ``properties``, ``required``, ``additionalProperties``
(bool), ``items``, ``minItems``/``maxItems``, ``minLength``/``maxLength``, ``minimum``/``maximum``,
``pattern`` and ``anyOf``. Unknown keywords are ignored; that is enough to judge tool arguments.
"""

from __future__ import annotations

import re
from typing import Any

_TYPES: dict[str, Any] = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
}


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Problems found (empty list = valid). Each is ``"<path>: <what>"``."""
    out: list[str] = []
    if not isinstance(schema, dict):
        return out
    any_of = schema.get("anyOf")
    if isinstance(any_of, list) and any_of:
        if not any(not validate(value, s, path) for s in any_of):
            out.append(f"{path}: matches none of the allowed shapes")
        return out
    t = schema.get("type")
    if t is not None:
        types = t if isinstance(t, list) else [t]
        if not any(_TYPES.get(x, lambda _v: True)(value) for x in types):
            return [f"{path}: expected {'/'.join(map(str, types))}"]
    if "const" in schema and value != schema["const"]:
        out.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: must be one of {schema['enum']}")
    if isinstance(value, str):
        if len(value) < int(schema.get("minLength", 0)):
            out.append(f"{path}: too short")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            out.append(f"{path}: too long")
        pat = schema.get("pattern")
        if isinstance(pat, str) and re.search(pat, value) is None:
            out.append(f"{path}: does not match the pattern")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{path}: below the minimum")
        if "maximum" in schema and value > schema["maximum"]:
            out.append(f"{path}: above the maximum")
    if isinstance(value, list):
        if len(value) < int(schema.get("minItems", 0)):
            out.append(f"{path}: too few items")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            out.append(f"{path}: too many items")
        items = schema.get("items")
        if isinstance(items, dict):
            for i, v in enumerate(value[:200]):
                out.extend(validate(v, items, f"{path}[{i}]"))
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        for key in schema.get("required") or []:
            if key not in value:
                out.append(f"{path}.{key}: required")
        for key, v in value.items():
            if key in props:
                out.extend(validate(v, props[key], f"{path}.{key}"))
            elif schema.get("additionalProperties") is False:
                out.append(f"{path}.{key}: not allowed")
    return out[:20]
