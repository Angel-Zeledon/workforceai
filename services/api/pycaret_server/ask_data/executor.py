"""Run a validated plan with pandas, under row / time / memory caps.

Nothing here evaluates text from the plan: operators, functions and parts
come from fixed tables, column names are looked up in the frame, and string
matching is literal (``regex=False``).
"""

from __future__ import annotations

import io
import json
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.ask_data.dsl import Column, group_label, output_kinds
from pycaret_server.llm.prompt_safety import MAX_COLUMNS, MAX_NAME_CHARS, clean_text

_DATE_LIKE = re.compile(r"^\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})")
MAX_GROUPS = 200_000
MAX_CELL_CHARS = 100


class ExecutionError(RuntimeError):
    """The plan could not run within the caps. ``kind``: ``time`` | ``too_large`` | ``empty``."""

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


@dataclass
class Limits:
    max_rows: int = 500_000
    max_memory_mb: int = 400
    time_limit_s: float = 8.0
    max_result_rows: int = 100


@dataclass
class Prepared:
    """A frame whose columns carry the cleaned labels the plan uses."""

    df: pd.DataFrame
    columns: list[Column]
    total_rows: int
    truncated: bool
    meta: dict[str, dict] = field(default_factory=dict)
    #: Set by whoever loads a frame of a data source: it stays True until
    #: :func:`restrict` (row security) cleared it. :func:`execute` refuses a frame that
    #: still needs it, so a caller that forgets the seam fails closed.
    needs_security: bool = False


# ------------------------------------------------------------------- loading


#: Rough bytes one cell takes once pandas holds it (text columns dominate), and how many
#: transient copies a query may make on top of the frame (filter, select, sort).
BYTES_PER_CELL = 64
COPY_FACTOR = 3
MIN_ROWS = 1000


def rows_allowed(blob: bytes, limits: Limits) -> int:
    """How many rows may be read, from the file header and the memory budget.

    Decided before anything is parsed: a wide file gets fewer rows than a narrow one,
    and a file whose first ``MIN_ROWS`` rows would not fit is refused.
    """
    head = blob[:65536].split(b"\n", 1)[0]
    columns = min(max(head.count(b",") + head.count(b"\t") + head.count(b";") + 1, 1), MAX_COLUMNS)
    budget = limits.max_memory_mb * 1024 * 1024 // COPY_FACTOR
    fits = budget // (columns * BYTES_PER_CELL)
    if fits < MIN_ROWS:
        raise ExecutionError("too_large", "the data is too wide to query", max_mb=limits.max_memory_mb)
    return min(limits.max_rows, fits)


def read_frame(blob: bytes, *, max_rows: int) -> tuple[pd.DataFrame, bool]:
    """Read at most ``max_rows`` rows of a CSV; the flag says whether more existed."""
    df = pd.read_csv(io.BytesIO(blob), nrows=max_rows + 1)
    if len(df) > max_rows:
        return df.iloc[:max_rows], True
    return df, False


def _looks_like_date(series: pd.Series) -> bool:
    sample = series.dropna().astype(str).head(200)
    if len(sample) < 3:
        return False
    if sample.str.match(_DATE_LIKE).mean() < 0.9:
        return False
    parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
    return bool(parsed.notna().mean() >= 0.9)


def _kind(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    return "categorical"


def prepare(df: pd.DataFrame, *, truncated: bool = False) -> Prepared:
    """Clean the labels, parse date-like text, classify every column."""
    if df.shape[1] > MAX_COLUMNS:
        df = df.iloc[:, :MAX_COLUMNS]
    labels: list[str] = []
    seen: set[str] = set()
    for idx, raw in enumerate(df.columns):
        name = clean_text(raw) or f"column {idx}"
        if name in seen:
            name = f"{name[: MAX_NAME_CHARS - 8]}#{idx}"
        seen.add(name)
        labels.append(name)
    df.columns = labels
    cols: list[Column] = []
    for name in labels:
        s = df[name]
        if pd.api.types.is_float_dtype(s) and bool(np.isinf(s.to_numpy()).any()):
            df[name] = s.replace([np.inf, -np.inf], np.nan)
            s = df[name]
        if s.dtype == object or pd.api.types.is_string_dtype(s):
            if _looks_like_date(s):
                df[name] = pd.to_datetime(s, errors="coerce", format="mixed")
        s = df[name]
        if pd.api.types.is_datetime64_any_dtype(s) and getattr(s.dt, "tz", None) is not None:
            df[name] = s.dt.tz_convert("UTC").dt.tz_localize(None)
        cols.append(Column(name, _kind(df[name])))
    return Prepared(df=df, columns=cols, total_rows=len(df), truncated=truncated)


def restrict(p: Prepared, row_security: Any | None) -> Prepared:
    """``p`` limited to the rows ``row_security`` allows, marked as secured.

    ``row_security`` is a :class:`pycaret_server.bi_security.RowSecurity` or ``None`` (nothing
    applies to this viewer). Everything computed afterwards (filters, groups, counts, column
    facts) only ever sees the allowed rows.
    """
    from dataclasses import replace

    if row_security is None:
        return replace(p, needs_security=False)
    try:
        df = row_security.apply(p.df)
    except ExecutionError:
        raise
    return replace(p, df=df, total_rows=len(df), needs_security=False)


def check_memory(df: pd.DataFrame, limits: Limits) -> None:
    used = int(df.memory_usage(deep=True).sum()) * COPY_FACTOR
    if used > limits.max_memory_mb * 1024 * 1024:
        raise ExecutionError("too_large", "the data is too large to query", max_mb=limits.max_memory_mb)


# --------------------------------------------------------------- column facts


def column_facts(p: Prepared) -> list[dict[str, Any]]:
    """Per column: kind, number of distinct values, range, and a few sample values.

    Sample values are given only for low-cardinality text columns (labels, not
    free text or identifiers) and are capped and cleaned.
    """
    if p.needs_security:
        raise ExecutionError("failed", "row security was not applied to this data")
    out: list[dict[str, Any]] = []
    n = max(len(p.df), 1)
    for c in p.columns:
        s = p.df[c.name]
        nun = int(s.nunique(dropna=True))
        fact: dict[str, Any] = {"name": c.name, "kind": c.kind, "distinct": nun}
        if c.kind in ("numeric", "datetime") and s.notna().any():
            lo, hi = s.min(), s.max()
            fact["min"] = _plain(lo)
            fact["max"] = _plain(hi)
        elif c.kind == "categorical" and 0 < nun <= 30 and nun / n <= 0.5:
            top = s.dropna().astype(str).value_counts().head(5).index
            fact["samples"] = [clean_text(v, 40) for v in top]
        out.append(fact)
    return out


# ---------------------------------------------------------------- execution


def _plain(v: Any) -> Any:
    """A JSON-safe Python value."""
    if v is None:
        return None
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        t = pd.Timestamp(v)
        if pd.isna(t):
            return None
        return t.isoformat()[:19] if (t.hour or t.minute or t.second) else t.date().isoformat()
    if isinstance(v, pd.Interval):
        return f"{_num(v.left)} to {_num(v.right)}"
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer, int)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return round(f, 6) if math.isfinite(f) else None
    if isinstance(v, str):
        return v[:MAX_CELL_CHARS]
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return str(v)[:MAX_CELL_CHARS]


def _num(x: float) -> str:
    return f"{x:.4g}"


_PART = {
    "year": lambda s: s.dt.year,
    "quarter": lambda s: s.dt.quarter,
    "month": lambda s: s.dt.month,
    "day": lambda s: s.dt.day,
    "weekday": lambda s: s.dt.dayofweek,
    "hour": lambda s: s.dt.hour,
}


def _filter_mask(df: pd.DataFrame, f: dict, kinds: dict[str, str]) -> pd.Series:
    name, op, value = f["column"], f["op"], f.get("value")
    s = df[name]
    kind = kinds[name]
    if f.get("part"):
        s = _PART[f["part"]](s)
        kind = "numeric"
    if op == "is_null":
        return s.isna()
    if op == "not_null":
        return s.notna()
    if kind == "datetime":
        value = [pd.Timestamp(v) for v in value] if isinstance(value, list) else pd.Timestamp(value)
    if kind == "categorical":
        s = s.astype("string")
        if op == "contains":
            return s.str.contains(str(value), case=False, regex=False, na=False).astype(bool)
        if op == "starts_with":
            return s.str.lower().str.startswith(str(value).lower(), na=False).astype(bool)
    if op == "eq":
        return (s == value).fillna(False).astype(bool)
    if op == "ne":
        return (s != value).fillna(True).astype(bool)
    if op == "gt":
        return (s > value).fillna(False).astype(bool)
    if op == "gte":
        return (s >= value).fillna(False).astype(bool)
    if op == "lt":
        return (s < value).fillna(False).astype(bool)
    if op == "lte":
        return (s <= value).fillna(False).astype(bool)
    if op == "between":
        return ((s >= value[0]) & (s <= value[1])).fillna(False).astype(bool)
    if op == "in":
        return s.isin(value).fillna(False).astype(bool)
    if op == "not_in":
        return (~s.isin(value)).astype(bool)
    raise ExecutionError("empty", "unsupported operator")  # unreachable: the plan is validated


def _group_key(df: pd.DataFrame, g: dict) -> pd.Series:
    s = df[g["column"]]
    if g.get("part"):
        s = _PART[g["part"]](s)
    elif g.get("bins"):
        s = pd.cut(s, bins=int(g["bins"]), duplicates="drop")
    return s.rename(group_label(g))


def _aggregate(
    df: pd.DataFrame,
    plan: dict,
    deadline: Any,
    metrics: dict[str, Any] | None = None,
    kinds: dict[str, str] | None = None,
) -> pd.DataFrame:
    from pycaret_server.metrics import compute

    aggs = plan["aggregations"]
    keys = [_group_key(df, g) for g in plan["group_by"]]
    deadline()
    if keys:
        grouped = df.groupby(keys, dropna=True, observed=True, sort=True)
        if grouped.ngroups > MAX_GROUPS:
            raise ExecutionError("too_large", "too many groups", max=MAX_GROUPS)
        parts = {}
        for a in aggs:
            col = a.get("column")
            if a["fn"] == "metric":
                parts[a["as"]] = compute.evaluate(df, (metrics or {})[a["metric"]], kinds or {}, keys)
            elif a["fn"] == "count" and col is None:
                parts[a["as"]] = grouped.size()
            else:
                parts[a["as"]] = grouped[col].agg(a["fn"])
            deadline()
        out = pd.DataFrame(parts).reset_index()
    else:
        row = {}
        for a in aggs:
            col = a.get("column")
            if a["fn"] == "metric":
                row[a["as"]] = compute.evaluate(df, (metrics or {})[a["metric"]], kinds or {})
                deadline()
                continue
            row[a["as"]] = len(df) if a["fn"] == "count" and col is None else df[col].agg(a["fn"])
            deadline()
        out = pd.DataFrame([row])
    return out


@dataclass
class Result:
    columns: list[str]
    kinds: dict[str, str]
    rows: list[list[Any]]
    matched_rows: int
    input_rows: int
    truncated_input: bool
    correlation: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "columns": self.columns,
            "kinds": self.kinds,
            "rows": self.rows,
            "matched_rows": self.matched_rows,
            "input_rows": self.input_rows,
            "truncated_input": self.truncated_input,
            "correlation": self.correlation,
        }


def execute(p: Prepared, plan: dict, limits: Limits, metrics: dict[str, Any] | None = None) -> Result:
    """Run a validated ``plan`` on ``p``. Raises :class:`ExecutionError` past a cap."""
    if p.needs_security:
        raise ExecutionError("failed", "row security was not applied to this data")
    started = time.monotonic()

    def deadline() -> None:
        if time.monotonic() - started > limits.time_limit_s:
            raise ExecutionError("time", "the question took too long", seconds=limits.time_limit_s)

    try:
        return _execute(p, plan, limits, deadline, metrics)
    except ExecutionError:
        raise
    except Exception as exc:  # noqa: BLE001 - a plan that passed validation but pandas refuses
        raise ExecutionError("failed", f"the query could not run ({type(exc).__name__})") from exc


def _execute(
    p: Prepared, plan: dict, limits: Limits, deadline: Any, metrics: dict[str, Any] | None = None
) -> Result:
    cols = {c.name: c for c in p.columns}
    kinds = {n: c.kind for n, c in cols.items()}
    from pycaret_server.metrics import compute

    # One combined row mask over the full frame (views, no copies), then a single copy of
    # only the columns the query reads.
    mask = None
    for f in plan["filters"]:
        m = _filter_mask(p.df, f, kinds)
        mask = m if mask is None else mask & m
        deadline()
    matched = int(mask.sum()) if mask is not None else len(p.df)
    out_kinds = output_kinds(plan, cols)
    if "aggregations" in plan:
        needed = list(
            dict.fromkeys(
                [g["column"] for g in plan["group_by"]]
                + [a["column"] for a in plan["aggregations"] if a.get("column")]
                + [
                    c
                    for a in plan["aggregations"]
                    if a["fn"] == "metric"
                    for c in compute.columns_used(metrics[a["metric"]])
                ]
            )
        )
    else:
        needed = list(plan["select"])
    df = p.df[needed] if mask is None else p.df.loc[mask, needed]
    deadline()

    if "aggregations" in plan:
        out = _aggregate(df, plan, deadline, metrics, kinds)
    else:
        out = df
    names = list(out.columns)

    corr = None
    chart = plan.get("chart")
    if chart and chart["type"] == "scatter":
        cx, cy = chart["x"], chart["y"]
        pair = out[[cx, cy]].dropna()
        if len(pair) >= 3 and pair[cx].nunique() > 1 and pair[cy].nunique() > 1:
            r = float(pair[cx].astype(float).corr(pair[cy].astype(float)))
            corr = round(r, 4) if math.isfinite(r) else None

    if plan["sort"]:
        out = out.sort_values(
            by=[s["by"] for s in plan["sort"]],
            ascending=[s["direction"] == "asc" for s in plan["sort"]],
            kind="stable",
            na_position="last",
        )
        deadline()
    out = out.head(min(plan["limit"], limits.max_result_rows))
    rows = [[_plain(v) for v in rec] for rec in out.itertuples(index=False, name=None)]
    return Result(
        columns=names,
        kinds={n: out_kinds[n] for n in names},
        rows=rows,
        matched_rows=matched,
        input_rows=p.total_rows,
        truncated_input=p.truncated,
        correlation=corr,
    )


# -------------------------------------------------------------------- figure


def _esc(v: Any) -> Any:
    """Plotly reads a small HTML subset (``<a href>``) in labels: show ``<`` and ``>`` as text."""
    if isinstance(v, str):
        return v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return v


def build_figure(plan: dict, result: dict[str, Any]) -> dict[str, Any] | None:
    """A Plotly figure (as a plain dict) for the plan's chart, or ``None``."""
    chart = plan.get("chart")
    if not chart or not result["rows"]:
        return None
    import plotly.graph_objects as go

    names = result["columns"]

    def col(name: str | None) -> list[Any]:
        if name is None or name not in names:
            return []
        i = names.index(name)
        return [_esc(r[i]) for r in result["rows"]]

    t, x, y = chart["type"], chart.get("x"), chart.get("y")
    if t == "bar":
        trace: Any = go.Bar(x=[str(v) for v in col(x)], y=col(y))
    elif t == "line":
        trace = go.Scatter(x=col(x), y=col(y), mode="lines+markers")
    elif t == "scatter":
        trace = go.Scatter(x=col(x), y=col(y), mode="markers")
    elif t == "histogram":
        trace = go.Histogram(x=col(x))
    else:
        trace = go.Box(y=col(y), x=[str(v) for v in col(x)] if x else None)
    fig = go.Figure(trace)
    fig.update_layout(
        xaxis_title=_esc(x or ""),
        yaxis_title=_esc(y or ("count" if t == "histogram" else "")),
        margin={"l": 50, "r": 20, "t": 20, "b": 50},
        height=320,
        showlegend=False,
    )
    return json.loads(fig.to_json())
