"""Incremental sync: bring only the rows newer than the last dataset version.

A data source with ``config['incremental_key']`` (a column that only grows: an id, an
``updated_at``) is refreshed in two steps:

1. before the read, the highest key value of the *previous version* is computed
   (:func:`begin`) and handed to the driver as the server-only ``_increment`` entry;
   SQL drivers add ``WHERE key > value`` around their query (:func:`wrap_query`), NoSQL
   drivers add the same condition to their own filter;
2. after the read, the new rows are appended to the previous version's rows
   (:func:`finish`). With ``incremental_unique_key`` a changed row replaces its older copy
   (an upsert), otherwise rows are only appended.

Rows deleted at the source stay in the dataset (the key only goes up). A full re-read happens
on the first import, when the previous version is missing, or when ``incremental_full`` is set.
The watermark comes from our own stored copy, never from user input, and is written as a
quoted literal with every quote doubled.
"""

from __future__ import annotations

import datetime as _dt
import io
import math
import re
from dataclasses import dataclass
from typing import Any, Callable

from pycaret_server.connectors.common import INCREMENT_KEY
from pycaret_server.datasources.sql_guard import InvalidNameError, dialect_of

_FALSE = (False, 0, "0", "false", "False", "", None)
_ISO_DT = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?)?(Z|[+-]\d{2}:?\d{2})?$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: Text that may be written inside a quoted literal (no backslash, no control character).
_BAD_TEXT = re.compile(r"[\x00-\x1f\x7f\\]")


@dataclass
class Plan:
    key: str
    unique: str | None
    watermark: Any
    previous: Any  # DataFrame of the previous version, or None for a first import
    previous_hash: str | None = None


def enabled(config: dict[str, Any]) -> bool:
    return bool(str(config.get("incremental_key") or "").strip()) and config.get(
        "incremental_full"
    ) in _FALSE


def supported(kind: str) -> bool:
    from pycaret_server.connectors.spec import supports

    return supports(kind, "incremental")


# ------------------------------------------------------------------ watermark


def _clean_number(x: Any) -> Any:
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def compute_watermark(series: Any) -> Any:
    """The largest value of a key column: a number, an ISO timestamp text, or a string."""
    import pandas as pd

    s = series.dropna()
    if s.empty:
        return None
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        v = s.max()
        v = v.item() if hasattr(v, "item") else v
        return _clean_number(v)
    as_text = s.astype(str)
    if bool(as_text.map(lambda t: bool(_ISO_DT.match(t.strip()))).all()):
        ts = pd.to_datetime(as_text, errors="coerce", utc=False, format="mixed")
        if not ts.isna().any():
            top = ts.max()
            if _ISO_DATE.match(as_text.iloc[0].strip()):
                return top.strftime("%Y-%m-%d")
            text = top.isoformat(sep=" ")
            return text
    return as_text.max()


def literal(value: Any, dialect: str) -> str:
    """``value`` as an SQL literal for ``dialect`` (numbers bare, everything else quoted)."""
    d = dialect_of(dialect)
    if isinstance(value, bool):
        raise InvalidNameError("A boolean cannot be an incremental key.")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise InvalidNameError("The incremental value is not a finite number.")
        return repr(value)
    if isinstance(value, (_dt.datetime, _dt.date)):
        value = value.isoformat(sep=" ") if isinstance(value, _dt.datetime) else value.isoformat()
    text = str(value)
    if len(text) > 200 or _BAD_TEXT.search(text):
        raise InvalidNameError("The incremental value cannot be used in a query.")
    quoted = "'" + text.replace("'", "''") + "'"
    if d in ("oracle", "trino", "presto", "athena"):
        if _ISO_DATE.match(text):
            return f"DATE {quoted}"
        if _ISO_DT.match(text):
            return f"TIMESTAMP {quoted}"
    return quoted


def wrap_query(
    query: str,
    config: dict[str, Any],
    dialect: str,
    quote: Callable[[str], str],
) -> str:
    """``query`` restricted to rows newer than the stored watermark (unchanged when none)."""
    inc = config.get(INCREMENT_KEY)
    if not isinstance(inc, dict) or not inc.get("key") or inc.get("after") is None:
        return query
    d = dialect_of(dialect)
    alias = "_pc_inc" if d == "oracle" else "AS _pc_inc"
    return (
        f"SELECT * FROM ({query}) {alias} "
        f"WHERE {quote(str(inc['key']))} > {literal(inc['after'], d)}"
    )


# ------------------------------------------------------------- refresh hooks


def _previous_frame(db: Any, ds: Any) -> tuple[Any, str | None]:
    import pandas as pd

    from pycaret_server import data_refresh
    from pycaret_server.datasources.uploads import local_file

    snap = data_refresh.active_snapshot(db, ds)
    if snap is None or not snap.snapshot_uri:
        return None, None
    path = local_file(snap.snapshot_uri)
    if path is not None:
        df = pd.read_csv(path, low_memory=False)
    else:
        from pycaret_server.storage import get_object_store

        df = pd.read_csv(io.BytesIO(get_object_store().get_bytes(snap.snapshot_uri)), low_memory=False)
    return df, snap.content_hash


def begin(db: Any, ds: Any, config: dict[str, Any]) -> Plan | None:
    """Prepare an incremental read: stamps ``_increment`` into ``config`` when it applies."""
    config.pop(INCREMENT_KEY, None)
    if not enabled(config) or not supported(ds.kind):
        return None
    key = str(config["incremental_key"]).strip()
    unique = str(config.get("incremental_unique_key") or "").strip() or None
    prev, prev_hash = _previous_frame(db, ds)
    if prev is None or key not in prev.columns:
        return Plan(key, unique, None, None)
    wm = compute_watermark(prev[key])
    if wm is not None:
        config[INCREMENT_KEY] = {"key": key, "after": wm}
    return Plan(key, unique, wm, prev, prev_hash)


def finish(plan: Plan | None, new: Any) -> tuple[Any, bool]:
    """``(frame to store, unchanged)``: the previous rows plus the new ones."""
    import pandas as pd

    if plan is None or plan.previous is None or plan.watermark is None:
        return new, False
    if new is None or len(new) == 0:
        return plan.previous, True
    prev = plan.previous
    # A new column at the source is added (empty for older rows) instead of failing the append.
    merged = pd.concat([prev, new.reindex(columns=list(dict.fromkeys([*prev.columns, *new.columns])))],
                       ignore_index=True, sort=False)
    if plan.unique and plan.unique in merged.columns:
        merged = merged.drop_duplicates(subset=[plan.unique], keep="last").reset_index(drop=True)
    return merged, False
