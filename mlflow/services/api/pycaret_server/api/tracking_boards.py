"""Dashboards of panels and threshold alerts on the metrics of tracked runs.

Routes under ``/api/v1`` (tag ``tracking-boards``):

  GET    /workspaces/{ws}/tracking/dashboards           list (``?project_id=``)
  POST   /workspaces/{ws}/tracking/dashboards           create in a project
  GET    /tracking/dashboards/{id}                      layout and panels
  PUT    /tracking/dashboards/{id}                      rename / replace the panels
  DELETE /tracking/dashboards/{id}
  GET    /tracking/dashboards/{id}/data                 live numbers of every panel (only readable runs)

  GET    /workspaces/{ws}/tracking/alert-rules          threshold rules on run metrics
  POST   /workspaces/{ws}/tracking/alert-rules
  PATCH  /tracking/alert-rules/{id}                     DELETE the same path
  GET    /workspaces/{ws}/tracking/alert-events         breaches (open or resolved), newest first

Members read; writing needs a project editor (dashboards) or a workspace writer (alert rules).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import require_project_role, require_workspace_writer
from pycaret_server.api.tracking import _reads, _writes
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Experiment,
    Project,
    TrackingAlertEvent,
    TrackingAlertRule,
    TrackingDashboard,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.tracking import alerts
from pycaret_server.tracking import dashboards as dash
from pycaret_server.tracking import service as svc

router = APIRouter(tags=["tracking-boards"])
Db = Annotated[Session, Depends(get_db)]
_DEMO = demo.Limit("run_boards", "Dashboards and alerts are not available in the demo.")


def _iso(dt: Any) -> str | None:
    if dt is None:
        return None
    from datetime import UTC

    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


# ------------------------------------------------------------------ dashboards


class DashboardCreate(BaseModel):
    project_id: str = Field(max_length=64)
    name: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=500)
    panels: list[dict[str, Any]] = Field(default_factory=list)


class DashboardSave(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    panels: list[dict[str, Any]] | None = None


def _dash_view(d: TrackingDashboard, *, panels: bool = True) -> dict[str, Any]:
    out = {
        "id": d.id,
        "workspace_id": d.workspace_id,
        "project_id": d.project_id,
        "name": d.name,
        "description": d.description,
        "panel_count": len(d.panels or []),
        "created_by": d.created_by,
        "updated_by": d.updated_by,
        "created_at": _iso(d.created_at),
        "updated_at": _iso(d.updated_at),
    }
    if panels:
        out["panels"] = d.panels or []
    return out


def _dash(db: Session, user: Any, dashboard_id: str, role: str) -> TrackingDashboard:
    d = db.get(TrackingDashboard, dashboard_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_dashboard_not_found", "dashboard not found")
    require_project_role(db, user, d.project_id, role, not_found="dashboard not found")  # type: ignore[arg-type]
    if role != "viewer":
        if demo.is_demo(user):
            raise demo.restricted(_DEMO)
        require_workspace_writer(user, db, d.workspace_id)
    return d


@router.get("/workspaces/{workspace_id}/tracking/dashboards", summary="List the dashboards of a workspace")
def list_dashboards(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    project_id: Annotated[str | None, Query(description="Only dashboards of this project.")] = None,
) -> list[dict[str, Any]]:
    """Dashboards of the projects the caller can see, newest update first (no panels)."""
    _reads(request, user)
    _require_access(user, db, workspace_id)
    q = select(TrackingDashboard).where(TrackingDashboard.workspace_id == workspace_id)
    if project_id:
        q = q.where(TrackingDashboard.project_id == project_id)
    out = []
    for d in db.scalars(q.order_by(TrackingDashboard.updated_at.desc()).limit(500)):
        try:
            require_project_role(db, user, d.project_id, "viewer")
        except ApiError:
            continue
        out.append(_dash_view(d, panels=False))
    return out


@router.post(
    "/workspaces/{workspace_id}/tracking/dashboards",
    status_code=status.HTTP_201_CREATED,
    summary="Create a dashboard in a project",
)
def create_dashboard(
    workspace_id: str, body: DashboardCreate, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """The panels are validated one by one; the name is unique inside the project."""
    _require_access(user, db, workspace_id)
    if demo.is_demo(user):
        raise demo.restricted(_DEMO)
    require_workspace_writer(user, db, workspace_id)
    _writes(request, user)
    proj = require_project_role(db, user, body.project_id, "editor")
    if proj.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    s = get_settings()
    name = dash.clean_name(body.name)
    panels = dash.parse_panels(body.panels, s.tracking_max_dashboard_panels)
    svc.check_workspace_cap(
        db,
        workspace_id,
        "dashboards",
        s.tracking_max_dashboards_per_project,
        select(func.count()).select_from(TrackingDashboard).where(TrackingDashboard.project_id == proj.id),
    )
    d = TrackingDashboard(
        workspace_id=workspace_id,
        project_id=proj.id,
        name=name,
        description=(body.description or None),
        panels=panels,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(d)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _name_taken() from None
    return _dash_view(d)


def _name_taken() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT, "tracking_dashboard_name_taken", "this project already has a dashboard with that name"
    )


@router.get("/tracking/dashboards/{dashboard_id}", summary="One dashboard with its panels")
def get_dashboard(dashboard_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _reads(request, user)
    return _dash_view(_dash(db, user, dashboard_id, "viewer"))


@router.put("/tracking/dashboards/{dashboard_id}", summary="Save a dashboard (name, description, panels)")
def save_dashboard(
    dashboard_id: str, body: DashboardSave, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    d = _dash(db, user, dashboard_id, "editor")
    _writes(request, user)
    if body.name is not None:
        d.name = dash.clean_name(body.name)
    if body.description is not None:
        d.description = body.description or None
    if body.panels is not None:
        d.panels = dash.parse_panels(body.panels, get_settings().tracking_max_dashboard_panels)
    d.updated_by = user.id
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _name_taken() from None
    return _dash_view(d)


@router.delete(
    "/tracking/dashboards/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a dashboard"
)
def delete_dashboard(dashboard_id: str, request: Request, user: CurrentUser, db: Db) -> None:
    d = _dash(db, user, dashboard_id, "editor")
    _writes(request, user)
    db.delete(d)
    db.commit()


@router.get("/tracking/dashboards/{dashboard_id}/data", summary="Live numbers of every panel")
def dashboard_data(dashboard_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Per panel id: the series, points, bars, rows or media entries to draw. Runs the caller cannot read are left out."""
    _reads(request, user)
    d = _dash(db, user, dashboard_id, "viewer")
    return {"panels": {p["id"]: dash.panel_data(db, user, p) for p in (d.panels or [])}}


# ------------------------------------------------------------------ alert rules


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    metric_key: str = Field(min_length=1, max_length=250)
    op: str = Field(description="gt, gte, lt or lte")
    threshold: float
    consecutive: int = Field(default=1, ge=1, le=alerts.MAX_CONSECUTIVE)
    project_id: str | None = Field(default=None, max_length=64)
    experiment_id: str | None = Field(default=None, max_length=64)
    channels: list[dict[str, Any]] = Field(default_factory=list)
    enabled: bool = True


class RulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    op: str | None = None
    threshold: float | None = None
    consecutive: int | None = Field(default=None, ge=1, le=alerts.MAX_CONSECUTIVE)
    channels: list[dict[str, Any]] | None = None
    enabled: bool | None = None


def _check_op(op: str) -> str:
    if op not in alerts.OPS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_alert_op_invalid",
            "op must be gt, gte, lt or lte",
            ops=list(alerts.OPS),
        )
    return op


def _rule(db: Session, user: Any, rule_id: str, *, write: bool) -> TrackingAlertRule:
    r = db.get(TrackingAlertRule, rule_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_alert_rule_not_found", "alert rule not found")
    if write:
        if demo.is_demo(user):
            raise demo.restricted(_DEMO)
        require_workspace_writer(user, db, r.workspace_id)
    else:
        _require_access(user, db, r.workspace_id)
    return r


@router.get("/workspaces/{workspace_id}/tracking/alert-rules", summary="List metric alert rules")
def list_rules(workspace_id: str, request: Request, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _reads(request, user)
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(TrackingAlertRule)
        .where(TrackingAlertRule.workspace_id == workspace_id)
        .order_by(TrackingAlertRule.created_at.desc())
    )
    return [alerts.rule_view(r) for r in rows]


@router.post(
    "/workspaces/{workspace_id}/tracking/alert-rules",
    status_code=status.HTTP_201_CREATED,
    summary="Create a metric alert rule",
)
def create_rule(workspace_id: str, body: RuleIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Opens an event (and notifies the channels) when ``consecutive`` points in a row cross the threshold."""
    _require_access(user, db, workspace_id)
    if demo.is_demo(user):
        raise demo.restricted(_DEMO)
    require_workspace_writer(user, db, workspace_id)
    _writes(request, user)
    op = _check_op(body.op)
    key = svc.clean_key(body.metric_key, "metric")
    project_id = experiment_id = None
    if body.experiment_id:
        exp = svc.experiment_for_read(db, user, body.experiment_id)
        experiment_id = exp.id
    elif body.project_id:
        proj = require_project_role(db, user, body.project_id, "viewer")
        if proj.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
        project_id = proj.id
    svc.check_workspace_cap(
        db,
        workspace_id,
        "alert_rules",
        get_settings().tracking_max_alert_rules_per_workspace,
        select(func.count()).select_from(TrackingAlertRule).where(TrackingAlertRule.workspace_id == workspace_id),
    )
    r = TrackingAlertRule(
        workspace_id=workspace_id,
        project_id=project_id,
        experiment_id=experiment_id,
        name=body.name.strip(),
        metric_key=key,
        op=op,
        threshold=body.threshold,
        consecutive=body.consecutive,
        channels=alerts.clean_channels(body.channels),
        enabled=body.enabled,
        created_by=user.id,
    )
    db.add(r)
    db.commit()
    return alerts.rule_view(r)


@router.patch("/tracking/alert-rules/{rule_id}", summary="Change a metric alert rule")
def patch_rule(rule_id: str, body: RulePatch, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    r = _rule(db, user, rule_id, write=True)
    _writes(request, user)
    if body.name is not None:
        r.name = body.name.strip()
    if body.op is not None:
        r.op = _check_op(body.op)
    if body.threshold is not None:
        r.threshold = body.threshold
    if body.consecutive is not None:
        r.consecutive = body.consecutive
    if body.channels is not None:
        r.channels = alerts.clean_channels(body.channels)
    if body.enabled is not None:
        r.enabled = body.enabled
    db.commit()
    return alerts.rule_view(r)


@router.delete(
    "/tracking/alert-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a metric alert rule"
)
def delete_rule(rule_id: str, request: Request, user: CurrentUser, db: Db) -> None:
    r = _rule(db, user, rule_id, write=True)
    _writes(request, user)
    db.delete(r)
    db.commit()


@router.get("/workspaces/{workspace_id}/tracking/alert-events", summary="Breaches of the metric alert rules")
def list_events(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    run_id: Annotated[str | None, Query(max_length=64)] = None,
    rule_id: Annotated[str | None, Query(max_length=64)] = None,
    status_: Annotated[str | None, Query(alias="status", pattern="^(open|resolved)$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict[str, Any]]:
    """Newest first. Only events of runs the caller can read."""
    _reads(request, user)
    _require_access(user, db, workspace_id)
    q = select(TrackingAlertEvent, TrackingAlertRule.name).join(
        TrackingAlertRule, TrackingAlertRule.id == TrackingAlertEvent.rule_id
    ).where(TrackingAlertEvent.workspace_id == workspace_id)
    if run_id:
        q = q.where(TrackingAlertEvent.run_id == run_id)
    if rule_id:
        q = q.where(TrackingAlertEvent.rule_id == rule_id)
    if status_:
        q = q.where(TrackingAlertEvent.status == status_)
    out: list[dict[str, Any]] = []
    readable: dict[str, bool] = {}
    for ev, rname in db.execute(q.order_by(TrackingAlertEvent.opened_at.desc()).limit(limit)):
        if ev.run_id not in readable:
            try:
                svc.code_run(db, user, ev.run_id, "viewer")
                readable[ev.run_id] = True
            except ApiError:
                readable[ev.run_id] = False
        if readable[ev.run_id]:
            out.append(alerts.event_view(ev, rname))
    return out


__all__ = ["router"]
