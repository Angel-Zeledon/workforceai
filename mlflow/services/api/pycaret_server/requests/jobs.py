"""Scheduling of materialisations: the ``materialize`` scheduled-job kind.

A recipe with a frequency owns one :class:`~pycaret_server.db.ScheduledJob` (kind ``materialize``,
``target_id`` = the recipe). The tick runs the recipe as its owner through
:func:`pycaret_server.requests.materialize.run`, in the scheduler's thread; the work is bounded by
the query's row cap and statement timeout (pushed down to the source) or the pivot's row, cell and
time caps, so a tick never loads an unbounded table into the API process.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.requests import materialize, seams
from pycaret_server.requests.models import Materialization

_log = logging.getLogger(__name__)
KIND = "materialize"
FREQUENCIES = ("off", "hourly", "daily", "weekly")


def job_of(db: Session, mat: Materialization) -> Any | None:
    from pycaret_server.db import ScheduledJob

    return db.scalar(
        select(ScheduledJob).where(ScheduledJob.kind == KIND, ScheduledJob.target_id == mat.id)
    )


def set_schedule(
    db: Session,
    mat: Materialization,
    user: Any,
    frequency: str,
    hour: int | None,
    weekday: int | None,
) -> None:
    """Turn the schedule on (hourly / daily / weekly, UTC) or off; commits."""
    from pycaret_server.api.data_refresh import AutoRefreshBody, schedule_for
    from pycaret_server.billing.account_limits import check_schedule
    from pycaret_server.db import ScheduledJob
    from pycaret_server.scheduler import schedule_job, unschedule_job

    job = job_of(db, mat)
    spec = {
        "frequency": frequency,
        "hour": 3 if hour is None else hour,
        "weekday": 0 if weekday is None else weekday,
    }
    mat.frequency = frequency
    if frequency == "off":
        if job is not None:
            job.enabled = False
            job.spec = spec
        db.commit()
        if job is not None:
            unschedule_job(job.id)
        return
    schedule = schedule_for(
        mat.id, AutoRefreshBody(frequency=frequency, hour=hour, weekday=weekday)
    )  # type: ignore[arg-type]
    check_schedule(db, mat.workspace_id, schedule)
    if job is None:
        job = ScheduledJob(
            workspace_id=mat.workspace_id,
            kind=KIND,
            target_id=mat.id,
            schedule=schedule,
            spec=spec,
            enabled=True,
            created_by=user.id,
        )
        db.add(job)
    else:
        job.schedule, job.spec, job.enabled = schedule, spec, True
    db.flush()
    mat.schedule_job_id = job.id
    db.commit()
    db.refresh(job)
    schedule_job(job)


def drop_schedule(db: Session, mat: Materialization) -> None:
    """Remove the scheduled job of a recipe that is being deleted (no commit)."""
    from pycaret_server.scheduler import unschedule_job

    job = job_of(db, mat)
    if job is not None:
        jid = job.id
        db.delete(job)
        try:
            unschedule_job(jid)
        except Exception:  # noqa: BLE001
            _log.debug("job %s was not in the scheduler", jid)


def run_scheduled(job_id: str) -> None:
    """The scheduler tick: run the recipe of this job as its owner and record the outcome."""
    from pycaret_server.db import ScheduledJob, User, get_session

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        mat = s.get(Materialization, (job.target_id or "").strip())
        if mat is None or not mat.enabled:
            job.last_run_at = datetime.now(UTC)
            job.last_status = "skipped"
            job.last_error = "dataset recipe not found or switched off"
            s.commit()
            return
        mat_id, ws = mat.id, mat.workspace_id
        owner = s.get(User, mat.owner_id) if mat.owner_id else None
        error: tuple[str, str] | None = None
        if owner is None or not owner.is_active:
            error = (
                "materialize_owner_not_allowed",
                "the owner of this recipe no longer exists or is inactive",
            )
        else:
            try:
                materialize.run(s, mat, owner, request=None, trigger="schedule")
            except ApiError as exc:
                error = (exc.code, str(exc.detail))
            except Exception as exc:  # noqa: BLE001 - a tick records its failure and returns
                _log.exception("materialization %s failed", mat_id)
                error = ("materialize_failed", type(exc).__name__)
        job = s.get(ScheduledJob, job_id)
        mat = s.get(Materialization, mat_id)
        if job is None:
            return
        job.last_run_at = datetime.now(UTC)
        if error is None:
            job.last_status = "ok"
            job.last_error = None
        else:
            job.last_status = "error"
            job.last_error = f"{error[0]}: {error[1]}"[:500]
            if mat is not None and mat.last_status != "error":
                mat.last_status, mat.last_error_code, mat.last_error = (
                    "error",
                    error[0],
                    error[1][:500],
                )
        s.commit()
        if error is not None and mat is not None:
            seams.emit(
                "materialization.failed",
                workspace_id=ws,
                entity_kind="data_source" if mat.data_source_id else None,
                entity_id=mat.data_source_id,
                entity_name=mat.name,
                severity="warning",
                category="failure",
                summary=error[1][:200],
                notify=[mat.owner_id] if mat.owner_id else [],
                notify_category="failure",
            )
