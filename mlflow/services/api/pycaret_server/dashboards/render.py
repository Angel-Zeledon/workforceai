"""Compute a dashboard: every panel is an Ask-your-data plan run by our own pandas code.

Metric panels become a plan with the ``metric`` aggregation; plan panels are the saved plan. Global
filters are added to each panel's plan as ordinary Ask filters. Nothing here evaluates text as code.
Per-panel failures are reported on the panel (``error``), never as a failed render. One concurrency
slot is held for the whole render, each data source is loaded once and released after its last panel,
and a whole-render deadline turns the remaining panels into coded errors.
"""

from __future__ import annotations

import time
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.api import ask_data as ask_api
from pycaret_server.ask_data import dsl, executor
from pycaret_server.config import get_settings
from pycaret_server.dashboards import calc as calcmod
from pycaret_server.dashboards import charts, query_seam, sources, spec as specmod
from pycaret_server.errors import ApiError
from pycaret_server.metrics import service as metric_service


def _panel_deadline(seconds: float) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "dashboard_panel_deadline",
        f"the dashboard took longer than {seconds:g} seconds; this panel was not computed",
        seconds=seconds,
    )


def _too_many_filters() -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "dashboard_panel_filter_limit",
        "this panel has too many filters once the dashboard filters are added",
        max=dsl.MAX_FILTERS,
    )


def _source_elsewhere() -> ApiError:
    return ApiError(
        status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found"
    )


# ---------------------------------------------------------------- filters


def effective_filters(spec: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    """Merge request values over the defaults; ``{"date": {...}|None, "values": {id: [..]}}``."""
    date_def = next((f for f in spec["filters"] if f["type"] == "date_range"), None)
    date_val = request.get("date")
    if date_val is None and date_def is not None:
        date_val = date_def.get("default")
    values: dict[str, list[str]] = {}
    for f in spec["filters"]:
        if f["type"] != "categorical":
            continue
        v = request.get("values", {}).get(f["id"])
        if v is None:
            v = f.get("default")
        if v:
            values[f["id"]] = v
    return {"date": date_val or None, "date_filter": date_def, "values": values, "cross": dict(request.get("cross") or {})}


def _date_bounds(value: dict[str, Any] | None, today: date) -> tuple[str | None, str | None]:
    """``(from, to_exclusive)`` ISO dates of a date value."""
    if not value:
        return None, None
    if "last_days" in value:
        return (today - timedelta(days=int(value["last_days"]) - 1)).isoformat(), None
    lo = value.get("from")
    hi = value.get("to")
    hi_excl = (date.fromisoformat(hi) + timedelta(days=1)).isoformat() if hi else None
    return lo, hi_excl


def panel_filters(
    panel: dict[str, Any],
    spec: dict[str, Any],
    eff: dict[str, Any],
    kinds: dict[str, str],
    metric_time: str | None,
    today: date,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Ask filters for the global filters of this panel, and the ids skipped (column missing)."""
    out: list[dict[str, Any]] = []
    skipped: list[str] = []
    date_def = eff["date_filter"]
    if eff["date"] and date_def is not None:
        column = date_def.get("column") or panel.get("date_column") or metric_time
        if column is None or kinds.get(column) != "datetime":
            skipped.append(date_def["id"])
        else:
            lo, hi = _date_bounds(eff["date"], today)
            if lo:
                out.append({"column": column, "op": "gte", "value": lo})
            if hi:
                out.append({"column": column, "op": "lt", "value": hi})
    for f in spec["filters"]:
        if f["type"] != "categorical" or f["id"] not in eff["values"]:
            continue
        if kinds.get(f["column"]) != "categorical":
            skipped.append(f["id"])
            continue
        out.append({"column": f["column"], "op": "in", "value": eff["values"][f["id"]]})
    for column, entry in eff.get("cross", {}).items():
        if entry.get("from") == panel["id"]:
            continue
        if kinds.get(column) != "categorical":
            skipped.append(f"cross:{column}")
            continue
        out.append({"column": column, "op": "in", "value": entry["values"]})
    return out, skipped


def saved_query_filters(
    panel: dict[str, Any],
    spec: dict[str, Any],
    eff: dict[str, Any],
    columns: list[str],
    kinds: dict[str, str],
    rows: list[list[Any]],
    today: date,
) -> tuple[list[list[Any]], list[str]]:
    """Global filters on the rows of a saved-query panel; returns the kept rows and the skipped ids.

    The saved query keeps its own SQL and parameters; a global filter applies when the result has
    its column (a date filter needs a date column: the filter's, else the panel's ``date_column``).
    Rows are filtered after the query's row cap, so a filter narrows what the query returned.
    """
    idx = {c: i for i, c in enumerate(columns)}
    keep: list[tuple[int, Any]] = []
    skipped: list[str] = []
    date_def = eff["date_filter"]
    lo = hi = None
    date_i: int | None = None
    if eff["date"] and date_def is not None:
        column = date_def.get("column") or panel.get("date_column")
        if column is None or column not in idx or kinds.get(column) != "date":
            skipped.append(date_def["id"])
        else:
            date_i = idx[column]
            lo, hi = _date_bounds(eff["date"], today)
    for f in spec["filters"]:
        if f["type"] != "categorical" or f["id"] not in eff["values"]:
            continue
        if f["column"] not in idx:
            skipped.append(f["id"])
            continue
        keep.append((idx[f["column"]], set(eff["values"][f["id"]])))
    for column, entry in eff.get("cross", {}).items():
        if entry.get("from") == panel["id"]:
            continue
        if column not in idx:
            skipped.append(f"cross:{column}")
            continue
        keep.append((idx[column], set(entry["values"])))

    def ok(row: list[Any]) -> bool:
        if date_i is not None:
            v = row[date_i]
            day = str(v)[:10] if v is not None else None
            if day is None or (lo and day < lo) or (hi and day >= hi):
                return False
        return all(row[i] is not None and str(row[i]) in allowed for i, allowed in keep)

    if date_i is None and not keep:
        return rows, skipped
    return [r for r in rows if ok(r)], skipped


# ---------------------------------------------------------------- plans


def build_plan(panel: dict[str, Any], extra: list[dict[str, Any]], columns: list[dsl.Column], names: dict[str, str]) -> dict:
    """The validated plan of a panel (raises :class:`dsl.PlanError`)."""
    limit = panel.get("limit", specmod.DEFAULT_LIMIT)
    if "plan" in panel:
        raw = dict(panel["plan"])
        raw["filters"] = list(raw.get("filters") or []) + extra
        if len(raw["filters"]) > dsl.MAX_FILTERS:
            raise _too_many_filters()
        if raw.get("limit") is None:
            raw["limit"] = limit
        return dsl.validate_plan(raw, columns, names)
    agg = {"fn": "metric", "metric": panel["metric"]}
    raw = {"filters": extra, "aggregations": [agg], "limit": limit}
    if len(extra) > dsl.MAX_FILTERS:
        raise _too_many_filters()
    if panel.get("group_by"):
        raw["group_by"] = [dict(panel["group_by"])]
    first = dsl.validate_plan(raw, columns, names)
    if first.get("group_by"):
        label = dsl.group_label(first["group_by"][0])
        value = first["aggregations"][0]["as"]
        sort = panel.get("sort", "value_desc")
        raw["sort"] = [{"by": value, "direction": "asc"}] if sort == "value_asc" else (
            [{"by": label, "direction": "asc"}] if sort == "label_asc" else [{"by": value, "direction": "desc"}]
        )
        return dsl.validate_plan(raw, columns, names)
    return first


def _execute(prepared: executor.Prepared, plan: dict, limits: executor.Limits, catalog: dict[str, Any]) -> dict[str, Any]:
    try:
        return executor.execute(prepared, plan, limits, catalog).as_dict()
    except executor.ExecutionError as exc:
        if exc.kind == "time":
            seconds = exc.params.get("seconds", 0)
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "ask_time_exceeded",
                f"the question took longer than {seconds} seconds",
                seconds=seconds,
            ) from exc
        if exc.kind == "too_large":
            max_mb = get_settings().ask_max_memory_mb
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "ask_data_too_large",
                f"the data is too large to query (limit {max_mb} MB in memory)",
                max_mb=max_mb,
            ) from exc
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ask_query_failed",
            "this question cannot be computed on this data; change a filter or a column",
        ) from exc
    except MemoryError as exc:
        max_mb = get_settings().ask_max_memory_mb
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "ask_data_too_large",
            f"the data is too large to query (limit {max_mb} MB in memory)",
            max_mb=max_mb,
        ) from exc


def _shape(panel: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Turn a result table into what the panel kind shows."""
    return charts.shape(panel, result)


# ---------------------------------------------------------------- render


def _error(exc: ApiError) -> dict[str, Any]:
    return {"code": exc.code, "params": exc.params}


def _calc_error(exc: calcmod.CalcError) -> ApiError:
    if exc.kind == "unknown_column":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_calc_unknown_column",
            f"the calculation {exc.params.get('calc', '')!r} names a column this panel does not have",
            calc=str(exc.params.get("calc", ""))[:32],
            column=str(exc.params.get("column", ""))[:60],
        )
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "dashboard_calc_invalid",
        "this calculation cannot be computed",
    )


def _click_of(panel: dict[str, Any], kinds: dict[str, str] | None, hint: dict[str, Any] | None) -> dict[str, Any] | None:
    """The column a click on this panel selects (``None``: nothing to select, or not a category)."""
    if not panel.get("on_click") and "drill" not in panel:
        return None
    column = None
    if hint:
        column = hint.get("column")
    elif "group_by" in panel and not panel["group_by"].get("part"):
        column = panel["group_by"]["column"]
    elif "plan" in panel:
        g = (panel["plan"].get("group_by") or [None])[0]
        if isinstance(g, dict) and not g.get("part") and not g.get("bins"):
            column = g.get("column")
    if column is None or (kinds is not None and kinds.get(column) not in (None, "categorical")):
        return None
    return {"column": column, "action": panel.get("on_click") or "drill", "drill": panel.get("drill")}


def render(
    db: Session,
    user: Any,
    workspace_id: str,
    spec: dict[str, Any],
    request_values: dict[str, Any],
    *,
    now: datetime | None = None,
    viewer: Any = None,
) -> dict[str, Any]:
    """Run every panel of ``spec``; returns ``{"panels": [...], "filters": {...}, "elapsed_ms": n}``.

    ``viewer`` is the row-security viewer (bi-rls) whose rows the panels show: the signed-in
    user's by default, an embed token's for an embedded dashboard.
    """
    from pycaret_server import bi_security

    if viewer is None:
        viewer = bi_security.viewer_for(db, user, workspace_id)
    settings = get_settings()
    started = time.monotonic()
    clock = now or datetime.now(UTC)
    today = clock.date()
    eff = effective_filters(spec, request_values)
    calcs = {c["id"]: c for c in spec.get("calculations", [])}
    last_use: dict[str, int] = {}
    for i, p in enumerate(spec["panels"]):
        if "data_source_id" in p:
            last_use[p["data_source_id"]] = i
    cache: dict[str, tuple[Any, executor.Prepared, dict[str, Any]] | ApiError] = {}
    out_panels: list[dict[str, Any]] = []
    with ExitStack() as stack:
        slot_held = False

        def hold() -> None:
            nonlocal slot_held
            if not slot_held:
                stack.enter_context(ask_api._slot())  # noqa: SLF001
                slot_held = True

        def load(dsid: str) -> tuple[Any, executor.Prepared, dict[str, Any]]:
            if dsid not in cache:
                hold()
                try:
                    ds = ask_api._data_source(db, user, dsid)  # noqa: SLF001
                    if ds.workspace_id != workspace_id:
                        raise _source_elsewhere()
                    prepared = ask_api._prepare(ds, user, db, viewer)  # noqa: SLF001
                    catalog = metric_service.load_catalog(db, workspace_id, ds.id)
                    cache[dsid] = (ds, prepared, catalog)
                except ApiError as exc:
                    cache[dsid] = exc
            hit = cache[dsid]
            if isinstance(hit, ApiError):
                raise hit
            return hit

        for i, panel in enumerate(spec["panels"]):
            base = {k: panel[k] for k in ("id", "kind", "title", "width", "height") if k in panel}
            if panel.get("mobile"):
                base["mobile"] = panel["mobile"]
            if panel["kind"] == "text":
                out_panels.append({**base, "text": panel["text"], "error": None})
                continue
            res: dict[str, Any] = {**base, "error": None, "skipped_filters": [], "metric": None}
            source_ids_seen: list[str] = []
            try:
                remaining = settings.dashboard_render_seconds - (time.monotonic() - started)
                if remaining <= 0:
                    raise _panel_deadline(settings.dashboard_render_seconds)
                table: dict[str, Any]
                click_hint: dict[str, Any] | None = None
                kinds_for_click: dict[str, str] | None = None
                source_ids: list[str] = []
                if "kpi_source" in panel:
                    kpi_runner = query_seam.get_kpi_runner()
                    if kpi_runner is None:
                        raise ApiError(
                            status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "dashboard_kpi_unavailable",
                            "deployment KPIs are not available on this server",
                        )
                    got = kpi_runner.run(
                        db, user, workspace_id, panel["kpi_source"], series=panel["kind"] not in charts_single()
                    )
                    table = {"columns": got["columns"], "kinds": got["kinds"], "rows": got["rows"]}
                    res["skipped_filters"] = [f["id"] for f in spec["filters"]]
                elif "saved_query_id" in panel:
                    runner = query_seam.get_runner()
                    if runner is None:
                        raise ApiError(
                            status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "dashboard_saved_query_unavailable",
                            "saved queries are not available on this server",
                        )
                    cap = min(panel["limit"], settings.dashboard_panel_max_rows)
                    got = runner.run(db, user, workspace_id, panel["saved_query_id"], limit=cap, viewer=viewer)
                    kept, skipped = saved_query_filters(
                        panel, spec, eff, list(got["columns"]), dict(got["kinds"]), list(got["rows"][:cap]), today
                    )
                    table = {"columns": got["columns"], "kinds": got["kinds"], "rows": kept}
                    res["skipped_filters"] = skipped
                    kinds_for_click = {c: ("categorical" if k in ("text", "categorical") else k) for c, k in dict(got["kinds"]).items()}
                elif "semantic" in panel:
                    hold()
                    got = sources.run_semantic(
                        db, user, workspace_id, panel, spec, eff, eff["cross"], today, _date_bounds,
                        settings.dashboard_panel_max_rows,
                    )
                    table = {k: got[k] for k in ("columns", "kinds", "rows")}
                    res["skipped_filters"] = got["skipped"]
                    res["unit"], res["currency"] = got["unit"], got["currency"]
                    res["matched_rows"] = got["meta"]["matched_rows"]
                    res["semantic_model"] = got["model"]
                    click_hint, source_ids = got["click"], got["data_source_ids"]
                elif "pivot_id" in panel or "pivot_spec" in panel:
                    hold()

                    def extra_for(kinds: dict[str, str], _panel: dict[str, Any] = panel) -> tuple[list, list]:
                        return panel_filters(_panel, spec, eff, kinds, None, today)

                    got = sources.run_pivot(db, user, workspace_id, panel, load, extra_for)
                    table = {k: got[k] for k in ("columns", "kinds", "rows") if k in got}
                    if "heat" in got:
                        table["heat"] = got["heat"]
                    res["skipped_filters"] = got["skipped"]
                    res["matched_rows"] = got["meta"]["matched_rows"]
                    res["input_rows"] = got["meta"]["input_rows"]
                    res["truncated_input"] = got["meta"]["truncated_input"]
                    res["pivot_kind"] = got["pivot_kind"]
                    click_hint, source_ids = got["click"], got["data_source_ids"]
                else:
                    dsid = panel["data_source_id"]
                    _ds, prepared, catalog = load(dsid)
                    kinds = {c.name: c.kind for c in prepared.columns}
                    kinds_for_click = kinds
                    source_ids = [dsid]
                    resolved = catalog.get(panel.get("metric", "")) if "metric" in panel else None
                    if "metric" in panel and resolved is None:
                        raise ApiError(
                            status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "dashboard_metric_unavailable",
                            f"{panel['metric']!r} is not an approved metric of this data source",
                            metric=str(panel["metric"])[:48],
                        )
                    metric_time = (resolved.spec or {}).get("time_column") if resolved is not None else None
                    extra, skipped = panel_filters(panel, spec, eff, kinds, metric_time, today)
                    res["skipped_filters"] = skipped
                    try:
                        plan = build_plan(panel, extra, prepared.columns, {k: v.name for k, v in catalog.items()})
                    except dsl.PlanError as exc:
                        raise ask_api._plan_api_error(exc) from exc  # noqa: SLF001
                    limits = ask_api._limits(user)  # noqa: SLF001
                    limits.time_limit_s = max(0.1, min(limits.time_limit_s, remaining))
                    limits.max_result_rows = settings.dashboard_panel_max_rows
                    result = _execute(prepared, plan, limits, catalog)
                    table = {k: result[k] for k in ("columns", "kinds", "rows")}
                    res["matched_rows"] = result["matched_rows"]
                    res["input_rows"] = result["input_rows"]
                    res["truncated_input"] = result["truncated_input"]
                    if resolved is not None:
                        res["metric"] = {"slug": resolved.slug, "name": resolved.name, "version": resolved.version}
                        res["unit"] = resolved.spec.get("unit")
                        res["currency"] = resolved.spec.get("currency")
                # Calculated fields, then the shape of the kind, then tones.
                if panel.get("calc"):
                    try:
                        cols, kinds_c, rows_c, _facts = calcmod.add_columns(
                            [calcs[c] for c in panel["calc"]], table["columns"], table["kinds"], table["rows"]
                        )
                    except calcmod.CalcError as exc:
                        raise _calc_error(exc) from exc
                    table = {**table, "columns": cols, "kinds": kinds_c, "rows": rows_c}
                shaped = _shape(panel, table)
                res.update(shaped)
                charts.add_tones(panel, res)
                click = _click_of(panel, kinds_for_click, click_hint)
                if click is not None:
                    res["click"] = click
                source_ids_seen = list(source_ids)
                fresh = sources.freshness(db, source_ids, clock, panel.get("stale_after_hours"))
                if fresh is not None:
                    res["freshness"] = fresh
            except ApiError as exc:
                res["error"] = _error(exc)
            out_panels.append(res)
            for ds_id in set(source_ids_seen) | ({panel["data_source_id"]} if "data_source_id" in panel else set()):
                if last_use.get(ds_id, -1) <= i:
                    cache.pop(ds_id, None)
    return {
        "panels": out_panels,
        "filters": {
            "date": eff["date"],
            "values": eff["values"],
            "cross": eff["cross"],
        },
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }


def charts_single() -> tuple[str, ...]:
    return specmod.SINGLE_KINDS
