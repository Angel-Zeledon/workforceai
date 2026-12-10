"""Run evidence-pack generation as a background job (in-process pool, or the Redis worker)."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import EvidencePack, Job, get_session
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

JOB_KIND = "evidence_pack"
ACTIVE = ("queued", "running")

_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=get_settings().evidence_workers, thread_name_prefix="pyc-evidence"
            )
        return _executor


def enqueue(db: Session, pack: EvidencePack) -> None:
    """Create the queue row for ``pack`` (already added to ``db``), commit and submit it."""
    q = Job(kind=JOB_KIND, status="queued", payload={"pack_id": pack.id}, max_attempts=1)
    db.add(q)
    db.flush()
    pack.job_id = q.id
    db.commit()
    submit(pack.id, q.id)


def submit(pack_id: str, job_id: str | None) -> Future | None:
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(run_inprocess, pack_id, job_id)


def _set(session: Session, pack_id: str, allowed: tuple[str, ...], **values: Any) -> bool:
    res = session.execute(
        update(EvidencePack)
        .where(EvidencePack.id == pack_id, EvidencePack.status.in_(allowed))
        .values(updated_at=datetime.now(UTC), **values)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return bool(res.rowcount)


def execute(pack_id: str) -> str:
    """Build the pack; returns the final status."""
    from pycaret_server import audit
    from pycaret_server.evidence import builder

    session = get_session()
    try:
        pack = session.get(EvidencePack, pack_id)
        if pack is None:
            return "failed"
        if not _set(session, pack_id, ("queued",), status="running", started_at=datetime.now(UTC)):
            return pack.status
        session.refresh(pack)
        try:
            facts = builder.build(session, pack)
        except ApiError as exc:
            session.rollback()
            _set(session, pack_id, ACTIVE, status="failed", error_code=exc.code,
                 finished_at=datetime.now(UTC))
            return "failed"
        except Exception:  # noqa: BLE001
            session.rollback()
            _log.exception("evidence pack %s failed", pack_id)
            _set(session, pack_id, ACTIVE, status="failed", error_code="evidence_pack_failed",
                 finished_at=datetime.now(UTC))
            return "failed"
        _set(session, pack_id, ACTIVE, status="succeeded", finished_at=datetime.now(UTC), **facts)
        pack = session.get(EvidencePack, pack_id)
        audit.record_event(
            session,
            "evidence.generated",
            user_id=pack.requested_by,
            workspace_id=pack.workspace_id,
            target_type="evidence_pack",
            target_id=pack.id,
            payload={"deployment_id": pack.deployment_id, "sha256": pack.sha256,
                     "manifest_sha256": pack.manifest_sha256, "files": pack.file_count},
        )
        session.commit()
        return "succeeded"
    finally:
        session.close()


def run_inprocess(pack_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        q = session.get(Job, job_id) if job_id else None
        if q is not None:
            q.status = "running"
            q.started_at = datetime.now(UTC)
            q.attempts += 1
            session.commit()
        try:
            final = execute(pack_id)
        except Exception:  # noqa: BLE001
            _log.exception("evidence job %s crashed", pack_id)
            final = "failed"
        if q is not None:
            q.status = "succeeded" if final == "succeeded" else "failed"
            q.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="evidence_pack"``."""
    pack_id = (job.payload or {}).get("pack_id")
    row = session.get(EvidencePack, pack_id) if pack_id else None
    if row is None or row.job_id != job.id:
        raise ValueError("job payload does not match its evidence pack")
    execute(pack_id)
