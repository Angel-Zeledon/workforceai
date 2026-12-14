"""The pivot spec (version 1) and its strict validation.

``validate_spec`` checks a raw JSON spec against the real columns and kinds of the
dataset (and the approved metrics) and returns a normalised copy. Anything unknown,
oversized or mistyped raises :class:`SpecError`. Nothing in a spec is evaluated.
"""

from __future__ import annotations

import math
import re
from typing import Any

from pycaret_server.ask_data import dsl
from pycaret_server.ask_data.dsl import Column, PlanError

MAX_ROW_DIMS = 3
MAX_COLUMN_DIMS = 2
MAX_MEASURES = 6
MAX_FILTERS = dsl.MAX_FILTERS
MAX_TOP_N = 50
MAX_STEPS = 10
MAX_STEP_FILTERS = 4
MAX_PERIODS = 24
MAX_NAME = 40
MAX_LABEL = 30

KINDS = ("pivot", "segment_compare", "cohort", "funnel")
BUCKETS = ("day", "week", "month", "quarter", "year")
FUNCTIONS = ("sum", "mean", "median", "min", "max", "count", "nunique")
PERCENT_OF = ("row", "column", "total")
CHART_TYPES = ("bar", "line", "stacked_bar", "area")
COHORT_PERIODS = ("week", "month", "quarter")
ADDITIVE = ("sum", "count")
_ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_ ]{0,39}")
_NAME = re.compile(r"\S.{0,79}")


class SpecError(ValueError):
    """A spec the validator refuses.

    ``kind``: ``malformed`` | ``unknown_column`` | ``type_mismatch`` | ``too_large`` | ``unknown_metric``.
    """

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


def _refuse(path: str, why: str) -> SpecError:
    return SpecError("malformed", f"{path}: {why}", path=path)


def _obj(value: Any, path: str, allowed: set[str], required: set[str] | frozenset = frozenset()) -> dict:
    if not isinstance(value, dict):
        raise _refuse(path, "must be an object")
    extra = sorted(str(k) for k in value if k not in allowed)
    if extra:
        raise _refuse(path, f"unknown key {extra[0][:40]!r}")
    for key in required:
        if key not in value:
            raise _refuse(path, f"missing {key!r}")
    return value


def _list(value: Any, path: str, maximum: int, minimum: int = 0) -> list:
    if value is None:
        value = []
    if not isinstance(value, list):
        raise _refuse(path, "must be a list")
    if len(value) > maximum:
        raise SpecError("too_large", f"{path}: at most {maximum} items", path=path, max=maximum)
    if len(value) < minimum:
        raise _refuse(path, f"at least {minimum} items")
    return value


def _col(value: Any, path: str, cols: dict[str, Column]) -> Column:
    if not isinstance(value, str):
        raise _refuse(path, "must be a column name")
    col = cols.get(value)
    if col is None:
        raise SpecError("unknown_column", f"{path}: unknown column {value[:60]!r}", column=value[:60], path=path)
    return col


def _whole(value: Any, path: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _refuse(path, "must be a whole number")
    if not lo <= value <= hi:
        raise SpecError("too_large", f"{path}: {lo}..{hi}", path=path, max=hi)
    return value


def _flag(value: Any, path: str, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise _refuse(path, "must be true or false")
    return value


def _text(value: Any, path: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _refuse(path, "must be non-empty text")
    value = value.strip()
    if len(value) > limit:
        raise SpecError("too_large", f"{path}: at most {limit} characters", path=path, max=limit)
    return value


def filters_of(raw: Any, columns: list[Column], path: str = "filters") -> list[dict]:
    try:
        return dsl.validate_filters(raw, columns, path)
    except PlanError as exc:
        kind = exc.kind if exc.kind in ("unknown_column", "type_mismatch", "too_large") else "malformed"
        raise SpecError(kind, str(exc), **exc.params) from exc


# ----------------------------------------------------------------- dimension


def dim_label(d: dict) -> str:
    """Output name of a dimension."""
    if d.get("bucket"):
        return f"{d['column']} ({d['bucket']})"
    if d.get("part"):
        return f"{d['column']} ({d['part']})"
    if d.get("bins") or d.get("bin_width"):
        return f"{d['column']} (bins)"
    return d["column"]


def _dim(raw: Any, path: str, cols: dict[str, Column]) -> dict:
    d = _obj(
        raw,
        path,
        {"column", "bucket", "part", "bins", "bin_width", "top_n", "top_by", "other", "other_label"},
        {"column"},
    )
    col = _col(d["column"], f"{path}.column", cols)
    out: dict[str, Any] = {"column": col.name}
    shaping = [k for k in ("bucket", "part", "bins", "bin_width") if d.get(k) is not None]
    if len(shaping) > 1:
        raise _refuse(path, "use only one of bucket, part, bins, bin_width")
    if d.get("bucket") is not None:
        if col.kind != "datetime":
            raise SpecError("type_mismatch", f"{path}.bucket: only a date column", path=path, expected="date")
        if d["bucket"] not in BUCKETS:
            raise _refuse(f"{path}.bucket", f"one of {', '.join(BUCKETS)}")
        out["bucket"] = d["bucket"]
    if d.get("part") is not None:
        if col.kind != "datetime":
            raise SpecError("type_mismatch", f"{path}.part: only a date column", path=path, expected="date")
        if d["part"] not in dsl.DATE_PARTS:
            raise _refuse(f"{path}.part", f"one of {', '.join(dsl.DATE_PARTS)}")
        out["part"] = d["part"]
    if d.get("bins") is not None:
        if col.kind != "numeric":
            raise SpecError("type_mismatch", f"{path}.bins: only a number column", path=path, expected="numeric")
        out["bins"] = _whole(d["bins"], f"{path}.bins", dsl.MIN_BINS, dsl.MAX_BINS)
    if d.get("bin_width") is not None:
        w = d["bin_width"]
        if col.kind != "numeric":
            raise SpecError(
                "type_mismatch", f"{path}.bin_width: only a number column", path=path, expected="numeric"
            )
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
            raise _refuse(f"{path}.bin_width", "must be a positive number")
        out["bin_width"] = float(w)
    if d.get("top_n") is not None:
        out["top_n"] = _whole(d["top_n"], f"{path}.top_n", 1, MAX_TOP_N)
        if d.get("top_by") is not None:
            out["top_by"] = _text(d["top_by"], f"{path}.top_by", MAX_NAME)
        out["other"] = _flag(d.get("other"), f"{path}.other", True)
        out["other_label"] = (
            _text(d["other_label"], f"{path}.other_label", MAX_LABEL) if d.get("other_label") is not None else "Other"
        )
    elif any(d.get(k) is not None for k in ("top_by", "other", "other_label")):
        raise _refuse(path, "top_by, other and other_label need top_n")
    return out


# ------------------------------------------------------------------- measure


def _simple(raw: Any, path: str, cols: dict[str, Column]) -> dict:
    a = _obj(raw, path, {"fn", "column"}, {"fn"})
    fn = a["fn"]
    if not isinstance(fn, str) or fn not in FUNCTIONS:
        raise _refuse(f"{path}.fn", f"one of {', '.join(FUNCTIONS)}")
    out: dict[str, Any] = {"fn": fn}
    if a.get("column") is None:
        if fn != "count":
            raise _refuse(f"{path}.column", f"{fn} needs a column")
        return out
    col = _col(a["column"], f"{path}.column", cols)
    if fn in ("sum", "mean", "median") and col.kind != "numeric":
        raise SpecError(
            "type_mismatch", f"{path}: {fn} needs a number column", path=path, expected="numeric", column=col.name
        )
    if fn in ("min", "max") and col.kind not in ("numeric", "datetime"):
        raise SpecError(
            "type_mismatch", f"{path}: {fn} needs a number or date column", path=path, expected="numeric", column=col.name
        )
    out["column"] = col.name
    return out


def _words(s: dict) -> str:
    return s["fn"] if "column" not in s else f"{s['fn']} of {s['column']}"


def _clean_alias(text: str) -> str:
    text = " ".join(re.sub(r"[^A-Za-z0-9_ ]", " ", text).split())[:MAX_NAME].strip()
    if not text:
        return "value"
    return text if not text[0].isdigit() else f"m {text}"[:MAX_NAME]


def _measure(raw: Any, path: str, cols: dict[str, Column], metrics: dict[str, str]) -> dict:
    m = _obj(raw, path, {"fn", "column", "as", "numerator", "denominator", "metric"}, {"fn"})
    fn = m["fn"]
    if fn == "ratio":
        for k in ("column", "metric"):
            if m.get(k) is not None:
                raise _refuse(f"{path}.{k}", "a ratio takes numerator and denominator")
        if m.get("numerator") is None or m.get("denominator") is None:
            raise _refuse(path, "a ratio needs numerator and denominator")
        num = _simple(m["numerator"], f"{path}.numerator", cols)
        den = _simple(m["denominator"], f"{path}.denominator", cols)
        for part, name in ((num, "numerator"), (den, "denominator")):
            if part.get("column") and cols[part["column"]].kind == "datetime":
                raise SpecError(
                    "type_mismatch", f"{path}.{name}: needs numbers", path=f"{path}.{name}", expected="numeric"
                )
        out: dict[str, Any] = {"fn": "ratio", "numerator": num, "denominator": den}
        default = _clean_alias(f"{_words(num)} per {_words(den)}")
    elif fn == "metric":
        slug = m.get("metric")
        if not isinstance(slug, str) or slug not in metrics:
            raise SpecError(
                "unknown_metric",
                f"{path}.metric: not an approved metric",
                metric=str(slug)[:48],
                path=f"{path}.metric",
            )
        for k in ("column", "numerator", "denominator"):
            if m.get(k) is not None:
                raise _refuse(f"{path}.{k}", "a metric takes no column")
        out = {"fn": "metric", "metric": slug}
        default = _clean_alias(metrics[slug])
    else:
        for k in ("numerator", "denominator", "metric"):
            if m.get(k) is not None:
                raise _refuse(f"{path}.{k}", f"not for {str(fn)[:20]}")
        out = _simple({k: v for k, v in m.items() if k in ("fn", "column")}, path, cols)
        default = _clean_alias(_words(out))
    alias = m.get("as")
    if alias is None:
        alias = default
    elif not isinstance(alias, str) or not _ALIAS.fullmatch(alias):
        raise _refuse(f"{path}.as", f"a short name of letters, digits, spaces and _ (max {MAX_NAME})")
    out["as"] = alias.strip()
    return out


def _measures(raw: Any, cols: dict[str, Column], metrics: dict[str, str], *, minimum: int = 1) -> list[dict]:
    items = _list(raw, "measures", MAX_MEASURES, minimum)
    out = [_measure(x, f"measures[{i}]", cols, metrics) for i, x in enumerate(items)]
    names = [x["as"] for x in out]
    if len(set(names)) != len(names):
        raise _refuse("measures", "two measures share a name")
    return out


# --------------------------------------------------------------------- kinds

_PIVOT_KEYS = {"kind", "rows", "columns", "measures", "filters", "sort", "totals", "percent_of", "chart"}


def _chart(raw: Any) -> dict | None:
    if raw is None:
        return None
    c = _obj(raw, "chart", {"type"})
    if c.get("type") is None:
        return {}
    if c["type"] not in CHART_TYPES:
        raise _refuse("chart.type", f"one of {', '.join(CHART_TYPES)}")
    return {"type": c["type"]}


def _pivot(top: dict, cols: dict[str, Column], columns: list[Column], metrics: dict[str, str]) -> dict:
    rows = [_dim(d, f"rows[{i}]", cols) for i, d in enumerate(_list(top.get("rows"), "rows", MAX_ROW_DIMS))]
    colds = [_dim(d, f"columns[{i}]", cols) for i, d in enumerate(_list(top.get("columns"), "columns", MAX_COLUMN_DIMS))]
    labels = [dim_label(d) for d in rows + colds]
    if len(set(labels)) != len(labels):
        raise _refuse("rows", "the same field twice")
    measures = _measures(top.get("measures"), cols, metrics)
    aliases = [m["as"] for m in measures]
    for d in rows + colds:
        if d.get("top_by") is not None and d["top_by"] not in aliases:
            raise _refuse("top_by", "must name one of the measures")
    out: dict[str, Any] = {
        "kind": "pivot",
        "rows": rows,
        "columns": colds,
        "measures": measures,
        "filters": filters_of(top.get("filters"), columns),
    }
    sort = top.get("sort")
    if sort is None:
        out["sort"] = {"by": "label", "direction": "asc"}
    else:
        s = _obj(sort, "sort", {"by", "direction"})
        by = s.get("by", "label")
        if by != "label" and by not in aliases:
            raise SpecError("unknown_column", "sort.by: not a measure", column=str(by)[:60], path="sort.by")
        direction = s.get("direction", "asc" if by == "label" else "desc")
        if direction not in ("asc", "desc"):
            raise _refuse("sort.direction", "asc or desc")
        out["sort"] = {"by": by, "direction": direction}
    t = _obj(top.get("totals") or {}, "totals", {"rows", "columns", "subtotals"})
    out["totals"] = {
        "rows": _flag(t.get("rows"), "totals.rows", True),
        "columns": _flag(t.get("columns"), "totals.columns", True),
        "subtotals": _flag(t.get("subtotals"), "totals.subtotals", False),
    }
    pct = top.get("percent_of")
    if pct is not None and pct not in PERCENT_OF:
        raise _refuse("percent_of", f"one of {', '.join(PERCENT_OF)}")
    out["percent_of"] = pct
    chart = _chart(top.get("chart"))
    if chart is not None:
        out["chart"] = chart
    return out


def _segment_compare(top: dict, cols: dict[str, Column], columns: list[Column], metrics: dict[str, str]) -> dict:
    segs = _list(top.get("segments"), "segments", 2, 2)
    segments = []
    for i, s in enumerate(segs):
        s = _obj(s, f"segments[{i}]", {"name", "filters"}, {"name"})
        segments.append(
            {
                "name": _text(s["name"], f"segments[{i}].name", MAX_LABEL),
                "filters": filters_of(s.get("filters"), columns, f"segments[{i}].filters"),
            }
        )
    if segments[0]["name"] == segments[1]["name"]:
        raise _refuse("segments", "the two segments need different names")
    rows = [_dim(d, f"rows[{i}]", cols) for i, d in enumerate(_list(top.get("rows"), "rows", MAX_ROW_DIMS - 1))]
    out = {
        "kind": "segment_compare",
        "segments": segments,
        "rows": rows,
        "measures": _measures(top.get("measures"), cols, metrics),
        "filters": filters_of(top.get("filters"), columns),
    }
    chart = _chart(top.get("chart"))
    if chart is not None:
        out["chart"] = chart
    return out


def _cohort(top: dict, cols: dict[str, Column], columns: list[Column]) -> dict:
    entity = _col(top.get("entity"), "entity", cols)
    date = _col(top.get("date"), "date", cols)
    if date.kind != "datetime":
        raise SpecError("type_mismatch", "date: must be a date column", path="date", expected="date")
    period = top.get("period", "month")
    if period not in COHORT_PERIODS:
        raise _refuse("period", f"one of {', '.join(COHORT_PERIODS)}")
    out: dict[str, Any] = {
        "kind": "cohort",
        "entity": entity.name,
        "date": date.name,
        "period": period,
        "periods": _whole(top.get("periods", 12), "periods", 1, MAX_PERIODS),
        "percent": _flag(top.get("percent"), "percent", True),
        "filters": filters_of(top.get("filters"), columns),
    }
    if top.get("value") is not None:
        v = _obj(top["value"], "value", {"fn", "column"}, {"fn", "column"})
        if v["fn"] != "sum":
            raise _refuse("value.fn", "only sum")
        c = _col(v["column"], "value.column", cols)
        if c.kind != "numeric":
            raise SpecError("type_mismatch", "value.column: needs a number column", path="value", expected="numeric")
        out["value"] = {"fn": "sum", "column": c.name}
    return out


def _funnel(top: dict, cols: dict[str, Column], columns: list[Column]) -> dict:
    entity = _col(top.get("entity"), "entity", cols)
    out: dict[str, Any] = {"kind": "funnel", "entity": entity.name}
    if top.get("date") is not None:
        date = _col(top["date"], "date", cols)
        if date.kind != "datetime":
            raise SpecError("type_mismatch", "date: must be a date column", path="date", expected="date")
        out["date"] = date.name
    steps = []
    for i, s in enumerate(_list(top.get("steps"), "steps", MAX_STEPS, 2)):
        s = _obj(s, f"steps[{i}]", {"name", "filters"}, {"name", "filters"})
        flt = filters_of(s["filters"], columns, f"steps[{i}].filters")
        if not flt or len(flt) > MAX_STEP_FILTERS:
            raise _refuse(f"steps[{i}].filters", f"1 to {MAX_STEP_FILTERS} filters")
        steps.append({"name": _text(s["name"], f"steps[{i}].name", MAX_LABEL), "filters": flt})
    names = [s["name"] for s in steps]
    if len(set(names)) != len(names):
        raise _refuse("steps", "two steps share a name")
    out["steps"] = steps
    out["filters"] = filters_of(top.get("filters"), columns)
    return out


def validate_spec(raw: Any, columns: list[Column], metrics: dict[str, str] | None = None) -> dict:
    """Return the normalised spec, or raise :class:`SpecError`."""
    metrics = metrics or {}
    cols = {c.name: c for c in columns}
    if not isinstance(raw, dict):
        raise _refuse("spec", "must be an object")
    kind = raw.get("kind", "pivot")
    if kind not in KINDS:
        raise _refuse("kind", f"one of {', '.join(KINDS)}")
    if kind == "pivot":
        return _pivot(_obj(raw, "spec", _PIVOT_KEYS), cols, columns, metrics)
    if kind == "segment_compare":
        return _segment_compare(
            _obj(raw, "spec", {"kind", "segments", "rows", "measures", "filters", "chart"}), cols, columns, metrics
        )
    if kind == "cohort":
        return _cohort(
            _obj(raw, "spec", {"kind", "entity", "date", "period", "periods", "value", "percent", "filters"}),
            cols,
            columns,
        )
    return _funnel(_obj(raw, "spec", {"kind", "entity", "date", "steps", "filters"}), cols, columns)


def validate_name(value: Any) -> str:
    if not isinstance(value, str) or not _NAME.fullmatch(value.strip()):
        raise _refuse("name", "1 to 80 characters")
    return value.strip()
