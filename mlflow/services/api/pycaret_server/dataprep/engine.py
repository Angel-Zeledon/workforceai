"""Run a recipe on pandas tables: operations, caps, previews, warnings.

``run(recipe, load, limits)`` executes the steps that feed the output, in
order. Every step is checked against the *current* table (its columns, types,
size) before and after it runs, so a problem is reported on the step that has
it. Heavy operations are sized before they run (a join counts its output rows
from the key counts first), and the time budget is checked between steps and
inside the formula evaluator.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.dataprep import expr as expr_mod
from pycaret_server.dataprep.errors import DataPrepError, Deadline
from pycaret_server.dataprep.recipe import used_steps, validate_recipe


@dataclass
class Limits:
    max_input_rows: int = 1_000_000
    max_rows: int = 2_000_000
    max_columns: int = 500
    max_cells: int = 60_000_000
    max_memory_mb: int = 1024
    max_pivot_columns: int = 100
    timeout_seconds: float | None = 120.0
    preview_rows: int = 8
    #: Rows read from each input when previewing (0 = all, for the real run).
    sample_input_rows: int = 0


@dataclass
class StepReport:
    id: str
    op: str
    source: str
    rows_in: int = 0
    rows_out: int = 0
    columns: list[dict[str, str]] = field(default_factory=list)
    preview: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    seconds: float = 0.0
    error: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "op": self.op,
            "source": self.source,
            "rows_in": self.rows_in,
            "rows_out": self.rows_out,
            "columns": self.columns,
            "preview": self.preview,
            "warnings": self.warnings,
            "seconds": round(self.seconds, 3),
            "error": self.error,
        }


@dataclass
class RunResult:
    frame: pd.DataFrame | None
    steps: list[StepReport]
    warnings: list[dict[str, Any]]
    error: dict[str, Any] | None = None


@dataclass
class Meta:
    """What the leakage checks need to know about a table."""

    aggregated: bool = False
    has_dates: bool = False
    from_target: bool = False


def warn(code: str, severity: str = "warning", **params: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "params": params}


# ----------------------------------------------------------------- helpers


def family(s: pd.Series) -> str:
    """number | text | bool | date for a column."""
    dt = s.dtype
    if pd.api.types.is_bool_dtype(dt):
        return "bool"
    if pd.api.types.is_numeric_dtype(dt):
        return "number"
    if pd.api.types.is_datetime64_any_dtype(dt):
        return "date"
    nn = s.dropna()
    if nn.empty:
        return "text"
    inferred = pd.api.types.infer_dtype(nn.head(2000), skipna=True)
    if inferred in ("integer", "floating", "mixed-integer-float", "decimal"):
        return "number"
    if inferred == "boolean":
        return "bool"
    if inferred in ("datetime", "datetime64", "date"):
        return "date"
    return "text"


_DATE_HINT = ("date", "fecha", "time", "_at", "_dt", "timestamp", "day", "month")


def looks_like_date(s: pd.Series, name: str = "") -> bool:
    fam = family(s)
    if fam == "date":
        return True
    if fam != "text":
        return False
    sample = s.dropna().head(200)
    if sample.empty or not any(h in name.lower() for h in _DATE_HINT):
        return False
    parsed = expr_mod.to_datetime(sample)
    return bool(parsed.notna().mean() >= 0.9)


def date_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if looks_like_date(df[c], str(c))]


def _parse_one(value: Any) -> Any:
    try:
        return pd.to_datetime(value, errors="coerce")
    except (ValueError, TypeError):
        return pd.NaT


def _jsonable(v: Any) -> Any:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if v is pd.NaT or v is pd.NA:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        f = float(v)
        return None if np.isnan(f) or np.isinf(f) else f
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, (pd.Timestamp,)):
        return v.isoformat()
    if isinstance(v, float) and np.isinf(v):
        return None
    if isinstance(v, (int, float, bool, str)):
        return v
    return str(v)


def head_rows(df: pd.DataFrame, n: int) -> list[dict[str, Any]]:
    out = []
    for rec in df.head(n).to_dict(orient="records"):
        out.append({str(k): _jsonable(v) for k, v in rec.items()})
    return out


def estimate_mb(df: pd.DataFrame) -> float:
    """Memory of a table in MB; object columns are estimated from a sample."""
    total = float(df.memory_usage(index=False, deep=False).sum())
    rows = len(df)
    if rows:
        # 500 first rows plus 500 spread over the table, so a skewed column cannot hide.
        probe = df if rows <= 1000 else pd.concat([df.head(500), df.sample(500, random_state=0)])
        for c in df.columns:
            if df[c].dtype == object:
                sample = probe[c].dropna()
                avg = (
                    float(sample.map(lambda v: len(v) if isinstance(v, str) else 8).mean())
                    if len(sample)
                    else 0.0
                )
                total += rows * (49 + avg)
    return total / (1024 * 1024)


def _unknown_column(col: str, step: str) -> DataPrepError:
    return DataPrepError(
        "dataprep_unknown_column",
        "The column {column} does not exist at this step.",
        column=str(col)[:80],
        step=step,
    )


def _need(df: pd.DataFrame, cols: list[str], step: str) -> None:
    for c in cols:
        if c not in df.columns:
            raise _unknown_column(c, step)


def _check_rows(rows: int, limits: Limits, step: str) -> None:
    if rows > limits.max_rows:
        raise DataPrepError(
            "dataprep_rows_over_cap",
            "This step would produce {rows} rows; the limit is {cap}. Filter or sample first.",
            status=413,
            rows=int(rows),
            cap=limits.max_rows,
            step=step,
        )


def _check_size(df: pd.DataFrame, limits: Limits, step: str) -> None:
    _check_rows(len(df), limits, step)
    if df.shape[1] > limits.max_columns:
        raise DataPrepError(
            "dataprep_columns_over_cap",
            "This step would produce {columns} columns; the limit is {cap}.",
            status=413,
            columns=int(df.shape[1]),
            cap=limits.max_columns,
            step=step,
        )
    cells = len(df) * df.shape[1]
    if cells > limits.max_cells:
        raise DataPrepError(
            "dataprep_cells_over_cap",
            "This table would have {cells} cells; the limit is {cap}.",
            status=413,
            cells=int(cells),
            cap=limits.max_cells,
            step=step,
        )
    mb = estimate_mb(df)
    if mb > limits.max_memory_mb:
        raise DataPrepError(
            "dataprep_memory_over_cap",
            "This table would use about {mb} MB of memory; the limit is {cap} MB.",
            status=413,
            mb=int(mb),
            cap=limits.max_memory_mb,
            step=step,
        )


def _precheck_cells(rows: int, cols: int, limits: Limits, step: str) -> None:
    """Refuse a step from its predicted shape, before pandas allocates it."""
    _check_rows(rows, limits, step)
    if cols > limits.max_columns:
        raise DataPrepError(
            "dataprep_columns_over_cap",
            "This step would produce {columns} columns; the limit is {cap}.",
            status=413,
            columns=int(cols),
            cap=limits.max_columns,
            step=step,
        )
    cells = int(rows) * int(cols)
    if cells > limits.max_cells:
        raise DataPrepError(
            "dataprep_cells_over_cap",
            "This table would have {cells} cells; the limit is {cap}.",
            status=413,
            cells=cells,
            cap=limits.max_cells,
            step=step,
        )


def _unique_names(names: list[str], step: str) -> None:
    seen: set[str] = set()
    for n in names:
        if n in seen:
            raise DataPrepError(
                "dataprep_duplicate_column",
                "The column name {column} would appear twice.",
                column=str(n)[:80],
                step=step,
            )
        seen.add(n)


# ------------------------------------------------------------------ filter


def _cmp_values(s: pd.Series, op: str, value: Any, col: str, step: str) -> tuple[pd.Series, Any]:
    fam = family(s)

    def bad_value() -> DataPrepError:
        return DataPrepError(
            "dataprep_filter_bad_value",
            "The value {value} cannot be compared with the column {column} ({type}).",
            value=str(value)[:60],
            column=col,
            type=fam,
            step=step,
        )

    if fam == "number":
        try:
            if isinstance(value, bool):
                raise ValueError
            return s, float(value)
        except (TypeError, ValueError):
            raise bad_value() from None
    if fam == "bool":
        if isinstance(value, bool):
            return s, value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return s, value.lower() == "true"
        raise bad_value()
    if fam == "date":
        v = _parse_one(value)
        if pd.isna(v):
            raise bad_value()
        return s, v
    # text
    if op in ("gt", "gte", "lt", "lte") and looks_like_date(s, col):
        v = _parse_one(value)
        if not pd.isna(v):
            return expr_mod.to_datetime(s), v
    return s.astype("object"), str(value)


def _condition(df: pd.DataFrame, c: dict, step: str) -> pd.Series:
    col, op = c["column"], c["operator"]
    if col not in df.columns:
        raise _unknown_column(col, step)
    s = df[col]
    if op == "is_null":
        return s.isna()
    if op == "not_null":
        return s.notna()
    if op in ("in", "not_in"):
        vals = []
        for v in c["value"]:
            _, vv = _cmp_values(s, "eq", v, col, step)
            vals.append(vv)
        base = s.astype("object") if family(s) == "text" else s
        res = base.isin(vals)
        return res if op == "in" else ~res
    s2, v = _cmp_values(s, op, c["value"], col, step)
    if op in ("contains", "not_contains", "startswith", "endswith"):
        if family(s) != "text":
            s2, v = (
                s.astype("object").map(lambda x: None if pd.isna(x) else str(x)),
                str(c["value"]),
            )
        text = s2.astype("object")
        if op in ("contains", "not_contains"):
            res = text.str.contains(v, regex=False, na=False)
            return res if op == "contains" else ~res & s.notna()
        if op == "startswith":
            return text.str.startswith(v, na=False)
        return text.str.endswith(v, na=False)
    if op == "eq":
        return (s2 == v).fillna(False).astype(bool)
    if op == "ne":
        return ((s2 != v) & s2.notna()).fillna(False).astype(bool)
    cmpd = {"gt": s2 > v, "gte": s2 >= v, "lt": s2 < v, "lte": s2 <= v}[op]
    return cmpd.fillna(False).astype(bool)


def op_filter(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    masks = [_condition(df, c, ctx.step) for c in p["conditions"]]
    mask = masks[0]
    for m in masks[1:]:
        mask = (mask & m) if p["mode"] == "all" else (mask | m)
    out = df[mask]
    if len(out) == 0 and len(df) > 0:
        ctx.warn("filter_empty", rows_in=len(df))
    return out


# --------------------------------------------------------- select / rename


def op_select(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    _need(df, p["columns"], ctx.step)
    if p["mode"] == "keep":
        return df[p["columns"]]
    keep = [c for c in df.columns if c not in set(p["columns"])]
    if not keep:
        raise DataPrepError(
            "dataprep_no_columns", "This step would remove every column.", step=ctx.step
        )
    return df[keep]


def op_rename(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    mapping = {r["from"]: r["to"] for r in p["renames"]}
    _need(df, list(mapping), ctx.step)
    new = [mapping.get(c, c) for c in df.columns]
    _unique_names(new, ctx.step)
    return df.rename(columns=mapping)


# ---------------------------------------------------------------- compute


def op_compute(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    name = p["name"]
    if name in df.columns and not p["overwrite"]:
        raise DataPrepError(
            "dataprep_duplicate_column",
            "The column name {column} would appear twice.",
            column=name[:80],
            step=ctx.step,
        )
    ast = expr_mod.parse(p["expression"])
    used = expr_mod.columns_used(ast)
    if ctx.target and ctx.target in used:
        ctx.warn("leak_target_expression", column=ctx.target)
    res = expr_mod.Evaluator(df, ctx.deadline).eval(ast)
    if not isinstance(res, pd.Series):
        res = pd.Series([res] * len(df), index=df.index)
    res = expr_mod.tidy(res)
    out = df.copy()
    out[name] = res
    if res.isna().mean() > 0.5 and len(df) > 0:
        ctx.warn("compute_mostly_empty", column=name, pct=round(float(res.isna().mean()) * 100))
    ctx.meta_out.from_target = bool(ctx.target and ctx.target in used) or ctx.meta_in.from_target
    return out


# ------------------------------------------------------------ sort / dedupe


def op_sort(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    cols = [b["column"] for b in p["by"]]
    _need(df, cols, ctx.step)
    return df.sort_values(
        by=cols,
        ascending=[b["ascending"] for b in p["by"]],
        kind="stable",
        na_position="last",
    )


def op_dedupe(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    cols = p["columns"] or None
    if cols:
        _need(df, cols, ctx.step)
    keep: Any = False if p["keep"] == "none" else p["keep"]
    return df.drop_duplicates(subset=cols, keep=keep)


def op_sample(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    if "n" in p:
        if p["n"] >= len(df):
            ctx.warn("sample_all", rows=len(df))
            return df
        return df.sample(n=p["n"], random_state=p["seed"]).sort_index()
    return df.sample(frac=p["fraction"], random_state=p["seed"]).sort_index()


# ------------------------------------------------------------------ group by

_PD_AGG = {
    "count": "count",
    "sum": "sum",
    "mean": "mean",
    "min": "min",
    "max": "max",
    "median": "median",
    "nunique": "nunique",
    "first": "first",
    "last": "last",
}
_NUMERIC_ONLY = {"sum", "mean", "median"}


def _agg_name(a: dict) -> str:
    if a["as"]:
        return a["as"]
    if a["column"] == "*":
        return "row_count"
    return f"{a['fn']}_{a['column']}"


def _scalar_agg(s: pd.Series, fn: str) -> Any:
    if fn in ("first", "last"):
        nn = s.dropna()
        return None if nn.empty else (nn.iloc[0] if fn == "first" else nn.iloc[-1])
    return getattr(s, _PD_AGG[fn])()


def op_group_by(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    keys = p["keys"]
    _need(df, keys, ctx.step)
    names = [_agg_name(a) for a in p["aggregations"]]
    _unique_names(list(keys) + names, ctx.step)
    for a in p["aggregations"]:
        if a["column"] != "*":
            if a["column"] not in df.columns:
                raise _unknown_column(a["column"], ctx.step)
            if a["fn"] in _NUMERIC_ONLY and family(df[a["column"]]) != "number":
                raise DataPrepError(
                    "dataprep_group_bad_agg",
                    "{fn} needs numbers, but {column} holds {type}.",
                    fn=a["fn"],
                    column=a["column"],
                    type=family(df[a["column"]]),
                    step=ctx.step,
                )
            if ctx.target and a["column"] == ctx.target:
                ctx.warn("leak_target_aggregate", column=ctx.target, fn=a["fn"])
                ctx.meta_out.from_target = True
    if keys:
        nulls = int(df[keys].isna().any(axis=1).sum())
        if nulls:
            ctx.warn("group_null_keys", "info", rows=nulls)
    ctx.meta_out.aggregated = True
    ctx.meta_out.has_dates = bool(date_columns(df))
    if not keys:
        data = {}
        for a, n in zip(p["aggregations"], names, strict=True):
            data[n] = [len(df)] if a["column"] == "*" else [_scalar_agg(df[a["column"]], a["fn"])]
        return pd.DataFrame(data)
    g = df.groupby(keys, dropna=False, sort=True)
    parts = []
    for a, n in zip(p["aggregations"], names, strict=True):
        ctx.deadline.check()
        if a["column"] == "*":
            parts.append(g.size().rename(n))
        else:
            parts.append(getattr(g[a["column"]], _PD_AGG[a["fn"]])().rename(n))
    out = pd.concat(parts, axis=1).reset_index()
    return out


# -------------------------------------------------------------- pivot / melt


def op_pivot(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    idx, col, val = p["index"], p["columns"], p["values"]
    _need(df, [*idx, col, val], ctx.step)
    if col in idx or val in idx or col == val:
        raise DataPrepError(
            "dataprep_recipe_invalid",
            "The recipe is not valid: {reason}.",
            reason="the pivot columns must be three different columns",
            step=ctx.step,
        )
    if p["agg"] in _NUMERIC_ONLY and family(df[val]) != "number":
        raise DataPrepError(
            "dataprep_group_bad_agg",
            "{fn} needs numbers, but {column} holds {type}.",
            fn=p["agg"],
            column=val,
            type=family(df[val]),
            step=ctx.step,
        )
    width = int(df[col].nunique(dropna=True))
    if width > ctx.limits.max_pivot_columns:
        raise DataPrepError(
            "dataprep_pivot_too_wide",
            "The column {column} has {count} different values; a pivot can make at most {cap} columns.",
            status=413,
            column=col,
            count=width,
            cap=ctx.limits.max_pivot_columns,
            step=ctx.step,
        )
    ctx.meta_out.aggregated = True
    ctx.meta_out.has_dates = bool(date_columns(df))
    if ctx.target and val == ctx.target:
        ctx.warn("leak_target_aggregate", column=ctx.target, fn=p["agg"])
        ctx.meta_out.from_target = True
    # Rows of the result: the distinct index combinations that exist (not their product).
    groups = int(df.drop_duplicates(subset=idx).shape[0])
    _precheck_cells(groups, len(idx) + width, ctx.limits, ctx.step)
    piv = df.pivot_table(
        index=idx, columns=col, values=val, aggfunc=_PD_AGG[p["agg"]], dropna=True, observed=True
    )
    piv.columns = [str(c) for c in piv.columns]
    out = piv.reset_index()
    names = [str(c) for c in out.columns]
    seen: dict[str, int] = {}
    fixed = []
    for n in names:
        if n in seen:
            seen[n] += 1
            fixed.append(f"{n}_{seen[n]}")
        else:
            seen[n] = 1
            fixed.append(n)
    out.columns = fixed
    return out


def op_unpivot(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    ids, vals = p["id_columns"], p["value_columns"]
    _need(df, [*ids, *vals], ctx.step)
    if set(ids) & set(vals):
        raise DataPrepError(
            "dataprep_recipe_invalid",
            "The recipe is not valid: {reason}.",
            reason="a column cannot be both kept and turned into rows",
            step=ctx.step,
        )
    _unique_names([*ids, p["name_column"], p["value_column"]], ctx.step)
    _precheck_cells(len(df) * len(vals), len(ids) + 2, ctx.limits, ctx.step)
    fams = {family(df[v]) for v in vals}
    if len(fams) > 1:
        ctx.warn("unpivot_mixed_types", types=sorted(fams))
        sub = df.copy()
        for v in vals:
            sub[v] = sub[v].map(lambda x: None if pd.isna(x) else str(x)).astype("object")
        df = sub
    return df.melt(
        id_vars=ids, value_vars=vals, var_name=p["name_column"], value_name=p["value_column"]
    )


# --------------------------------------------------------------------- union


def op_union(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    other = ctx.table(p["with"])
    common = [c for c in df.columns if c in set(other.columns)]
    if not common:
        raise DataPrepError(
            "dataprep_union_no_common_columns",
            "The two tables have no column name in common, so they cannot be stacked.",
            step=ctx.step,
        )
    only_left = [c for c in df.columns if c not in set(other.columns)]
    only_right = [c for c in other.columns if c not in set(df.columns)]
    if only_left or only_right:
        ctx.warn(
            "union_columns_differ",
            only_left=only_left[:10],
            only_right=only_right[:10],
            count=len(only_left) + len(only_right),
        )
    _precheck_cells(
        len(df) + len(other),
        len(set(df.columns) | set(other.columns)) + (1 if p["origin_column"] else 0),
        ctx.limits,
        ctx.step,
    )
    a, b = df, other
    if p["origin_column"]:
        _unique_names(
            [*df.columns, *[c for c in other.columns if c not in df.columns], p["origin_column"]],
            ctx.step,
        )
        a = df.assign(**{p["origin_column"]: p["source"]})
        b = other.assign(**{p["origin_column"]: p["with"]})
    out = pd.concat([a, b], ignore_index=True, sort=False)
    ctx.meta_out.has_dates = ctx.meta_in.has_dates
    return out


# ---------------------------------------------------------------------- join


def _norm_key(s: pd.Series) -> pd.Series:
    """Keys as text, whole numbers without ``.0``; empty stays empty."""
    fam = family(s)
    if fam == "number":
        nn = s.dropna()
        if len(nn) and (nn == nn.round()).all() and nn.abs().max() < 2**53:
            return s.map(lambda v: None if pd.isna(v) else str(int(v))).astype("object")
    if fam == "date":
        return (
            expr_mod.to_datetime(s)
            .map(lambda v: None if pd.isna(v) else v.isoformat())
            .astype("object")
        )
    return s.map(lambda v: None if pd.isna(v) else str(v)).astype("object")


def _key_frame(df: pd.DataFrame, cols: list[str], coerce: bool, prefix: str) -> pd.DataFrame:
    data = {}
    for i, c in enumerate(cols):
        data[f"{prefix}{i}"] = _norm_key(df[c]) if coerce else df[c]
    return pd.DataFrame(data, index=df.index)


def _estimate_join(lk: pd.DataFrame, rk: pd.DataFrame, how: str) -> dict[str, Any]:
    cols = list(lk.columns)
    lok = lk.dropna()
    rok = rk.dropna()
    lc = lok.groupby(cols, sort=False).size().rename("l")
    rc = rok.groupby(cols, sort=False).size().rename("r")
    both = pd.concat([lc, rc], axis=1)
    both.columns = ["l", "r"]
    matched_keys = both.dropna()
    matched = int((matched_keys["l"] * matched_keys["r"]).sum()) if len(matched_keys) else 0
    left_only = int(both["l"][both["r"].isna()].sum()) + (len(lk) - len(lok))
    right_only = int(both["r"][both["l"].isna()].sum()) + (len(rk) - len(rok))
    rows = {
        "inner": matched,
        "left": matched + left_only,
        "right": matched + right_only,
        "outer": matched + left_only + right_only,
    }[how]
    return {
        "rows": rows,
        "matched": matched,
        "right_dupes": int((rc > 1).sum()),
        "right_max": int(rc.max()) if len(rc) else 0,
        "m2m": int(((matched_keys["l"] > 1) & (matched_keys["r"] > 1)).sum())
        if len(matched_keys)
        else 0,
        "null_keys": (len(lk) - len(lok)) + (len(rk) - len(rok)),
    }


def _check_key_types(
    left: pd.DataFrame, right: pd.DataFrame, keys: list[dict], step: str, coerce: bool
) -> bool:
    mismatch = False
    for k in keys:
        fl, fr = family(left[k["left"]]), family(right[k["right"]])
        if fl != fr:
            if not coerce:
                raise DataPrepError(
                    "dataprep_join_key_type_mismatch",
                    "The key {left} ({left_type}) and {right} ({right_type}) hold different kinds of values, so they cannot match. Convert one of them, or allow matching as text.",
                    left=k["left"],
                    right=k["right"],
                    left_type=fl,
                    right_type=fr,
                    step=step,
                )
            mismatch = True
    return mismatch


def op_join(df: pd.DataFrame, p: dict, ctx: _Ctx) -> pd.DataFrame:
    right = ctx.table(p["with"])
    right_meta = ctx.meta(p["with"])
    if p.get("as_of"):
        return _join_as_of(df, right, right_meta, p, ctx)
    keys = p["keys"]
    _need(df, [k["left"] for k in keys], ctx.step)
    if any(k["right"] not in right.columns for k in keys):
        raise _unknown_column(
            next(k["right"] for k in keys if k["right"] not in right.columns), ctx.step
        )
    how = p["how"]
    coerced = _check_key_types(df, right, keys, ctx.step, p["coerce_keys"])
    if coerced:
        ctx.warn("join_coerced_keys")
    lcols = [k["left"] for k in keys]
    rcols = [k["right"] for k in keys]
    lk = _key_frame(df, lcols, coerced, "__jk")
    rk = _key_frame(right, rcols, coerced, "__jk")
    est = _estimate_join(lk, rk, how)
    _precheck_cells(
        est["rows"], len(df.columns) + len(right.columns) - len(rcols), ctx.limits, ctx.step
    )
    if est["null_keys"]:
        ctx.warn("join_null_keys", "info", rows=est["null_keys"])
    if est["right_dupes"]:
        ctx.warn(
            "join_repeated_both_sides" if est["m2m"] else "join_duplicate_keys",
            keys=est["right_dupes"],
            max_per_key=est["right_max"],
        )
    base = {
        "inner": len(df),
        "left": len(df),
        "right": len(right),
        "outer": max(len(df), len(right)),
    }[how]
    if est["rows"] > base:
        ctx.warn("join_rows_multiplied", rows_in=int(base), rows_out=int(est["rows"]))
    if est["matched"] == 0 and len(df) and len(right):
        ctx.warn("join_no_match")
    _leak_join_check(df, right, right_meta, ctx)

    ctx.deadline.check()
    # Rows with an empty key never match (like SQL): merge the others, append these.
    lnull = lk.isna().any(axis=1)
    rnull = rk.isna().any(axis=1)
    L = pd.concat([df, lk], axis=1)
    L["__lo"] = np.arange(len(L))
    R = pd.concat([right, rk], axis=1)
    jk = list(lk.columns)
    # Right key columns are dropped (the key lives on under the left name).
    R = R.drop(columns=rcols)
    clash = [c for c in R.columns if c in set(L.columns) and c not in jk]
    R = R.rename(columns={c: f"{c}{p['suffix']}" for c in clash})
    final_right = [c for c in R.columns if c not in jk]
    _unique_names([*df.columns, *final_right], ctx.step)

    merged = L[~lnull].merge(R[~rnull], on=jk, how=how, sort=False)
    parts = [merged]
    if how in ("left", "outer") and lnull.any():
        parts.append(L[lnull])
    if how in ("right", "outer") and rnull.any():
        ro = R[rnull]
        parts.append(ro)
    out = pd.concat(parts, ignore_index=True, sort=False) if len(parts) > 1 else merged
    # Rows only on the right take the key from the right table.
    for i, lc in enumerate(lcols):
        out[lc] = out[lc].where(out[lc].notna(), out[jk[i]])
    if how in ("left", "inner", "outer") and "__lo" in out:
        out = out.sort_values("__lo", kind="stable", na_position="last")
    out = out.drop(columns=[*jk, "__lo"]).reset_index(drop=True)
    out = out[[*df.columns, *final_right]]
    ctx.meta_out.has_dates = ctx.meta_in.has_dates or right_meta.has_dates
    return out


def _leak_join_check(left: pd.DataFrame, right: pd.DataFrame, right_meta: Meta, ctx: _Ctx) -> None:
    if right_meta.aggregated and right_meta.has_dates and ctx.meta_in.has_dates:
        ctx.warn("leak_time_unaware_join")
    if right_meta.from_target:
        ctx.warn("leak_target_aggregate", column=ctx.target or "", fn="join")
        ctx.meta_out.from_target = True


def _as_of_key(s: pd.Series, col: str, side: str, step: str) -> pd.Series:
    fam = family(s)
    if fam == "number":
        return s.astype("float64")
    if fam in ("date", "text"):
        parsed = expr_mod.to_datetime(s)
        lost = int((parsed.isna() & s.notna()).sum())
        if fam == "text" and lost:
            raise DataPrepError(
                "dataprep_asof_key_type",
                "The column {column} must hold dates or numbers to match by date; {count} values are not dates.",
                column=col,
                count=lost,
                step=step,
            )
        if getattr(parsed.dt, "tz", None) is not None:
            parsed = parsed.dt.tz_convert("UTC").dt.tz_localize(None)
        return parsed.astype("datetime64[ns]")
    raise DataPrepError(
        "dataprep_asof_key_type",
        "The column {column} must hold dates or numbers to match by date; {count} values are not dates.",
        column=col,
        count=int(len(s)),
        step=step,
    )


def _join_as_of(
    df: pd.DataFrame, right: pd.DataFrame, right_meta: Meta, p: dict, ctx: _Ctx
) -> pd.DataFrame:
    a = p["as_of"]
    keys = p["keys"]
    _need(df, [a["left"], *[k["left"] for k in keys]], ctx.step)
    for c in [a["right"], *[k["right"] for k in keys]]:
        if c not in right.columns:
            raise _unknown_column(c, ctx.step)
    lon = _as_of_key(df[a["left"]], a["left"], "left", ctx.step)
    ron = _as_of_key(right[a["right"]], a["right"], "right", ctx.step)
    if (lon.dtype.kind == "M") != (ron.dtype.kind == "M"):
        raise DataPrepError(
            "dataprep_join_key_type_mismatch",
            "The key {left} ({left_type}) and {right} ({right_type}) hold different kinds of values, so they cannot match. Convert one of them, or allow matching as text.",
            left=a["left"],
            right=a["right"],
            left_type=family(df[a["left"]]),
            right_type=family(right[a["right"]]),
            step=ctx.step,
        )
    if a["direction"] != "backward":
        ctx.warn("leak_future_as_of", direction=a["direction"])
    if right_meta.from_target:
        ctx.warn("leak_target_aggregate", column=ctx.target or "", fn="join")
        ctx.meta_out.from_target = True
    tol = a.get("tolerance_days")
    tolerance = None
    if tol is not None:
        tolerance = pd.Timedelta(days=tol) if lon.dtype.kind == "M" else float(tol)

    by_l = [k["left"] for k in keys]
    by_r = [k["right"] for k in keys]
    L = df.copy()
    L["__lo"] = np.arange(len(L))
    L["__on"] = lon.values
    R = right.copy()
    R["__on"] = ron.values
    for i, (bl, br) in enumerate(zip(by_l, by_r, strict=True)):
        L[f"__by{i}"] = _norm_key(df[bl]).values
        R[f"__by{i}"] = _norm_key(right[br]).values
    bys = [f"__by{i}" for i in range(len(keys))]
    lbad = L["__on"].isna()
    if bys:
        lbad |= L[bys].isna().any(axis=1)
        # An empty "by" key never matches: give each such left row its own value.
        for b in bys:
            L[b] = L[b].where(
                L[b].notna(), pd.Series([f"__null_{i}" for i in range(len(L))], index=L.index)
            )
    R = R[R["__on"].notna()].copy()
    R["__m"] = 1
    if bys:
        R = R[R[bys].notna().all(axis=1)]
    drop_r = [*by_r]
    R = R.drop(columns=[c for c in drop_r if c in R.columns])
    R_cols_clash = [c for c in R.columns if c in set(L.columns) and not c.startswith("__")]
    R = R.rename(columns={c: f"{c}{p['suffix']}" for c in R_cols_clash})
    final_right = [c for c in R.columns if not c.startswith("__")]
    _unique_names([*df.columns, *final_right], ctx.step)
    _precheck_cells(len(df), len(df.columns) + len(final_right), ctx.limits, ctx.step)
    ctx.deadline.check()
    Ls = L[~lbad].sort_values("__on", kind="stable")
    Rs = R.sort_values("__on", kind="stable")
    res = pd.merge_asof(
        Ls,
        Rs,
        on="__on",
        by=bys or None,
        direction=a["direction"],
        tolerance=tolerance,
    )
    res = pd.concat([res, L[lbad]], ignore_index=True, sort=False)
    if p["how"] == "inner":
        res = res[res["__m"].notna()]
    res = res.sort_values("__lo", kind="stable")
    out = res[[*df.columns, *final_right]].reset_index(drop=True)
    ctx.meta_out.has_dates = True
    if len(out) and len(final_right):
        none_matched = out[final_right].isna().all(axis=1).mean()
        if none_matched > 0.99:
            ctx.warn("join_no_match")
    return out


# --------------------------------------------------------------------- core


@dataclass
class _Ctx:
    step: str
    limits: Limits
    deadline: Deadline
    target: str | None
    tables: dict[str, pd.DataFrame]
    metas: dict[str, Meta]
    meta_in: Meta
    meta_out: Meta
    sink: list[dict[str, Any]]

    def table(self, name: str) -> pd.DataFrame:
        return self.tables[name]

    def meta(self, name: str) -> Meta:
        return self.metas.get(name, Meta())

    def warn(self, code: str, severity: str = "warning", **params: Any) -> None:
        self.sink.append({**warn(code, severity, **params), "step": self.step})


_OPS: dict[str, Callable[[pd.DataFrame, dict, _Ctx], pd.DataFrame]] = {
    "join": op_join,
    "union": op_union,
    "filter": op_filter,
    "select": op_select,
    "rename": op_rename,
    "group_by": op_group_by,
    "pivot": op_pivot,
    "unpivot": op_unpivot,
    "compute": op_compute,
    "sort": op_sort,
    "dedupe": op_dedupe,
    "sample": op_sample,
}


def describe_columns(df: pd.DataFrame) -> list[dict[str, str]]:
    return [{"name": str(c), "type": family(df[c])} for c in df.columns]


def run(
    recipe: dict,
    load: Callable[[str], pd.DataFrame],
    limits: Limits | None = None,
    *,
    stop_after: str | None = None,
) -> RunResult:
    """Run a validated-or-raw recipe.

    ``load(alias)`` returns the input table (the caller applies the input row
    caps). A step error does not raise: it is recorded on that step's report and
    the run stops there (``RunResult.error``) so the web app can show how far the
    recipe got. A recipe that is not structurally valid raises.
    """
    limits = limits or Limits()
    recipe = validate_recipe(recipe)
    deadline = Deadline(limits.timeout_seconds)
    target = recipe.get("target")
    tables: dict[str, pd.DataFrame] = {}
    metas: dict[str, Meta] = {}
    reports: list[StepReport] = []
    warnings: list[dict[str, Any]] = []

    needed_inputs: set[str] = set()
    steps = used_steps(recipe)
    names_in = {i["alias"] for i in recipe["inputs"]}
    for s in steps:
        for ref in (s["source"], s.get("with")):
            if ref in names_in:
                needed_inputs.add(ref)
    try:
        for inp in recipe["inputs"]:
            if inp["alias"] not in needed_inputs:
                continue
            deadline.check()
            df = load(inp["alias"])
            _check_size(df, limits, inp["alias"])
            tables[inp["alias"]] = df
            metas[inp["alias"]] = Meta(
                has_dates=bool(date_columns(df.head(500))), from_target=False
            )
    except DataPrepError as exc:
        return RunResult(None, [], [], _err(exc))

    final = None
    for s in steps:
        rep = StepReport(id=s["id"], op=s["op"], source=s["source"])
        t0 = time.monotonic()
        try:
            deadline.check()
            src = tables[s["source"]]
            rep.rows_in = len(src)
            meta_in = metas.get(s["source"], Meta())
            meta_out = Meta(
                aggregated=meta_in.aggregated,
                has_dates=meta_in.has_dates,
                from_target=meta_in.from_target,
            )
            ctx = _Ctx(
                s["id"], limits, deadline, target, tables, metas, meta_in, meta_out, rep.warnings
            )
            out = _OPS[s["op"]](src, s, ctx)
            _check_size(out, limits, s["id"])
            out = out.reset_index(drop=True)
            tables[s["id"]] = out
            metas[s["id"]] = meta_out
            rep.rows_out = len(out)
            rep.columns = describe_columns(out)
            rep.preview = head_rows(out, limits.preview_rows)
            final = out
        except DataPrepError as exc:
            rep.error = _err(exc, s["id"])
            rep.seconds = time.monotonic() - t0
            reports.append(rep)
            warnings.extend(rep.warnings)
            return RunResult(None, reports, warnings, rep.error)
        except Exception as exc:  # noqa: BLE001 - pandas can raise anything; report its type
            failure = DataPrepError(
                "dataprep_step_failed",
                "This step could not run on this data. Check the column types.",
                step=s["id"],
                reason=type(exc).__name__,
            )
            rep.error = _err(failure, s["id"])
            rep.seconds = time.monotonic() - t0
            reports.append(rep)
            warnings.extend(rep.warnings)
            return RunResult(None, reports, warnings, rep.error)
        rep.seconds = time.monotonic() - t0
        reports.append(rep)
        warnings.extend(rep.warnings)
        if stop_after and s["id"] == stop_after:
            break
    result_frame = tables.get(recipe["output"]) if not stop_after else final
    return RunResult(result_frame, reports, warnings, None)


def _err(exc: DataPrepError, step: str | None = None) -> dict[str, Any]:
    params = dict(exc.params)
    if step and "step" not in params:
        params["step"] = step
    return {
        "code": exc.code,
        "message": exc.message,
        "params": params,
        "status": exc.status,
        "step": params.get("step"),
    }
