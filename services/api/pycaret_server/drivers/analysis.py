"""Key drivers: which segments moved a metric between two periods or segments.

Deterministic, CPU only, no model and no LLM. The metric is a sum of a numeric
column (or a row count). Two *sides* of the same table are compared (a
baseline and a current one). A side is a date window and/or fixed
``column = value`` filters, so the same code answers "why did sales fall in
November" (two periods) and "why is store A behind store B" (two segments).

Every segment is a combination of up to three dimensions (``region = North``,
``region = North and channel = Web``). A segment is kept when it holds at
least ``min_support`` of the rows of the two sides (pruning); the survivors are
ranked by how much of the total change they carry. A deeper segment that only
repeats what its shorter parent already says is dropped. The result is
association, not cause: the wording of every surface says so.

The configuration (``compare`` etc.) is validated strictly; hostile input
(wrong types, huge lists, unknown keys) answers a coded 422.
"""

from __future__ import annotations

import itertools
import time
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.llm.prompt_safety import clean_text

VERSION = 1
AGGS = ("sum", "count")
UNITS = ("week", "month", "quarter")
MAX_DIMS = 8
MAX_DEPTH = 3
MAX_CARDINALITY = 50
MAX_VALUE_CHARS = 60
MAX_COLUMNS_SCANNED = 200
MAX_TOP = 50
KEEP_PER_COMBO = 300
EMPTY_LABEL = "(empty)"
_WATERFALL_SEGMENTS = 5


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


# ----------------------------------------------------------------- columns


def _is_numeric(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)


def parse_dates(s: pd.Series) -> pd.Series | None:
    """The column as naive datetimes, or ``None`` when it is not a date column."""
    if pd.api.types.is_datetime64_any_dtype(s):
        out = s
    elif _is_numeric(s) or pd.api.types.is_bool_dtype(s):
        return None
    else:
        sample = s.dropna().astype(str).head(200)
        if sample.empty:
            return None
        try:
            probe = pd.to_datetime(sample, errors="coerce", utc=True, format="mixed")
        except (TypeError, ValueError):
            return None
        if probe.notna().mean() < 0.9:
            return None
        out = pd.to_datetime(s, errors="coerce", utc=True, format="mixed")
    if getattr(out.dt, "tz", None) is not None:
        out = out.dt.tz_convert("UTC").dt.tz_localize(None)
    return out


def _text(s: pd.Series) -> pd.Series:
    """A column as short text labels (missing -> ``(empty)``), numbers without ``.0``."""
    if pd.api.types.is_float_dtype(s):
        nn = s.dropna()
        if len(nn) and bool(np.isfinite(nn).all()) and bool((nn == nn.round()).all()):
            s = s.round().astype("Int64")
    if pd.api.types.is_datetime64_any_dtype(s):
        out = s.dt.strftime("%Y-%m-%d").astype(object)
    else:
        out = s.astype(object)
    out = out.where(s.notna(), EMPTY_LABEL).astype(str)
    return out.str.slice(0, MAX_VALUE_CHARS)


def describe_columns(df: pd.DataFrame) -> dict[str, Any]:
    """What the pickers need: columns with kinds, and the sensible choices for each role."""
    cols: list[dict[str, Any]] = []
    metrics: list[str] = []
    dates: list[str] = []
    dims: list[str] = []
    for name in list(df.columns)[:MAX_COLUMNS_SCANNED]:
        s = df[name]
        nun = int(s.nunique(dropna=True))
        if _is_numeric(s):
            kind = "numeric"
            metrics.append(str(name))
            if nun <= 12 and pd.api.types.is_integer_dtype(s) and nun >= 2:
                dims.append(str(name))
        elif pd.api.types.is_bool_dtype(s):
            kind = "boolean"
            dims.append(str(name))
        else:
            d = parse_dates(s)
            if d is not None:
                kind = "datetime"
                dates.append(str(name))
            else:
                kind = "categorical"
                if 2 <= nun <= MAX_CARDINALITY:
                    dims.append(str(name))
        entry: dict[str, Any] = {"name": str(name), "kind": kind, "unique": nun}
        if str(name) in dims:
            entry["values"] = sorted(_text(s).unique().tolist())[:MAX_CARDINALITY]
        cols.append(entry)
    return {"columns": cols, "metrics": metrics, "date_columns": dates, "dimensions": dims}


# ------------------------------------------------------------------ config


def _day(value: Any, field: str) -> pd.Timestamp:
    if not isinstance(value, str) or not value.strip() or len(value) > 32:
        raise _bad("drivers_date_invalid", "dates must be text like 2026-11-30", field=field)
    try:
        ts = pd.Timestamp(value.strip())
    except (ValueError, TypeError) as exc:
        raise _bad("drivers_date_invalid", "dates must be text like 2026-11-30", field=field) from exc
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts


def _equals(raw: Any, field: str) -> dict[str, str]:
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict) or len(raw) > 3:
        raise _bad("drivers_config_invalid", "equals must hold up to 3 column values", field=field)
    out: dict[str, str] = {}
    for k, v in raw.items():
        if (
            not isinstance(k, str)
            or not k
            or len(k) > 200
            or isinstance(v, (dict, list))
            or v is None
            or (isinstance(v, str) and len(v) > 200)
        ):
            raise _bad("drivers_config_invalid", "equals must map a column to a value", field=field)
        out[k] = str(v)[:MAX_VALUE_CHARS]
    return out


def normalise_config(cfg: Any) -> dict[str, Any]:
    """Validate a request / saved configuration and return it in canonical form."""
    if not isinstance(cfg, dict):
        raise _bad("drivers_config_invalid", "the configuration must be an object", field="config")
    allowed = {"metric", "date_column", "compare", "dimensions", "max_depth", "min_support", "top"}
    extra = sorted(set(cfg) - allowed)
    if extra:
        raise _bad("drivers_config_invalid", "unknown setting", field=str(extra[0])[:60])
    metric = cfg.get("metric")
    if not isinstance(metric, dict) or set(metric) - {"column", "agg", "label"}:
        raise _bad("drivers_config_invalid", "metric must be {column, agg}", field="metric")
    agg = metric.get("agg", "sum")
    if agg not in AGGS:
        raise _bad("drivers_config_invalid", "agg must be sum or count", field="metric.agg")
    column = metric.get("column")
    if agg == "sum" and (not isinstance(column, str) or not column or len(column) > 200):
        raise _bad("drivers_config_invalid", "pick the column to add up", field="metric.column")
    if agg == "count":
        column = column if isinstance(column, str) and column else None
    label = metric.get("label")
    out: dict[str, Any] = {
        "metric": {
            "agg": agg,
            "column": column,
            "label": clean_text(label, 80) if isinstance(label, str) and label.strip() else None,
        }
    }
    dc = cfg.get("date_column")
    if dc is not None and (not isinstance(dc, str) or not dc or len(dc) > 200):
        raise _bad("drivers_config_invalid", "date_column must be a column name", field="date_column")
    out["date_column"] = dc
    out["compare"] = _normalise_compare(cfg.get("compare"), dc)
    dims = cfg.get("dimensions")
    if dims is not None:
        if (
            not isinstance(dims, list)
            or not dims
            or len(dims) > MAX_DIMS
            or not all(isinstance(d, str) and d and len(d) <= 200 for d in dims)
        ):
            raise _bad(
                "drivers_config_invalid",
                f"dimensions must list 1 to {MAX_DIMS} columns",
                field="dimensions",
            )
        dims = list(dict.fromkeys(dims))
    out["dimensions"] = dims
    for key, lo, hi, default in (("max_depth", 1, MAX_DEPTH, 2), ("top", 1, MAX_TOP, 10)):
        v = cfg.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise _bad("drivers_config_invalid", f"{key} must be {lo} to {hi}", field=key)
        out[key] = v
    ms = cfg.get("min_support", 0.01)
    if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not 0 <= float(ms) <= 0.5:
        raise _bad("drivers_config_invalid", "min_support must be 0 to 0.5", field="min_support")
    out["min_support"] = float(ms)
    return out


def _normalise_compare(raw: Any, date_column: str | None) -> dict[str, Any]:
    if raw is None:
        raw = {"mode": "last_period", "unit": "month"}
    if not isinstance(raw, dict):
        raise _bad("drivers_config_invalid", "compare must be an object", field="compare")
    mode = raw.get("mode")
    if mode == "last_period":
        unit = raw.get("unit", "month")
        if unit not in UNITS:
            raise _bad("drivers_config_invalid", "unit must be week, month or quarter", field="unit")
        if not date_column:
            raise _bad("drivers_date_required", "pick the date column to compare periods")
        return {"mode": mode, "unit": unit}
    if mode == "trailing":
        days = raw.get("days", 7)
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 366:
            raise _bad("drivers_config_invalid", "days must be 1 to 366", field="days")
        if not date_column:
            raise _bad("drivers_date_required", "pick the date column to compare periods")
        return {"mode": mode, "days": days}
    if mode == "custom":
        sides: dict[str, Any] = {"mode": "custom"}
        uses_dates = False
        for name in ("baseline", "current"):
            side = raw.get(name)
            if not isinstance(side, dict) or set(side) - {"date_from", "date_to", "equals"}:
                raise _bad("drivers_config_invalid", f"{name} must be an object", field=name)
            clean: dict[str, Any] = {"equals": _equals(side.get("equals"), f"{name}.equals")}
            df_, dt_ = side.get("date_from"), side.get("date_to")
            if (df_ is None) != (dt_ is None):
                raise _bad("drivers_config_invalid", "give both dates or none", field=name)
            if df_ is not None:
                a, b = _day(df_, f"{name}.date_from"), _day(dt_, f"{name}.date_to")
                if b < a:
                    raise _bad("drivers_date_invalid", "the end is before the start", field=name)
                clean["date_from"], clean["date_to"] = a.date().isoformat(), b.date().isoformat()
                uses_dates = True
            if not clean["equals"] and df_ is None:
                raise _bad("drivers_side_empty", "each side needs dates or a column value", side=name)
            sides[name] = clean
        if uses_dates and not date_column:
            raise _bad("drivers_date_required", "pick the date column to compare periods")
        return sides
    raise _bad("drivers_config_invalid", "compare.mode is not valid", field="compare.mode")


# ------------------------------------------------------------------- sides


def _period(unit: str, anchor: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """``[start, end)`` of the calendar ``unit`` containing ``anchor``."""
    if unit == "week":
        start = anchor - pd.Timedelta(days=anchor.weekday())
        return start, start + pd.Timedelta(days=7)
    if unit == "month":
        start = anchor.replace(day=1)
        return start, start + pd.DateOffset(months=1)
    start = anchor.replace(month=3 * ((anchor.month - 1) // 3) + 1, day=1)
    return start, start + pd.DateOffset(months=3)


def _label(unit: str | None, start: pd.Timestamp, end: pd.Timestamp) -> str:
    last = (end - pd.Timedelta(days=1)).date()
    if unit == "month":
        return f"{start.year}-{start.month:02d}"
    if unit == "quarter":
        return f"{start.year}-Q{(start.month - 1) // 3 + 1}"
    return f"{start.date().isoformat()} .. {last.isoformat()}"


def resolve_sides(cfg: dict[str, Any], dates: pd.Series | None) -> tuple[dict, dict]:
    """The baseline and current side as ``{label, start, end, equals}`` (end exclusive)."""
    cmp = cfg["compare"]
    if cmp["mode"] == "custom":
        sides = []
        for name in ("baseline", "current"):
            s = cmp[name]
            start = end = None
            if "date_from" in s:
                start = pd.Timestamp(s["date_from"])
                end = pd.Timestamp(s["date_to"]) + pd.Timedelta(days=1)
            eq = dict(s["equals"])
            parts = []
            if start is not None:
                parts.append(_label(None, start, end))
            parts += [f"{k} = {v}" for k, v in eq.items()]
            sides.append({"label": ", ".join(parts), "start": start, "end": end, "equals": eq})
        b, c = sides
        same_eq = b["equals"] == c["equals"]
        if same_eq and (b["start"] is None or c["start"] is None):
            raise _bad("drivers_sides_identical", "the two sides select the same rows")
        if same_eq and b["start"] is not None and b["start"] < c["end"] and c["start"] < b["end"]:
            raise _bad("drivers_periods_overlap", "the two periods overlap")
        return b, c
    if dates is None or dates.notna().sum() == 0:
        raise _bad("drivers_date_column_invalid", "that column has no usable dates")
    top = dates.max().normalize()
    if cmp["mode"] == "trailing":
        n = cmp["days"]
        c_end = top + pd.Timedelta(days=1)
        c_start = c_end - pd.Timedelta(days=n)
        b_start = c_start - pd.Timedelta(days=n)
        unit = None
        b_end = c_start
    else:
        unit = cmp["unit"]
        start, end = _period(unit, top)
        if top + pd.Timedelta(days=1) < end:  # the data stops mid-period: use the last full one
            c_start, c_end = _period(unit, start - pd.Timedelta(days=1))
        else:
            c_start, c_end = start, end
        b_start, b_end = _period(unit, c_start - pd.Timedelta(days=1))
    return (
        {"label": _label(unit, b_start, b_end), "start": b_start, "end": b_end, "equals": {}},
        {"label": _label(unit, c_start, c_end), "start": c_start, "end": c_end, "equals": {}},
    )


# ---------------------------------------------------------------- analysis


def _mask(df_text: dict[str, pd.Series], dates: pd.Series | None, side: dict, n: int) -> np.ndarray:
    m = np.ones(n, dtype=bool)
    if side["start"] is not None and dates is not None:
        d = dates.to_numpy()
        m &= (d >= np.datetime64(side["start"])) & (d < np.datetime64(side["end"]))
    for col, val in side["equals"].items():
        m &= (df_text[col] == val).to_numpy()
    return m


def _num(x: float) -> float:
    return float(round(float(x), 6))


def _dedupe(segments: list[dict]) -> list[dict]:
    """Keep the most specific segment when a parent and its child tell the same story.

    ``region = North`` fell by 100 and ``region = North and channel = Web`` by 95:
    the child already carries (80 to 125 percent of) the parent's change, so the
    parent is dropped and the child, which says where exactly, is kept.
    """
    sets = [frozenset((c["column"], c["value"]) for c in s["conditions"]) for s in segments]
    drop: set[int] = set()
    for i, parent in enumerate(segments):
        if parent["change"] == 0:
            continue
        for j, child in enumerate(segments):
            if len(sets[j]) > len(sets[i]) and sets[i] < sets[j]:
                if 0.8 <= child["change"] / parent["change"] <= 1.25:
                    drop.add(i)
                    break
    return [s for i, s in enumerate(segments) if i not in drop]


def _disjoint(a: dict, b: dict) -> bool:
    da = {c["column"]: c["value"] for c in a["conditions"]}
    return any(c["column"] in da and da[c["column"]] != c["value"] for c in b["conditions"])


def segment_label(seg: dict) -> str:
    return " · ".join(f"{c['column']} = {c['value']}" for c in seg["conditions"])


def analyze(df: pd.DataFrame, config: dict[str, Any], *, deadline_seconds: float = 20.0) -> dict[str, Any]:
    """Run the analysis on ``df`` with a configuration from :func:`normalise_config`."""
    started = time.monotonic()
    cfg = config
    names = {str(c): c for c in df.columns}
    metric = cfg["metric"]
    mcol = metric["column"]
    if mcol is not None and mcol not in names:
        raise _bad("drivers_column_unknown", "that column is not in the data", column=mcol[:80])
    if metric["agg"] == "sum" and not _is_numeric(df[names[mcol]]):
        raise _bad("drivers_metric_not_numeric", "the column to add up must be numeric", column=mcol[:80])
    dc = cfg["date_column"]
    dates = None
    if dc is not None:
        if dc not in names:
            raise _bad("drivers_column_unknown", "that column is not in the data", column=dc[:80])
        dates = parse_dates(df[names[dc]])
        if dates is None or dates.notna().mean() < 0.5:
            raise _bad("drivers_date_column_invalid", "that column has no usable dates", column=dc[:80])
    base, cur = resolve_sides(cfg, dates)

    # Dimensions: the user's choice, else every low-cardinality column that is not fixed by a side.
    fixed = set(base["equals"]) | set(cur["equals"])
    for col in fixed:
        if col not in names:
            raise _bad("drivers_column_unknown", "that column is not in the data", column=col[:80])
    if cfg["dimensions"] is not None:
        dims = list(cfg["dimensions"])
        for d in dims:
            if d not in names:
                raise _bad("drivers_column_unknown", "that column is not in the data", column=d[:80])
    else:
        info = describe_columns(df)
        dims = [d for d in info["dimensions"] if d != mcol and d != dc]
    dims = [d for d in dims if d not in fixed and d != dc and d != mcol][:MAX_DIMS]
    if not dims:
        raise _bad("drivers_no_dimensions", "there is no column to break the change down by")

    n = len(df)
    text = {c: _text(df[names[c]]) for c in set(dims) | fixed}
    mb = _mask(text, dates, base, n)
    mc = _mask(text, dates, cur, n)
    rows_b, rows_c = int(mb.sum()), int(mc.sum())
    warnings: list[str] = []
    if rows_b == 0 or rows_c == 0:
        raise _bad(
            "drivers_side_has_no_rows",
            "one of the two sides has no rows",
            side="baseline" if rows_b == 0 else "current",
        )
    if metric["agg"] == "sum":
        vals = pd.to_numeric(df[names[mcol]], errors="coerce").to_numpy(dtype=float)
        bad = ~np.isfinite(vals)
        if bad[mb | mc].any():
            warnings.append("metric_missing_values")
        vals = np.where(bad, 0.0, vals)
    else:
        vals = np.ones(n)
    use = mb | mc
    work = pd.DataFrame(
        {
            "b": np.where(mb, vals, 0.0)[use],
            "c": np.where(mc, vals, 0.0)[use],
            "nb": mb[use].astype(np.int64),
            "nc": mc[use].astype(np.int64),
        }
    )
    for d in dims:
        t = text[d].to_numpy()[use]
        work[d] = pd.Categorical(t)
        if work[d].nunique() > MAX_CARDINALITY:
            dims = [x for x in dims if x != d]
            warnings.append("dimension_skipped_many_values")
    dims = [d for d in dims if d in work.columns and work[d].nunique() <= MAX_CARDINALITY]
    if not dims:
        raise _bad("drivers_no_dimensions", "there is no column to break the change down by")
    total_b, total_c = float(work["b"].sum()), float(work["c"].sum())
    change = total_c - total_b
    rows_total = rows_b + rows_c
    floor_rows = cfg["min_support"] * rows_total

    candidates: list[dict] = []
    truncated = False
    for depth in range(1, min(cfg["max_depth"], len(dims)) + 1):
        for combo in itertools.combinations(dims, depth):
            if time.monotonic() - started > deadline_seconds:
                truncated = True
                break
            g = work.groupby(list(combo), observed=True, sort=False)[["b", "c", "nb", "nc"]].sum()
            g = g[(g["nb"] + g["nc"]) >= max(floor_rows, 1)]
            if g.empty:
                continue
            g = g.assign(_chg=g["c"] - g["b"])
            g = g.reindex(g["_chg"].abs().sort_values(ascending=False).index).head(KEEP_PER_COMBO)
            idx = g.index if depth > 1 else [(v,) for v in g.index]
            for key, row in zip(idx, g.itertuples(index=False), strict=True):
                b, c = float(row.b), float(row.c)
                candidates.append(
                    {
                        "conditions": [
                            {"column": col, "value": str(v)} for col, v in zip(combo, key, strict=True)
                        ],
                        "baseline": _num(b),
                        "current": _num(c),
                        "change": _num(c - b),
                        "pct_change": _num((c - b) / abs(b)) if b != 0 else None,
                        "share_of_change": _num((c - b) / change) if abs(change) > 1e-12 else None,
                        "support": _num((int(row.nb) + int(row.nc)) / rows_total),
                        "kind": "new" if b == 0 and c != 0 else ("gone" if c == 0 and b != 0 else "moved"),
                    }
                )
        if truncated:
            warnings.append("time_limit")
            break
    candidates = [s for s in candidates if s["change"] != 0]
    candidates.sort(key=lambda s: (-abs(s["change"]), len(s["conditions"]), segment_label(s)))
    segments = _dedupe(candidates[:400])[: cfg["top"]]

    chosen: list[dict] = []
    for s in segments:
        if len(chosen) >= _WATERFALL_SEGMENTS:
            break
        if all(_disjoint(s, o) for o in chosen):
            chosen.append(s)
    explained = sum(s["change"] for s in chosen)
    waterfall = [{"kind": "start", "label": base["label"], "value": _num(total_b)}]
    waterfall += [
        {"kind": "delta", "label": segment_label(s), "value": s["change"], "segment": segments.index(s)}
        for s in chosen
    ]
    waterfall.append({"kind": "other", "label": "", "value": _num(change - explained)})
    waterfall.append({"kind": "end", "label": cur["label"], "value": _num(total_c)})
    if total_b == 0:
        warnings.append("baseline_is_zero")
    if min(rows_b, rows_c) < 30:
        warnings.append("few_rows")

    label = metric["label"] or (
        f"sum of {mcol}" if metric["agg"] == "sum" else (f"rows ({mcol})" if mcol else "rows")
    )

    def side_out(s: dict, rows: int) -> dict:
        return {"label": s["label"], "rows": rows, "equals": dict(s["equals"])}

    return {
        "version": VERSION,
        "metric": {"label": label, "agg": metric["agg"], "column": mcol},
        "date_column": dc,
        "baseline": side_out(base, rows_b),
        "current": side_out(cur, rows_c),
        "totals": {
            "baseline": _num(total_b),
            "current": _num(total_c),
            "change": _num(change),
            "pct_change": _num(change / abs(total_b)) if total_b != 0 else None,
        },
        "dimensions_used": dims,
        "segments": segments,
        "waterfall": waterfall,
        "rows_considered": int(use.sum()),
        "truncated": truncated,
        "warnings": list(dict.fromkeys(warnings)),
    }

