"""Background computation of validation and monitoring reports.

Running the tests scores up to 20 000 rows per sample with the model, so it is
a ``jobs`` row of kind ``validation_report`` (no table of its own) run by the
worker (Redis backend) or the in-process pool. The row's ``payload`` carries
the request, the progress and, when done, the id of the report it wrote, or
a coded error. ``correlation_id`` is the report id (a validation run) or the
deployment id (a monitoring report now), so "one at a time" is one query.
Cancelling sets ``status='cancelled'``; the computation checks it between
phases and stops without writing anything.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, Job, ValidationReport
from pycaret_server.db.session import get_session
from pycaret_server.errors import ApiError, coded_params

_log = logging.getLogger(__name__)

JOB_KIND = "validation_report"
ACTIVE = ("queued", "running")
PHASES: dict[str, tuple[str, ...]] = {
    "validation": ("loading", "out_of_time", "tests", "saving"),
    "monitoring": ("loading", "live", "tests", "saving"),
}
_executor: ThreadPoolExecutor | None = None


class Cancelled(Exception):
    """The job was cancelled; nothing is written."""


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-valreport")
    return _executor


def _cutoff() -> datetime:
    from pycaret_server.billing import plans

    return plans._fresh_cutoff()  # noqa: SLF001


def _aware(v: datetime | None) -> datetime | None:
    if v is None:
        return None
    return v if v.tzinfo else v.replace(tzinfo=UTC)


def is_stale(job: Job) -> bool:
    """A queued / running job not touched for a while: its worker is gone."""
    updated = _aware(job.updated_at)
    return job.status in ACTIVE and updated is not None and updated < _cutoff()


# ------------------------------------------------------------------ rows


def active_job(db: Session, key: str) -> Job | None:
    """The queued or running (not stale) job of a report id or deployment id."""
    return db.scalars(
        select(Job)
        .where(
            Job.kind == JOB_KIND,
            Job.correlation_id == key,
            Job.status.in_(ACTIVE),
            Job.updated_at >= _cutoff(),
        )
        .order_by(Job.created_at.desc())
        .limit(1)
    ).first()


def latest_job(db: Session, key: str) -> Job | None:
    return db.scalars(
        select(Job)
        .where(Job.kind == JOB_KIND, Job.correlation_id == key)
        .order_by(Job.created_at.desc())
        .limit(1)
    ).first()


def already_running(job: Job) -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "valreport_already_running",
        "the tests of this report are already running; wait for them or cancel them",
        job_id=job.id,
    )


def start(db: Session, mode: str, key: str, payload: dict[str, Any]) -> Job:
    """Queue a computation (409 ``valreport_already_running`` when one is in flight)."""
    if active := active_job(db, key):
        raise already_running(active)
    phases = PHASES[mode]
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload={
            **payload,
            "mode": mode,
            "progress": {"phase": "queued", "done": 0, "total": len(phases)},
        },
        max_attempts=1,
        correlation_id=key,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    submit(job.id)
    return job


def submit(job_id: str) -> None:
    """Redis queue when configured, else the in-process pool."""
    settings = get_settings()
    if settings.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    _get_executor().submit(_run_inprocess, job_id)


def _run_inprocess(job_id: str) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None or job.status != "queued":
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        job.attempts += 1
        session.commit()
        try:
            handle_job(job, session)
            final, error = "succeeded", None
        except Exception as exc:  # noqa: BLE001
            final, error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status != "cancelled")
            .values(status=final, error=error, finished_at=datetime.now(UTC))
            .execution_options(synchronize_session=False)
        )
        session.commit()
    finally:
        session.close()


def cancel(db: Session, job: Job) -> Job:
    """Stop a queued or running job. A finished one is returned unchanged."""
    if job.status in ACTIVE:
        job.status = "cancelled"
        job.locked_by = None
        job.finished_at = datetime.now(UTC)
        job.payload = {
            **(job.payload or {}),
            "progress": {**((job.payload or {}).get("progress") or {}), "phase": "cancelled"},
        }
        db.commit()
        db.refresh(job)
    return job


# -------------------------------------------------------------- execution


def _save(session: Session, job: Job, **changes: Any) -> None:
    job.payload = {**(job.payload or {}), **changes}
    session.commit()


def handle_job(job: Job, session: Session) -> None:
    """Compute the report of ``job`` (worker handler and in-process path)."""
    from pycaret_server.valreport import service as S

    p = dict(job.payload or {})
    job_id = job.id
    mode = str(p.get("mode") or "validation")
    phases = PHASES.get(mode, PHASES["validation"])

    def cancelled() -> bool:
        return session.scalar(select(Job.status).where(Job.id == job_id)) == "cancelled"

    def step(phase: str) -> None:
        if cancelled():
            raise Cancelled
        done = phases.index(phase) if phase in phases else 0
        _save(session, job, progress={"phase": phase, "done": done, "total": len(phases)})

    lang = "es" if p.get("lang") == "es" else "en"
    try:
        if mode == "monitoring":
            d = session.get(Deployment, p.get("deployment_id"))
            if d is None or d.workspace_id != p.get("workspace_id"):
                raise ApiError(
                    status.HTTP_404_NOT_FOUND,
                    "valreport_model_gone",
                    "the deployment of this report no longer exists",
                )
            r = S.run_monitoring(session, d, p.get("created_by"), dict(p.get("spec") or {}), lang, step=step)
        else:
            r = session.get(ValidationReport, p.get("report_id"))
            if r is None or r.workspace_id != p.get("workspace_id"):
                raise ApiError(
                    status.HTTP_404_NOT_FOUND,
                    "valreport_report_gone",
                    "the report was deleted while its tests were running",
                )
            r = S.run_validation(session, r, lang, step=step)
        if cancelled():
            return
        _save(
            session,
            job,
            result={"report_id": r.id, "overall": r.overall},
            progress={"phase": "done", "done": len(phases), "total": len(phases)},
        )
    except Cancelled:
        session.rollback()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        coded = exc if coded_params(exc)[0] else None
        if coded is None:
            _log.exception("validation report job %s failed", job_id)
            coded = ApiError(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "valreport_job_failed",
                "the tests could not finish",
                reason=f"{type(exc).__name__}: {exc}"[:300],
            )
        job = session.get(Job, job_id) or job
        _save(session, job, error=_error(coded))
        raise


# ---------------------------------------------------------------- reading


def _error(exc: BaseException) -> dict[str, Any]:
    code, params = coded_params(exc)
    message = exc.detail if isinstance(exc, ApiError) else str(exc)
    return {"code": code, "message": str(message)[:500], "params": params}


def _stale_error() -> dict[str, Any]:
    return _error(
        ApiError(
            status.HTTP_409_CONFLICT,
            "valreport_job_stale",
            "the computation stopped without finishing; run the tests again",
        )
    )


def _iso(v: datetime | None) -> str | None:
    v = _aware(v)
    return v.isoformat() if v else None


def serialise(job: Job) -> dict[str, Any]:
    p = job.payload or {}
    stale = is_stale(job)
    error = p.get("error")
    if stale and not error:
        error = _stale_error()
    return {
        "id": job.id,
        "mode": p.get("mode") or "validation",
        "report_id": p.get("report_id"),
        "deployment_id": p.get("deployment_id"),
        "status": "failed" if stale else job.status,
        "progress": p.get("progress") or {"phase": "queued", "done": 0, "total": 4},
        "error": error,
        "result": p.get("result"),
        "created_at": _iso(job.created_at),
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
    }


def for_report(db: Session, r: ValidationReport) -> dict[str, Any] | None:
    """The job to show next to a report: one in flight, or a failure newer than the results."""
    job = latest_job(db, r.id)
    if job is None:
        return None
    out = serialise(job)
    if out["status"] in ACTIVE:
        return out
    if out["status"] == "failed":
        computed = _aware(r.computed_at)
        created = _aware(job.created_at)
        if computed is None or (created is not None and created > computed):
            return out
    return None
