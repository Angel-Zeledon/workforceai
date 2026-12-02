"""Scheduled predictions: a deployment scores a data source on a timetable.

Routes (all under ``/api/v1``):

- ``GET  /deployments/{ref}/prediction-schedules``           - a deployment's schedules.
- ``POST /deployments/{ref}/prediction-schedules``           - create (editors).
- ``POST /deployments/{ref}/prediction-schedules/preview``   - dry run of a draft: first rows, counts.
- ``GET  /workspaces/{id}/prediction-schedules``             - every schedule of the workspace.
- ``GET  /workspaces/{id}/prediction-recipients``            - members that may receive the mail.
- ``GET|PATCH|DELETE /prediction-schedules/{id}``
- ``POST /prediction-schedules/{id}/run-now``                - queue a run now.
- ``GET  /prediction-schedules/{id}/runs``                   - history.
- ``POST|DELETE /prediction-schedules/{id}/link``            - create / rotate / revoke the private CSV link.
- ``GET  /prediction-runs/{id}`` and ``/download``           - one run and its result file.

Public (no authentication, no cookies): ``GET /p/{token}.csv`` always serves
the newest result. The token is 32 random bytes; only its SHA-256 is stored,
it is shown once, and it is redacted from the logs.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.batch_predictions import _content_disposition, _get_deployment
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.shares import public_base_url, sharing_enabled
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    Deployment,
    PredictionRun,
    PredictionSchedule,
    User,
    Workspace,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.pred_schedules import jobs, limits, output, recipients, runner, timetable
from pycaret_server.pred_schedules.errors import RunError
from pycaret_server.ratelimit import client_ip, enforce_limit

log = logging.getLogger(__name__)

router = APIRouter(tags=["prediction-schedules"])
#: Mounted without a prefix: the private CSV link lives under ``/p``.
pages_router = APIRouter(tags=["Public"], include_in_schema=False)

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
TOKEN_BYTES = 32


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ schemas


class ScheduleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    data_source_id: str
    timetable: dict[str, Any] = Field(
        description=(
            'daily/weekly/monthly/cron: {"frequency": "weekly", "weekday": 0, "hour": 8, '
            '"minute": 0} (weekday 0 = Monday; monthly uses "day" 1-28; cron uses "cron").'
        )
    )
    timezone: str = Field(default="UTC", description="IANA name, e.g. Europe/Madrid.")
    output: dict[str, Any] | None = Field(
        default=None,
        description=(
            '{"filters": [{"column": "probability_churn", "op": ">=", "value": 0.7}], '
            '"sort": {"column": "probability_churn", "descending": true}, "top_n": 100, '
            '"columns": ["customer_id", "prediction", "probability_churn"], '
            '"id_columns": ["customer_id"]}'
        ),
    )
    delivery: dict[str, Any] | None = Field(
        default=None,
        description=(
            '{"email": {"enabled": true, "user_ids": ["<member id>"]}, '
            '"webhook": {"enabled": false}}. Email goes only to workspace members '
            "with a verified address. The private CSV link has its own routes."
        ),
    )
    enabled: bool = True


class SchedulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    data_source_id: str | None = None
    timetable: dict[str, Any] | None = None
    timezone: str | None = None
    output: dict[str, Any] | None = None
    delivery: dict[str, Any] | None = None
    enabled: bool | None = None


class PreviewBody(BaseModel):
    data_source_id: str
    output: dict[str, Any] | None = None


# ------------------------------------------------------------------ helpers


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def _serialise_run(r: PredictionRun) -> dict[str, Any]:
    d = r.details or {}
    return {
        "id": r.id,
        "schedule_id": r.schedule_id,
        "status": r.status,
        "trigger": r.trigger,
        "created_at": _iso(r.created_at),
        "started_at": _iso(r.started_at),
        "finished_at": _iso(r.finished_at),
        "duration_ms": r.duration_ms,
        "rows_in": r.rows_in,
        "rows_matched": r.rows_matched,
        "rows_out": r.rows_out,
        "output_bytes": r.output_bytes,
        "summary": d.get("summary"),
        "delivery": d.get("delivery"),
        "warnings": d.get("warnings") or [],
        "error": r.error,
        "error_code": r.error_code,
        "error_params": dict(r.error_params or {}),
        "downloadable": bool(r.output_uri) and r.status == "succeeded",
        "download_url": (
            f"/api/v1/prediction-runs/{r.id}/download"
            if r.output_uri and r.status == "succeeded"
            else None
        ),
        "expires_at": _iso(r.output_expires_at) if r.output_uri else None,
    }


def _serialise(db: Session, s: PredictionSchedule, *, last_run: PredictionRun | None = None) -> dict:
    dep = db.get(Deployment, s.deployment_id)
    ds = db.get(DataSource, s.data_source_id) if s.data_source_id else None
    try:
        nxt = timetable.next_fire(s.timetable, s.timezone) if s.enabled else None
    except Exception:  # noqa: BLE001
        nxt = None
    if last_run is None:
        last_run = db.scalar(
            select(PredictionRun)
            .where(PredictionRun.schedule_id == s.id)
            .order_by(PredictionRun.created_at.desc())
            .limit(1)
        )
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "deployment_id": s.deployment_id,
        "deployment_slug": dep.endpoint_slug if dep else None,
        "data_source_id": s.data_source_id,
        "data_source_name": ds.name if ds else None,
        "name": s.name,
        "enabled": s.enabled,
        "timetable": dict(s.timetable or {}),
        "timezone": s.timezone,
        "output": dict(s.output or {}),
        "delivery": dict(s.delivery or {}),
        "link": {
            "enabled": s.link_token_hash is not None,
            "created_at": _iso(s.link_created_at),
            "rotated_at": _iso(s.link_rotated_at),
        },
        "next_run_at": _iso(nxt),
        "last_run_at": _iso(s.last_run_at),
        "last_status": s.last_status,
        "consecutive_failures": s.consecutive_failures,
        "last_run": _serialise_run(last_run) if last_run else None,
        "created_at": _iso(s.created_at),
        "created_by": s.created_by,
    }


def _get_schedule(db: Session, schedule_id: str) -> PredictionSchedule:
    s = db.get(PredictionSchedule, schedule_id)
    if s is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "pred_schedule_not_found", "scheduled prediction not found"
        )
    return s


def _check_data_source(db: Session, user: Any, workspace_id: str, data_source_id: str) -> DataSource:
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role

    ds = db.get(DataSource, data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "pred_data_source_missing",
            "that data source is not in this workspace",
        )
    if ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, workspace_id)
    return ds


def _default_zone(db: Session, workspace_id: str) -> str:
    ws = db.get(Workspace, workspace_id)
    tz = (ws.config or {}).get("timezone") if ws and isinstance(ws.config, dict) else None
    return tz if isinstance(tz, str) and tz else "UTC"


def _check_frequency(db: Session, workspace_id: str, tt: dict[str, Any]) -> None:
    if tt["frequency"] == "cron":
        from pycaret_server.billing.account_limits import check_schedule

        check_schedule(db, workspace_id, {"cron": tt["cron"]})


# --------------------------------------------------------------- list / read


@router.get(
    "/deployments/{deployment_ref}/prediction-schedules",
    summary="Scheduled predictions of a deployment",
)
def list_deployment_schedules(
    deployment_ref: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(PredictionSchedule)
        .where(PredictionSchedule.deployment_id == d.id)
        .order_by(PredictionSchedule.created_at.desc())
    ).all()
    return {"items": [_serialise(db, s) for s in rows]}


@router.get(
    "/workspaces/{workspace_id}/prediction-schedules",
    summary="Scheduled predictions of a workspace",
)
def list_workspace_schedules(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(PredictionSchedule)
        .where(PredictionSchedule.workspace_id == workspace_id)
        .order_by(PredictionSchedule.created_at.desc())
    ).all()
    return {"items": [_serialise(db, s) for s in rows]}


@router.get(
    "/workspaces/{workspace_id}/prediction-recipients",
    summary="Members that may receive scheduled results by email",
)
def list_recipients(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    return {
        "items": [
            {"id": u.id, "name": u.display_name, "email": u.email}
            for u in recipients.eligible(db, workspace_id)
        ],
        "max": get_settings().pred_max_recipients,
    }


@router.get("/prediction-schedules/{schedule_id}", summary="One scheduled prediction")
def get_schedule(
    schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    s = _get_schedule(db, schedule_id)
    _require_access(user, db, s.workspace_id)
    return _serialise(db, s)


# ------------------------------------------------------------- create / edit


@router.post(
    "/deployments/{deployment_ref}/prediction-schedules",
    status_code=status.HTTP_201_CREATED,
    summary="Schedule predictions on a data source",
)
def create_schedule(
    deployment_ref: str,
    payload: ScheduleCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    _check_data_source(db, user, d.workspace_id, payload.data_source_id)
    tt, tz = timetable.normalise(
        payload.timetable, payload.timezone or _default_zone(db, d.workspace_id)
    )
    _check_frequency(db, d.workspace_id, tt)
    out = output.normalise(payload.output)
    delivery = recipients.normalise_delivery(db, d.workspace_id, payload.delivery)
    limits.check_schedule_count(db, d.workspace_id)
    s = PredictionSchedule(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        data_source_id=payload.data_source_id,
        name=payload.name.strip(),
        enabled=payload.enabled,
        timetable=tt,
        timezone=tz,
        output=out,
        delivery=delivery,
        created_by=user.id,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    jobs.schedule(s)
    return _serialise(db, s)


@router.patch("/prediction-schedules/{schedule_id}", summary="Change a scheduled prediction")
def patch_schedule(
    schedule_id: str,
    payload: SchedulePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    s = _get_schedule(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    if payload.data_source_id is not None:
        _check_data_source(db, user, s.workspace_id, payload.data_source_id)
        s.data_source_id = payload.data_source_id
    if payload.timetable is not None or payload.timezone is not None:
        tt, tz = timetable.normalise(
            payload.timetable if payload.timetable is not None else s.timetable,
            payload.timezone if payload.timezone is not None else s.timezone,
        )
        _check_frequency(db, s.workspace_id, tt)
        s.timetable, s.timezone = tt, tz
    if payload.output is not None:
        s.output = output.normalise(payload.output)
    if payload.delivery is not None:
        s.delivery = recipients.normalise_delivery(db, s.workspace_id, payload.delivery)
    if payload.name is not None:
        s.name = payload.name.strip()
    if payload.enabled is not None:
        if payload.enabled and not s.enabled:
            # Turning it back on after failures starts a new streak, with a new mail if it fails.
            s.consecutive_failures, s.failure_notified_at = 0, None
            # The owner of record becomes the person who re-enabled it (they were checked above).
            s.created_by = user.id
        s.enabled = payload.enabled
    db.commit()
    db.refresh(s)
    jobs.schedule(s)
    return _serialise(db, s)


@router.delete(
    "/prediction-schedules/{schedule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a scheduled prediction and its results",
)
def delete_schedule(
    schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    s = _get_schedule(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    jobs.unschedule(s.id)
    jobs.delete_files(db, s.id)
    # Rows go with it (including the private link, which stops answering at once).
    for r in db.scalars(select(PredictionRun).where(PredictionRun.schedule_id == s.id)).all():
        db.delete(r)
    db.delete(s)
    db.commit()


# ------------------------------------------------------------ preview / run


@router.post(
    "/deployments/{deployment_ref}/prediction-schedules/preview",
    summary="Try a schedule on the data now: the first 20 rows and the counts",
)
def preview(
    deployment_ref: str,
    payload: PreviewBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    s = get_settings()
    enforce_limit(
        request,
        "pred:preview",
        user.id,
        s.rate_limit_pred_preview_user,
        s.rate_limit_pred_preview_window_seconds,
    )
    ds = _check_data_source(db, user, d.workspace_id, payload.data_source_id)
    out = output.normalise(payload.output)
    try:
        shaped = runner.score_and_shape(
            db, deployment=d, ds=ds, user_id=user.id, out_spec=out, preview=True
        )
    except RunError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    db.rollback()  # a preview changes nothing
    return {
        "columns": shaped.columns_all,
        "out_columns": [str(c) for c in shaped.table.columns],
        "rows": output.preview_rows(shaped.table, 20),
        "rows_in": shaped.rows_in,
        "rows_matched": shaped.rows_matched,
        "rows_out": int(len(shaped.table)),
        "sampled": shaped.sampled,
        "warnings": shaped.warnings,
    }


@router.post(
    "/prediction-schedules/{schedule_id}/run-now",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run a scheduled prediction now",
)
def run_now(
    schedule_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    s = _get_schedule(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    cfg = get_settings()
    enforce_limit(
        request,
        "pred:runnow",
        user.id,
        cfg.rate_limit_pred_run_now_user,
        cfg.rate_limit_pred_run_now_window_seconds,
    )
    limits.check_daily_runs(db, s.workspace_id)
    busy = db.scalar(
        select(PredictionRun.id).where(
            PredictionRun.schedule_id == s.id, PredictionRun.status.in_(("queued", "running"))
        )
    )
    if busy:
        raise ApiError(
            status.HTTP_409_CONFLICT, "pred_run_in_progress", "a run is already in progress"
        )
    run = jobs.new_run(db, s, "manual", user.id)
    jobs.submit(run.id, run.job_id)
    return _serialise_run(run)


@router.get("/prediction-schedules/{schedule_id}/runs", summary="History of a scheduled prediction")
def list_runs(
    schedule_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 30,
) -> dict:
    s = _get_schedule(db, schedule_id)
    _require_access(user, db, s.workspace_id)
    rows = db.scalars(
        select(PredictionRun)
        .where(PredictionRun.schedule_id == s.id)
        .order_by(PredictionRun.created_at.desc())
        .limit(max(1, min(limit, 200)))
    ).all()
    return {"items": [_serialise_run(r) for r in rows]}


def _get_run(db: Session, user: Any, run_id: str) -> PredictionRun:
    r = db.get(PredictionRun, run_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pred_run_not_found", "run not found")
    _require_access(user, db, r.workspace_id)
    return r


@router.get("/prediction-runs/{run_id}", summary="One run of a scheduled prediction")
def get_run(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    return _serialise_run(_get_run(db, user, run_id))


@router.get("/prediction-runs/{run_id}/download", summary="Download the CSV of one run")
def download_run(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    r = _get_run(db, user, run_id)
    if r.status != "succeeded" or not r.output_uri:
        raise ApiError(
            status.HTTP_410_GONE,
            "pred_result_expired",
            "this result file is no longer available",
        )
    from pycaret_server.storage import get_object_store

    try:
        blob = get_object_store().get_bytes(r.output_uri)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_410_GONE, "pred_result_expired", "this result file is no longer available"
        ) from exc
    s = db.get(PredictionSchedule, r.schedule_id)
    day = (r.created_at or datetime.now(UTC)).date().isoformat()
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", (s.name if s else "predictions")).strip("-") or "predictions"
    return Response(
        content=blob,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": _content_disposition(f"{name}-{day}.csv"),
            "X-Content-Type-Options": "nosniff",
        },
    )


# --------------------------------------------------------------- private link


def _require_link_ready(db: Session, s: PredictionSchedule) -> None:
    if public_base_url() is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "pred_link_unavailable",
            "private links need the server's public address to be set",
        )
    if not sharing_enabled(db.get(Workspace, s.workspace_id)):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "pred_link_disabled",
            "an admin turned off public links for this workspace",
        )


@router.post(
    "/prediction-schedules/{schedule_id}/link",
    summary="Create or rotate the private CSV link (shown once)",
)
def create_link(
    schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Make a private, unguessable link that always serves the latest CSV.

    A Google Sheet can pull it with ``=IMPORTDATA("<link>")``. The token is in
    the URL and shown only in this answer; only its hash is stored. Calling
    this again rotates it: the old link stops working at once.
    """
    s = _get_schedule(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    _require_link_ready(db, s)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    now = datetime.now(UTC)
    rotated = s.link_token_hash is not None
    s.link_token_hash = hash_token(token)
    s.link_created_at = s.link_created_at if rotated and s.link_created_at else now
    s.link_rotated_at = now if rotated else None
    # The link serves with the permissions of the owner of record.
    s.created_by = s.created_by or user.id
    db.commit()
    return {
        "url": f"{public_base_url()}/p/{token}.csv",
        "importdata": f'=IMPORTDATA("{public_base_url()}/p/{token}.csv")',
        "rotated": rotated,
    }


@router.delete(
    "/prediction-schedules/{schedule_id}/link",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the private CSV link",
)
def revoke_link(
    schedule_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    s = _get_schedule(db, schedule_id)
    require_workspace_writer(user, db, s.workspace_id)
    s.link_token_hash = None
    s.link_created_at = s.link_rotated_at = None
    db.commit()


# ------------------------------------------------------------------- public

_PUBLIC_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "cross-origin",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


def _owner_still_in(db: Session, s: PredictionSchedule) -> bool:
    if not s.created_by:
        return False
    owner = db.get(User, s.created_by)
    if owner is None or not owner.is_active:
        return False
    if owner.is_superuser:
        return True
    return (
        db.scalar(
            select(WorkspaceMember.id).where(
                WorkspaceMember.workspace_id == s.workspace_id,
                WorkspaceMember.user_id == owner.id,
                WorkspaceMember.role.notin_(("viewer", "service_account")),
            )
        )
        is not None
    )


def find_live_link(db: Session, token: str) -> PredictionSchedule | None:
    """The schedule for ``token`` when its link works."""
    if public_base_url() is None or not TOKEN_RE.match(token):
        return None
    s = db.scalar(
        select(PredictionSchedule).where(PredictionSchedule.link_token_hash == hash_token(token))
    )
    if s is None or not sharing_enabled(db.get(Workspace, s.workspace_id)):
        return None
    if not _owner_still_in(db, s):
        return None
    return s


def _plain(code: int, text: str) -> Response:
    return Response(
        text, status_code=code, media_type="text/plain; charset=utf-8", headers=_PUBLIC_HEADERS
    )


@pages_router.get("/p/{token}.csv")
def public_csv(token: str, request: Request, db: Annotated[Session, Depends(get_db)]) -> Response:
    cfg = get_settings()
    ip = client_ip(request, cfg)
    enforce_limit(
        request, "pred:link", ip, cfg.rate_limit_pred_link_ip, cfg.rate_limit_pred_link_window_seconds
    )
    s = find_live_link(db, token)
    if s is None:
        enforce_limit(
            request,
            "pred:link:miss",
            ip,
            cfg.rate_limit_pred_link_miss_ip,
            cfg.rate_limit_pred_link_miss_window_seconds,
        )
        return _plain(404, "not found\n")
    # One link, one budget, however many addresses pull it.
    enforce_limit(
        request,
        "pred:link:token",
        s.id,
        cfg.rate_limit_pred_link_token,
        cfg.rate_limit_pred_link_window_seconds,
    )
    run = db.scalar(
        select(PredictionRun)
        .where(
            PredictionRun.schedule_id == s.id,
            PredictionRun.status == "succeeded",
            PredictionRun.output_uri.is_not(None),
        )
        .order_by(PredictionRun.created_at.desc())
        .limit(1)
    )
    if run is None:
        return _plain(404, "no result yet\n")
    from pycaret_server.storage import get_object_store

    try:
        blob = get_object_store().get_bytes(run.output_uri)
    except Exception:  # noqa: BLE001
        return _plain(404, "no result yet\n")
    return Response(
        blob,
        media_type="text/csv; charset=utf-8",
        headers={**_PUBLIC_HEADERS, "Content-Disposition": 'inline; filename="predictions.csv"'},
    )

