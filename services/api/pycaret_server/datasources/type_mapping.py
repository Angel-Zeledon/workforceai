"""One place that turns warehouse result types into plain pandas columns.

Snowflake, BigQuery and Databricks hand back Python objects pandas has no native column for:
``decimal.Decimal`` (NUMBER / NUMERIC / DECIMAL), ``datetime.date`` and ``datetime.time``,
lists and dicts (ARRAY / STRUCT / VARIANT / MAP), bytes and ``db_dtypes`` extension arrays.
Left alone they break CSV snapshots, profiling and training in different ways per backend.
:func:`normalise_frame` maps each to a stable shape:

=====================================  ==============================================
source                                 result column
=====================================  ==============================================
Decimal, all whole and fit in int64    ``Int64`` (nullable integer)
Decimal otherwise                      ``float64``
``date``                               ``datetime64[ns]`` (ISO text when out of range)
``time``                               ``HH:MM:SS[.ffffff]`` text
tz-aware ``datetime``                  ``datetime64[ns, UTC]``
list / tuple / dict / numpy array      compact JSON text
bytes / memoryview                     ``base64:<text>``
``Timedelta``                          seconds, ``float64``
anything else                          untouched
=====================================  ==============================================

Column names, order and row count never change.
"""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import json
from typing import Any

_INT64_MAX = 2**63 - 1
_INT64_MIN = -(2**63)


def _first(values: Any) -> Any:
    for v in values:
        if v is not None and not _isna(v):
            return v
    return None


def _isna(v: Any) -> bool:
    try:
        import pandas as pd

        r = pd.isna(v)
        return bool(r) if isinstance(r, bool | int) or getattr(r, "shape", None) == () else False
    except (TypeError, ValueError):
        return False


def _jsonable(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return float(v) if v != v.to_integral_value() else int(v)
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    if isinstance(v, dt.time):
        return v.isoformat()
    if isinstance(v, bytes | bytearray | memoryview):
        return "base64:" + base64.b64encode(bytes(v)).decode("ascii")
    if hasattr(v, "tolist"):  # numpy arrays and scalars
        return _jsonable(v.tolist())
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple | set | frozenset):
        return [_jsonable(x) for x in v]
    return v


def to_json_text(v: Any) -> str | None:
    """Compact JSON text of a nested value (``None`` stays ``None``)."""
    if v is None:
        return None
    try:
        return json.dumps(_jsonable(v), separators=(",", ":"), ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(v)


def _decimal_column(s: Any) -> Any:
    import pandas as pd

    vals = [v for v in s if isinstance(v, decimal.Decimal)]
    whole = all(v.is_finite() and v == v.to_integral_value() for v in vals)
    in_range = all(_INT64_MIN <= int(v) <= _INT64_MAX for v in vals if v.is_finite())
    if vals and whole and in_range:
        return pd.Series(
            [None if v is None or _isna(v) else int(v) for v in s], index=s.index, dtype="Int64"
        )
    return pd.Series(
        [None if v is None or _isna(v) else float(v) for v in s], index=s.index, dtype="float64"
    )


def _date_column(s: Any) -> Any:
    import pandas as pd

    try:
        return pd.to_datetime(s.map(lambda v: None if v is None or _isna(v) else v.isoformat()))
    except (ValueError, OverflowError, pd.errors.OutOfBoundsDatetime):
        return s.map(lambda v: None if v is None or _isna(v) else v.isoformat())


def _time_column(s: Any) -> Any:
    return s.map(lambda v: None if v is None or _isna(v) else v.isoformat())


def normalise_column(s: Any) -> Any:
    """One column mapped by the table in the module docstring."""
    import pandas as pd

    dtype = s.dtype
    name = str(dtype)
    # db_dtypes (BigQuery DATE / TIME) and pandas extension arrays of objects.
    if name in ("dbdate", "dbtime") or name.startswith("db"):
        s = s.astype(object)
        dtype = s.dtype
    if pd.api.types.is_timedelta64_dtype(dtype):
        return s.dt.total_seconds()
    if dtype != object:
        return s
    sample = _first(s)
    if sample is None:
        return s
    if isinstance(sample, decimal.Decimal):
        return _decimal_column(s)
    if isinstance(sample, dt.datetime):
        # Mixed naive / aware cells cannot become one datetime column.
        try:
            return pd.to_datetime(s, utc=any(getattr(v, "tzinfo", None) for v in s if v is not None))
        except (ValueError, TypeError, OverflowError):
            return s.map(lambda v: None if v is None or _isna(v) else v.isoformat())
    if isinstance(sample, dt.date):
        return _date_column(s)
    if isinstance(sample, dt.time):
        return _time_column(s)
    if isinstance(sample, bytes | bytearray | memoryview):
        return s.map(lambda v: None if v is None or _isna(v) else _jsonable(v))
    if isinstance(sample, list | tuple | dict | set | frozenset) or hasattr(sample, "tolist"):
        return s.map(lambda v: None if v is None else to_json_text(v))
    return s


def normalise_frame(df: Any) -> Any:
    """A copy-light version of ``df`` with every column mapped (see the module docstring)."""
    out = df.copy(deep=False)
    for i in range(out.shape[1]):
        # Positional, so duplicate column names cannot turn a column into a frame.
        out.isetitem(i, normalise_column(out.iloc[:, i]))
    return out
