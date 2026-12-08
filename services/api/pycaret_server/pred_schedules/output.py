"""Shape the scored table: filter, sort, top N, columns, and a spreadsheet-safe CSV.

``filters`` rows are ``{"column", "op", "value"}`` (all must hold). The column
names are those of the *scored* table: the data source's own columns plus
``prediction`` and, for classifiers, ``probability_<class>``; with the
deployment's action rule on, also ``decision`` (yes/no) and ``rank``.
``control_pct`` (0-50) holds that share of the listed rows the rule says yes
to out on purpose; they get ``control`` = 1 (do not act on them).
"""

from __future__ import annotations

import io
from typing import Any

import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.pred_schedules.errors import RunError

OPS = (">", ">=", "<", "<=", "==", "!=", "contains", "is_empty", "not_empty")
MAX_FILTERS = 5
MAX_COLUMNS = 200
MAX_TOP_N = 1_000_000
#: Cells starting with one of these run as a formula in a spreadsheet.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def normalise(output: Any) -> dict[str, Any]:
    """Validate the ``output`` block of a schedule and return it in canonical form."""
    if output is None:
        output = {}
    if not isinstance(output, dict):
        raise _bad("pred_output_invalid", "output must be an object", field="output")
    out: dict[str, Any] = {}
    filters = output.get("filters") or []
    if not isinstance(filters, list) or len(filters) > MAX_FILTERS:
        raise _bad("pred_output_invalid", f"at most {MAX_FILTERS} filters", field="filters")
    clean_filters = []
    for f in filters:
        if not isinstance(f, dict):
            raise _bad("pred_output_invalid", "a filter must be an object", field="filters")
        col, op, val = f.get("column"), f.get("op"), f.get("value")
        if not isinstance(col, str) or not col.strip() or len(col) > 200:
            raise _bad("pred_output_invalid", "a filter needs a column", field="filters")
        if op not in OPS:
            raise _bad("pred_output_invalid", "unknown filter operator", field="filters")
        needs_value = op not in ("is_empty", "not_empty")
        if needs_value:
            if isinstance(val, bool) or not isinstance(val, (int, float, str)):
                raise _bad("pred_output_invalid", "a filter needs a value", field="filters")
            if isinstance(val, str) and len(val) > 200:
                raise _bad("pred_output_invalid", "a filter value is too long", field="filters")
            if isinstance(val, float) and val != val:
                raise _bad("pred_output_invalid", "a filter value is not a number", field="filters")
        item: dict[str, Any] = {"column": col, "op": op}
        if needs_value:
            item["value"] = val
        clean_filters.append(item)
    out["filters"] = clean_filters
    sort = output.get("sort")
    if sort:
        if (
            not isinstance(sort, dict)
            or not isinstance(sort.get("column"), str)
            or not sort["column"]
        ):
            raise _bad("pred_output_invalid", "sort needs a column", field="sort")
        out["sort"] = {
            "column": sort["column"][:200],
            "descending": bool(sort.get("descending", True)),
        }
    top_n = output.get("top_n")
    if top_n not in (None, ""):
        if isinstance(top_n, bool) or not isinstance(top_n, int) or not 1 <= top_n <= MAX_TOP_N:
            raise _bad("pred_output_invalid", "top_n must be a positive whole number", field="top_n")
        out["top_n"] = top_n
    for key in ("columns", "id_columns"):
        cols = output.get(key) or []
        limit = MAX_COLUMNS if key == "columns" else 3
        if (
            not isinstance(cols, list)
            or len(cols) > limit
            or not all(isinstance(c, str) and c and len(c) <= 200 for c in cols)
            or len(set(cols)) != len(cols)
        ):
            raise _bad("pred_output_invalid", f"{key} must be a list of column names", field=key)
        out[key] = cols
    control = output.get("control_pct")
    if control not in (None, "", 0):
        from pycaret_server.action_monitor import clean_control_pct

        try:
            out["control_pct"] = clean_control_pct(control)
        except ValueError:
            raise _bad(
                "pred_output_invalid",
                "control_pct must be a whole number from 0 to 50",
                field="control_pct",
            ) from None
    return out


def _compare(series: pd.Series, op: str, value: Any) -> pd.Series:
    if op == "is_empty":
        return series.isna() | (series.astype(str).str.strip() == "")
    if op == "not_empty":
        return ~(series.isna() | (series.astype(str).str.strip() == ""))
    if op == "contains":
        return series.astype(str).str.contains(str(value), case=False, regex=False, na=False)
    numeric_value = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not numeric_value:
        try:
            value = float(str(value).strip())
            numeric_value = True
        except ValueError:
            pass
    if numeric_value:
        nums = pd.to_numeric(series, errors="coerce")
        if op == "==":
            return nums == value
        if op == "!=":
            return nums != value
        return {">": nums > value, ">=": nums >= value, "<": nums < value, "<=": nums <= value}[op]
    text = series.astype(str)
    if op == "==":
        return text.str.casefold() == str(value).casefold()
    if op == "!=":
        return text.str.casefold() != str(value).casefold()
    raise RunError(
        f"the filter '{op}' needs a number, but {value!r} is not one",
        code="pred_filter_needs_number",
        op=op,
    )


def apply(df: pd.DataFrame, output: dict[str, Any]) -> tuple[pd.DataFrame, int]:
    """``(result, rows_matched)``: filters, sort, top N, then column selection."""
    out, matched = select_rows(df, output)
    return finish(out, output), matched


def select_rows(df: pd.DataFrame, output: dict[str, Any]) -> tuple[pd.DataFrame, int]:
    """The listed rows (filters, sort, top N) with ``df``'s own index, and how many matched."""
    mask = pd.Series(True, index=df.index)
    for f in output.get("filters") or []:
        if f["column"] not in df.columns:
            raise RunError(
                f"the filter column {f['column']!r} is not in the scored table",
                code="pred_column_missing",
                column=f["column"],
            )
        mask &= _compare(df[f["column"]], f["op"], f.get("value")).fillna(False)
    out = df[mask]
    matched = int(len(out))
    sort = output.get("sort")
    if sort:
        if sort["column"] not in out.columns:
            raise RunError(
                f"the sort column {sort['column']!r} is not in the scored table",
                code="pred_column_missing",
                column=sort["column"],
            )
        out = out.sort_values(sort["column"], ascending=not sort["descending"], kind="mergesort")
    if output.get("top_n"):
        out = out.head(int(output["top_n"]))
    return out, matched


def finish(
    out: pd.DataFrame, output: dict[str, Any], keep: list[str] | None = None
) -> pd.DataFrame:
    """Column selection (plus the ``keep`` columns, e.g. ``control``) and a fresh index."""
    cols = output.get("columns") or []
    if cols:
        missing = [c for c in cols if c not in out.columns]
        if missing:
            raise RunError(
                f"columns not in the scored table: {', '.join(missing)}",
                code="pred_column_missing",
                column=missing[0],
            )
        out = out[[*cols, *(c for c in keep or [] if c not in cols and c in out.columns)]]
    return out.reset_index(drop=True)


def _safe_cell(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def safe_frame(df: pd.DataFrame) -> pd.DataFrame:
    """A copy of ``df`` where no text cell or header can run as a spreadsheet formula.

    A text cell starting with ``=``, ``+``, ``-``, ``@``, tab or carriage return
    gets a leading quote (Excel, Sheets and LibreOffice then show it as text).
    Real numbers are not touched.
    """
    safe = df.copy()
    safe.columns = [_safe_cell(str(c)) for c in safe.columns]
    for col in range(safe.shape[1]):
        s = safe.iloc[:, col]
        if s.dtype == object or str(s.dtype) in ("string", "category"):
            safe.isetitem(col, s.astype(object).map(_safe_cell))
    return safe


def safe_csv(df: pd.DataFrame) -> bytes:
    """UTF-8 CSV of :func:`safe_frame`."""
    buf = io.StringIO()
    safe_frame(df).to_csv(buf, index=False, lineterminator="\n")
    return buf.getvalue().encode("utf-8")


def json_cell(v: Any) -> Any:
    if v is None or (isinstance(v, float) and v != v):
        return None
    if hasattr(v, "item"):
        try:
            v = v.item()
        except Exception:  # noqa: BLE001
            return str(v)
    if isinstance(v, (str, int, float, bool)):
        return _safe_cell(v) if isinstance(v, str) else v
    return str(v)


def preview_rows(df: pd.DataFrame, n: int = 20) -> list[dict[str, Any]]:
    """The first ``n`` rows as JSON-safe dicts (text cells made formula-safe too)."""
    return [
        {str(k): json_cell(v) for k, v in rec.items()}
        for rec in df.head(n).to_dict(orient="records")
    ]
