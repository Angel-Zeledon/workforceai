"""Dashboards in the database: create, edit (a new version per save), restore, archive, deep validation, share payload."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.api import ask_data as ask_api
from pycaret_server.ask_data import dsl
from pycaret_server.config import get_settings
from pycaret_server.dashboards import render as renderer
from pycaret_server.db import Dashboard, DashboardVersion, User
from pycaret_server.errors import ApiError
from pycaret_server.metrics import service as metric_service


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def get_active(db: Session, dashboard_id: str) -> Dashboard | None:
    d = db.get(Dashboard, dashboard_id)
    return d if d is not None and d.archived_at is None else None


def active_dashboards(db: Session, workspace_id: str) -> list[Dashboard]:
    return list(
        db.scalars(
            select(Dashboard)
            .where(Dashboard.workspace_id == workspace_id, Dashboard.archived_at.is_(None))
            .order_by(Dashboard.name, Dashboard.id)
        )
    )


def version_row(db: Session, dashboard_id: str, version: int) -> DashboardVersion | None:
    return db.scalar(
        select(DashboardVersion).where(
            DashboardVersion.dashboard_id == dashboard_id, DashboardVersion.version == version
        )
    )


def versions_of(db: Session, dashboard_id: str) -> list[DashboardVersion]:
    return list(
        db.scalars(
            select(DashboardVersion)
            .where(DashboardVersion.dashboard_id == dashboard_id)
            .order_by(DashboardVersion.version.desc())
        )
    )


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    real = {i for i in ids if i}
    if not real:
        return {}
    rows = db.execute(select(User.id, User.display_name, User.email).where(User.id.in_(real))).all()
    return {r[0]: (r[1] or r[2].split("@")[0]) for r in rows}


def serialise(db: Session, d: Dashboard, *, spec: dict[str, Any] | None = None, detail: bool = False) -> dict[str, Any]:
    cur = version_row(db, d.id, d.current_version)
    body = spec if spec is not None else (cur.spec if cur else None)
    names = _names(db, {d.created_by, cur.created_by if cur else None})
    out: dict[str, Any] = {
        "id": d.id,
        "workspace_id": d.workspace_id,
        "name": d.name,
        "current_version": d.current_version,
        "created_by": names.get(d.created_by or ""),
        "created_at": _iso(d.created_at),
        "updated_at": _iso(d.updated_at),
        "panel_count": len((body or {}).get("panels", [])),
    }
    if detail:
        out["spec"] = body
        out["note"] = cur.note if cur else None
    return out


def serialise_version(v: DashboardVersion, names: dict[str, str]) -> dict[str, Any]:
    return {
        "version": v.version,
        "note": v.note,
        "created_at": _iso(v.created_at),
        "created_by": names.get(v.created_by or ""),
        "panel_count": len(v.spec.get("panels", [])),
    }


def _prune(db: Session, d: Dashboard) -> None:
    keep = get_settings().dashboard_versions_keep
    floor = d.current_version - keep
    if floor > 0:
        db.execute(
            delete(DashboardVersion).where(
                DashboardVersion.dashboard_id == d.id, DashboardVersion.version <= floor
            )
        )


def create(db: Session, workspace_id: str, user_id: str, spec: dict[str, Any], note: str | None) -> Dashboard:
    d = Dashboard(workspace_id=workspace_id, name=spec["title"], created_by=user_id, current_version=1)
    db.add(d)
    db.flush()
    db.add(DashboardVersion(dashboard_id=d.id, version=1, spec=spec, note=note, created_by=user_id))
    return d


def add_version(db: Session, d: Dashboard, user_id: str, spec: dict[str, Any], note: str | None) -> DashboardVersion:
    """Append ``spec`` as the next version and make it current."""
    top = db.scalar(select(func.max(DashboardVersion.version)).where(DashboardVersion.dashboard_id == d.id)) or 0
    v = DashboardVersion(dashboard_id=d.id, version=top + 1, spec=spec, note=note, created_by=user_id)
    db.add(v)
    d.current_version = top + 1
    d.name = spec["title"]
    db.flush()
    _prune(db, d)
    return v


# ----------------------------------------------------------- deep validation


def _require_visible_sources(db: Session, user: Any, spec: dict[str, Any]) -> None:
    """A panel may only read a dataset or saved query the author can see (restricted items are not probed)."""
    from pycaret_server.perms import service as perms

    for panel in spec["panels"]:
        for kind, key in (("data_source", "data_source_id"), ("query", "saved_query_id")):
            rid = panel.get(key)
            if not isinstance(rid, str):
                continue
            try:
                perms.require_viewer_of(db, user, kind, rid)
            except ApiError as exc:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "dashboard_source_invalid",
                    f"the data source of panel {panel['id']!r} is not available in this workspace",
                    panel=panel["id"],
                ) from exc


def deep_validate(db: Session, user: Any, workspace_id: str, spec: dict[str, Any]) -> None:
    """Check every data panel against its real data source (raises :class:`ApiError`)."""
    seen: dict[str, tuple[list[dsl.Column], dict[str, str]]] = {}
    _require_visible_sources(db, user, spec)
    for panel in spec["panels"]:
        if panel["kind"] == "text" or "saved_query_id" in panel or "kpi_source" in panel:
            continue
        pid = panel["id"]
        dsid = panel["data_source_id"]
        if dsid not in seen:
            try:
                ds = ask_api._data_source(db, user, dsid)  # noqa: SLF001
            except ApiError:
                ds = None
            if ds is None or ds.workspace_id != workspace_id:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "dashboard_source_invalid",
                    f"the data source of panel {pid!r} is not available in this workspace",
                    panel=pid,
                )
            facts = ask_api._schema(ds, user, db, ask_api._viewer(db, user, ds))  # noqa: SLF001
            columns = [dsl.Column(f["name"], f["kind"]) for f in facts["columns"]]
            catalog = metric_service.load_catalog(db, workspace_id, ds.id)
            seen[dsid] = (columns, {k: v.name for k, v in catalog.items()})
        columns, names = seen[dsid]
        try:
            renderer.build_plan(panel, [], columns, names)
        except dsl.PlanError as exc:
            if exc.kind == "unknown_metric":
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "dashboard_metric_unknown",
                    f"panel {pid!r} uses a metric that is not approved on this data source",
                    panel=pid,
                    metric=str(exc.params.get("metric", ""))[:48],
                ) from exc
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "dashboard_plan_invalid",
                f"the query of panel {pid!r} is not valid at {str(exc.params.get('path', ''))[:80]}",
                panel=pid,
                path=str(exc.params.get("path", ""))[:80],
            ) from exc


# ------------------------------------------------------------- share payload

PAYLOAD_PANEL_KEYS = (
    "kind", "title", "width", "height", "text", "columns", "kinds", "rows", "x", "series", "value", "label", "unit", "currency",
)


def public_payload(spec: dict[str, Any], rendered: dict[str, Any]) -> dict[str, Any]:
    """The frozen, allowlisted content of a public link: no ids, no sources, no metric slugs."""
    panels = []
    for p in rendered["panels"]:
        item = {k: p[k] for k in PAYLOAD_PANEL_KEYS if k in p}
        item["failed"] = p.get("error") is not None
        if item["failed"]:
            for k in ("columns", "kinds", "rows", "x", "series", "value"):
                item.pop(k, None)
        panels.append(item)
    applied = []
    flt = rendered["filters"]
    for f in spec["filters"]:
        if f["type"] == "date_range" and flt.get("date"):
            applied.append({"label": f["label"], "value": flt["date"]})
        elif f["type"] == "categorical" and f["id"] in flt.get("values", {}):
            applied.append({"label": f["label"], "value": flt["values"][f["id"]]})
    return {
        "title": spec["title"],
        "description": spec.get("description"),
        "panels": panels,
        "filters": applied,
        "generated_at": datetime.now(UTC).isoformat(),
    }
