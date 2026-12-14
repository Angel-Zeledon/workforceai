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
KINDS = ("kpi", "table", "bar", "line", "pie", "text")
DATA_KINDS = ("kpi", "table", "bar", "line", "pie")
FILTER_TYPES = ("date_range", "categorical")
SORTS = ("value_desc", "value_asc", "label_asc")
PIE_MAX = 12
DEFAULT_LIMIT = 12
MAX_PANEL_LIMIT = 100
PARTS = ("year", "quarter", "month", "day", "weekday", "hour")
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
_DATA_KEYS = ("data_source_id", "saved_query_id", "metric", "plan", "group_by", "sort", "limit", "date_column", "kpi_source")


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


def _panel(raw: Any, i: int, seen: set[str]) -> dict[str, Any]:
    f = f"panels[{i}]"
    pid = raw.get("id") if isinstance(raw, dict) else None
    label = str(pid)[:32]
    try:
        d = _obj(
            raw,
            f,
            {"id", "kind", "title", "width", "height", "text", *_DATA_KEYS},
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
            banned = [k for k in d if k in _DATA_KEYS]
            if banned:
                raise _spec(f"{f}.{banned[0]}", "a text panel has no data")
            out["text"] = text(d.get("text"), f"{f}.text", MAX_TEXT, multiline=True)
            return out
        if d.get("text") is not None:
            raise _spec(f"{f}.text", "only for text panels")
        sq = d.get("saved_query_id")
        if sq is not None:
            if not isinstance(sq, str) or not 1 <= len(sq) <= 64:
                raise _spec(f"{f}.saved_query_id", "a saved query id")
            for k in ("data_source_id", "metric", "plan", "group_by", "sort", "date_column"):
                if d.get(k) is not None:
                    raise _spec(f"{f}.{k}", "not with a saved query")
            out["saved_query_id"] = sq
            out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, 1 if kind == "kpi" else DEFAULT_LIMIT)
            if kind == "pie" and out["limit"] > PIE_MAX:
                raise _spec(f"{f}.limit", f"a pie shows at most {PIE_MAX} slices")
            return out
        ks = d.get("kpi_source")
        if ks is not None:
            if kind not in ("kpi", "line", "bar"):
                raise _spec(f"{f}.kpi_source", "only for KPI, line and bar panels")
            for k in ("data_source_id", "metric", "plan", "group_by", "sort", "date_column"):
                if d.get(k) is not None:
                    raise _spec(f"{f}.{k}", "not with a deployment KPI")
            from pycaret_server.dashboards.query_seam import clean_kpi_source

            try:
                out["kpi_source"] = clean_kpi_source(ks)
            except ValueError as exc:
                raise _spec(f"{f}.kpi_source", str(exc)) from None
            out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, 1 if kind == "kpi" else DEFAULT_LIMIT)
            return out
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
            sort = d.get("sort", "value_desc" if kind in ("bar", "pie") else "label_asc")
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
        default_limit = 1 if kind == "kpi" else DEFAULT_LIMIT
        out["limit"] = _int(d.get("limit"), f"{f}.limit", 1, MAX_PANEL_LIMIT, default_limit)
        if kind == "pie" and out["limit"] > PIE_MAX:
            raise _spec(f"{f}.limit", f"a pie shows at most {PIE_MAX} slices")
        if d.get("date_column") is not None:
            out["date_column"] = _column(d["date_column"], f"{f}.date_column")
        aggs = plan.get("aggregations") if isinstance(plan, dict) else None
        grouped = out.get("group_by") is not None or (
            isinstance(plan, dict) and bool(plan.get("group_by")) and bool(aggs)
        )
        aggregated = metric is not None or bool(aggs)
        if kind == "kpi" and (not aggregated or grouped):
            raise _spec(f"{f}.kind", "a KPI needs one calculated value without grouping")
        if kind in ("bar", "line", "pie") and not grouped:
            raise _spec(f"{f}.kind", "a chart needs a calculation grouped by a column")
        return out
    except SpecError as exc:
        if exc.kind == "panel":
            raise
        raise SpecError("panel", str(exc), panel=label, field=exc.params.get("field", f)) from None


def validate(raw: Any) -> dict[str, Any]:
    """The normalised document or :class:`SpecError`."""
    d = _obj(raw, "spec", {"title", "description", "filters", "panels"}, {"title"})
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
    seen = set()
    out["panels"] = [_panel(p, i, seen) for i, p in enumerate(pl)]
    return out


def request_filters(raw: Any) -> dict[str, Any]:
    """Validate the ``filters`` of a render request: ``{"date": {...}, "values": {id: [..]}}``."""
    if raw is None:
        return {}
    d = _obj(raw, "filters", {"date", "values"})
    out: dict[str, Any] = {}
    if d.get("date") is not None:
        out["date"] = date_value(d["date"], "filters.date")
    vals = d.get("values")
    if vals is not None:
        if not isinstance(vals, dict) or len(vals) > MAX_FILTERS:
            raise _spec("filters.values", "an object keyed by filter id")
        out["values"] = {str(k)[:32]: values_value(v, f"filters.values.{str(k)[:32]}") for k, v in vals.items()}
    return out
