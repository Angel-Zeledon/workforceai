"""Run a validated pivot spec with pandas, under row / cell / time caps.

Nothing here evaluates text from the spec. Dimensions become integer codes plus
labels (so a missing value never breaks a group key); every total is aggregated
from the rows at its own level, never summed from cells, so means, medians,
distinct counts and ratios stay correct.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.ask_data.executor import Prepared, _filter_mask
from pycaret_server.pivot.spec import ADDITIVE, dim_label

MAX_LABEL_CHARS = 100
MAX_CHART_SERIES = 20
MAX_CHART_POINTS = 500
EMPTY_LABEL = "(empty)"
_EPOCH_MONDAY = date(1970, 1, 5)
_FREQ = {"day": "D", "week": "W-SUN", "month": "M", "quarter": "Q", "year": "Y"}
_PART = {
    "year": lambda s: s.dt.year,
    "quarter": lambda s: s.dt.quarter,
    "month": lambda s: s.dt.month,
    "day": lambda s: s.dt.day,
    "weekday": lambda s: s.dt.dayofweek,
    "hour": lambda s: s.dt.hour,
}


class PivotError(RuntimeError):
    """The spec could not run within the caps.

    ``kind``: ``time`` | ``too_many_cells`` | ``dimension_too_wide`` | ``failed``.
    """

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


@dataclass
class PivotLimits:
    max_cells: int = 20_000
    time_limit_s: float = 8.0


@dataclass
class Dim:
    spec: dict
    label: str
    codes: np.ndarray
    labels: list[str]
    specials: dict[int, str]
    kind: str  # date | number | category


@dataclass
class Ctx:
    kinds: dict[str, str]
    metrics: dict[str, Any]
    limits: PivotLimits
    started: float = field(default_factory=time.monotonic)

    def deadline(self) -> None:
        if time.monotonic() - self.started > self.limits.time_limit_s:
            raise PivotError("time", "the pivot took too long", seconds=self.limits.time_limit_s)


# ------------------------------------------------------------------ values


def _val(v: Any) -> Any:
    """A JSON-safe value: NaN / inf / NaT become ``None``, dates ISO text."""
    if v is None:
        return None
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        t = pd.Timestamp(v)
        if pd.isna(t):
            return None
        return t.isoformat()[:19] if (t.hour or t.minute or t.second) else t.date().isoformat()
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return f if math.isfinite(f) else None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return str(v)[:MAX_LABEL_CHARS]


def _num_label(x: Any) -> str:
    f = float(x)
    return str(int(f)) if f.is_integer() and abs(f) < 1e15 else format(f, ".6g")


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# --------------------------------------------------------------- aggregation


def _simple_series(g: Any, size: Any, fn: str, column: str | None) -> pd.Series:
    if fn == "count" and column is None:
        return size
    return g[column].agg(fn)


def _agg(df: pd.DataFrame, keys: list[np.ndarray], measures: list[dict], ctx: Ctx) -> dict[tuple, list[Any]]:
    """Aggregate every measure by the integer ``keys``; ``{key tuple: [value per measure]}``."""
    from pycaret_server.metrics import compute

    ctx.deadline()
    kser = [pd.Series(k, index=df.index, name=f"k{i}") for i, k in enumerate(keys)]
    if not kser:
        kser = [pd.Series(0, index=df.index, name="k0")]
    g = df.groupby(kser, sort=False)
    size = g.size()
    parts: dict[str, pd.Series] = {}
    for m in measures:
        if m["fn"] == "metric":
            res = compute.evaluate(df, ctx.metrics[m["metric"]], ctx.kinds, kser)
        elif m["fn"] == "ratio":
            num = _simple_series(g, size, m["numerator"]["fn"], m["numerator"].get("column"))
            den = _simple_series(g, size, m["denominator"]["fn"], m["denominator"].get("column"))
            res = num / den.where(den != 0)
        else:
            res = _simple_series(g, size, m["fn"], m.get("column"))
        parts[m["as"]] = res
        ctx.deadline()
    if len(size) == 0:
        return {}
    frame = pd.DataFrame(parts, columns=[m["as"] for m in measures])
    out: dict[tuple, list[Any]] = {}
    plain_keys = not keys
    for idx, row in zip(frame.index, frame.itertuples(index=False, name=None), strict=True):
        key = () if plain_keys else (tuple(int(i) for i in idx) if isinstance(idx, tuple) else (int(idx),))
        out[key] = [_val(v) for v in row]
    return out


def _empty_values(measures: list[dict]) -> list[Any]:
    return [0 if m["fn"] in ("sum", "count", "nunique") else None for m in measures]


# --------------------------------------------------------------- dimensions


def _factorize(values: pd.Series | pd.Index | Any) -> tuple[np.ndarray, Any]:
    codes, uniques = pd.factorize(values, sort=True)
    return np.asarray(codes, dtype=np.int64), uniques


def _period_label(p: pd.Period, bucket: str) -> str:
    if bucket == "week":
        return p.start_time.date().isoformat()
    if bucket == "quarter":
        return f"{p.year}-Q{p.quarter}"
    return str(p)


def _base_dim(df: pd.DataFrame, d: dict, kinds: dict[str, str]) -> tuple[np.ndarray, list[str], str]:
    s = df[d["column"]]
    kind = kinds[d["column"]]
    if d.get("bucket"):
        per = s.dt.to_period(_FREQ[d["bucket"]])
        codes, uniques = _factorize(per)
        return codes, [_period_label(p, d["bucket"]) for p in uniques], "date"
    if d.get("part"):
        codes, uniques = _factorize(_PART[d["part"]](s))
        return codes, [str(int(v)) for v in uniques], "number"
    if d.get("bins") or d.get("bin_width"):
        x = s.to_numpy(dtype=float, na_value=np.nan)
        ok = np.isfinite(x)
        codes = np.full(len(x), -1, dtype=np.int64)
        if ok.any():
            lo, hi = float(x[ok].min()), float(x[ok].max())
            if d.get("bin_width"):
                width = float(d["bin_width"])
                lo = math.floor(lo / width) * width
                nb = int(math.floor((hi - lo) / width)) + 1
            else:
                nb = int(d["bins"])
                width = (hi - lo) / nb if hi > lo else 0.0
            idx = np.zeros(int(ok.sum()), dtype=np.int64) if width == 0 else np.floor((x[ok] - lo) / width).astype(np.int64)
            idx = np.clip(idx, 0, max(nb - 1, 0))
            codes[ok] = idx
            used = np.unique(idx)
            remap = {int(u): i for i, u in enumerate(used)}
            codes[ok] = np.array([remap[int(i)] for i in idx], dtype=np.int64) if len(idx) else idx
            labels = [f"{_num_label(lo + int(u) * width)} to {_num_label(lo + (int(u) + 1) * width)}" for u in used]
            return codes, labels, "number"
        return codes, [], "number"
    if kind == "numeric":
        codes, uniques = _factorize(s)
        return codes, [_num_label(v) for v in uniques], "number"
    if kind == "boolean":
        codes, uniques = _factorize(s)
        return codes, ["true" if bool(v) else "false" for v in uniques], "category"
    if kind == "datetime":
        codes, uniques = _factorize(s)
        return codes, [_val(v) or "" for v in uniques], "date"
    codes, uniques = _factorize(s.astype("string"))
    return codes, [str(v)[:MAX_LABEL_CHARS] for v in uniques], "category"


def _build_dim(
    df: pd.DataFrame, d: dict, measures: list[dict], ctx: Ctx
) -> tuple[Dim, np.ndarray | None]:
    """Codes + labels of one dimension (top-N and "Other" applied), and an optional keep-mask."""
    codes, labels, kind = _base_dim(df, d, ctx.kinds)
    ctx.deadline()
    cap = ctx.limits.max_cells
    if not d.get("top_n") and len(labels) > cap:
        raise PivotError("dimension_too_wide", "too many distinct values", column=d["column"], max=cap)
    specials: dict[int, str] = {}
    if (codes < 0).any():
        codes = np.where(codes < 0, len(labels), codes)
        labels = [*labels, EMPTY_LABEL]
        specials[len(labels) - 1] = "empty"
    keep = None
    if d.get("top_n"):
        by = d.get("top_by") or measures[0]["as"]
        rank_measure = next(m for m in measures if m["as"] == by)
        totals = _agg(df, [codes], [rank_measure], ctx)

        def score(c: int) -> float:
            v = totals.get((c,), [None])[0]
            return float(v) if _is_num(v) else -math.inf

        order = sorted(range(len(labels)), key=lambda c: (-score(c), c))
        n = int(d["top_n"])
        top, rest = order[:n], order[n:]
        remap = {old: new for new, old in enumerate(top)}
        new_labels = [labels[c] for c in top]
        new_specials = {remap[c]: s for c, s in specials.items() if c in remap}
        if rest and d.get("other", True):
            remap.update({c: len(top) for c in rest})
            new_labels.append(d.get("other_label") or "Other")
            new_specials[len(top)] = "other"
        mapping = np.full(len(labels), -1, dtype=np.int64)
        for old, new in remap.items():
            mapping[old] = new
        codes = mapping[codes] if len(codes) else codes
        if rest and not d.get("other", True):
            keep = codes >= 0
        labels, specials = new_labels, new_specials
    return Dim(d, dim_label(d), codes, labels, specials, kind), keep


def _build_dims(
    df: pd.DataFrame, specs: list[dict], measures: list[dict], ctx: Ctx
) -> tuple[pd.DataFrame, list[Dim]]:
    """Build every dimension; rows hidden by ``other: false`` leave the frame and every code array."""
    dims: list[Dim] = []
    for d in specs:
        dim, keep = _build_dim(df, d, measures, ctx)
        if keep is not None:
            df = df[keep]
            for prev in dims:
                prev.codes = prev.codes[keep]
            dim.codes = dim.codes[keep]
        dims.append(dim)
    return df, dims


def _row_codes(dims: list[Dim], idx: slice | np.ndarray | None = None) -> list[np.ndarray]:
    return [d.codes if idx is None else d.codes[idx] for d in dims]


def _tuple_count(dims: list[Dim], df_len: int) -> int:
    if not dims or df_len == 0:
        return 1 if not dims else 0
    frame = pd.DataFrame({f"k{i}": d.codes for i, d in enumerate(dims)})
    return int(frame.groupby(list(frame.columns), sort=False).ngroups)


def _order_key(dim: Dim, c: int) -> tuple[int, int]:
    return (1 if c in dim.specials else 0, c)


# ----------------------------------------------------------------- loading


def _spec_columns(spec: dict, metrics: dict[str, Any]) -> list[str]:
    from pycaret_server.metrics import compute

    cols: list[str] = []

    def add(filters: list[dict]) -> None:
        cols.extend(f["column"] for f in filters)

    add(spec.get("filters", []))
    for d in spec.get("rows", []) + spec.get("columns", []):
        cols.append(d["column"])
    for m in spec.get("measures", []):
        if m["fn"] == "metric":
            cols.extend(compute.columns_used(metrics[m["metric"]]))
        elif m["fn"] == "ratio":
            cols.extend(p["column"] for p in (m["numerator"], m["denominator"]) if p.get("column"))
        elif m.get("column"):
            cols.append(m["column"])
    for s in spec.get("segments", []):
        add(s["filters"])
    for s in spec.get("steps", []):
        add(s["filters"])
    for k in ("entity", "date"):
        if spec.get(k):
            cols.append(spec[k])
    if spec.get("value"):
        cols.append(spec["value"]["column"])
    return list(dict.fromkeys(cols))


def _mask(df: pd.DataFrame, filters: list[dict], kinds: dict[str, str], ctx: Ctx) -> pd.Series | None:
    mask = None
    for f in filters:
        m = _filter_mask(df, f, kinds)
        mask = m if mask is None else mask & m
        ctx.deadline()
    return mask


# ------------------------------------------------------------------- shared


def _measure_info(measures: list[dict], ctx: Ctx, percent: bool) -> list[dict]:
    out = []
    for m in measures:
        date_valued = m["fn"] in ("min", "max") and ctx.kinds.get(m.get("column", ""), "") == "datetime"
        out.append(
            {
                "alias": m["as"],
                "fn": m["fn"],
                "percent": bool(percent and m["fn"] in ADDITIVE),
                "value": "date" if date_valued else "number",
            }
        )
    return out


def _check_cells(n: int, ctx: Ctx) -> None:
    if n > ctx.limits.max_cells:
        raise PivotError("too_many_cells", "too many cells", cells=n, limit=ctx.limits.max_cells)


def _headers_for_columns(
    coldims: list[Dim], col_keys: list[tuple], measures: list[dict], show_total: bool
) -> tuple[list[list[dict]], list[dict]]:
    """Header levels with colspans and the aligned leaf list for a column pivot."""
    m = len(measures)
    leaves: list[dict] = []
    levels: list[list[dict]] = [[] for _ in range(len(coldims))]
    for ck in col_keys:
        for lv in range(len(coldims)):
            label = coldims[lv].labels[ck[lv]]
            special = coldims[lv].specials.get(ck[lv])
            prev = levels[lv][-1] if levels[lv] else None
            same_parent = prev is not None and prev.get("_path") == ck[: lv + 1]
            if same_parent:
                prev["span"] += m
            else:
                levels[lv].append({"label": label, "span": m, "special": special, "total": False, "_path": ck[: lv + 1]})
        for mi, ms in enumerate(measures):
            leaves.append({"id": f"{'.'.join(map(str, ck))}|{mi}", "measure": ms["as"], "total": False, "key": ck})
    if show_total:
        for lv in range(len(coldims)):
            levels[lv].append(
                {"label": "" if lv else "Total", "span": m, "special": None, "total": lv == 0, "_path": ("total",)}
            )
        for mi, ms in enumerate(measures):
            leaves.append({"id": f"total|{mi}", "measure": ms["as"], "total": True, "key": None})
    for lv in levels:
        for node in lv:
            node.pop("_path", None)
    if m > 1 or not coldims:
        levels.append(
            [
                {"label": leaf["measure"], "span": 1, "special": None, "total": False, "measure": True}
                for leaf in leaves
            ]
        )
    return levels, leaves


# -------------------------------------------------------------------- pivot


def _run_pivot(df: pd.DataFrame, spec: dict, ctx: Ctx) -> dict[str, Any]:
    measures = spec["measures"]
    df, dims = _build_dims(df, spec["rows"] + spec["columns"], measures, ctx)
    rowdims, coldims = dims[: len(spec["rows"])], dims[len(spec["rows"]) :]
    R, C, M = len(rowdims), len(coldims), len(measures)
    ctx.deadline()
    n_rows = _tuple_count(rowdims, len(df))
    n_cols = _tuple_count(coldims, len(df))
    _check_cells(n_rows * n_cols * M, ctx)

    rcodes, ccodes = _row_codes(rowdims), _row_codes(coldims)
    blank = _empty_values(measures)
    cells = _agg(df, rcodes + ccodes, measures, ctx)
    row_tot = {k: _agg(df, rcodes[:k], measures, ctx) for k in range(R + 1)}
    grand = row_tot[0].get((), blank)
    col_tot = _agg(df, ccodes, measures, ctx) if C else {(): grand}
    subtotals = spec["totals"]["subtotals"] and R > 1
    sub = {k: _agg(df, rcodes[:k] + ccodes, measures, ctx) for k in range(1, R)} if subtotals else {}

    # ---- order of rows (a tree) and of columns
    present = sorted(row_tot[R]) if R else [()]
    sort = spec["sort"]
    mi_sort = next((i for i, m in enumerate(measures) if m["as"] == sort["by"]), None)
    reverse = sort["direction"] == "desc"

    def child_order(prefix: tuple) -> list[int]:
        level = len(prefix)
        dim = rowdims[level]
        codes = {k[level] for k in present if k[:level] == prefix}
        normal = [c for c in codes if c not in dim.specials]
        if mi_sort is None:
            normal.sort(reverse=reverse)
        else:
            def score(c: int) -> float:
                v = row_tot[level + 1].get(prefix + (c,), [None] * M)[mi_sort]
                return float(v) if _is_num(v) else -math.inf

            normal.sort(key=lambda c: (score(c), -c), reverse=reverse)
        return normal + sorted(c for c in codes if c in dim.specials)

    col_keys = sorted(col_tot, key=lambda ck: tuple(_order_key(coldims[i], c) for i, c in enumerate(ck))) if C else [()]
    levels, leaves = _headers_for_columns(coldims, col_keys, measures, bool(spec["totals"]["columns"] and C))
    if C == 0:
        leaves = [{"id": f"|{mi}", "measure": m["as"], "total": False, "key": ()} for mi, m in enumerate(measures)]
        levels = [[{"label": m["as"], "span": 1, "special": None, "total": False, "measure": True} for m in measures]]
    pct = spec["percent_of"]
    mi_of = {m["as"]: i for i, m in enumerate(measures)}

    def share(v: Any, den: Any) -> Any:
        if not (_is_num(v) and _is_num(den)) or den == 0:
            return None
        return v / den

    def row_cells(rk: tuple, kind: str) -> list[Any]:
        level = len(rk)
        if kind == "total":
            body, row_den = col_tot, grand
        elif kind == "subtotal":
            body, row_den = sub[level], row_tot[level].get(rk, blank)
        else:
            body, row_den = cells, row_tot[R].get(rk, blank)
        out: list[Any] = []
        for leaf in leaves:
            mi = mi_of[leaf["measure"]]
            if leaf["total"]:
                v, col_den = row_den[mi], grand[mi]
            else:
                ck = leaf["key"]
                got = body.get(ck if kind == "total" else rk + ck)
                v = got[mi] if got is not None else None
                col_den = (col_tot.get(ck) or blank)[mi]
            if pct and measures[mi]["fn"] in ADDITIVE and v is not None:
                v = share(v, {"row": row_den[mi], "column": col_den, "total": grand[mi]}[pct])
            out.append(v)
        return out

    out_rows: list[dict] = []

    def emit(prefix: tuple) -> None:
        if len(prefix) == R:
            out_rows.append(_row(rowdims, prefix, "data", row_cells(prefix, "data")))
            return
        for c in child_order(prefix):
            emit(prefix + (c,))
            if subtotals and len(prefix) + 1 < R:
                out_rows.append(_row(rowdims, prefix + (c,), "subtotal", row_cells(prefix + (c,), "subtotal")))

    emit(())
    if R and spec["totals"]["rows"]:
        out_rows.append(_row(rowdims, (), "total", row_cells((), "total")))

    infos = _measure_info(measures, ctx, bool(pct))
    chart = _chart_of(spec, rowdims, coldims, leaves, out_rows, infos)
    return {
        "kind": "pivot",
        "row_dims": [{"label": d.label, "column": d.spec["column"], "kind": d.kind} for d in rowdims],
        "column_dims": [{"label": d.label, "column": d.spec["column"], "kind": d.kind} for d in coldims],
        "header_levels": levels,
        "leaves": [{k: v for k, v in leaf.items() if k != "key"} for leaf in leaves],
        "rows": out_rows,
        "measures": infos,
        "chart": chart,
        "cells": n_rows * n_cols * M,
    }


def _row(dims: list[Dim], key: tuple, kind: str, cells: list[Any]) -> dict:
    return {
        "type": kind,
        "keys": [dims[i].labels[c] for i, c in enumerate(key)],
        "specials": [dims[i].specials.get(c) for i, c in enumerate(key)],
        "cells": cells,
    }


def _chart_of(
    spec: dict, rowdims: list[Dim], coldims: list[Dim], leaves: list[dict], rows: list[dict], infos: list[dict]
) -> dict:
    data = [r for r in rows if r["type"] == "data"][:MAX_CHART_POINTS]
    value_of = {i["alias"]: i["value"] for i in infos}
    picked = [i for i, leaf in enumerate(leaves) if not leaf["total"] and value_of[leaf["measure"]] == "number"]
    many = len(infos) > 1
    series = []
    for i in picked[:MAX_CHART_SERIES]:
        leaf = leaves[i]
        parts = [coldims[lv].labels[c] for lv, c in enumerate(leaf["key"] or ())]
        if many or not parts:
            parts.append(leaf["measure"])
        series.append({"name": " / ".join(parts), "values": [r["cells"][i] for r in data]})
    x_kind = rowdims[0].kind if len(rowdims) == 1 else "category"
    chosen = (spec.get("chart") or {}).get("type")
    return {
        "x": [" / ".join(r["keys"]) if r["keys"] else "All" for r in data],
        "x_kind": x_kind,
        "series": series,
        "suggested": chosen or ("line" if x_kind == "date" else "bar"),
        "truncated_series": len(picked) > MAX_CHART_SERIES,
    }


# ---------------------------------------------------------- segment compare


def _run_segments(df: pd.DataFrame, spec: dict, ctx: Ctx) -> dict[str, Any]:
    measures, segs = spec["measures"], spec["segments"]
    df, rowdims = _build_dims(df, spec["rows"], measures, ctx)
    R, M = len(rowdims), len(measures)
    _check_cells(_tuple_count(rowdims, len(df)) * M * 4, ctx)
    per_seg: list[dict[tuple, list]] = []
    totals: list[list[Any]] = []
    matched: list[int] = []
    for s in segs:
        mask = _mask(df, s["filters"], ctx.kinds, ctx)
        sub = df if mask is None else df[mask.to_numpy()]
        idx = slice(None) if mask is None else mask.to_numpy()
        per_seg.append(_agg(sub, _row_codes(rowdims, idx), measures, ctx))
        totals.append(_agg(sub, [], measures, ctx).get((), _empty_values(measures)))
        matched.append(len(sub))
    present = sorted({k for p in per_seg for k in p}, key=lambda k: tuple(_order_key(rowdims[i], c) for i, c in enumerate(k)))

    def four(a: Any, b: Any) -> list[Any]:
        if _is_num(a) and _is_num(b):
            return [a, b, b - a, (b - a) / a if a else None]
        return [a, b, None, None]

    def cells_for(av: list | None, bv: list | None) -> list[Any]:
        av = av or [None] * M
        bv = bv or [None] * M
        out: list[Any] = []
        for mi in range(M):
            out.extend(four(av[mi], bv[mi]))
        return out

    rows = [
        _row(rowdims, k, "data", cells_for(per_seg[0].get(k), per_seg[1].get(k))) for k in present
    ]
    if R:
        rows.append({"type": "total", "keys": [], "specials": [], "cells": cells_for(totals[0], totals[1])})
    leaves = []
    for mi, m in enumerate(measures):
        for j, name in enumerate([segs[0]["name"], segs[1]["name"], "difference", "change"]):
            leaves.append({"id": f"{mi}|{j}", "measure": m["as"], "total": False, "role": ["a", "b", "difference", "change"][j]})
    levels = [
        [{"label": m["as"], "span": 4, "special": None, "total": False, "measure": True} for m in measures],
        [
            {"label": lab, "span": 1, "special": None, "total": False, "role": role}
            for _ in measures
            for lab, role in (
                (segs[0]["name"], "a"),
                (segs[1]["name"], "b"),
                ("", "difference"),
                ("", "change"),
            )
        ],
    ]
    data = [r for r in rows if r["type"] == "data"][:MAX_CHART_POINTS]
    series = []
    for mi, m in enumerate(measures):
        if m["fn"] in ("min", "max") and ctx.kinds.get(m.get("column", ""), "") == "datetime":
            continue
        for j, seg in enumerate(segs):
            series.append(
                {
                    "name": seg["name"] if M == 1 else f"{seg['name']} / {m['as']}",
                    "values": [r["cells"][mi * 4 + j] for r in data],
                }
            )
    x_kind = rowdims[0].kind if R == 1 else "category"
    return {
        "kind": "segment_compare",
        "row_dims": [{"label": d.label, "column": d.spec["column"], "kind": d.kind} for d in rowdims],
        "column_dims": [],
        "header_levels": levels,
        "leaves": leaves,
        "rows": rows,
        "measures": _measure_info(measures, ctx, False),
        "chart": {
            "x": [" / ".join(r["keys"]) or "All" for r in data] if R else ["All"],
            "x_kind": x_kind,
            "series": series[:MAX_CHART_SERIES],
            "suggested": (spec.get("chart") or {}).get("type") or ("line" if x_kind == "date" else "bar"),
            "truncated_series": len(series) > MAX_CHART_SERIES,
        },
        "cells": len(rows) * M * 4,
        "segments": [{"name": s["name"], "rows": n} for s, n in zip(segs, matched, strict=True)],
    }


# ------------------------------------------------------------------- cohort


def _ordinal(s: pd.Series, period: str) -> np.ndarray:
    if period == "month":
        return (s.dt.year * 12 + s.dt.month - 1).to_numpy(dtype=np.int64)
    if period == "quarter":
        return (s.dt.year * 4 + s.dt.quarter - 1).to_numpy(dtype=np.int64)
    days = (s.dt.normalize() - pd.Timestamp(_EPOCH_MONDAY)).dt.days.to_numpy(dtype=np.int64)
    return days // 7


def _ordinal_label(o: int, period: str) -> str:
    if period == "month":
        return f"{o // 12}-{o % 12 + 1:02d}"
    if period == "quarter":
        return f"{o // 4}-Q{o % 4 + 1}"
    return (_EPOCH_MONDAY + timedelta(days=7 * o)).isoformat()


def _run_cohort(df: pd.DataFrame, spec: dict, ctx: Ctx) -> dict[str, Any]:
    n_periods, period = spec["periods"], spec["period"]
    value = spec.get("value")
    cols = list(dict.fromkeys([spec["entity"], spec["date"]] + ([value["column"]] if value else [])))
    d = df[cols].dropna(subset=[spec["entity"], spec["date"]])
    ctx.deadline()
    base_leaves = [{"id": "size", "measure": "size", "total": False}] + [
        {"id": f"p{k}", "measure": str(k), "total": False} for k in range(n_periods)
    ]
    levels = [
        [
            {"label": "size", "span": 1, "special": None, "total": False, "measure": True, "role": "size"},
            {"label": "periods", "span": n_periods, "special": None, "total": False, "role": "periods"},
        ],
        [{"label": "", "span": 1, "special": None, "total": False}]
        + [{"label": str(k), "span": 1, "special": None, "total": False} for k in range(n_periods)],
    ]
    meta = {
        "kind": "cohort",
        "row_dims": [{"label": spec["date"] + f" ({period})", "column": spec["date"], "kind": "date"}],
        "column_dims": [],
        "header_levels": levels,
        "leaves": base_leaves,
        "measures": [{"alias": "retained", "fn": "nunique" if not value else "sum", "percent": spec["percent"], "value": "number"}],
    }
    if d.empty:
        return {**meta, "rows": [], "chart": {"x": [], "x_kind": "date", "series": [], "suggested": "line", "truncated_series": False}, "cells": 0}
    ent = pd.factorize(d[spec["entity"]])[0].astype(np.int64)
    ordv = _ordinal(d[spec["date"]], period)
    frame = pd.DataFrame({"e": ent, "o": ordv})
    if value:
        frame["v"] = d[value["column"]].to_numpy(dtype=float, na_value=np.nan)
    first = frame.groupby("e")["o"].min()
    frame["c"] = first.reindex(frame["e"]).to_numpy()
    frame["k"] = frame["o"] - frame["c"]
    last = int(frame["o"].max())
    n_cohorts = int(first.nunique())
    _check_cells(n_cohorts * (n_periods + 1), ctx)
    frame = frame[frame["k"] < n_periods]
    ctx.deadline()
    sizes = first.value_counts()
    if value:
        base = frame.groupby(["c", "k"])["v"].sum()
    else:
        base = frame.groupby(["c", "k"])["e"].nunique()
    cohorts = sorted(int(c) for c in sizes.index)
    rows: list[dict] = []
    acc_num = np.zeros(n_periods)
    acc_den = np.zeros(n_periods)
    for c in cohorts:
        size = int(sizes[c])
        zero = base.get((c, 0))
        cells: list[Any] = [size]
        for k in range(n_periods):
            if c + k > last:
                cells.append(None)
                continue
            v = float(base.get((c, k), 0.0))
            if spec["percent"]:
                den = float(zero) if value else float(size)
                cells.append(v / den if den else None)
                acc_num[k] += v
                acc_den[k] += den
            else:
                cells.append(v)
                acc_num[k] += v
        rows.append({"type": "data", "keys": [_ordinal_label(c, period)], "specials": [None], "cells": [_val(x) for x in cells]})
    total = [None] + [
        (_val(acc_num[k] / acc_den[k]) if spec["percent"] and acc_den[k] else (None if spec["percent"] else _val(acc_num[k])))
        for k in range(n_periods)
    ]
    rows.append({"type": "total", "keys": [], "specials": [], "cells": total})
    data = rows[:-1][:MAX_CHART_POINTS]
    series = [
        {"name": f"{k}", "values": [r["cells"][1 + k] for r in data]} for k in range(min(n_periods, MAX_CHART_SERIES))
    ]
    return {
        **meta,
        "rows": rows,
        "chart": {
            "x": [r["keys"][0] for r in data],
            "x_kind": "date",
            "series": series,
            "suggested": "line",
            "truncated_series": n_periods > MAX_CHART_SERIES,
        },
        "cells": len(rows) * (n_periods + 1),
    }


# ------------------------------------------------------------------- funnel


def _run_funnel(df: pd.DataFrame, spec: dict, ctx: Ctx) -> dict[str, Any]:
    entity, date_col, steps = spec["entity"], spec.get("date"), spec["steps"]
    ent = pd.factorize(df[entity])[0].astype(np.int64)
    times = None
    if date_col:
        t = df[date_col]
        times = t.to_numpy(dtype="datetime64[ns]").astype(np.int64)
        valid_time = t.notna().to_numpy()
    counts: list[int] = []
    current: pd.Series | None = None
    for i, s in enumerate(steps):
        ctx.deadline()
        m = _mask(df, s["filters"], ctx.kinds, ctx)
        sel = np.ones(len(df), dtype=bool) if m is None else m.to_numpy()
        sel = sel & (ent >= 0)
        if times is not None:
            sel = sel & valid_time
        e = ent[sel]
        if current is None:
            if times is not None:
                current = pd.Series(times[sel], index=e).groupby(level=0).min()
            else:
                current = pd.Series(0, index=np.unique(e))
        else:
            if times is not None:
                cand = pd.DataFrame({"e": e, "t": times[sel]})
                cand = cand[cand["e"].isin(current.index)]
                cand = cand[cand["t"].to_numpy() >= current.reindex(cand["e"]).to_numpy()]
                current = cand.groupby("e")["t"].min() if len(cand) else current.iloc[0:0]
            else:
                current = current[current.index.isin(np.unique(e))]
        counts.append(int(len(current)))
    first = counts[0]
    rows = []
    for i, s in enumerate(steps):
        n = counts[i]
        prev = counts[i - 1] if i else n
        rows.append(
            {
                "type": "data",
                "keys": [s["name"]],
                "specials": [None],
                "cells": [n, (n / first) if first else None, (n / prev) if prev else None, (prev - n) if i else 0],
            }
        )
    leaves = [
        {"id": r, "measure": r, "total": False}
        for r in ("entities", "of_first", "of_previous", "dropped")
    ]
    return {
        "kind": "funnel",
        "row_dims": [{"label": "step", "column": entity, "kind": "category"}],
        "column_dims": [],
        "header_levels": [[{"label": x["measure"], "span": 1, "special": None, "total": False, "measure": True} for x in leaves]],
        "leaves": leaves,
        "rows": rows,
        "measures": [{"alias": "entities", "fn": "nunique", "percent": False, "value": "number"}],
        "chart": {
            "x": [s["name"] for s in steps],
            "x_kind": "category",
            "series": [{"name": "entities", "values": counts}],
            "suggested": "bar",
            "truncated_series": False,
        },
        "cells": len(rows) * 4,
        "ordered": bool(date_col),
    }


# ------------------------------------------------------------------- entry


def execute(
    p: Prepared, spec: dict, limits: PivotLimits, metrics: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Run a validated ``spec`` on ``p``; the typed result dict. Raises :class:`PivotError`."""
    metrics = metrics or {}
    ctx = Ctx(kinds={c.name: c.kind for c in p.columns}, metrics=metrics, limits=limits)
    t0 = time.monotonic()
    try:
        needed = _spec_columns(spec, metrics)
        mask = _mask(p.df, spec.get("filters", []), ctx.kinds, ctx)
        matched = int(mask.sum()) if mask is not None else len(p.df)
        cols = needed or [p.df.columns[0]]
        df = p.df[cols] if mask is None else p.df.loc[mask, cols]
        ctx.deadline()
        kind = spec["kind"]
        if kind == "pivot":
            result = _run_pivot(df, spec, ctx)
        elif kind == "segment_compare":
            result = _run_segments(df, spec, ctx)
        elif kind == "cohort":
            result = _run_cohort(df, spec, ctx)
        else:
            result = _run_funnel(df, spec, ctx)
    except PivotError:
        raise
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - a spec that passed validation but pandas refuses
        raise PivotError("failed", f"the pivot could not run ({type(exc).__name__})") from exc
    used = [
        ctx.metrics[m["metric"]].info() for m in spec.get("measures", []) if m["fn"] == "metric"
    ]
    cells = result.pop("cells", 0)
    result["meta"] = {
        "input_rows": p.total_rows,
        "matched_rows": matched,
        "truncated_input": p.truncated,
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "cells": cells,
        "metrics": used,
    }
    if "segments" in result:
        result["meta"]["segments"] = result.pop("segments")
    return result
