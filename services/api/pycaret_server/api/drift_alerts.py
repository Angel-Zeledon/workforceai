"""Drift thresholds, on-demand checks and drift alerts for a deployment.

Routes (under ``/api/v1``):

  GET  /deployments/{id}/drift-settings     thresholds + schedule state
  PUT  /deployments/{id}/drift-settings     upsert the ``drift_monitor`` schedule
  POST /deployments/{id}/drift-check        compute a report now (admin)
  GET  /deployments/{id}/drift-alerts       paginated alert history
  GET  /workspaces/{ws}/drift-alerts        workspace-wide alert history
  POST /drift-alerts/{id}/acknowledge       mark an open alert as seen

Thresholds are stored on the deployment's existing ``drift_monitor``
``ScheduledJob`` (spec ``psi_threshold`` + ``feature_thresholds``), so the
scheduler, the run-now endpoint and these settings share one row. Works for
external deployments too: they own a hidden ``Deployment`` row and share
``prediction_logs`` storage.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.drift import _serialise as _serialise_report
from pycaret_server.api.schedules import _validate_schedule, validate_spec
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Deployment,
    DriftAlert,
    DriftReport,
    ExternalDeployment,
    ScheduledJob,
    get_db,
)
from pycaret_server.drift_monitor import (
    DEFAULT_PSI_THRESHOLD,
    MIN_ROWS_FOR_CHECK,
    drift_schedule_for,
    feature_psi,
    run_drift_check,
    thresholds_from_spec,
)
from pycaret_server.scheduler import schedule_job

router = APIRouter(tags=["drift-alerts"])

DEFAULT_INTERVAL_SECONDS = 3600
_ALERT_STATUSES = {"open", "acknowledged", "resolved"}


class DriftSettingsUpdate(BaseModel):
    enabled: bool = True
    interval_seconds: int | None = Field(default=None, ge=30)
    cron: str | None = None
    psi_threshold: float = Field(default=DEFAULT_PSI_THRESHOLD, gt=0)
    feature_thresholds: dict[str, float] = Field(default_factory=dict)


def _deployment(db: Session, deployment_id: str) -> Deployment:
    dep = db.get(Deployment, deployment_id)
    if dep is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "deployment not found")
    return dep


def _label(db: Session, dep: Deployment) -> str:
    if dep.status == "external":
        ext = db.scalar(
            select(ExternalDeployment).where(ExternalDeployment.deployment_id == dep.id)
        )
        if ext is not None:
            return ext.name
    return dep.endpoint_slug


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def serialise_alert(a: DriftAlert, label: str | None = None) -> dict[str, Any]:
    return {
        "id": a.id,
        "workspace_id": a.workspace_id,
        "deployment_id": a.deployment_id,
        "deployment_label": label,
        "drift_report_id": a.drift_report_id,
        "status": a.status,
        "psi_threshold": a.psi_threshold,
        "breached_features": list(a.breached_features or []),
        "max_psi": a.max_psi,
        "occurrences": a.occurrences,
        "first_seen_at": _iso(a.first_seen_at),
        "last_seen_at": _iso(a.last_seen_at),
        "acknowledged_at": _iso(a.acknowledged_at),
        "acknowledged_by": a.acknowledged_by,
        "resolved_at": _iso(a.resolved_at),
        "notifications": dict(a.notifications or {}),
        "created_at": _iso(a.created_at),
    }


def _settings_payload(db: Session, dep: Deployment, sched: ScheduledJob | None) -> dict[str, Any]:
    default, overrides = thresholds_from_spec(sched.spec if sched else None)
    latest = db.scalars(
        select(DriftReport)
        .where(DriftReport.deployment_id == dep.id)
        .order_by(DriftReport.created_at.desc())
        .limit(1)
    ).first()
    features = []
    if latest is not None:
        for name, entry in sorted(dict(latest.feature_drift_json or {}).items()):
            features.append({"name": name, "psi": feature_psi(entry)})
    schedule = dict(sched.schedule or {}) if sched else {}
    return {
        "deployment_id": dep.id,
        "deployment_label": _label(db, dep),
        "external": dep.status == "external",
        "schedule_id": sched.id if sched else None,
        "enabled": bool(sched.enabled) if sched else False,
        "interval_seconds": schedule.get("interval_seconds"),
        "cron": schedule.get("cron"),
        "psi_threshold": default,
        "default_psi_threshold": DEFAULT_PSI_THRESHOLD,
        "feature_thresholds": overrides,
        "min_rows": MIN_ROWS_FOR_CHECK * 2,
        "last_run_at": _iso(sched.last_run_at) if sched else None,
        "last_status": sched.last_status if sched else None,
        "last_error": sched.last_error if sched else None,
        "latest_report_at": _iso(latest.created_at) if latest else None,
        "features": features,
    }


@router.get("/deployments/{deployment_id}/drift-settings")
def get_drift_settings(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    dep = _deployment(db, deployment_id)
    _require_access(user, db, dep.workspace_id)
    return _settings_payload(db, dep, drift_schedule_for(db, dep.id))


@router.put("/deployments/{deployment_id}/drift-settings")
def put_drift_settings(
    deployment_id: str,
    payload: DriftSettingsUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create or update the deployment's ``drift_monitor`` schedule."""
    dep = _deployment(db, deployment_id)
    _require_admin(user, db, dep.workspace_id)
    if payload.cron:
        schedule: dict[str, Any] = {"cron": payload.cron}
    else:
        schedule = {"interval_seconds": payload.interval_seconds or DEFAULT_INTERVAL_SECONDS}
    _validate_schedule(schedule)
    spec = {
        "psi_threshold": payload.psi_threshold,
        "feature_thresholds": {
            k.strip(): v for k, v in payload.feature_thresholds.items() if k.strip()
        },
    }
    validate_spec("drift_monitor", spec)

    sched = drift_schedule_for(db, dep.id)
    if sched is None:
        sched = ScheduledJob(
            workspace_id=dep.workspace_id,
            kind="drift_monitor",
            target_id=dep.id,
            created_by=user.id,
        )
        db.add(sched)
    sched.schedule = schedule
    sched.spec = {**dict(sched.spec or {}), **spec}
    sched.enabled = payload.enabled
    db.commit()
    db.refresh(sched)
    schedule_job(sched)
    return _settings_payload(db, dep, sched)


@router.post("/deployments/{deployment_id}/drift-check")
def check_drift_now(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Compute a drift report from the prediction logs right now."""
    dep = _deployment(db, deployment_id)
    _require_admin(user, db, dep.workspace_id)
    report = run_drift_check(db, dep.id, user.id)
    open_alert = None
    if report is not None:
        open_alert = db.scalars(
            select(DriftAlert)
            .where(
                DriftAlert.deployment_id == dep.id,
                DriftAlert.status.in_(("open", "acknowledged")),
            )
            .order_by(DriftAlert.created_at.desc())
            .limit(1)
        ).first()
    return {
        "report": _serialise_report(report).model_dump(mode="json") if report else None,
        "alert": serialise_alert(open_alert, _label(db, dep)) if open_alert else None,
        "message": None
        if report
        else f"Not enough logged predictions yet (need {MIN_ROWS_FOR_CHECK * 2}).",
    }


def _list_alerts(
    db: Session,
    *,
    where: list[Any],
    status_filter: str | None,
    limit: int,
    offset: int,
) -> dict:
    if status_filter:
        if status_filter not in _ALERT_STATUSES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"status must be one of {sorted(_ALERT_STATUSES)}",
            )
        where = [*where, DriftAlert.status == status_filter]
    total = db.scalar(select(func.count()).select_from(DriftAlert).where(*where)) or 0
    rows = db.scalars(
        select(DriftAlert)
        .where(*where)
        .order_by(DriftAlert.last_seen_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    labels: dict[str, str] = {}
    for r in rows:
        if r.deployment_id not in labels:
            dep = db.get(Deployment, r.deployment_id)
            labels[r.deployment_id] = _label(db, dep) if dep else r.deployment_id
    return {
        "items": [serialise_alert(r, labels.get(r.deployment_id)) for r in rows],
        "total": total,
    }


@router.get("/deployments/{deployment_id}/drift-alerts")
def list_deployment_alerts(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    dep = _deployment(db, deployment_id)
    _require_access(user, db, dep.workspace_id)
    return _list_alerts(
        db,
        where=[DriftAlert.deployment_id == dep.id],
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get("/workspaces/{workspace_id}/drift-alerts")
def list_workspace_alerts(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    _require_access(user, db, workspace_id)
    return _list_alerts(
        db,
        where=[DriftAlert.workspace_id == workspace_id],
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.post("/drift-alerts/{alert_id}/acknowledge")
def acknowledge_alert(
    alert_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    alert = db.get(DriftAlert, alert_id)
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "drift alert not found")
    _require_access(user, db, alert.workspace_id)
    if alert.status == "resolved":
        raise HTTPException(status.HTTP_409_CONFLICT, "alert is already resolved")
    if alert.status == "open":
        alert.status = "acknowledged"
        alert.acknowledged_at = datetime.now(UTC)
        alert.acknowledged_by = user.id
        db.commit()
        db.refresh(alert)
    dep = db.get(Deployment, alert.deployment_id)
    return serialise_alert(alert, _label(db, dep) if dep else None)
