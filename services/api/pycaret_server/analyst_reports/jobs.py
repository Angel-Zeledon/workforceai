"""Scheduler glue and clean-up of report schedules (in-process, like saved summaries)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.analyst_reports import limits, runner, timing
from pycaret_server.config import get_settings
from pycaret_server.db import ReportRun, ReportSchedule, get_session
from pycaret_server.pred_schedules.errors import RunError

_log = logging.getLogger("pycaret.reports")

SCHEDULER_PREFIX = "rep:"
PURGE_JOB_ID = "system:report-purge"
#: A run still "running" after this long is marked failed by the purge.
STUCK_AFTER = timedelta(hours=1)


def busy(db: Session, schedule_id: str) -> bool:
    return bool(
        db.scalar(
            select(ReportRun.id).where(
                ReportRun.schedule_id == schedule_id,
                ReportRun.status == "running",
                ReportRun.created_at > datetime.now(UTC) - STUCK_AFTER,
            )
        )
    )


def fire(schedule_id: str) -> None:
    """A tick of the timetable (never raises)."""
    try:
        with get_session() as db:
            sched = db.get(ReportSchedule, schedule_id)
            if sched is None:
                unschedule(schedule_id)
                return
            if not sched.enabled or busy(db, sched.id):
                return
            cap = limits.daily_runs_exhausted(db, sched.workspace_id)
            if cap is not None:
                run = ReportRun(
                    schedule_id=sched.id,
                    workspace_id=sched.workspace_id,
                    status="failed",
                    trigger="schedule",
                    error=f"daily run limit of {cap} reached",
                    error_code="report_daily_run_limit",
                    error_params={"max": cap},
                    finished_at=datetime.now(UTC),
                )
                db.add(run)
                db.commit()
                return
            runner.run_schedule(db, sched, "schedule")
    except Exception:  # noqa: BLE001 - a tick must never take the scheduler down
        _log.exception("could not run report schedule %s", schedule_id)


def schedule(sched: ReportSchedule) -> None:
    from pycaret_server.scheduler import get_scheduler

    sch = get_scheduler()
    job_id = SCHEDULER_PREFIX + sched.id
    try:
        sch.remove_job(job_id)
    except Exception:  # noqa: BLE001 - not scheduled yet
        pass
    if sched.enabled:
        sch.add_job(
            fire,
            trigger=timing.trigger_for(sched.timetable, sched.timezone),
            id=job_id,
            kwargs={"schedule_id": sched.id},
            replace_existing=True,
            misfire_grace_time=3600,
            coalesce=True,
            max_instances=1,
        )


def unschedule(schedule_id: str) -> None:
    from pycaret_server.scheduler import get_scheduler

    try:
        get_scheduler().remove_job(SCHEDULER_PREFIX + schedule_id)
    except Exception:  # noqa: BLE001 - already gone
        pass


def unschedule_where(db: Session, clause) -> int:
    """Remove the scheduler jobs of the schedules matching ``clause`` (before their rows go)."""
    ids = db.scalars(select(ReportSchedule.id).where(clause)).all()
    for i in ids:
        unschedule(i)
    return len(ids)


def register_from_db() -> int:
    n = 0
    with get_session() as s:
        for row in s.scalars(select(ReportSchedule).where(ReportSchedule.enabled.is_(True))).all():
            try:
                schedule(row)
                n += 1
            except Exception:  # noqa: BLE001
                _log.exception("failed to schedule report %s", row.id)
    return n


def purge(now: datetime | None = None) -> dict[str, int]:
    """Fail stuck runs and delete old history rows (idempotent)."""
    now = now or datetime.now(UTC)
    counts = {"stuck": 0, "rows": 0}
    with get_session() as db:
        for run in db.scalars(
            select(ReportRun).where(ReportRun.status == "running", ReportRun.created_at < now - STUCK_AFTER)
        ).all():
            stuck = RunError("the run did not finish", code="report_run_stuck")
            run.status, run.error, run.error_code = "failed", str(stuck), stuck.code
            run.finished_at = now
            counts["stuck"] += 1
        cutoff = now - timedelta(days=get_settings().report_history_retention_days)
        for run in db.scalars(select(ReportRun).where(ReportRun.created_at < cutoff)).all():
            db.delete(run)
            counts["rows"] += 1
        db.commit()
    return counts


def run_purge() -> None:
    try:
        purge()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("report purge failed")


def schedule_purge() -> None:
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    get_scheduler().add_job(
        run_purge,
        IntervalTrigger(minutes=get_settings().report_purge_interval_minutes),
        id=PURGE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
