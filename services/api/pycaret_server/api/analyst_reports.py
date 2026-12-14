"""Scheduled reports and threshold alerts (``pycaret_server.analyst_reports``).

Routes (all under ``/api/v1``):

- ``GET|POST /workspaces/{id}/report-schedules``          - list / create (editors).
- ``POST     /workspaces/{id}/report-schedules/preview``  - render a draft now, deliver nothing.
- ``GET      /workspaces/{id}/report-recipients``         - members that may receive the mail.
- ``GET|PATCH|DELETE /report-schedules/{id}``
- ``POST     /report-schedules/{id}/send-now|pause|resume``
- ``GET      /report-schedules/{id}/runs``                - history.

Mail goes only to workspace members with a verified address (never a typed
address: this cannot become a mail relay). Webhook delivery uses the workspace's
webhook subscriptions (``report.delivered``, ``report.alert``, ``report.failed``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.analyst_reports import alerts, jobs, limits, runner, sources, timing
from pycaret_server.api.connections import SQL_SOURCE_KINDS, _can_run_sql
from pycaret_server.api.project_access import READ_ONLY_WORKSPACE_ROLES, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, ReportRun, ReportSchedule, Workspace, get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.pred_schedules import recipients
from pycaret_server.pred_schedules.errors import RunError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["analyst-reports"])


# ------------------------------------------------------------------ schemas


class ReportCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    source: dict[str, Any] = Field(
        description=(
            'What to report. A governed metric: {"kind": "metric", "data_source_id": "...", '
            '"metric": "net_sales", "group_by": [{"column": "country"}], "limit": 20}. '
            'A saved Ask-your-data plan: {"kind": "query_plan", "data_source_id": "...", "plan": {...}} '
            'or {"kind": "query_plan", "turn_id": "<one of your questions>"}. '
            'A saved SQL query: {"kind": "saved_query", "query_id": "..."}. '
            'A dashboard (every panel): {"kind": "dashboard", "dashboard_id": "..."}.'
        )
    )
    timetable: dict[str, Any] = Field(
        description=(
            'daily/weekly/monthly/cron as for scheduled predictions, or {"frequency": "interval", '
            '"every_minutes": 60}.'
        )
    )
    timezone: str | None = Field(default=None, description="IANA name, e.g. Europe/Madrid.")
    language: Literal["en", "es"] = "en"
    mode: Literal["report", "alert"] = Field(
        default="report",
        description="report: deliver on every run. alert: deliver only when the alert condition breaches.",
    )
    alert: dict[str, Any] | None = Field(
        default=None,
        description=(
            '{"op": "gt|gte|lt|lte|rises_pct|falls_pct", "value": 1000, "cooldown_minutes": 60}. '
            "Needs a source with one number (a metric without group_by)."
        ),
    )
    delivery: dict[str, Any] | None = Field(
        default=None,
        description='{"email": {"enabled": true, "user_ids": ["<member id>"]}, "webhook": {"enabled": false}}',
    )
    enabled: bool = True


class ReportPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    source: dict[str, Any] | None = None
    timetable: dict[str, Any] | None = None
    timezone: str | None = None
    language: Literal["en", "es"] | None = None
    mode: Literal["report", "alert"] | None = None
    alert: dict[str, Any] | None = None
    clear_alert: bool = False
    delivery: dict[str, Any] | None = None


class ReportPreview(BaseModel):
    source: dict[str, Any]
    alert: dict[str, Any] | None = None


# ------------------------------------------------------------------ helpers


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def _serialise_run(r: ReportRun) -> dict[str, Any]:
    d = r.details or {}
    return {
        "id": r.id,
        "schedule_id": r.schedule_id,
        "status": r.status,
        "trigger": r.trigger,
        "started_at": _iso(r.started_at),
        "finished_at": _iso(r.finished_at),
        "created_at": _iso(r.created_at),
        "duration_ms": r.duration_ms,
        "rows": r.rows,
        "value": r.value,
        "previous_value": r.previous_value,
        "alert_fired": bool(r.alert_fired),
        "error": r.error,
        "error_code": r.error_code,
        "error_params": dict(r.error_params or {}),
        "delivered_to": dict(r.delivered_to or {}),
        "delivery": {k: d.get(k) for k in ("email", "webhook", "alert") if d.get(k) is not None},
        "notes": d.get("notes") or [],
    }


def _describe_source(db: Session, s: ReportSchedule) -> dict[str, Any]:
    src = dict(s.source or {})
    ds = db.get(DataSource, s.data_source_id) if s.data_source_id else None
    out: dict[str, Any] = {
        "kind": src.get("kind"),
        "metric": src.get("metric"),
        "data_source_id": s.data_source_id,
        "data_source_name": ds.name if ds else None,
        "grouped": bool(src.get("group_by")),
        "name": None,
    }
    if src.get("kind") == "saved_query":
        from pycaret_server.db import SavedQuery

        q = db.get(SavedQuery, src.get("query_id"))
        out["name"] = q.name if q else None
    elif src.get("kind") == "dashboard":
        from pycaret_server.db import Dashboard

        d = db.get(Dashboard, src.get("dashboard_id"))
        out["name"] = d.name if d else None
    return out


def _serialise(db: Session, s: ReportSchedule, *, last_run: ReportRun | None = None) -> dict[str, Any]:
    try:
        nxt = timing.next_fire(s.timetable, s.timezone) if s.enabled else None
    except Exception:  # noqa: BLE001
        nxt = None
    if last_run is None:
        last_run = db.scalar(
            select(ReportRun).where(ReportRun.schedule_id == s.id).order_by(ReportRun.created_at.desc()).limit(1)
        )
    state = dict(s.state or {})
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "name": s.name,
        "language": s.language,
        "enabled": s.enabled,
        "mode": s.mode,
        "source": dict(s.source or {}),
        "source_info": _describe_source(db, s),
        "timetable": dict(s.timetable or {}),
        "timezone": s.timezone,
        "delivery": dict(s.delivery or {}),
        "alert": dict(s.alert) if s.alert else None,
        "alert_state": {
            "breached": bool(state.get("breached")),
            "last_fired_at": state.get("last_fired_at"),
            "last_value": state.get("last_value"),
        },
        "next_run_at": _iso(nxt),
        "last_run_at": _iso(s.last_run_at),
        "last_status": s.last_status,
        "consecutive_failures": s.consecutive_failures,
        "last_run": _serialise_run(last_run) if last_run else None,
        "created_at": _iso(s.created_at),
        "created_by": s.created_by,
    }


def _guard(db: Session, user: Any, s: ReportSchedule) -> None:
    """A report on a database source is for members who may run queries on it (403 otherwise)."""
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role

    ds = db.get(DataSource, s.data_source_id) if s.data_source_id else None
    if ds is not None and ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, s.workspace_id)


def _get(db: Session, schedule_id: str) -> ReportSchedule:
    s = db.get(ReportSchedule, schedule_id)
    if s is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "report_not_found", "scheduled report not found")
    return s


def _default_zone(db: Session, workspace_id: str) -> str:
    ws = db.get(Workspace, workspace_id)
    tz = (ws.config or {}).get("timezone") if ws and isinstance(ws.config, dict) else None
    return tz if isinstance(tz, str) and tz else "UTC"


def normalise_delivery(db: Session, workspace_id: str, delivery: Any) -> dict[str, Any]:
    if delivery is None:
        delivery = {}
    if not isinstance(delivery, dict):
        raise _bad("report_delivery_invalid", "delivery must be an object")
    email = delivery.get("email") or {}
    if not isinstance(email, dict):
        raise _bad("report_delivery_invalid", "delivery.email must be an object")
    ids = email.get("user_ids") or []
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise _bad("report_delivery_invalid", "delivery.email.user_ids must be a list of member ids")
    ids = list(dict.fromkeys(ids))
    cap = limits.recipient_cap(db, workspace_id)
    if len(ids) > cap:
        raise _bad("report_too_many_recipients", f"at most {cap} recipients per report", max=cap)
    ok = {u.id for u in recipients.eligible(db, workspace_id)}
    bad = [i for i in ids if i not in ok]
    if bad:
        raise _bad(
            "report_recipient_not_allowed",
            "only workspace members with a verified email can receive reports",
            count=len(bad),
        )
    enabled = bool(email.get("enabled", bool(ids)))
    if enabled and not ids:
        raise _bad("report_recipient_required", "choose at least one workspace member to email")
    webhook = delivery.get("webhook")
    wh = isinstance(webhook, dict) and bool(webhook.get("enabled"))
    if not enabled and not wh:
        raise _bad("report_no_delivery", "choose at least one way to deliver: email or webhook")
    return {"email": {"enabled": enabled, "user_ids": ids}, "webhook": {"enabled": wh}}


def _check_alert(mode: str, alert_raw: Any, source: dict[str, Any]) -> dict[str, Any] | None:
    if mode == "alert" and alert_raw is None:
        raise _bad("report_alert_required", "an alert report needs a condition")
    if alert_raw is None:
        return None
    cond = alerts.normalise(alert_raw)
    if not sources.get_kind(source.get("kind")).scalar(source):
        raise _bad(
            "report_alert_needs_value",
            "an alert needs a source that gives one number: a metric without group_by or a query that ends in one value",
        )
    return cond


# --------------------------------------------------------------- list / read


@router.get("/workspaces/{workspace_id}/report-schedules", summary="Scheduled reports and alerts of a workspace")
def list_reports(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    m = _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ReportSchedule)
        .where(ReportSchedule.workspace_id == workspace_id)
        .order_by(ReportSchedule.created_at.desc())
    ).all()
    if not _can_run_sql(user, m):
        sql_ids = set(
            db.scalars(
                select(DataSource.id).where(
                    DataSource.workspace_id == workspace_id, DataSource.kind.in_(SQL_SOURCE_KINDS)
                )
            ).all()
        )
        rows = [r for r in rows if r.data_source_id not in sql_ids]
    cap = limits._cap(db, workspace_id, "max_report_schedules", get_settings().report_max_schedules_per_workspace)[0]
    return {
        "items": [_serialise(db, s) for s in rows],
        "can_write": m is None or m.role not in READ_ONLY_WORKSPACE_ROLES,
        "limits": {
            "max_schedules": cap,
            "max_recipients": limits.recipient_cap(db, workspace_id),
            "max_runs_per_day": limits.daily_runs_cap(db, workspace_id),
            "runs_today": limits.runs_today(db, workspace_id),
            "min_interval_minutes": get_settings().report_min_interval_minutes,
            "kinds": sources.kinds(),
        },
    }


@router.get("/workspaces/{workspace_id}/report-recipients", summary="Members that may receive reports by email")
def list_recipients(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    _require_access(user, db, workspace_id)
    return {
        "items": [
            {"id": u.id, "name": u.display_name, "email": u.email} for u in recipients.eligible(db, workspace_id)
        ],
        "max": limits.recipient_cap(db, workspace_id),
    }


@router.get("/report-schedules/{schedule_id}", summary="One scheduled report")
def get_report(schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    s = _get(db, schedule_id)
    _require_access(user, db, s.workspace_id)
    _guard(db, user, s)
    return _serialise(db, s)


# ------------------------------------------------------------- create / edit


@router.post(
    "/workspaces/{workspace_id}/report-schedules",
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a report or a threshold alert",
)
def create_report(
    workspace_id: str,
    payload: ReportCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    require_workspace_writer(user, db, workspace_id)
    limits.check_schedule_count(db, workspace_id)
    source, ds_id = sources.normalise_source(db, user, workspace_id, payload.source)
    tt, tz = timing.normalise(payload.timetable, payload.timezone or _default_zone(db, workspace_id))
    limits.check_interval(db, workspace_id, tt)
    cond = _check_alert(payload.mode, payload.alert, source)
    delivery = normalise_delivery(db, workspace_id, payload.delivery)
    s = ReportSchedule(
        workspace_id=workspace_id,
        data_source_id=ds_id,
        name=payload.name.strip(),
        language=payload.language,
        enabled=payload.enabled,
        mode=payload.mode,
        source=source,
        timetable=tt,
        timezone=tz,
        delivery=delivery,
        alert=cond,
        state={},
        created_by=user.id,
    )
    db.add(s)
    audit.record_event(
        db,
        "reports.create",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="report_schedule",
        payload={"mode": s.mode, "kind": source["kind"]},
    )
    db.commit()
    db.refresh(s)
    jobs.schedule(s)
    return _serialise(db, s)


@router.post("/workspaces/{workspace_id}/report-schedules/preview", summary="Render a draft report now, without sending it")
def preview(
    workspace_id: str,
    payload: ReportPreview,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    require_workspace_writer(user, db, workspace_id)
    cfg = get_settings()
    enforce_limit(
        request, "report:preview", user.id, cfg.rate_limit_report_send_user, cfg.rate_limit_report_send_window_seconds
    )
    source, ds_id = sources.normalise_source(db, user, workspace_id, payload.source)
    cond = _check_alert("report", payload.alert, source)
    draft = ReportSchedule(
        workspace_id=workspace_id, data_source_id=ds_id, name="preview", source=source, created_by=user.id, state={}
    )
    try:
        content = sources.build_source(db, draft).render()
    except RunError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    db.rollback()  # a preview changes nothing
    would_fire = alerts.breached(cond, content.value, None) if cond else None
    return {
        "columns": content.columns,
        "rows": content.rows[:20],
        "row_count": len(content.rows),
        "value": content.value,
        "value_label": content.value_label,
        "unit": content.unit,
        "currency": content.currency,
        "definition": content.definition,
        "notes": content.notes,
        "alert_breached_now": would_fire,
    }


@router.patch("/report-schedules/{schedule_id}", summary="Change a scheduled report")
def patch_report(
    schedule_id: str,
    payload: ReportPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    s = _get(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    _guard(db, user, s)
    if payload.source is not None:
        s.source, s.data_source_id = sources.normalise_source(db, user, s.workspace_id, payload.source)
        s.state = {}  # a different subject: the old baseline does not apply
    if payload.timetable is not None or payload.timezone is not None:
        tt, tz = timing.normalise(
            payload.timetable if payload.timetable is not None else s.timetable,
            payload.timezone if payload.timezone is not None else s.timezone,
        )
        limits.check_interval(db, s.workspace_id, tt)
        s.timetable, s.timezone = tt, tz
    mode = payload.mode or s.mode
    alert_raw = None if payload.clear_alert else (payload.alert if payload.alert is not None else s.alert)
    s.alert = _check_alert(mode, alert_raw, s.source)
    if payload.alert is not None:
        s.state = {k: v for k, v in (s.state or {}).items() if k == "last_value"}
    s.mode = mode
    if payload.delivery is not None:
        s.delivery = normalise_delivery(db, s.workspace_id, payload.delivery)
    if payload.name is not None:
        s.name = payload.name.strip()
    if payload.language is not None:
        s.language = payload.language
    # Always the identity of whoever last edited it: runs act as them.
    s.created_by = user.id
    audit.record_event(
        db, "reports.edit", request=request, user_id=user.id, workspace_id=s.workspace_id,
        target_type="report_schedule", target_id=s.id,
    )
    db.commit()
    db.refresh(s)
    jobs.schedule(s)
    return _serialise(db, s)


@router.delete(
    "/report-schedules/{schedule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a scheduled report and its history",
)
def delete_report(
    schedule_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    s = _get(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    _guard(db, user, s)
    jobs.unschedule(s.id)
    for r in db.scalars(select(ReportRun).where(ReportRun.schedule_id == s.id)).all():
        db.delete(r)
    audit.record_event(
        db, "reports.delete", request=request, user_id=user.id, workspace_id=s.workspace_id,
        target_type="report_schedule", target_id=s.id,
    )
    db.delete(s)
    db.commit()


@router.post("/report-schedules/{schedule_id}/pause", summary="Pause a scheduled report")
def pause_report(schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    s = _get(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    _guard(db, user, s)
    s.enabled = False
    db.commit()
    db.refresh(s)
    jobs.unschedule(s.id)
    return _serialise(db, s)


@router.post("/report-schedules/{schedule_id}/resume", summary="Resume a paused scheduled report")
def resume_report(schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    s = _get(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    _guard(db, user, s)
    s.enabled = True
    # A new streak; the person resuming becomes the identity the runs act as.
    s.consecutive_failures, s.failure_notified_at, s.created_by = 0, None, user.id
    db.commit()
    db.refresh(s)
    jobs.schedule(s)
    return _serialise(db, s)


# ------------------------------------------------------------ send / history


@router.post(
    "/report-schedules/{schedule_id}/send-now",
    summary="Run a report now and deliver it",
)
def send_now(
    schedule_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    s = _get(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    _guard(db, user, s)
    cfg = get_settings()
    enforce_limit(
        request, "report:send", user.id, cfg.rate_limit_report_send_user, cfg.rate_limit_report_send_window_seconds
    )
    limits.check_daily_runs(db, s.workspace_id)
    if jobs.busy(db, s.id):
        raise ApiError(status.HTTP_409_CONFLICT, "report_run_in_progress", "a run is already in progress")
    audit.record_event(
        db, "reports.send_now", request=request, user_id=user.id, workspace_id=s.workspace_id,
        target_type="report_schedule", target_id=s.id,
    )
    db.commit()
    run = runner.run_schedule(db, s, "manual")
    return _serialise_run(run)


@router.get("/report-schedules/{schedule_id}/runs", summary="History of a scheduled report")
def list_runs(
    schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], limit: int = 30
) -> dict:
    s = _get(db, schedule_id)
    _require_access(user, db, s.workspace_id)
    _guard(db, user, s)
    rows = db.scalars(
        select(ReportRun)
        .where(ReportRun.schedule_id == s.id)
        .order_by(ReportRun.created_at.desc())
        .limit(max(1, min(limit, 200)))
    ).all()
    return {"items": [_serialise_run(r) for r in rows]}
