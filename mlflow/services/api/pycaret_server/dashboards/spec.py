"""The dashboard document: strict, bounded, structural validation (no data needed).

Deep checks (does the metric exist, are the columns real) live in ``service.deep_validate`` because they
need the data source. Unknown keys are refused everywhere; text is plain (the UI and the public page escape it).
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

MAX_PANELS = 24
MAX_FILTERS = 6
MAX_TITLE = 120
MAX_DESCRIPTION = 300
MAX_TEXT = 2000
MAX_LABEL = 60
MAX_PLAN_BYTES = 8000
MAX_DEFAULT_VALUES = 50
MAX_VALUE_CHARS = 100
KINDS = (
    "kpi", "table", "bar", "line", "pie", "text",
    "scatter", "area", "stacked_bar", "stacked_area", "combo", "heatmap", "funnel", "gauge", "map", "retention",
)
DATA_KINDS = tuple(k for k in KINDS if k != "text")
#: Charts that need one calculation grouped by one column (a category axis).
GROUPED_KINDS = ("bar", "line", "pie", "area", "stacked_bar", "stacked_area", "combo", "funnel", "map")
#: One number: a KPI or a gauge.
SINGLE_KINDS = ("kpi", "gauge")
#: Kinds that only make sense on a saved pivot (funnel / cohort) or a plan with two groups.
PIVOT_KINDS = ("retention",)
MAP_REGIONS = ("world", "us")
TONES = ("good", "warn", "bad", "info", "muted")
FORMAT_OPS = ("gt", "gte", "lt", "lte", "eq", "ne", "between")
MAX_FORMAT_RULES = 6
MAX_CALCULATIONS = 10
MAX_PANEL_CALCS = 5
MAX_LINE_SERIES = 6
CLICKS = ("cross_filter", "drill")
DRILL_TARGETS = ("dashboard", "explore", "rows")
DRILL_ID_MAX = 64
MAX_STALE_HOURS = 24 * 365
MAX_CROSS_COLUMNS = 4
MAX_CROSS_VALUES = 20
MAX_DECIMALS = 6
CALC_UNITS = ("count", "money", "percent", "other")
FILTER_TYPES = ("date_range", "categorical")
SORTS = ("value_desc", "value_asc", "label_asc")
PIE_MAX = 12
DEFAULT_LIMIT = 12
MAX_PANEL_LIMIT = 100
PARTS = ("year", "quarter", "month", "day", "weekday", "hour")
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
_DATA_KEYS = (
    "data_source_id", "saved_query_id", "metric", "plan", "group_by", "sort", "limit", "date_column", "kpi_source",
    "semantic", "pivot_id", "pivot_spec",
)
#: Display options every non-text panel may carry (none of them changes which data is read).
_OPTION_KEYS = (
    "format", "calc", "line_series", "gauge", "map_region", "on_click", "drill", "stale_after_hours", "mobile",
)


class SpecError(ValueError):
    """The document is refused. ``kind``: ``spec`` | ``panel`` | ``filter`` | ``limit``; ``params`` feed the message."""

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


def _spec(field: str, why: str = "invalid") -> SpecError:
    return SpecError("spec", f"{field}: {why}", field=field[:80])


def _obj(raw: Any, field: str, allowed: set[str], required: set[str] | frozenset[str] = frozenset()) -> dict:
    if not isinstance(raw, dict):
        raise _spec(field, "must be an object")
    extra = sorted(set(raw) - allowed)
    if extra:
        raise _spec(f"{field}.{str(extra[0])[:30]}", "unknown key")
    for key in required:
        if key not in raw:
            raise _spec(f"{field}.{key}", "required")
    return raw


def text(raw: Any, field: str, maximum: int, *, required: bool = True, multiline: bool = False) -> str | None:
    if raw is None:
        if required:
            raise _spec(field, "required")
        return None
    if not isinstance(raw, str):
        raise _spec(field, "must be text")
    value = _CTRL.sub("", raw)
    if not multiline:
        value = value.replace("\n", " ").replace("\r", " ")
    value = value.strip()
    if required and not value:
        raise _spec(field, "required")
    if len(value) > maximum:
        raise _spec(field, f"longer than {maximum}")
    return value or None


def _int(raw: Any, field: str, lo: int, hi: int, default: int) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or not lo <= raw <= hi:
        raise _spec(field, f"a whole number {lo}..{hi}")
    return raw


def _iso(raw: Any, field: str) -> str:
    if not isinstance(raw, str):
        raise _spec(field, "an ISO date (YYYY-MM-DD)")
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        raise _spec(field, "an ISO date (YYYY-MM-DD)") from None


def date_value(raw: Any, field: str) -> dict[str, Any]:
    """A date range value: ``{"last_days": N}`` or ``{"from"?, "to"?}`` (also used for render requests)."""
    d = _obj(raw, field, {"from", "to", "last_days"})
    if "last_days" in d:
        if "from" in d or "to" in d:
            raise _spec(field, "last_days excludes from / to")
        return {"last_days": _int(d["last_days"], f"{field}.last_days", 1, 3650, 30)}
    out: dict[str, Any] = {}
    for key in ("from", "to"):
        if d.get(key) is not None:
            out[key] = _iso(d[key], f"{field}.{key}")
    if "from" in out and "to" in out and out["from"] > out["to"]:
        raise _spec(field, "from is after to")
    return out


def values_value(raw: Any, field: str) -> list[str]:
    if not isinstance(raw, list) or len(raw) > MAX_DEFAULT_VALUES:
        raise _spec(field, f"a list of up to {MAX_DEFAULT_VALUES} texts")
    out: list[str] = []
    for i, v in enumerate(raw):
        if not isinstance(v, str) or not v or len(v) > MAX_VALUE_CHARS:
            raise _spec(f"{field}[{i}]", f"a text of 1..{MAX_VALUE_CHARS} characters")
        out.append(v)
    return out


def _column(raw: Any, field: str) -> str:
    value = text(raw, field, 120)
    assert value is not None
    return value


def _filter(raw: Any, i: int, seen: set[str]) -> dict[str, Any]:
    f = f"filters[{i}]"
    try:
        d = _obj(raw, f, {"id", "type", "label", "column", "default"}, {"id", "type", "label"})
        fid = d["id"]
        if not isinstance(fid, str) or not _ID.fullmatch(fid):
            raise _spec(f"{f}.id", "lowercase letters, digits, - and _ (max 32)")
        if fid in seen:
            raise _spec(f"{f}.id", "duplicate")
        seen.add(fid)
        if d["type"] not in FILTER_TYPES:
            raise _spec(f"{f}.type", f"one of {FILTER_TYPES}")
        out: dict[str, Any] = {"id": fid, "type": d["type"], "label": text(d["label"], f"{f}.label", MAX_LABEL)}
        if d["type"] == "categorical":
            out["column"] = _column(d.get("column"), f"{f}.column")
            if d.get("default") is not None:
                out["default"] = values_value(d["default"], f"{f}.default")
        else:
            if d.get("column") is not None:
                out["column"] = _column(d["column"], f"{f}.column")
            if d.get("default") is not None:
                out["default"] = date_value(d["default"], f"{f}.default")
        return out
    except SpecError as exc:
        raise SpecError("filter", str(exc), field=exc.params.get("field", f)) from None


def _group_by(raw: Any, f: str) -> dict[str, str]:
    d = _obj(raw, f, {"column", "part"}, {"column"})
    out = {"column": _column(d["column"], f"{f}.column")}
    if d.get("part") is not None:
        if d["part"] not in PARTS:
            raise _spec(f"{f}.part", f"one of {PARTS}")
        out["part"] = d["part"]
    return out


def _num(raw: Any, field: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw != raw or abs(raw) > 1e15:
        raise _spec(field, "a number")
    return float(raw) if not float(raw).is_integer() else int(raw)


def _format_rules(raw: Any, f: str) -> list[dict[str, Any]]:
    """Conditional formatting: ``[{"op", "value", "tone", "column"?}]``; the first rule that matches wins."""
    if not isinstance(raw, list) or len(raw) > MAX_FORMAT_RULES:
        raise _spec(f, f"a list of up to {MAX_FORMAT_RULES} rules")
    out: list[dict[str, Any]] = []
    for i, r in enumerate(raw):
        g = f"{f}[{i}]"
        d = _obj(r, g, {"op", "value", "tone", "column"}, {"op", "value", "tone"})
        if d["op"] not in FORMAT_OPS:
            raise _spec(f"{g}.op", f"one of {FORMAT_OPS}")
        if d["tone"] not in TONES:
            raise _spec(f"{g}.tone", f"one of {TONES}")
        if d["op"] == "between":
            v = d["value"]
            if not isinstance(v, list) or len(v) != 2:
                raise _spec(f"{g}.value", "two numbers [low, high]")
            lo, hi = _num(v[0], f"{g}.value[0]"), _num(v[1], f"{g}.value[1]")
            if lo > hi:
                raise _spec(f"{g}.value", "low is above high")
            value: Any = [lo, hi]
        else:
            value = _num(d["value"], f"{g}.value")
        rule: dict[str, Any] = {"op": d["op"], "value": value, "tone": d["tone"]}
        if d.get("column") is not None:
            rule["column"] = _column(d["column"], f"{g}.column")
        out.append(rule)
    return out


def _options(d: dict[str, Any], out: dict[str, Any], kind: str, f: str, calc_ids: set[str] | None) -> None:
    """Validate and copy the display options of a data panel into ``out``."""
    if d.get("format") is not None:
        out["format"] = _format_rules(d["format"], f"{f}.format")
    if d.get("calc") is not None:
        ids = d["calc"]
        if not isinstance(ids, list) or len(ids) > MAX_PANEL_CALCS or len(set(map(str, ids))) != len(ids):
            raise _spec(f"{f}.calc", f"a list of up to {MAX_PANEL_CALCS} calculation ids")
        for cid in ids:
            if not isinstance(cid, str) or (calc_ids is not None and cid not in calc_ids):
                raise _spec(f"{f}.calc", "names a calculation the dashboard does not define")
        out["calc"] = list(ids)
    if d.get("line_series") is not None:
        if kind != "combo":
            raise _spec(f"{f}.line_series", "only for combo panels")
        ls = d["line_series"]
        if not isinstance(ls, list) or len(ls) > MAX_LINE_SERIES:
            raise _spec(f"{f}.line_series", f"a list of up to {MAX_LINE_SERIES} column names")
        out["line_series"] = [_column(x, f"{f}.line_series") for x in ls]
    if d.get("gauge") is not None:
        if kind != "gauge":
            raise _spec(f"{f}.gauge", "only for gauge panels")
        g = _obj(d["gauge"], f"{f}.gauge", {"min", "max"}, {"max"})
        lo = _num(g.get("min", 0), f"{f}.gauge.min")
        hi = _num(g["max"], f"{f}.gauge.max")
        if hi <= lo:
            raise _spec(f"{f}.gauge.max", "must be above min")
        out["gauge"] = {"min": lo, "max": hi}
    elif kind == "gauge":
        out["gauge"] = {"min": 0, "max": 100}
    if d.get("map_region") is not None:
        if kind != "map":
            raise _spec(f"{f}.map_region", "only for map panels")
        if d["map_region"] not in MAP_REGIONS:
            raise _spec(f"{f}.map_region", f"one of {MAP_REGIONS}")
        out["map_region"] = d["map_region"]
    elif kind == "map":
        out["map_region"] = "world"
    if d.get("on_click") is not None:
        if d["on_click"] not in CLICKS:
            raise _spec(f"{f}.on_click", f"one of {CLICKS}")
        if kind in SINGLE_KINDS or kind in ("table", "scatter"):
            raise _spec(f"{f}.on_click", "this kind has nothing to click")
        out["on_click"] = d["on_click"]
    if d.get("drill") is not None:
        dr = _obj(d["drill"], f"{f}.drill", {"to", "dashboard_id"}, {"to"})
        if dr["to"] not in DRILL_TARGETS:
            raise _spec(f"{f}.drill.to", f"one of {DRILL_TARGETS}")
        clean: dict[str, Any] = {"to": dr["to"]}
        if dr["to"] == "dashboard":
            did = dr.get("dashboard_id")
            if not isinstance(did, str) or not 1 <= len(did) <= DRILL_ID_MAX:
                raise _spec(f"{f}.drill.dashboard_id", "a dashboard id")
            clean["dashboard_id"] = did
        elif dr.get("dashboard_id") is not None:
            raise _spec(f"{f}.drill.dashboard_id", "only when drilling to a dashboard")
        out["drill"] = clean
        out.setdefault("on_click", "drill")
    if d.get("stale_after_hours") is not None:
        out["stale_after_hours"] = _int(d["stale_after_hours"], f"{f}.stale_after_hours", 1, MAX_STALE_HOURS, 24)
    if d.get("mobile") is not None:
        m = _obj(d["mobile"], f"{f}.mobile", {"order", "hide"})
        mob: dict[str, Any] = {}
        if m.get("order") is not None:
            mob["order"] = _int(m["order"], f"{f}.mobile.order", 1, 99, 1)
        if m.get("hide") is not None:
            if not isinstance(m["hide"], bool):
                raise _spec(f"{f}.mobile.hide", "true or false")
            mob["hide"] = m["hide"]
        out["mobile"] = mob


def _semantic_source(raw: Any, f: str) -> dict[str, Any]:
    d = _obj(raw, f, {"model_id", "request"}, {"model_id", "request"})
    mid = d["model_id"]
    if not isinstance(mid, str) or not 1 <= len(mid) <= 64:
        raise _spec(f"{f}.model_id", "a semantic model id")
    req = d["request"]
    if not isinstance(req, dict):
        raise _spec(f"{f}.request", "must be an object")
    if len(json.dumps(req, default=str)) > MAX_PLAN_BYTES:
        raise _spec(f"{f}.request", f"larger than {MAX_PLAN_BYTES} bytes")
    return {"model_id": mid, "request": req}


def _own_source(d: dict[str, Any], out: dict[str, Any], kind: str, f: str) -> bool:
    """A semantic or pivot source: copies it into ``out`` and returns ``True``; ``False`` for the others."""
    has_sem, has_piv = d.get("semantic") is not None, d.get("pivot_id") is not None or d.get("pivot_spec") is not None
    if not (has_sem or has_piv):
        return False
    banned = ("saved_query_id", "kpi_source", "metric", "plan", "group_by", "sort")
    for k in banned:
        if d.get(k) is not None:
            raise _spec(f"{f}.{k}", "not with this kind of source")
    if has_sem:
        if has_piv or d.get("data_source_id") is not None:
            raise _spec(f"{f}.semantic", "a semantic model is the only source of the panel")
        out["semantic"] = _semantic_source(d["semantic"], f"{f}.semantic")
        if d.get("date_column") is not None:
            out["date_column"] = _column(d["date_column"], f"{f}.date_column")
    else:
        pid, psp = d.get("pivot_id"), d.get("pivot_spec")
        if (pid is None) == (psp is None):
            raise _spec(f"{f}.pivot_id", "give a saved pivot or a pivot spec with its data source (not both)")
        if pid is not None:
            if not isinstance(pid, str) or not 1 <= len(pid) <= 64:
                raise _spec(f"{f}.pivot_id", "a saved pivot id")
            if d.get("data_source_id") is not None:
                raise _spec(f"{f}.data_source_id", "a saved pivot already names its data")
            out["pivot_id"] = pid
        else:
            ds = d.get("data_source_id")
            if not isinstance(ds, str) or not 1 <= len(ds) <= 64:
                raise _spec(f"{f}.data_source_id", "required with a pivot spec")
            if not isinstance(psp, dict) or len(json.dumps(psp, default=str)) > MAX_PLAN_BYTES:
                raise _spec(f"{f}.pivot_spec", f"an object of at most {MAX_PLAN_BYTES} bytes")
            out["data_source_id"], out["pivot_spec"] = ds, psp
        if d.get("date_column") is not None:
            out["date_column"] = _column(d["date_column"], f"{f}.date_column")
    out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, 1 if kind in SINGLE_KINDS else DEFAULT_LIMIT)
    return True


def _panel(raw: Any, i: int, seen: set[str], calc_ids: set[str] | None = None) -> dict[str, Any]:
    f = f"panels[{i}]"
    pid = raw.get("id") if isinstance(raw, dict) else None
    label = str(pid)[:32]
    try:
        d = _obj(
            raw,
            f,
            {"id", "kind", "title", "width", "height", "text", *_DATA_KEYS, *_OPTION_KEYS},
            {"id", "kind"},
        )
        if not isinstance(pid, str) or not _ID.fullmatch(pid):
            raise _spec(f"{f}.id", "lowercase letters, digits, - and _ (max 32)")
        if pid in seen:
            raise _spec(f"{f}.id", "duplicate")
        seen.add(pid)
        kind = d["kind"]
        if kind not in KINDS:
            raise _spec(f"{f}.kind", f"one of {KINDS}")
        out: dict[str, Any] = {
            "id": pid,
            "kind": kind,
            "title": text(d.get("title"), f"{f}.title", MAX_TITLE, required=kind != "text") or "",
            "width": _int(d.get("width"), f"{f}.width", 1, 12, 12 if kind == "text" else 6),
            "height": _int(d.get("height"), f"{f}.height", 1, 4, 2),
        }
        if kind == "text":
            banned = [k for k in d if k in _DATA_KEYS or k in _OPTION_KEYS and k != "mobile"]
            if banned:
                raise _spec(f"{f}.{banned[0]}", "a text panel has no data")
            out["text"] = text(d.get("text"), f"{f}.text", MAX_TEXT, multiline=True)
            if d.get("mobile") is not None:
                _options({"mobile": d["mobile"]}, out, kind, f, calc_ids)
            return out
        if d.get("text") is not None:
            raise _spec(f"{f}.text", "only for text panels")
        single_limit = 1 if kind in SINGLE_KINDS else DEFAULT_LIMIT
        sq = d.get("saved_query_id")
        if sq is not None:
            if not isinstance(sq, str) or not 1 <= len(sq) <= 64:
                raise _spec(f"{f}.saved_query_id", "a saved query id")
            for k in ("data_source_id", "metric", "plan", "group_by", "sort", "date_column", "semantic", "pivot_id", "pivot_spec"):
                if d.get(k) is not None:
                    raise _spec(f"{f}.{k}", "not with a saved query")
            out["saved_query_id"] = sq
            out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, single_limit)
            if kind == "pie" and out["limit"] > PIE_MAX:
                raise _spec(f"{f}.limit", f"a pie shows at most {PIE_MAX} slices")
            _options(d, out, kind, f, calc_ids)
            return out
        ks = d.get("kpi_source")
        if ks is not None:
            if kind not in ("kpi", "line", "bar", "gauge", "area"):
                raise _spec(f"{f}.kpi_source", "only for KPI, gauge, line, area and bar panels")
            for k in ("data_source_id", "metric", "plan", "group_by", "sort", "date_column", "semantic", "pivot_id", "pivot_spec"):
                if d.get(k) is not None:
                    raise _spec(f"{f}.{k}", "not with a deployment KPI")
            from pycaret_server.dashboards.query_seam import clean_kpi_source

            try:
                out["kpi_source"] = clean_kpi_source(ks)
            except ValueError as exc:
                raise _spec(f"{f}.kpi_source", str(exc)) from None
            out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, single_limit)
            _options(d, out, kind, f, calc_ids)
            return out
        if _own_source(d, out, kind, f):
            if kind == "retention" and "semantic" in out:
                raise _spec(f"{f}.kind", "a retention panel reads a cohort pivot")
            _options(d, out, kind, f, calc_ids)
            return out
        if kind in PIVOT_KINDS:
            raise _spec(f"{f}.pivot_id", "a retention panel reads a cohort pivot (saved or inline)")
        ds = d.get("data_source_id")
        if not isinstance(ds, str) or not 1 <= len(ds) <= 64:
            raise _spec(f"{f}.data_source_id", "required")
        out["data_source_id"] = ds
        metric, plan = d.get("metric"), d.get("plan")
        if (metric is None) == (plan is None):
            raise _spec(f"{f}.metric", "give a metric or a plan (not both, not neither)")
        if metric is not None:
            if not isinstance(metric, str) or not 1 <= len(metric) <= 48:
                raise _spec(f"{f}.metric", "a metric slug")
            out["metric"] = metric
            if d.get("group_by") is not None:
                out["group_by"] = _group_by(d["group_by"], f"{f}.group_by")
            sort = d.get("sort", "value_desc" if kind in ("bar", "pie", "funnel", "map") else "label_asc")
            if sort not in SORTS:
                raise _spec(f"{f}.sort", f"one of {SORTS}")
            out["sort"] = sort
        else:
            if not isinstance(plan, dict):
                raise _spec(f"{f}.plan", "must be an object")
            if len(json.dumps(plan, default=str)) > MAX_PLAN_BYTES:
                raise _spec(f"{f}.plan", f"larger than {MAX_PLAN_BYTES} bytes")
            for k in ("group_by", "sort"):
                if d.get(k) is not None:
                    raise _spec(f"{f}.{k}", "belongs inside the plan")
            out["plan"] = plan
        out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, single_limit)
        if kind == "pie" and out["limit"] > PIE_MAX:
            raise _spec(f"{f}.limit", f"a pie shows at most {PIE_MAX} slices")
        if d.get("date_column") is not None:
            out["date_column"] = _column(d["date_column"], f"{f}.date_column")
        aggs = plan.get("aggregations") if isinstance(plan, dict) else None
        groups = len(plan.get("group_by") or []) if isinstance(plan, dict) else 0
        grouped = out.get("group_by") is not None or (groups > 0 and bool(aggs))
        aggregated = metric is not None or bool(aggs)
        if kind in SINGLE_KINDS and (not aggregated or grouped):
            raise _spec(f"{f}.kind", "a KPI or gauge needs one calculated value without grouping")
        if kind in GROUPED_KINDS and not grouped:
            raise _spec(f"{f}.kind", "a chart needs a calculation grouped by a column")
        if kind == "heatmap" and not (aggs and groups == 2):
            raise _spec(f"{f}.kind", "a heatmap needs a calculation grouped by exactly two columns (use a plan)")
        _options(d, out, kind, f, calc_ids)
        return out
    except SpecError as exc:
        if exc.kind == "panel":
            raise
        raise SpecError("panel", str(exc), panel=label, field=exc.params.get("field", f)) from None


def _theme(raw: Any) -> dict[str, Any]:
    from pycaret_server.dashboards import themes

    d = _obj(raw, "theme", {"palette", "accent"}, {"palette"})
    if d["palette"] not in themes.THEMES:
        raise _spec("theme.palette", f"one of {tuple(themes.THEMES)}")
    out: dict[str, Any] = {"palette": d["palette"]}
    if d.get("accent") is not None:
        if not isinstance(d["accent"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", d["accent"]):
            raise _spec("theme.accent", "a colour like #2563eb")
        out["accent"] = d["accent"].lower()
    return out


def _calculation(raw: Any, i: int, seen: set[str]) -> dict[str, Any]:
    from pycaret_server.dashboards import calc

    f = f"calculations[{i}]"
    d = _obj(raw, f, {"id", "label", "formula", "decimals", "unit"}, {"id", "label", "formula"})
    cid = d["id"]
    if not isinstance(cid, str) or not _ID.fullmatch(cid):
        raise _spec(f"{f}.id", "lowercase letters, digits, - and _ (max 32)")
    if cid in seen:
        raise _spec(f"{f}.id", "duplicate")
    seen.add(cid)
    out: dict[str, Any] = {
        "id": cid,
        "label": text(d["label"], f"{f}.label", MAX_LABEL),
        "formula": text(d["formula"], f"{f}.formula", calc.MAX_CHARS),
    }
    try:
        calc.check(out["formula"])
    except calc.CalcError as exc:
        raise _spec(f"{f}.formula", str(exc)) from None
    if d.get("decimals") is not None:
        out["decimals"] = _int(d["decimals"], f"{f}.decimals", 0, MAX_DECIMALS, 2)
    if d.get("unit") is not None:
        if d["unit"] not in CALC_UNITS:
            raise _spec(f"{f}.unit", f"one of {CALC_UNITS}")
        out["unit"] = d["unit"]
    return out


def validate(raw: Any) -> dict[str, Any]:
    """The normalised document or :class:`SpecError`."""
    d = _obj(raw, "spec", {"title", "description", "filters", "panels", "theme", "calculations"}, {"title"})
    out: dict[str, Any] = {
        "title": text(d["title"], "title", MAX_TITLE),
        "description": text(d.get("description"), "description", MAX_DESCRIPTION, required=False),
    }
    fl = d.get("filters") or []
    if not isinstance(fl, list):
        raise _spec("filters", "must be a list")
    if len(fl) > MAX_FILTERS:
        raise SpecError("limit", f"filters: at most {MAX_FILTERS}", what="filters", max=MAX_FILTERS)
    seen: set[str] = set()
    out["filters"] = [_filter(x, i, seen) for i, x in enumerate(fl)]
    if sum(1 for x in out["filters"] if x["type"] == "date_range") > 1:
        raise SpecError("filter", "filters: only one date range", field="filters")
    pl = d.get("panels") or []
    if not isinstance(pl, list):
        raise _spec("panels", "must be a list")
    if len(pl) > MAX_PANELS:
        raise SpecError("limit", f"panels: at most {MAX_PANELS}", what="panels", max=MAX_PANELS)
    cl = d.get("calculations") or []
    if not isinstance(cl, list):
        raise _spec("calculations", "must be a list")
    if len(cl) > MAX_CALCULATIONS:
        raise SpecError("limit", f"calculations: at most {MAX_CALCULATIONS}", what="calculations", max=MAX_CALCULATIONS)
    cseen: set[str] = set()
    calcs = [_calculation(c, i, cseen) for i, c in enumerate(cl)]
    if calcs:
        out["calculations"] = calcs
    seen = set()
    out["panels"] = [_panel(p, i, seen, cseen) for i, p in enumerate(pl)]
    if d.get("theme") is not None:
        out["theme"] = _theme(d["theme"])
    return out


def request_filters(raw: Any) -> dict[str, Any]:
    """Validate the ``filters`` of a render request: ``{"date": {...}, "values": {id: [..]}}``."""
    if raw is None:
        return {}
    d = _obj(raw, "filters", {"date", "values", "cross"})
    out: dict[str, Any] = {}
    if d.get("date") is not None:
        out["date"] = date_value(d["date"], "filters.date")
    vals = d.get("values")
    if vals is not None:
        if not isinstance(vals, dict) or len(vals) > MAX_FILTERS:
            raise _spec("filters.values", "an object keyed by filter id")
        out["values"] = {str(k)[:32]: values_value(v, f"filters.values.{str(k)[:32]}") for k, v in vals.items()}
    cross = d.get("cross")
    if cross is not None:
        out["cross"] = cross_value(cross)
    return out


def cross_value(raw: Any) -> dict[str, dict[str, Any]]:
    """Cross-filter selections of a render request: ``{column: {"values": [..], "from": panel id | None}}``."""
    if not isinstance(raw, dict) or len(raw) > MAX_CROSS_COLUMNS:
        raise _spec("filters.cross", f"an object with at most {MAX_CROSS_COLUMNS} columns")
    out: dict[str, dict[str, Any]] = {}
    for col, v in raw.items():
        name = _column(col, "filters.cross")
        d = _obj(v, f"filters.cross.{name[:40]}", {"values", "from"}, {"values"})
        vals = d["values"]
        if not isinstance(vals, list) or not 1 <= len(vals) <= MAX_CROSS_VALUES:
            raise _spec(f"filters.cross.{name[:40]}.values", f"1 to {MAX_CROSS_VALUES} values")
        clean = []
        for x in vals:
            if isinstance(x, bool) or not isinstance(x, str | int | float):
                raise _spec(f"filters.cross.{name[:40]}.values", "text or number values")
            clean.append(str(x)[:MAX_VALUE_CHARS])
        entry: dict[str, Any] = {"values": clean}
        if d.get("from") is not None:
            if not isinstance(d["from"], str) or not _ID.fullmatch(d["from"]):
                raise _spec(f"filters.cross.{name[:40]}.from", "a panel id")
            entry["from"] = d["from"]
        out[name] = entry
    return out
