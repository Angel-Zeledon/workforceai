"""Feature view definitions: validation against the source, types, entity keys."""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

#: Install-wide bounds of one definition (the evaluation caps are in ``PlanLimits``).
MAX_FEATURES = 200
MAX_ENTITY_KEYS = 5
MAX_TAGS = 20
MAX_TTL_SECONDS = 10 * 365 * 24 * 3600
DTYPES = ("int", "float", "string", "bool", "timestamp")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]{0,119}$")


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME_RE.fullmatch(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_name_invalid",
            "a feature view name starts with a letter and uses letters, digits, - or _ (120 max)",
        )
    return name


def infer_dtype(series: Any) -> str:
    """The feature type of a pandas column."""
    import pandas as pd

    if pd.api.types.is_bool_dtype(series):
        return "bool"
    if pd.api.types.is_integer_dtype(series):
        return "int"
    if pd.api.types.is_float_dtype(series):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "timestamp"
    return "string"


def _columns_error(missing: list[str]) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "featstore_columns_missing",
        f"these columns are not in the data source: {', '.join(missing[:10])}",
        columns=", ".join(missing[:10]),
    )


def validate(
    columns: dict[str, str],
    *,
    entity_keys: list[str],
    timestamp_column: str | None,
    features: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Normalised ``features`` of a definition over a source with ``columns`` (name -> dtype).

    ``features`` ``None`` or empty means every column that is not a key or the timestamp.
    Raises coded 422s for unknown columns, overlaps and bounds.
    """
    keys = [str(k).strip() for k in entity_keys or [] if str(k).strip()]
    if not keys:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_entity_keys_required",
            "choose at least one entity key column (for example customer_id)",
        )
    if len(keys) > MAX_ENTITY_KEYS or len(set(keys)) != len(keys):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_entity_keys_invalid",
            f"use 1 to {MAX_ENTITY_KEYS} different entity key columns",
            max=MAX_ENTITY_KEYS,
        )
    wanted = list(keys) + ([timestamp_column] if timestamp_column else [])
    missing = [c for c in wanted if c not in columns]
    if missing:
        raise _columns_error(missing)
    reserved = set(keys) | ({timestamp_column} if timestamp_column else set())
    if not features:
        features = [{"name": c} for c in columns if c not in reserved]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for f in features:
        name = str((f or {}).get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(
            {
                "name": name,
                "dtype": str(f.get("dtype") or columns.get(name) or "string"),
                "description": (str(f.get("description") or "").strip()[:500] or None),
            }
        )
    missing = [f["name"] for f in out if f["name"] not in columns]
    if missing:
        raise _columns_error(missing)
    clash = [f["name"] for f in out if f["name"] in reserved]
    if clash:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_feature_is_key",
            f"a key or timestamp column cannot also be a feature: {', '.join(clash[:10])}",
            columns=", ".join(clash[:10]),
        )
    bad = [f["name"] for f in out if f["dtype"] not in DTYPES]
    if bad:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_dtype_invalid",
            f"unknown feature type for: {', '.join(bad[:10])}",
            columns=", ".join(bad[:10]),
        )
    if not out or len(out) > MAX_FEATURES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_feature_count",
            f"a feature view holds 1 to {MAX_FEATURES} features",
            max=MAX_FEATURES,
        )
    return out


def check_ttl(ttl_seconds: int | None) -> int | None:
    if ttl_seconds is None:
        return None
    if not 60 <= int(ttl_seconds) <= MAX_TTL_SECONDS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_ttl_invalid",
            "the lookback must be between 1 minute and 10 years",
        )
    return int(ttl_seconds)


def clean_tags(tags: list[str] | None) -> list[str]:
    out: list[str] = []
    for t in tags or []:
        t = str(t).strip()[:40]
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


# ----------------------------------------------------------------- entity keys


def key_part(value: Any) -> str | None:
    """Canonical text of one key value, so ``7``, ``7.0`` and ``"7"`` meet."""
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value):
            return None
        if value.is_integer():
            return str(int(value))
        return repr(value)
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return key_part(value.item())  # numpy scalar
        except (AttributeError, ValueError):
            pass
    if isinstance(value, datetime):
        return value.isoformat()
    text = str(value).strip()
    if text.lower() in ("", "nan", "none", "nat"):
        return None
    try:
        as_float = float(text)
    except ValueError:
        return text
    if math.isfinite(as_float) and as_float.is_integer() and re.fullmatch(r"-?\d+(\.0+)?", text):
        return str(int(as_float))
    return text


def entity_key(values: list[Any]) -> str | None:
    """The stored key of one entity: JSON of its key parts, ``None`` when one is missing."""
    parts = [key_part(v) for v in values]
    if any(p is None for p in parts):
        return None
    key = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return key if len(key) <= 512 else None


def jsonable(value: Any) -> Any:
    """A feature value as JSON (NaN -> None, numpy -> python, time -> ISO text)."""
    if value is None:
        return None
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            value = value.item()
        except (AttributeError, ValueError):
            pass
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # noqa: BLE001
            return str(value)
    if isinstance(value, (str, int, float, bool)):
        return value
    try:
        import pandas as pd

        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


def to_utc_times(series: Any) -> Any:
    """A column parsed as UTC timestamps; unparseable values become NaT."""
    import pandas as pd

    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        # Epoch seconds (or milliseconds when they look too large for seconds).
        num = pd.to_numeric(series, errors="coerce")
        unit = "ms" if num.abs().max() > 1e11 else "s"
        out = pd.to_datetime(num, unit=unit, utc=True, errors="coerce")
    elif pd.api.types.is_datetime64_any_dtype(series):
        out = pd.to_datetime(series, utc=True, errors="coerce")
    else:
        out = pd.to_datetime(series.astype(object), utc=True, errors="coerce", format="mixed")
    # One resolution on both sides of a join (``merge_asof`` refuses a mix).
    return out.astype("datetime64[ns, UTC]")
