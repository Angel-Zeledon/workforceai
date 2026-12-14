"""Keep a data source up to date: schedule, history, schema changes, follow-ups.

Routes (under ``/api/v1``):

  GET  /data-sources/{id}/auto-refresh                      state, schedule, history, links
  PUT  /data-sources/{id}/auto-refresh                      hourly / daily / weekly / off + options
  POST /data-sources/{id}/datasets/{dataset_id}/accept      use a held version

The refresh itself is ``POST /data-sources/{id}/refresh`` (``api/connections.py``) and the
schedule tick (``worker._handle_dataset_refresh``); both call
``pycaret_server.data_refresh.refresh_data_source``. The schedule is a normal
``ScheduledJob`` of kind ``dataset_refresh`` (one per data source): this module only gives it
friendly settings and the same plan check as ``/schedules``.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import data_refresh as engine
from pycaret_server.api.connections import _can_run_sql
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import check_schedule
from pycaret_server.db import Dataset, DataSource, Deployment, ScheduledJob, get_db
from pycaret_server.errors import ApiError
from pycaret_server.scheduler import schedule_job, unschedule_job

router = APIRouter(tags=["data-refresh"])

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
HISTORY_LIMIT = 20


class OnChange(BaseModel):
    retrain_deployment_ids: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Deployments to retrain (guarded: only promoted when the new model wins). "
        "Each needs its own retrain schedule.",
    )
    rerun_pipeline_ids: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Pipelines to run again on the new data (no promotion).",
    )
    drift_check: bool = Field(
        default=False, description="Check drift on the deployments built from this data."
    )


class AutoRefreshBody(BaseModel):
    frequency: Literal["hourly", "daily", "weekly", "off"]
    hour: int | None = Field(default=None, ge=0, le=23, description="UTC hour (daily, weekly).")
    weekday: int | None = Field(default=None, ge=0, le=6, description="0 = Monday (weekly).")
    keep: int | None = Field(
        default=None, ge=1, le=engine.MAX_KEEP, description="Versions whose file is kept."
    )
    schema_policy: Literal["pause", "accept"] | None = Field(
        default=None,
        description="`pause`: a scheduled refresh whose columns changed in a breaking way is "
        "held until a person accepts it. `accept`: use it anyway.",
    )
    notify: bool | None = None
    on_change: OnChange | None = None
    freshness_sla_hours: int | None = Field(
        default=None,
        ge=1,
        le=8760,
        description="Alert (inbox, mail, webhook) and show a stale badge on dashboards when the last good "
        "refresh is older than this many hours. Send null to remove the limit.",
    )


def _minute_for(ds_id: str) -> int:
    """A stable minute of the hour per source, so refreshes do not all start at :00."""
    return int(hashlib.sha256(ds_id.encode()).hexdigest()[:4], 16) % 60


def schedule_for(ds_id: str, body: AutoRefreshBody) -> dict[str, str]:
    minute = _minute_for(ds_id)
    hour = 3 if body.hour is None else body.hour
    if body.frequency == "hourly":
        return {"cron": f"{minute} * * * *"}
    if body.frequency == "daily":
        return {"cron": f"{minute} {hour} * * *"}
    day = _WEEKDAYS[0 if body.weekday is None else body.weekday]
    return {"cron": f"{minute} {hour} * * {day}"}


def next_run_at(schedule: dict[str, Any] | None, enabled: bool) -> str | None:
    """When the schedule fires next (UTC ISO), or ``None`` when it is off."""
    if not schedule or not enabled:
        return None
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    now = datetime.now(UTC)
    try:
        if schedule.get("cron"):
            trigger: Any = CronTrigger.from_crontab(str(schedule["cron"]), timezone="UTC")
            nxt = trigger.get_next_fire_time(None, now)
        else:
            trigger = IntervalTrigger(seconds=int(schedule["interval_seconds"]))
            nxt = trigger.get_next_fire_time(None, now)
    except Exception:  # noqa: BLE001 - a malformed row shows no next run
        return None
    return nxt.isoformat() if nxt else None


def _get_source(db: Session, data_source_id: str) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _history_row(d: Dataset) -> dict[str, Any]:
    return {
        "id": d.id,
        "version": d.version,
        "created_at": _iso(d.created_at),
        "row_count": d.row_count,
        "byte_count": d.byte_count,
        "columns": len((d.schema_json or {}).get("columns", [])),
        "status": d.status,
        "trigger": d.trigger,
        "schema_changes": d.schema_changes or [],
        "has_file": bool(d.snapshot_uri),
    }


def serialise_state(db: Session, ds: DataSource, user: Any, membership: Any) -> dict[str, Any]:
    ok, reason = engine.refreshable(ds)
    sched = engine.refresh_schedule(db, ds)
    spec = (sched.spec or {}) if sched else {}
    settings = engine.settings_from_spec(spec)
    history = db.scalars(
        select(Dataset)
        .where(Dataset.data_source_id == ds.id)
        .order_by(Dataset.version.desc())
        .limit(HISTORY_LIMIT)
    ).all()
    held = next((d for d in history if d.status == "held"), None)
    can_see_links = _can_run_sql(user, membership)
    return {
        "data_source_id": ds.id,
        "refreshable": ok,
        "reason": reason,
        "last_refreshed_at": _iso(ds.last_refresh_at),
        "last_checked_at": _iso(ds.last_checked_at),
        "last_status": ds.last_refresh_status,
        "last_error_code": ds.last_refresh_error,
        "failures_in_a_row": int(ds.refresh_failures or 0),
        "schedule": {
            "id": sched.id,
            "enabled": sched.enabled,
            "frequency": spec.get("frequency") or ("custom" if sched.enabled else "off"),
            "hour": spec.get("hour"),
            "weekday": spec.get("weekday"),
            "schedule": sched.schedule,
            "next_run_at": next_run_at(sched.schedule, sched.enabled),
            "last_run_at": _iso(sched.last_run_at),
            "last_status": sched.last_status,
        }
        if sched
        else None,
        "settings": {**settings, "freshness_sla_hours": engine.freshness_sla_hours(ds)},
        "held": _history_row(held) if held else None,
        "history": [_history_row(d) for d in history],
        "linked": {
            "pipelines": engine.linked_pipelines(db, ds) if can_see_links else [],
            "deployments": engine.linked_deployments(db, ds) if can_see_links else [],
        },
    }


@router.get("/data-sources/{data_source_id}/auto-refresh")
def get_auto_refresh(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """When the data was last refreshed, the schedule, the version history with its
    column changes, a version waiting to be accepted, and the pipelines and deployments
    that use this data. Any workspace member can read it."""
    ds = _get_source(db, data_source_id)
    membership = _require_access(user, db, ds.workspace_id)
    return serialise_state(db, ds, user, membership)


def _check_on_change(db: Session, ds: DataSource, on: OnChange) -> None:
    """Every id must belong to this workspace (and to this data source's pipelines)."""
    linked_specs = {p["id"] for p in engine.linked_pipelines(db, ds)}
    for pid in on.rerun_pipeline_ids:
        if pid not in linked_specs:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "refresh_pipeline_not_linked",
                "that pipeline does not use this data source",
                pipeline_id=pid,
            )
    for did in on.retrain_deployment_ids:
        dep = db.get(Deployment, did)
        if dep is None or dep.workspace_id != ds.workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "refresh_deployment_not_found",
                "that deployment is not in this workspace",
                deployment_id=did,
            )
        has_schedule = db.scalar(
            select(ScheduledJob.id).where(
                ScheduledJob.kind == "deployment_retrain", ScheduledJob.target_id == did
            )
        )
        if not has_schedule:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "refresh_deployment_needs_retrain_schedule",
                "set up guarded retraining on that deployment first",
                deployment_id=did,
            )


@router.put("/data-sources/{data_source_id}/auto-refresh")
def put_auto_refresh(
    data_source_id: str,
    body: AutoRefreshBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Set how often the data is refreshed: ``hourly`` / ``daily`` / ``weekly`` / ``off``.

    Creates or updates the single ``dataset_refresh`` schedule of this data source (the same
    plan check as ``/schedules``: a plan's shortest interval applies). ``on_change`` picks what
    starts after a refresh that found new data: a guarded retrain of deployments, a re-run
    of pipelines, a drift check. Workspace admins only; demo accounts cannot schedule.
    """
    ds = _get_source(db, data_source_id)
    _require_admin(user, db, ds.workspace_id)
    ok, _reason = engine.refreshable(ds)
    if not ok and body.frequency != "off":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "data_source_not_refreshable",
            "this data source has no link or connection to refresh from; "
            "add it again from a link or a database",
        )
    if "freshness_sla_hours" in body.model_fields_set:
        cfg = dict(ds.config or {})
        if body.freshness_sla_hours is None:
            cfg.pop("freshness_sla_hours", None)
            cfg.pop("stale_alerted_for", None)
        else:
            cfg["freshness_sla_hours"] = body.freshness_sla_hours
        ds.config = cfg
        db.commit()
    sched = engine.refresh_schedule(db, ds)
    if sched is None and body.frequency == "off":
        return serialise_state(db, ds, user, _require_access(user, db, ds.workspace_id))

    spec = dict(sched.spec or {}) if sched else {}
    if body.keep is not None:
        spec["keep"] = body.keep
    if body.schema_policy is not None:
        spec["schema_policy"] = body.schema_policy
    if body.notify is not None:
        spec["notify"] = body.notify
    if body.on_change is not None:
        _check_on_change(db, ds, body.on_change)
        spec["on_change"] = body.on_change.model_dump()
    spec["frequency"] = body.frequency
    if body.frequency != "off":
        spec["hour"] = 3 if body.hour is None else body.hour
        spec["weekday"] = 0 if body.weekday is None else body.weekday
        schedule = schedule_for(ds.id, body)
        check_schedule(db, ds.workspace_id, schedule)
    else:
        schedule = sched.schedule if sched else {"cron": "0 3 * * *"}

    if sched is None:
        sched = ScheduledJob(
            workspace_id=ds.workspace_id,
            kind="dataset_refresh",
            target_id=ds.id,
            schedule=schedule,
            spec=spec,
            enabled=True,
            created_by=user.id,
        )
        db.add(sched)
    else:
        sched.schedule = schedule
        sched.spec = spec
    sched.enabled = body.frequency != "off"
    db.commit()
    db.refresh(sched)
    if sched.enabled:
        schedule_job(sched)
    else:
        unschedule_job(sched.id)
    return serialise_state(db, ds, user, _require_access(user, db, ds.workspace_id))


@router.post("/data-sources/{data_source_id}/datasets/{dataset_id}/accept")
def accept_held_version(
    data_source_id: str,
    dataset_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Use a held version: a scheduled refresh found changed columns (removed, renamed or a
    different type) and kept the new data aside. Accepting makes it the version runs read.
    Editors and above; the person should have looked at the column changes first."""
    ds = _get_source(db, data_source_id)
    membership = require_workspace_writer(user, db, ds.workspace_id)
    snap = db.get(Dataset, dataset_id)
    if snap is None or snap.data_source_id != ds.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dataset_version_not_found", "version not found")
    engine.accept_snapshot(db, ds, snap)
    engine.refresh_recommenders_after_change(db, ds)
    return serialise_state(db, ds, user, membership)



# ---------------------------------------------------------------------------
# Incremental sync (w1-de-transforms): a cursor column, merge on key, per-source mode.
# ---------------------------------------------------------------------------


class SyncBody(BaseModel):
    mode: Literal["full", "incremental", "append"] = Field(
        description="`full` reads everything each time; `incremental` reads rows past the cursor and merges them "
        "by key; `append` reads rows past the cursor and adds them."
    )
    cursor_column: str | None = Field(default=None, description="Column that only grows (updated_at, id).")
    keys: list[str] = Field(default_factory=list, max_length=5, description="Key columns to merge on (incremental).")


def _sync_view(ds: DataSource) -> dict[str, Any]:
    from pycaret_server.transforms import sync as sync_mod

    cfg = ds.config or {}
    return {
        "supported": sync_mod.supported(ds),
        "sync": cfg.get("sync") or {"mode": "full"},
        "state": cfg.get("sync_state"),
    }


@router.get("/data-sources/{data_source_id}/sync", summary="Incremental sync settings and the position reached")
def get_sync(data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _get_source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    return _sync_view(ds)


@router.put("/data-sources/{data_source_id}/sync", summary="Set how a database source is read on refresh")
def put_sync(data_source_id: str, body: SyncBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    from pycaret_server.transforms import sync as sync_mod
    from pycaret_server.transforms.errors import TransformError, to_api

    ds = _get_source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    if not sync_mod.supported(ds):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "sync_unsupported_source",
            "only databases and warehouses read with SQL can sync incrementally", kind=ds.kind,
        )
    try:
        clean = sync_mod.normalize(body.model_dump())
    except TransformError as exc:
        raise to_api(exc) from exc
    cfg = dict(ds.config or {})
    cfg["sync"] = clean
    cfg.pop("sync_state", None)  # a new setting starts from a full read
    ds.config = cfg
    db.commit()
    return _sync_view(ds)


@router.post("/data-sources/{data_source_id}/sync/reset", summary="Forget the cursor: the next refresh reads everything")
def reset_sync(data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _get_source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    cfg = dict(ds.config or {})
    cfg.pop("sync_state", None)
    ds.config = cfg
    db.commit()
    return _sync_view(ds)
