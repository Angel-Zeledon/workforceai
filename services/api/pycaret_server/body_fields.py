"""Read fields of an untyped JSON body, refusing what the database cannot hold.

Several routes take a plain ``dict`` body. Reading it with ``int(...)`` /
``list(...)`` / ``payload.get(...)`` turned a careless value into a 500 (or, on
Postgres, a driver error at commit). These helpers return a clean value or
raise a coded 422 that names the field. A missing key and ``null`` are the same.
"""

from __future__ import annotations

import math
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

_422 = status.HTTP_422_UNPROCESSABLE_CONTENT


def invalid(field: str) -> ApiError:
    return ApiError(_422, "field_invalid", f"the value of {field!r} is not valid", field=field)


def too_long(field: str, max_length: int) -> ApiError:
    return ApiError(
        _422,
        "field_too_long",
        f"{field!r} is too long: use at most {max_length} characters",
        field=field,
        max_length=max_length,
    )


def text(payload: dict[str, Any], field: str, *, max_length: int | None = None) -> str | None:
    """A string field (numbers are accepted as text), or ``None``."""
    value = payload.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise invalid(field)
    try:
        out = str(value)
    except ValueError as exc:  # an integer with thousands of digits
        raise invalid(field) from exc
    if max_length is not None and len(out) > max_length:
        raise too_long(field, max_length)
    return out


def text_list(payload: dict[str, Any], field: str, *, max_length: int = 128) -> list[str]:
    """A list of strings (empty when absent)."""
    value = payload.get(field)
    if value is None:
        return []
    if not isinstance(value, list):
        raise invalid(field)
    out = []
    for item in value:
        clean = text({field: item}, field, max_length=max_length)
        if clean is None:
            raise invalid(field)
        out.append(clean)
    return out


def mapping(payload: dict[str, Any], field: str) -> dict[str, Any]:
    """An object field (empty when absent)."""
    value = payload.get(field)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise invalid(field)
    return dict(value)


def number(
    payload: dict[str, Any], field: str, *, ge: float | None = None, le: float | None = None
) -> float | None:
    """A finite number (numeric strings accepted), or ``None``."""
    value = payload.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise invalid(field)
    try:
        out = float(value)
    except (ValueError, OverflowError) as exc:
        raise invalid(field) from exc
    if not math.isfinite(out):
        raise invalid(field)
    if (ge is not None and out < ge) or (le is not None and out > le):
        raise ApiError(_422, "field_out_of_range", f"{field!r} is out of range", field=field)
    return out


def integer(
    payload: dict[str, Any], field: str, *, ge: int = -(2**31), le: int = 2**31 - 1
) -> int | None:
    """A whole number that fits a database integer, or ``None``."""
    out = number(payload, field, ge=ge, le=le)
    if out is None:
        return None
    if out != int(out):
        raise invalid(field)
    return int(out)
