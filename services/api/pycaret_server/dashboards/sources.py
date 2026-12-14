"""Panel sources beyond a data source plan: semantic models and pivots, plus freshness and click metadata.

Every function runs inside the render's Ask concurrency slot (the caller holds it). Global and cross
filters reach these sources the same way they reach a plan: as filters on columns that exist.
"""

from __future__ import annotations

import copy
import dataclasses
from datetime import datetime
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError

MAX_SEMANTIC_FILTERS = 12


def _semantic_missing() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "semantic_not_found", "semantic model not found")


def _pivot_missing() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "pivot_not_found", "pivot not found")


# ----------------------------------------------------------------- semantic


def _entity_columns(spec: dict[str, Any]) -> list[tuple[str, str, str]]:
    """``(entity key, column, role)`` of every visible column of the model."""
    return [
        (e["key"], c["name"], c["role"])
        for e in spec["entities"]
        for c in e["columns"]
        if not c.get("hidden")
    ]


def _find_column(
    spec: dict[str, Any], name: str, roles: tuple[str, ...], prefer: list[str]
) -> tuple[str, str] | None:
    """Entity and column for ``name`` (``entity.column`` or a bare name): requested entities first."""
    cols = _entity_columns(spec)
    if "." in name:
        ent, col = name.split(".", 1)
        return (ent, col) if any(e == ent and c == col and r in roles for e, c, r in cols) else None
    hits = [(e, c) for e, c, r in cols if c == name and r in roles]
    for ent in prefer:
        for e, c in hits:
            if e == ent:
                return e, c
    return hits[0] if hits else None


def semantic_request(
    panel: dict[str, Any],
    model_spec: dict[str, Any],
    spec: dict[str, Any],
    eff: dict[str, Any],
    cross: dict[str, dict[str, Any]],
    today: Any,
    date_bounds: Any,
    max_rows: int,
) -> tuple[dict[str, Any], list[str]]:
    """The model request of a panel with the dashboard's filters added, and the filter ids it could not use."""
    req = copy.deepcopy(panel["semantic"]["request"])
    filters = list(req.get("filters") or [])
    skipped: list[str] = []
    prefer = [d.get("entity") for d in (req.get("dimensions") or []) if isinstance(d, dict) and d.get("entity")]
    date_def = eff["date_filter"]
    if eff["date"] and date_def is not None:
        name = date_def.get("column") or panel.get("date_column")
        hit = _find_column(model_spec, name, ("date",), prefer) if name else None
        if hit is None:
            skipped.append(date_def["id"])
        else:
            lo, hi = date_bounds(eff["date"], today)
            if lo:
                filters.append({"entity": hit[0], "column": hit[1], "op": "gte", "value": lo})
            if hi:
                filters.append({"entity": hit[0], "column": hit[1], "op": "lt", "value": hi})
    for f in spec["filters"]:
        if f["type"] != "categorical" or f["id"] not in eff["values"]:
            continue
        hit = _find_column(model_spec, f["column"], ("dimension",), prefer)
        if hit is None:
            skipped.append(f["id"])
        else:
            filters.append({"entity": hit[0], "column": hit[1], "op": "in", "value": eff["values"][f["id"]]})
    for col, entry in cross.items():
        if entry.get("from") == panel["id"]:
            continue
        hit = _find_column(model_spec, col, ("dimension",), prefer)
        if hit is None:
            skipped.append(f"cross:{col}")
        else:
            filters.append({"entity": hit[0], "column": hit[1], "op": "in", "value": entry["values"]})
    if len(filters) > MAX_SEMANTIC_FILTERS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_panel_filter_limit",
            "this panel has too many filters once the dashboard filters are added",
            max=MAX_SEMANTIC_FILTERS,
        )
    if filters:
        req["filters"] = filters
    req["limit"] = min(int(req.get("limit") or panel["limit"]), max_rows)
    return req, skipped


def run_semantic(
    db: Session,
    user: Any,
    workspace_id: str,
    panel: dict[str, Any],
    spec: dict[str, Any],
    eff: dict[str, Any],
    cross: dict[str, dict[str, Any]],
    today: Any,
    date_bounds: Any,
    max_rows: int,
) -> dict[str, Any]:
    from pycaret_server.api.semantic import _fail
    from pycaret_server.semantic import service as sem
    from pycaret_server.semantic.spec import SemanticError

    src = panel["semantic"]
    m = sem.get_active(db, workspace_id, src["model_id"])
    if m is None:
        raise _semantic_missing()
    version = sem.version(db, m)
    if version is None:
        raise _semantic_missing()
    req, skipped = semantic_request(panel, version.spec, spec, eff, cross, today, date_bounds, max_rows)
    try:
        got = sem.run_query(db, user, m, req, None, hold_slot=False)
    except SemanticError as exc:
        raise _fail(exc) from exc
    labels: list[str] = []
    kinds: dict[str, str] = {}
    for c in got["columns"]:
        name = str(c["label"])[:80]
        while name in labels:
            name += " *"
        labels.append(name)
        kinds[name] = "numeric" if c["role"] == "measure" else "categorical"
    first_measure = next((c for c in got["columns"] if c["role"] == "measure"), None)
    first_dim = next((c for c in got["columns"] if c["role"] == "dimension"), None)
    return {
        "columns": labels,
        "kinds": kinds,
        "rows": got["rows"],
        "skipped": skipped,
        "unit": first_measure.get("unit") if first_measure else None,
        "currency": first_measure.get("currency") if first_measure else None,
        "click": ({"column": first_dim["key"].split(".", 1)[-1], "entity": first_dim["entity"]} if first_dim else None),
        "data_source_ids": sorted({e["data_source_id"] for e in version.spec["entities"]}),
        "meta": {"matched_rows": got["row_count"], "truncated": got["truncated"]},
        "model": {"id": m.id, "name": m.name, "version": version.version},
    }


# ----------------------------------------------------------------- pivot


def pivot_table(result: dict[str, Any]) -> dict[str, Any]:
    """A pivot result as a flat table (``columns / kinds / rows``) and, for a cohort, a ``heat`` matrix."""
    kind = result["kind"]
    rows = result["rows"]
    if kind == "funnel":
        names = [lf["measure"] for lf in result["leaves"]]
        cols = [result["row_dims"][0]["label"]] + names
        data = [[r["keys"][0], *r["cells"]] for r in rows if r["type"] == "data"]
        return {"columns": cols, "kinds": {c: ("numeric" if i else "categorical") for i, c in enumerate(cols)}, "rows": data}
    if kind == "cohort":
        sizes = [r for r in rows if r["type"] == "data"]
        periods = [str(i) for i in range(len(sizes[0]["cells"]) - 1)] if sizes else []
        cols = [result["row_dims"][0]["label"], "size", *periods]
        data = [[r["keys"][0], *r["cells"]] for r in sizes]
        heat = {
            "x_label": "period",
            "y_label": cols[0],
            "value_label": result["measures"][0]["alias"],
            "xs": periods,
            "ys": [r["keys"][0] for r in sizes][:40],
            "values": [r["cells"][1:] for r in sizes][:40],
            "percent": bool(result["measures"][0].get("percent")),
            "truncated": len(sizes) > 40,
        }
        return {
            "columns": cols,
            "kinds": {c: ("numeric" if i else "categorical") for i, c in enumerate(cols)},
            "rows": data,
            "heat": heat,
        }
    chart = result["chart"]
    label = " / ".join(d["label"] for d in result["row_dims"]) or "All"
    names = [s["name"] for s in chart["series"]]
    cols = [label]
    for n in names:
        name = n
        while name in cols:
            name += " *"
        cols.append(name)
    data = [[x, *[s["values"][i] for s in chart["series"]]] for i, x in enumerate(chart["x"])]
    return {"columns": cols, "kinds": {c: ("numeric" if i else "categorical") for i, c in enumerate(cols)}, "rows": data}


def run_pivot(
    db: Session,
    user: Any,
    workspace_id: str,
    panel: dict[str, Any],
    load: Any,
    extra_filters: Any,
) -> dict[str, Any]:
    """Run a saved or inline pivot with the panel's filters appended. ``load(data_source_id)`` returns ``(ds, prepared, catalog)``."""
    from pycaret_server.api import pivot as pivot_api
    from pycaret_server.pivot import engine, service as piv_service, spec as pivspec
    from pycaret_server.pivot.models import SavedPivot

    if "pivot_id" in panel:
        saved = db.get(SavedPivot, panel["pivot_id"])
        if saved is None or saved.workspace_id != workspace_id:
            raise _pivot_missing()
        dsid, raw = saved.data_source_id, copy.deepcopy(saved.spec)
    else:
        dsid, raw = panel["data_source_id"], copy.deepcopy(panel["pivot_spec"])
    ds, prepared, catalog = load(dsid)
    kinds = {c.name: c.kind for c in prepared.columns}
    extra, skipped = extra_filters(kinds)
    raw["filters"] = list(raw.get("filters") or []) + extra
    rows_cap = piv_service.row_cap(db, ds.workspace_id)
    if rows_cap and len(prepared.df) > rows_cap:
        prepared = dataclasses.replace(prepared, df=prepared.df.iloc[:rows_cap], truncated=True)
    try:
        pspec = pivspec.validate_spec(raw, prepared.columns, {k: v.name for k, v in catalog.items()})
    except pivspec.SpecError as exc:
        raise pivot_api._spec_api_error(exc) from exc  # noqa: SLF001
    try:
        result = engine.execute(prepared, pspec, piv_service.run_limits(db, ds.workspace_id), catalog)
    except engine.PivotError as exc:
        raise pivot_api._run_error(exc) from exc  # noqa: SLF001
    table = pivot_table(result)
    first_row = (result.get("row_dims") or [None])[0]
    click = None
    if first_row and kinds.get(first_row.get("column")) == "categorical" and result["kind"] in ("pivot", "segment_compare"):
        click = {"column": first_row["column"]}
    return {
        **table,
        "skipped": skipped,
        "click": click,
        "data_source_ids": [ds.id],
        "meta": result["meta"],
        "pivot_kind": result["kind"],
    }


# ----------------------------------------------------------------- freshness


def _aware(v: datetime | None) -> datetime | None:
    if v is None:
        return None
    from datetime import UTC

    return v if v.tzinfo else v.replace(tzinfo=UTC)


def freshness(db: Session, ds_ids: list[str], now: datetime, stale_after_hours: int | None) -> dict[str, Any] | None:
    """When the data behind a panel was last refreshed and whether that is too old.

    ``stale`` is ``None`` when neither the panel (``stale_after_hours``) nor a source (``config.freshness_sla_hours``)
    sets a limit. A source whose last scheduled refresh failed is flagged ``refresh_failed`` whatever its age.
    """
    from pycaret_server.db import DataSource

    as_of: datetime | None = None
    limit = stale_after_hours
    failed = False
    for did in ds_ids:
        ds = db.get(DataSource, did)
        if ds is None:
            continue
        t = _aware(ds.last_refresh_at) or _aware(getattr(ds, "created_at", None))
        if t is not None and (as_of is None or t < as_of):
            as_of = t
        sla = (ds.config or {}).get("freshness_sla_hours")
        if limit is None and isinstance(sla, int | float) and not isinstance(sla, bool) and sla > 0:
            limit = float(sla)
        elif isinstance(sla, int | float) and not isinstance(sla, bool) and sla > 0 and stale_after_hours is None:
            limit = min(limit, float(sla))
        failed = failed or ds.last_refresh_status == "error"
    if as_of is None:
        return None
    hours = max(0.0, (now - as_of).total_seconds() / 3600)
    return {
        "as_of": as_of.isoformat(),
        "age_hours": round(hours, 1),
        "limit_hours": limit,
        "stale": (hours > limit) if limit is not None else None,
        "refresh_failed": failed,
    }
