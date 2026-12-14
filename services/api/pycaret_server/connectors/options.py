"""Per-import options: what a person chooses next to the table (filter, limit, key ...)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import status

from pycaret_server.connectors.spec import option_keys, spec_for
from pycaret_server.errors import ApiError

_MAX_TEXT = 8_000


def is_collection_kind(kind: str) -> bool:
    """Kinds whose "table" is a collection / index / key pattern (never split on a dot)."""
    spec = spec_for(kind)
    return bool(spec and not spec.legacy_form and not spec.sql and spec.group != "files")


def clean(kind: str, options: dict[str, Any] | None) -> dict[str, Any]:
    """The accepted options of ``kind``; unknown keys are dropped, values are bounded.

    JSON-typed options (``filter``) may arrive as an object: they are stored as compact JSON text
    so the data source config stays a flat, readable document.
    """
    if not options:
        return {}
    allowed = option_keys(kind)
    out: dict[str, Any] = {}
    for key, value in options.items():
        if key not in allowed or value is None or value == "":
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, separators=(",", ":"), default=str)
        if isinstance(value, bool):
            out[key] = value
            continue
        if isinstance(value, (int, float)):
            out[key] = value
            continue
        text = str(value)
        if len(text) > _MAX_TEXT:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "connector_option_too_long",
                f"The option {key!r} is too long.",
                option=key,
            )
        out[key] = text
    return out
