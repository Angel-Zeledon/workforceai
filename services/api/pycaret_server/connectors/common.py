"""Helpers every connector shares: row caps, timeouts, egress checks, value coercion."""

from __future__ import annotations

import base64
import datetime as _dt
import decimal
import json
import uuid
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from pycaret_server.connectors import errors as cerr
from pycaret_server.datasources.sql_guard import InvalidNameError, RowCapExceededError

#: Config keys only the server writes (stamped from the plan, never read from a stored config).
ROW_CAP_KEY = "_row_cap"
INCREMENT_KEY = "_increment"


def settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def row_cap(config: Mapping[str, Any]) -> int:
    """Most rows one read may bring in: the server's SQL cap, lowered by the plan's cap."""
    cap = int(settings().sql_query_max_rows)
    plan = config.get(ROW_CAP_KEY)
    if isinstance(plan, int) and plan > 0:
        cap = min(cap, plan)
    return cap


def user_limit(config: Mapping[str, Any]) -> int | None:
    """The reader's own ``limit`` (a smaller import on purpose), ``None`` when absent."""
    raw = config.get("limit")
    if raw in (None, ""):
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError) as exc:
        raise InvalidNameError("The row limit must be a whole number.") from exc
    if n < 1:
        raise InvalidNameError("The row limit must be at least 1.")
    return n


def check_cap(n_rows: int, cap: int) -> None:
    if n_rows > cap:
        raise RowCapExceededError(
            f"The source returns more than {cap:,} rows. Add a filter, lower the limit or "
            "import it in pieces (an incremental key brings only new rows)."
        )


def query_timeout_s() -> int:
    return int(settings().sql_query_timeout_seconds)


def connect_timeout_s() -> int:
    return int(settings().sql_connect_timeout_seconds)


def checked_endpoint(host: Any, port: Any = None) -> str:
    """The host after the egress policy (a public address, or an allowed private one).

    Libraries that cannot be pinned to the checked address are still checked here before
    the first byte is sent, the same level of protection the SQL engines without a pin have.
    """
    from pycaret_server.connectors.netutil import check_host_port

    return check_host_port(host, port)


# ------------------------------------------------------------------ coercion


def jsonable_cell(v: Any) -> Any:
    """A value of any client library as something a CSV cell and ``json.dumps`` accept."""
    if v is None or isinstance(v, (str, bool, int, float)):
        return v
    if isinstance(v, decimal.Decimal):
        return float(v) if v == v and v.is_finite() else str(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, _dt.timedelta):
        return v.total_seconds()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        raw = bytes(v)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return base64.b64encode(raw).decode("ascii")
    if isinstance(v, (set, frozenset, list, tuple, Mapping)):
        return json.dumps(_plain(v), default=str)
    # numpy scalars, bson ObjectId / Decimal128 / Int64, Cassandra types ...
    item = getattr(v, "item", None)
    if callable(item):
        try:
            return jsonable_cell(item())
        except Exception:  # noqa: BLE001
            pass
    to_decimal = getattr(v, "to_decimal", None)  # bson.Decimal128
    if callable(to_decimal):
        try:
            return jsonable_cell(to_decimal())
        except Exception:  # noqa: BLE001
            pass
    return str(v)


def _plain(v: Any) -> Any:
    """A nested value as plain JSON structures (nested containers stay containers)."""
    if isinstance(v, Mapping):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (set, frozenset)):
        return sorted((_plain(x) for x in v), key=str)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if v is None or isinstance(v, (str, bool, int, float)):
        return v
    out = jsonable_cell(v)
    return out


def flatten_doc(doc: Mapping[str, Any], *, sep: str = ".", max_depth: int = 4) -> dict[str, Any]:
    """One document as one flat row: nested objects become ``a.b.c`` columns, lists stay JSON.

    Depth is bounded so a deeply nested document cannot turn into thousands of columns.
    """
    out: dict[str, Any] = {}

    def walk(prefix: str, value: Any, depth: int) -> None:
        if isinstance(value, Mapping) and value and depth < max_depth:
            for k, v in value.items():
                walk(f"{prefix}{sep}{k}" if prefix else str(k), v, depth + 1)
        else:
            out[prefix] = jsonable_cell(value)

    for k, v in doc.items():
        walk(str(k), v, 1)
    return out


def frame_from_docs(docs: Iterable[Mapping[str, Any]], *, max_columns: int | None = None) -> Any:
    """A DataFrame of flattened documents; columns are the union in order of first appearance."""
    import pandas as pd

    from pycaret_server.datasources.tabular_limits import check_table_shape

    rows: list[dict[str, Any]] = []
    cols: dict[str, None] = {}
    for d in docs:
        flat = flatten_doc(d)
        for k in flat:
            cols.setdefault(k, None)
        if max_columns is not None and len(cols) > max_columns:
            check_table_shape(len(rows), len(cols), objects=True)
        rows.append(flat)
    check_table_shape(len(rows), len(cols), objects=True)
    return pd.DataFrame(rows, columns=list(cols)) if rows else pd.DataFrame(columns=list(cols))


def infer_columns(df: Any) -> list[dict[str, Any]]:
    """``SchemaDescription.columns`` of a sampled frame (sample-based: nothing is promised
    about documents that were not in the sample)."""
    from pycaret_server.datasources._sql_common import columns_from_dataframe

    return columns_from_dataframe(df)


# ------------------------------------------------------------------ JSON options


def json_option(value: Any, *, what: str) -> Any:
    """A filter / projection given as JSON text or as an already parsed object."""
    if value in (None, ""):
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except ValueError as exc:
        raise cerr.coded(
            cerr.INVALID_FILTER, f"The {what} is not valid JSON.", detail=True
        ) from exc


def walk_keys(obj: Any) -> Iterator[str]:
    """Every dict key of a nested JSON value (operators such as ``$where`` are keys)."""
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            yield str(k)
            yield from walk_keys(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from walk_keys(v)


def reject_operators(obj: Any, banned: frozenset[str], *, what: str = "filter") -> None:
    """Refuse server-side scripting / write operators anywhere in a JSON filter."""
    bad = sorted({k for k in walk_keys(obj) if k.lower() in banned})
    if bad:
        raise cerr.coded(
            cerr.INVALID_FILTER,
            f"The {what} uses {', '.join(bad)}, which is not allowed (it runs code or writes).",
            detail=True,
        )


def projection_list(value: Any) -> list[str] | None:
    """A projection as a list of names (JSON list or comma-separated text)."""
    if value in (None, ""):
        return None
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if text.startswith("["):
        parsed = json_option(text, what="projection")
        return [str(v).strip() for v in parsed if str(v).strip()]
    return [p.strip() for p in text.split(",") if p.strip()]
