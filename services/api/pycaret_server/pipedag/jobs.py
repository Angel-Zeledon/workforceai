"""Steps run as jobs on the worker queue, not in the API process.

The driver of a run (``engine.execute_run``) only decides *what* runs next. Each step instance is
dispatched as a ``Job`` of kind ``pipedag_step``: to the Redis worker (``pycaret-server worker``)
when ``runs_backend == "redis"``, otherwise to a small in-process pool (same pattern as the other
job kinds). The worker handler runs the step, heartbeats the job, follows the run's cancel flag
and enforces the step timeout: when a handler call blocks past its deadline the step is marked
failed from the watchdog even though the call itself cannot be interrupted.

The driver waits for the job (:func:`dispatch_and_wait`) and also guards against a lost worker: a
running job whose heartbeat went silent is cancelled and the step marked failed (or retried by
the next attempt of the run).
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from pycaret_server.config import get_settings
from pycaret_server.db import Job, get_session
from pycaret_server.pipedag.models import PipedagRun, PipedagStepRun

_log = logging.getLogger(__name__)

JOB_KIND = "pipedag_step"
HEARTBEAT_EVERY = 2.0
#: Extra seconds after the deadline before the watchdog gives up on a blocked call.
TIMEOUT_GRACE = 5.0
TERMINAL = ("succeeded", "failed", "cancelled")

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=24, thread_name_prefix="pyc-pipedag-step")
        return _executor


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ---------------------------------------------------------------- dispatching


def submit(job_id: str) -> Future | None:
    """Queue the job on Redis, or run it on the in-process pool when there is no Redis."""
    s = get_settings()
    if s.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=s.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running the step in-process")
    return _get_executor().submit(_run_inprocess, job_id)


def _run_inprocess(job_id: str) -> None:
    """The worker's claim-run-settle cycle for the in-process pool."""
    with get_session() as session:
        res = session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "queued")
            .values(status="running", locked_by="inprocess", locked_at=_now(), started_at=_now(),
                    heartbeat_at=_now(), attempts=Job.attempts + 1)
        )
        session.commit()
        if not res.rowcount:
            return
        job = session.get(Job, job_id)
        try:
            handle_job(job, session)
            values = {"status": "succeeded"}
        except Exception as exc:  # noqa: BLE001
            _log.warning("pipeline step job %s failed: %s", job_id, type(exc).__name__)
            session.rollback()
            values = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500]}
        for attempt in range(6):  # a busy database (SQLite) must not lose the outcome
            try:
                session.execute(
                    update(Job)
                    .where(Job.id == job_id, Job.status != "cancelled")
                    .values(finished_at=_now(), locked_by=None, **values)
                )
                session.commit()
                break
            except OperationalError:
                session.rollback()
                time.sleep(0.2 * (attempt + 1))


def dispatch_and_wait(run_id: str, key: str, cancel: threading.Event) -> None:
    """Run one step instance as a job and block until the job (and so the step) is settled.

    Never raises: a lost worker or a crashed job is written to the step row.
    """
    from pycaret_server.pipedag import engine

    with get_session() as db:
        job = Job(
            kind=JOB_KIND,
            status="queued",
            payload={"run_id": run_id, "key": key},
            max_attempts=1,
        )
        db.add(job)
        db.commit()
        job_id = job.id
    try:
        submit(job_id)
    except Exception as exc:  # noqa: BLE001
        engine._set_row(  # noqa: SLF001
            run_id, key, status="failed", error=f"{type(exc).__name__}: {exc}"[:2000],
            error_code="pipeline_step_failed", error_params={"detail": "dispatch"}, finished_at=_now(),
        )
        return
    stale = _stale_seconds()
    sent_cancel = False
    delay = 0.1
    while True:
        with get_session() as s:
            job = s.get(Job, job_id)
            if job is None:
                return
            status, beat = job.status, _aware(job.heartbeat_at) or _aware(job.locked_at)
            error = job.error
        if status in TERMINAL:
            _settle_step(run_id, key, status, error)
            return
        if cancel.is_set() and not sent_cancel:
            sent_cancel = True  # the worker sees run.cancel_requested; a queued job is withdrawn below
            with get_session() as s:
                s.execute(
                    update(Job).where(Job.id == job_id, Job.status == "queued")
                    .values(status="cancelled", finished_at=_now())
                )
                s.commit()
        if status == "running" and beat is not None and (_now() - beat).total_seconds() > stale:
            with get_session() as s:
                s.execute(
                    update(Job).where(Job.id == job_id, Job.status == "running")
                    .values(status="cancelled", finished_at=_now(), error="worker lost", locked_by=None)
                )
                s.commit()
            engine._set_row(  # noqa: SLF001
                run_id, key, status="failed", error="the worker running this step stopped responding",
                error_code="pipeline_step_failed", error_params={"detail": "worker lost"}, finished_at=_now(),
            )
            return
        time.sleep(delay)
        delay = min(delay * 1.5, 1.5)


def _stale_seconds() -> float:
    """Silence of a running step job (no heartbeat) after which its worker counts as lost."""
    return float(max(30, int(get_settings().pipedag_stale_run_seconds)))


def _settle_step(run_id: str, key: str, job_status: str, error: str | None) -> None:
    """A job that ended while its step still looks active means the step crashed or was withdrawn."""
    from pycaret_server.pipedag import engine

    with get_session() as s:
        row = s.scalars(
            select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
        ).first()
        if row is None or row.status not in ("running", "pending"):
            return
        run = s.get(PipedagRun, run_id)
        cancelled = job_status == "cancelled" and run is not None and run.cancel_requested
    if cancelled:
        engine._set_row(run_id, key, status="cancelled", finished_at=_now())  # noqa: SLF001
        return
    engine._set_row(  # noqa: SLF001
        run_id, key, status="failed", error=(error or "the step job ended without a result")[:2000],
        error_code="pipeline_step_failed", error_params={"detail": (error or "job ended")[:200]},
        finished_at=_now(),
    )


# ------------------------------------------------------------- worker handler


def handle_job(job: Job, session) -> None:
    """Worker handler for ``kind="pipedag_step"``: run the step, heartbeat, cancel, time out."""
    from pycaret_server.pipedag import engine

    run_id = str((job.payload or {}).get("run_id") or "")
    key = str((job.payload or {}).get("key") or "")
    if not run_id or not key:
        raise ValueError("pipedag_step payload needs run_id and key")
    cancel = engine.cancel_event(run_id)
    job_id = job.id
    worker = threading.Thread(
        target=engine._run_unit, args=(run_id, key, cancel), name=f"pipedag-{key}", daemon=True  # noqa: SLF001
    )
    worker.start()
    last_beat = 0.0
    timed_out_at: float | None = None
    while worker.is_alive():
        worker.join(0.25)
        now = time.monotonic()
        if now - last_beat >= HEARTBEAT_EVERY:
            last_beat = now
            with get_session() as s:
                s.execute(update(Job).where(Job.id == job_id).values(heartbeat_at=_now()))
                run = s.get(PipedagRun, run_id)
                if run is not None and run.cancel_requested:
                    cancel.set()
                step_state = _step_deadline(s, run, key)
                s.commit()
            if step_state is not None and _now() >= step_state + timedelta(seconds=TIMEOUT_GRACE):
                timed_out_at = timed_out_at or now
        if timed_out_at is not None and worker.is_alive():
            # The handler call is blocked past its deadline: fail the step from here
            # (the run's shared cancel flag stays untouched: this is a step failure, not a cancel).
            worker.join(TIMEOUT_GRACE)
            if worker.is_alive():
                _fail_timeout(run_id, key)
                return


def _step_deadline(session, run: PipedagRun | None, key: str) -> datetime | None:
    if run is None:
        return None
    row = session.scalars(
        select(PipedagStepRun).where(PipedagStepRun.run_id == run.id, PipedagStepRun.key == key)
    ).first()
    if row is None or row.status != "running" or row.started_at is None:
        return None
    step = next((s for s in run.spec["steps"] if s["id"] == row.step_id), None)
    timeout = (step or {}).get("timeout_seconds")
    if not timeout:
        return None
    return _aware(row.started_at) + timedelta(seconds=timeout)  # type: ignore[operator]


def _fail_timeout(run_id: str, key: str) -> None:
    from pycaret_server.pipedag import engine

    with get_session() as s:
        row = s.scalars(
            select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
        ).first()
        run = s.get(PipedagRun, run_id)
        step = next((x for x in (run.spec["steps"] if run else []) if row and x["id"] == row.step_id), None)
        if row is None or row.status != "running":
            return
        limit = (step or {}).get("timeout_seconds")
    engine._set_row(  # noqa: SLF001
        run_id, key, status="failed", error=f"timed out after {limit}s (the call did not return)",
        error_code="pipeline_step_timeout", error_params={"step_id": key, "limit": limit},
        finished_at=_now(),
    )
