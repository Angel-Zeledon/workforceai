"""Key drivers: which segments moved a metric between two periods or segments.

Deterministic, CPU only, no model and no LLM. The metric is a sum of a numeric
column, a row count or a ratio of two sums (average ticket, margin %, conversion). Two *sides* of the same table are compared (a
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
import re
import time
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.llm.prompt_safety import clean_text

VERSION = 1
AGGS = ("sum", "count", "ratio")
UNITS = ("week", "month", "quarter")
BASES = ("auto", "previous", "year_ago")
TRAILING_BASES = ("previous", "year_ago")
MIN_MONTHS_FOR_YEAR_AGO = 13
_QTY_HINT = ("qty", "quantity", "units", "unit", "unidades", "cantidad", "pieces", "piezas", "volume", "volumen")
_PRODUCT_HINT = ("sku", "product", "producto", "item", "articulo", "artículo", "article")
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
        if str(name).startswith("__m_"):  # hidden columns of an approved metric definition
            continue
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
    quantity = [m for m in metrics if any(h in m.lower() for h in _QTY_HINT)]
    products = [d for d in dims if any(h in d.lower() for h in _PRODUCT_HINT)]
    return {
        "columns": cols,
        "metrics": metrics,
        "date_columns": dates,
        "dimensions": dims,
        "quantity_columns": quantity,
        "product_columns": products,
    }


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
    allowed = {
        "metric", "date_column", "compare", "dimensions", "max_depth", "min_support", "top", "pvm",
        "metric_definition",
    }
    extra = sorted(set(cfg) - allowed)
    if extra:
        raise _bad("drivers_config_invalid", "unknown setting", field=str(extra[0])[:60])
    definition = cfg.get("metric_definition")
    if definition is not None and (
        not isinstance(definition, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_]{0,47}", definition)
    ):
        raise _bad("drivers_config_invalid", "metric_definition must be a metric slug", field="metric_definition")
    metric = cfg.get("metric")
    if definition is not None and metric is None:
        # The approved definition supplies the real metric when the analysis runs.
        metric = {"column": "__m_value", "agg": "sum"}
    if not isinstance(metric, dict) or set(metric) - {"column", "agg", "label", "denominator"}:
        raise _bad("drivers_config_invalid", "metric must be {column, agg}", field="metric")
    agg = metric.get("agg", "sum")
    if agg not in AGGS:
        raise _bad("drivers_config_invalid", "agg must be sum, count or ratio", field="metric.agg")
    column = metric.get("column")
    if agg in ("sum", "ratio") and (not isinstance(column, str) or not column or len(column) > 200):
        raise _bad("drivers_config_invalid", "pick the column to add up", field="metric.column")
    if agg == "count":
        column = column if isinstance(column, str) and column else None
    denominator = metric.get("denominator")
    if denominator is not None and (
        agg != "ratio" or not isinstance(denominator, str) or not denominator or len(denominator) > 200
        or denominator == column
    ):
        raise _bad("drivers_config_invalid", "denominator needs a ratio and another column", field="metric.denominator")
    label = metric.get("label")
    out: dict[str, Any] = {
        "metric": {
            "agg": agg,
            "column": column,
            "denominator": denominator,
            "label": clean_text(label, 80) if isinstance(label, str) and label.strip() else None,
        }
    }
    if definition is not None:
        out["metric_definition"] = definition
    out["pvm"] = _normalise_pvm(cfg.get("pvm"), agg)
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


def _normalise_pvm(raw: Any, agg: str) -> dict[str, Any] | None:
    """``{"quantity": column, "product": column | None}`` for a price-volume-mix bridge."""
    if raw is None:
        return None
    if (
        agg != "sum"
        or not isinstance(raw, dict)
        or set(raw) - {"quantity", "product"}
        or not isinstance(raw.get("quantity"), str)
        or not raw["quantity"]
        or len(raw["quantity"]) > 200
    ):
        raise _bad("drivers_config_invalid", "pvm needs a quantity column and a sum metric", field="pvm")
    product = raw.get("product")
    if product is not None and (not isinstance(product, str) or not product or len(product) > 200):
        raise _bad("drivers_config_invalid", "pvm.product must be a column name", field="pvm.product")
    return {"quantity": raw["quantity"], "product": product}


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
        basis = raw.get("basis", "auto")
        if basis not in BASES:
            raise _bad("drivers_config_invalid", "basis must be auto, previous or year_ago", field="basis")
        if not date_column:
            raise _bad("drivers_date_required", "pick the date column to compare periods")
        return {"mode": mode, "unit": unit, "basis": basis}
    if mode == "trailing":
        days = raw.get("days", 7)
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 366:
            raise _bad("drivers_config_invalid", "days must be 1 to 366", field="days")
        basis = raw.get("basis", "previous")
        if basis not in TRAILING_BASES:
            raise _bad("drivers_config_invalid", "basis must be previous or year_ago", field="basis")
        if not date_column:
            raise _bad("drivers_date_required", "pick the date column to compare periods")
        return {"mode": mode, "days": days, "basis": basis}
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
            sides.append(
                {"label": ", ".join(parts), "start": start, "end": end, "equals": eq, "basis": "custom"}
            )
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
    requested = cmp.get("basis", "previous" if cmp["mode"] == "trailing" else "auto")
    if cmp["mode"] == "trailing":
        n = cmp["days"]
        c_end = top + pd.Timedelta(days=1)
        c_start = c_end - pd.Timedelta(days=n)
        unit = None
        prev = (c_start - pd.Timedelta(days=n), c_start)
        ago = (c_start - pd.Timedelta(days=364), c_end - pd.Timedelta(days=364))
    else:
        unit = cmp["unit"]
        start, end = _period(unit, top)
        if top + pd.Timedelta(days=1) < end:  # the data stops mid-period: use the last full one
            c_start, c_end = _period(unit, start - pd.Timedelta(days=1))
        else:
            c_start, c_end = start, end
        prev = _period(unit, c_start - pd.Timedelta(days=1))
        ago = _year_ago(unit, c_start, c_end)
    basis = requested
    if basis == "auto":
        basis = "year_ago" if _has_year_of_history(dates, ago[0]) else "previous"
    b_start, b_end = ago if basis == "year_ago" else prev
    return (
        {
            "label": _label(unit, b_start, b_end),
            "start": b_start,
            "end": b_end,
            "equals": {},
            "basis": basis,
            "requested_basis": requested,
            "year_ago": ago,
            "previous": prev,
            "unit": unit,
        },
        {"label": _label(unit, c_start, c_end), "start": c_start, "end": c_end, "equals": {}},
    )


def _year_ago(unit: str, start: pd.Timestamp, end: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """The same calendar period one year earlier (weeks: 52 weeks, so weekdays line up)."""
    if unit == "week":
        shift = pd.Timedelta(days=364)
        return start - shift, end - shift
    off = pd.DateOffset(years=1)
    return start - off, end - off


def _has_year_of_history(dates: pd.Series, ago_start: pd.Timestamp) -> bool:
    """13 or more distinct months of data, reaching back to the start of the year-ago period."""
    d = dates.dropna()
    if d.empty or d.dt.to_period("M").nunique() < MIN_MONTHS_FOR_YEAR_AGO:
        return False
    return bool(d.min().normalize() <= ago_start)


def ratio_effects(
    num0: np.ndarray, den0: np.ndarray, num1: np.ndarray, den1: np.ndarray
) -> dict[str, np.ndarray]:
    """Split the change of a ratio ``N / D`` across the cells of one partition.

    With ``w`` the cell's share of the denominator and ``r`` its own rate, the
    total is ``sum(w * r)``. Each cell moves it two ways: its rate changed
    (``(w0 + w1) / 2 * (r1 - r0)``) or its weight changed
    (``(w1 - w0) * ((r0 + r1) / 2 - mean total)``). Using midpoints leaves no
    interaction leftover: rate + mix over all cells is exactly the change of the
    total, so nothing is summed that should not be (a falling overall rate can
    come with every cell improving: that is mix, not rate). A cell missing on
    one side has no rate there, so its whole move is mix.
    """
    big_d0, big_d1 = float(den0.sum()), float(den1.sum())
    w0, w1 = den0 / big_d0, den1 / big_d1
    with np.errstate(divide="ignore", invalid="ignore"):
        r0 = np.where(den0 != 0, num0 / den0, np.nan)
        r1 = np.where(den1 != 0, num1 / den1, np.nan)
    r0f = np.where(np.isnan(r0), np.where(np.isnan(r1), 0.0, r1), r0)
    r1f = np.where(np.isnan(r1), r0f, r1)
    rbar = (float(num0.sum()) / big_d0 + float(num1.sum()) / big_d1) / 2
    rate = (w0 + w1) / 2 * (r1f - r0f)
    mix = (w1 - w0) * ((r0f + r1f) / 2 - rbar)
    return {"r0": np.nan_to_num(r0), "r1": np.nan_to_num(r1), "rate": rate, "mix": mix}


def _ratio_cells(g: pd.DataFrame) -> pd.DataFrame:
    """Per cell of a group-by: own rate before/after and its rate and mix effects.

    The cells are a partition of all rows of the two sides, so the effects of
    one group-by add up to the change of the whole ratio (the caller filters
    the cells only after this, so the sums stay exact).
    """
    e = ratio_effects(g["b"].to_numpy(), g["db"].to_numpy(), g["c"].to_numpy(), g["dc"].to_numpy())
    return g.assign(
        x_base=e["r0"],
        x_cur=e["r1"],
        x_rate=e["rate"],
        x_mix=e["mix"],
        x_chg=e["rate"] + e["mix"],
        x_new=g["db"] == 0,
        x_gone=g["dc"] == 0,
    )


def pvm_bridge(
    revenue: np.ndarray,
    quantity: np.ndarray,
    product: np.ndarray | None,
    mb: np.ndarray,
    mc: np.ndarray,
    *,
    top: int = 8,
) -> dict[str, Any]:
    """Price-volume-mix bridge of revenue between two sides, as finance teams do it.

    Per product (one row per product when ``product`` is ``None``) with
    quantity ``Q``, revenue ``R`` and price ``p = R / Q``:

    * price = ``(p1 - p0) * Q1`` for products sold on both sides;
    * volume = ``(Qc1 - Qc0) * Pc0``: the quantity change of those products at
      their average base price ``Pc0``;
    * mix = ``sum((Q1 - Q0) * p0) - volume``: the shift between cheap and dear
      products;
    * new / lost = the whole revenue change of products with quantity only on
      the current / baseline side;
    * residual = whatever is left: revenue of products with no usable quantity
      on either side. Everything adds up to the change of the revenue.
    """
    n = len(revenue)
    keys = product if product is not None else np.zeros(n, dtype=np.int8)
    frame = pd.DataFrame(
        {
            "k": keys[mb | mc],
            "r0": np.where(mb, revenue, 0.0)[mb | mc],
            "r1": np.where(mc, revenue, 0.0)[mb | mc],
            "q0": np.where(mb, quantity, 0.0)[mb | mc],
            "q1": np.where(mc, quantity, 0.0)[mb | mc],
        }
    )
    g = frame.groupby("k", sort=False)[["r0", "r1", "q0", "q1"]].sum()
    r0, r1, q0, q1 = (g[c].to_numpy() for c in ("r0", "r1", "q0", "q1"))
    in0, in1 = q0 > 0, q1 > 0
    both = in0 & in1
    with np.errstate(divide="ignore", invalid="ignore"):
        p0 = np.where(in0, r0 / np.where(in0, q0, 1), 0.0)
        p1 = np.where(in1, r1 / np.where(in1, q1, 1), 0.0)
    price_i = np.where(both, (p1 - p0) * q1, 0.0)
    qc0, qc1 = float(q0[both].sum()), float(q1[both].sum())
    pc0 = float(r0[both].sum()) / qc0 if qc0 > 0 else 0.0
    volume = (qc1 - qc0) * pc0
    vm_i = np.where(both, (q1 - q0) * p0, 0.0)
    mix = float(vm_i.sum()) - volume
    new_i = np.where(in1 & ~in0, r1 - r0, 0.0)
    lost_i = np.where(in0 & ~in1, r1 - r0, 0.0)
    change = float(r1.sum() - r0.sum())
    price = float(price_i.sum())
    new, lost = float(new_i.sum()), float(lost_i.sum())
    residual = change - price - volume - mix - new - lost
    rows = []
    if product is not None:
        total_i = np.where(both, price_i + vm_i, np.where(in1 & ~in0, new_i, np.where(in0 & ~in1, lost_i, 0.0)))
        kind = np.where(both, "moved", np.where(in1 & ~in0, "new", np.where(in0 & ~in1, "gone", "unpriced")))
        for pos in np.argsort(-np.abs(total_i), kind="stable")[:top]:
            if total_i[pos] == 0:
                continue
            rows.append(
                {
                    "product": str(g.index[pos]),
                    "kind": str(kind[pos]),
                    "price": _num(price_i[pos]),
                    "volume_mix": _num(vm_i[pos]) if both[pos] else _num(total_i[pos]),
                    "change": _num(total_i[pos]),
                }
            )
    t0, t1 = float(q0[in0].sum()), float(q1[in1].sum())
    return {
        "baseline": _num(r0.sum()),
        "current": _num(r1.sum()),
        "change": _num(change),
        "price": _num(price),
        "volume": _num(volume),
        "mix": _num(mix),
        "new": _num(new),
        "lost": _num(lost),
        "residual": _num(residual),
        "quantity_baseline": _num(t0),
        "quantity_current": _num(t1),
        "avg_price_baseline": _num(float(r0[in0].sum()) / t0) if t0 > 0 else None,
        "avg_price_current": _num(float(r1[in1].sum()) / t1) if t1 > 0 else None,
        "products": rows,
    }


def _side_total(mask: np.ndarray, num: np.ndarray, den: np.ndarray | None) -> float | None:
    if not mask.any():
        return None
    if den is None:
        return float(num[mask].sum())
    d = float(den[mask].sum())
    return float(num[mask].sum()) / d if d != 0 else None


def _seasonal_repeat(
    base: dict, cur: dict, dates: pd.Series, num: np.ndarray, den: np.ndarray | None, pct: float | None
) -> dict[str, Any] | None:
    """The same move a year earlier, when the comparison was period-over-period.

    ``None`` when the year-ago periods have no data. ``repeats`` is true when the
    change had the same direction and at least half the size last year: the
    change is probably the season, not news.
    """
    unit = cur.get("unit") or base.get("unit")
    if unit is None or pct is None:
        return None
    d = dates.to_numpy()
    sides = []
    for start, end in (_year_ago(unit, base["start"], base["end"]), _year_ago(unit, cur["start"], cur["end"])):
        m = (d >= np.datetime64(start)) & (d < np.datetime64(end))
        sides.append(_side_total(m, num, den))
    if sides[0] in (None, 0) or sides[1] is None:
        return None
    ya_pct = (sides[1] - sides[0]) / abs(sides[0])
    return {
        "previous_year_pct_change": _num(ya_pct),
        "repeats": bool(ya_pct * pct > 0 and abs(ya_pct) >= 0.5 * abs(pct)),
    }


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
    den_col = metric.get("denominator")
    is_ratio = metric["agg"] == "ratio"
    pvm_cfg = cfg.get("pvm")
    for col in (mcol if metric["agg"] != "count" else None, den_col, (pvm_cfg or {}).get("quantity")):
        if col is None:
            continue
        if col not in names:
            raise _bad("drivers_column_unknown", "that column is not in the data", column=col[:80])
        if not _is_numeric(df[names[col]]):
            raise _bad("drivers_metric_not_numeric", "the column to add up must be numeric", column=col[:80])
    pvm_product = (pvm_cfg or {}).get("product")
    if pvm_product is not None and pvm_product not in names:
        raise _bad("drivers_column_unknown", "that column is not in the data", column=pvm_product[:80])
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
    use = mb | mc

    def column_values(col: str, tag: str) -> np.ndarray:
        v = pd.to_numeric(df[names[col]], errors="coerce").to_numpy(dtype=float)
        miss = ~np.isfinite(v)
        if miss[use].any():
            warnings.append(tag)
        return np.where(miss, 0.0, v)

    den = None
    if metric["agg"] == "count":
        vals = np.ones(n)
    else:
        vals = column_values(mcol, "metric_missing_values")
        if is_ratio:
            den = column_values(den_col, "metric_missing_values") if den_col else np.ones(n)
    frame = {
        "b": np.where(mb, vals, 0.0)[use],
        "c": np.where(mc, vals, 0.0)[use],
        "nb": mb[use].astype(np.int64),
        "nc": mc[use].astype(np.int64),
    }
    if den is not None:
        frame["db"] = np.where(mb, den, 0.0)[use]
        frame["dc"] = np.where(mc, den, 0.0)[use]
    work = pd.DataFrame(frame)
    for d in dims:
        t = text[d].to_numpy()[use]
        work[d] = pd.Categorical(t)
        if work[d].nunique() > MAX_CARDINALITY:
            dims = [x for x in dims if x != d]
            warnings.append("dimension_skipped_many_values")
    dims = [d for d in dims if d in work.columns and work[d].nunique() <= MAX_CARDINALITY]
    if not dims:
        raise _bad("drivers_no_dimensions", "there is no column to break the change down by")
    if is_ratio:
        d_b, d_c = float(work["db"].sum()), float(work["dc"].sum())
        if d_b == 0 or d_c == 0:
            raise _bad(
                "drivers_ratio_denominator_zero",
                "the denominator adds up to zero on one side",
                side="baseline" if d_b == 0 else "current",
            )
        total_b, total_c = float(work["b"].sum()) / d_b, float(work["c"].sum()) / d_c
    else:
        d_b = d_c = 0.0
        total_b, total_c = float(work["b"].sum()), float(work["c"].sum())
    change = total_c - total_b
    rows_total = rows_b + rows_c
    floor_rows = cfg["min_support"] * rows_total

    candidates: list[dict] = []
    truncated = False
    sum_cols = ["b", "c", "nb", "nc"] + (["db", "dc"] if is_ratio else [])
    for depth in range(1, min(cfg["max_depth"], len(dims)) + 1):
        for combo in itertools.combinations(dims, depth):
            if time.monotonic() - started > deadline_seconds:
                truncated = True
                break
            g = work.groupby(list(combo), observed=True, sort=False)[sum_cols].sum()
            if is_ratio:
                g = _ratio_cells(g)
            else:
                g = g.assign(
                    x_base=g["b"], x_cur=g["c"], x_chg=g["c"] - g["b"], x_new=g["b"] == 0, x_gone=g["c"] == 0
                )
            g = g[(g["nb"] + g["nc"]) >= max(floor_rows, 1)]
            if g.empty:
                continue
            g = g.reindex(g["x_chg"].abs().sort_values(ascending=False).index).head(KEEP_PER_COMBO)
            idx = g.index if depth > 1 else [(v,) for v in g.index]
            for key, row in zip(idx, g.itertuples(index=False), strict=True):
                b, c, chg = float(row.x_base), float(row.x_cur), float(row.x_chg)
                seg = {
                    "conditions": [
                        {"column": col, "value": str(v)} for col, v in zip(combo, key, strict=True)
                    ],
                    "baseline": _num(b),
                    "current": _num(c),
                    "change": _num(chg),
                    "pct_change": _num((c - b) / abs(b)) if b != 0 else None,
                    "share_of_change": _num(chg / change) if abs(change) > 1e-12 else None,
                    "support": _num((int(row.nb) + int(row.nc)) / rows_total),
                    "kind": "new" if row.x_new and not row.x_gone else ("gone" if row.x_gone and not row.x_new else "moved"),
                }
                if is_ratio:
                    seg["rate_effect"] = _num(row.x_rate)
                    seg["mix_effect"] = _num(row.x_mix)
                candidates.append(seg)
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
    pct_total = change / abs(total_b) if total_b != 0 else None
    seasonality = None
    if base.get("basis") == "previous" and dates is not None and base.get("unit"):
        seasonality = _seasonal_repeat(base, cur, dates, vals, den, pct_total)
        if seasonality and seasonality["repeats"]:
            warnings.append("seasonal_repeat")
    pvm = None
    if pvm_cfg:
        qty = column_values(pvm_cfg["quantity"], "quantity_missing_values")
        prod = _text(df[names[pvm_product]]).to_numpy() if pvm_product else None
        pvm = pvm_bridge(vals, qty, prod, mb, mc)
        pvm["quantity_column"] = pvm_cfg["quantity"]
        pvm["product_column"] = pvm_product
    if total_b == 0:
        warnings.append("baseline_is_zero")
    if min(rows_b, rows_c) < 30:
        warnings.append("few_rows")

    if is_ratio:
        auto_label = f"{mcol} per {den_col}" if den_col else f"average {mcol}"
    elif metric["agg"] == "sum":
        auto_label = f"sum of {mcol}"
    else:
        auto_label = f"rows ({mcol})" if mcol else "rows"
    label = metric["label"] or auto_label

    def side_out(s: dict, rows: int) -> dict:
        return {"label": s["label"], "rows": rows, "equals": dict(s["equals"])}

    return {
        "version": VERSION,
        "metric": {"label": label, "agg": metric["agg"], "column": mcol, "denominator": den_col},
        "basis": {"kind": base.get("basis", "custom"), "requested": base.get("requested_basis")},
        "seasonality": seasonality,
        "pvm": pvm,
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

