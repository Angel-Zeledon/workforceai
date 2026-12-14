"""Queueing, the scheduler glue and the clean-up of scheduled predictions.

A tick (or "run now") creates a ``PredictionRun`` and a ``Job`` of kind
``scheduled_prediction``; the job goes to the Redis worker, or to a small
in-process executor when there is none (same pattern as file batch jobs).
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Job, PredictionRun, PredictionSchedule, get_session
from pycaret_server.pred_schedules import limits, runner, timetable
from pycaret_server.pred_schedules.errors import RunError

_log = logging.getLogger("pycaret.predsched")

JOB_KIND = "scheduled_prediction"
SCHEDULER_PREFIX = "pred:"
PURGE_JOB_ID = "system:pred-purge"
#: A run still queued / running after this long is marked failed by the purge.
STUCK_AFTER = timedelta(hours=2)

_executor: ThreadPoolExecutor | None = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-predsched")
    return _executor


# ------------------------------------------------------------------ queueing


def new_run(db: Session, sched: PredictionSchedule, trigger: str, user_id: str | None) -> PredictionRun:
    """Create the queued run + job rows (committed). The caller submits it."""
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload={"schedule_id": sched.id},
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    run = PredictionRun(
        schedule_id=sched.id,
        workspace_id=sched.workspace_id,
        job_id=job.id,
        status="queued",
        trigger=trigger,
        created_by=user_id,
    )
    db.add(run)
    db.flush()
    job.payload = {"prediction_run_id": run.id, "schedule_id": sched.id}
    db.commit()
    db.refresh(run)
    return run


def _run_inprocess(run_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status = "running"
            job.started_at = datetime.now(UTC)
            job.attempts += 1
            session.commit()
        try:
            status, error = runner.execute_run(run_id)
        except Exception as exc:  # noqa: BLE001 - execute_run should not raise
            _log.exception("prediction run %s crashed", run_id)
            status, error = "failed", f"{type(exc).__name__}: {exc}"
        if job is not None:
            job.status = "succeeded" if status == "succeeded" else "failed"
            job.error = None if status == "succeeded" else error
            job.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def submit(run_id: str, job_id: str | None) -> Future | None:
    """Hand the run to the Redis queue, or the in-process executor as fallback."""
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(_run_inprocess, run_id, job_id)


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="scheduled_prediction"``."""
    run_id = (job.payload or {}).get("prediction_run_id")
    if not run_id:
        raise ValueError("scheduled_prediction payload missing prediction_run_id")
    run = session.get(PredictionRun, run_id)
    if run is None or run.job_id != job.id:
        _log.warning("job %s: payload names a prediction run of another job", job.id)
        raise ValueError("job payload does not match its prediction run")
    status, error = runner.execute_run(run_id)
    if status != "succeeded":
        raise RuntimeError(error or "scheduled prediction failed")


# ----------------------------------------------------------------- scheduler


def _fail_now(db: Session, run: PredictionRun, exc: RunError) -> None:
    run.status = "failed"
    run.error, run.error_code, run.error_params = str(exc), exc.code, dict(exc.params)
    run.finished_at = datetime.now(UTC)
    db.commit()


def fire(schedule_id: str) -> None:
    """A tick of the timetable: queue one run (never raises)."""
    try:
        with get_session() as db:
            sched = db.get(PredictionSchedule, schedule_id)
            if sched is None or not sched.enabled:
                return
            # One tick, one run: skip while a run of this schedule is still going.
            busy = db.scalar(
                select(PredictionRun.id).where(
                    PredictionRun.schedule_id == sched.id,
                    PredictionRun.status.in_(("queued", "running")),
                    PredictionRun.created_at > datetime.now(UTC) - STUCK_AFTER,
                )
            )
            if busy:
                _log.info("prediction schedule %s: previous run still going; skipped", sched.id)
                return
            run = new_run(db, sched, "schedule", sched.created_by)
            cap = limits.daily_runs_exhausted(db, sched.workspace_id)
            # new_run already counts itself, so "reached" means over the cap.
            if cap is not None and limits.runs_today(db, sched.workspace_id) > cap:
                _fail_now(
                    db,
                    run,
                    RunError(
                        f"daily run limit of {cap} reached", code="pred_daily_run_limit", max=cap
                    ),
                )
                return
            run_id, job_id = run.id, run.job_id
        submit(run_id, job_id)
    except Exception:  # noqa: BLE001 - a tick must never take the scheduler down
        _log.exception("could not queue a run of prediction schedule %s", schedule_id)


def schedule(sched: PredictionSchedule) -> None:
    """Add, replace or remove the schedule's job in the live scheduler."""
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
            trigger=timetable.trigger_for(sched.timetable, sched.timezone),
            id=job_id,
            kwargs={"schedule_id": sched.id},
            replace_existing=True,
            misfire_grace_time=600,
            coalesce=True,
            max_instances=1,
        )


def unschedule(schedule_id: str) -> None:
    from pycaret_server.scheduler import get_scheduler

    try:
        get_scheduler().remove_job(SCHEDULER_PREFIX + schedule_id)
    except Exception:  # noqa: BLE001 - already gone
        pass


def register_from_db() -> int:
    """Hydrate the scheduler from the enabled schedules. Returns how many loaded."""
    n = 0
    with get_session() as s:
        for row in s.scalars(
            select(PredictionSchedule).where(PredictionSchedule.enabled.is_(True))
        ).all():
            try:
                schedule(row)
                n += 1
            except Exception:  # noqa: BLE001
                _log.exception("failed to schedule prediction schedule %s", row.id)
    return n


# --------------------------------------------------------------------- purge


def purge(now: datetime | None = None) -> dict[str, int]:
    """Delete expired result files, old history rows and stuck runs (idempotent)."""
    from pycaret_server.storage import get_object_store

    now = now or datetime.now(UTC)
    settings = get_settings()
    counts = {"files": 0, "rows": 0, "stuck": 0}
    store = get_object_store()
    with get_session() as db:
        for run in db.scalars(
            select(PredictionRun).where(
                PredictionRun.status.in_(("queued", "running")),
                PredictionRun.created_at < now - STUCK_AFTER,
            )
        ).all():
            _fail_now(db, run, RunError("the run did not finish", code="pred_run_stuck"))
            counts["stuck"] += 1
        # The newest successful result of each schedule is what the link serves.
        latest: dict[str, str] = {}
        for sid, rid in db.execute(
            select(PredictionRun.schedule_id, PredictionRun.id)
            .where(PredictionRun.status == "succeeded", PredictionRun.output_uri.is_not(None))
            .order_by(PredictionRun.created_at.asc())
        ).all():
            latest[sid] = rid
        keep = set(latest.values())
        for run in db.scalars(
            select(PredictionRun).where(
                PredictionRun.output_uri.is_not(None), PredictionRun.output_expires_at < now
            )
        ).all():
            if run.id in keep:
                continue
            try:
                store.delete(run.output_uri)
            except Exception:  # noqa: BLE001
                _log.info("could not delete %s", run.id, exc_info=True)
            run.output_uri = None
            counts["files"] += 1
        cutoff = now - timedelta(days=settings.pred_history_retention_days)
        for run in db.scalars(
            select(PredictionRun).where(PredictionRun.created_at < cutoff)
        ).all():
            if run.id in keep:
                continue
            if run.output_uri:
                try:
                    store.delete(run.output_uri)
                except Exception:  # noqa: BLE001
                    pass
            db.delete(run)
            counts["rows"] += 1
        db.commit()
    return counts


def delete_files(db: Session, schedule_id: str) -> None:
    """Delete every stored result of a schedule (before its rows go)."""
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    for uri in db.scalars(
        select(PredictionRun.output_uri).where(
            PredictionRun.schedule_id == schedule_id, PredictionRun.output_uri.is_not(None)
        )
    ).all():
        try:
            store.delete(uri)
        except Exception:  # noqa: BLE001
            _log.info("could not delete a result file of %s", schedule_id, exc_info=True)


def run_purge() -> None:
    try:
        purge()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("prediction purge failed")
    try:
        from pycaret_server import crm_push

        crm_push.reap_stuck()
    except Exception:  # noqa: BLE001
        _log.exception("crm push clean-up failed")
    try:
        from pycaret_server.actions import dispatch

        dispatch.purge()
    except Exception:  # noqa: BLE001
        _log.exception("action delivery purge failed")


def schedule_purge() -> None:
    """Run :func:`purge` every ``PYCARET_PRED_PURGE_INTERVAL_MINUTES``."""
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    get_scheduler().add_job(
        run_purge,
        IntervalTrigger(minutes=get_settings().pred_purge_interval_minutes),
        id=PURGE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
