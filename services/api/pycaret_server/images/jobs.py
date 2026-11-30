"""Dispatch of ``kind="image_embed"`` jobs (Redis queue or in-process executor)."""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime

from pycaret_server.config import get_settings
from pycaret_server.db import Job, get_session

_log = logging.getLogger(__name__)
_executor: ThreadPoolExecutor | None = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        # One embedding job at a time per process: it already uses the cores.
        _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pyc-image")
    return _executor


def _run_inprocess(job_id: str) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None:
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        job.attempts += 1
        session.commit()
        try:
            handle_job(job, session)
            job.status = "succeeded"
            job.error = None
        except Exception as exc:  # noqa: BLE001
            _log.warning("image embedding job %s failed: %s", job_id, exc)
            session.rollback()
            job = session.get(Job, job_id)
            job.status = "failed"  # type: ignore[union-attr]
            job.error = type(exc).__name__  # type: ignore[union-attr]  (details are in the log)
        job.finished_at = datetime.now(UTC)  # type: ignore[union-attr]
        session.commit()
    finally:
        session.close()


def submit(job_id: str) -> Future | None:
    s = get_settings()
    if s.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=s.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(_run_inprocess, job_id)


def handle_job(job: Job, session) -> None:
    """Worker handler for ``kind="image_embed"``."""
    from pycaret_server.images.features import run_embedding_job

    source_id = (job.payload or {}).get("data_source_id")
    if not source_id:
        raise ValueError("image_embed payload missing data_source_id")
    run_embedding_job(session, str(source_id), job.id)
