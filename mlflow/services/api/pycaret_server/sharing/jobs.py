"""Queueing, admission and clean-up of share renders.

A new share is returned at once with status ``rendering``; a ``share_render``
job on the worker queue draws its charts in a child process that is killed at
``share_render_timeout_seconds``. Without Redis (single-process installs) the
same job runs on one background thread, which only waits for the child.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, exists, func, or_, select, text, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Job, RunShare, RunShareImage, User, WorkspaceMember, get_session
from pycaret_server.errors import ApiError

_log = logging.getLogger("pycaret.share")

JOB_KIND = "share_render"
_executor: ThreadPoolExecutor | None = None


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _stale_before() -> datetime:
    return datetime.now(UTC) - timedelta(seconds=get_settings().share_render_timeout_seconds * 2 + 60)


# ---------------------------------------------------------------- admission


def active_filter(now: datetime | None = None) -> list[Any]:
    now = now or datetime.now(UTC)
    return [
        RunShare.revoked_at.is_(None),
        (RunShare.expires_at.is_(None)) | (RunShare.expires_at > now),
    ]


def count_active(db: Session, workspace_id: str) -> int:
    """Working links of a workspace, counted in SQL (no payload or image loaded)."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(RunShare)
            .where(RunShare.workspace_id == workspace_id, *active_filter())
        )
        or 0
    )


#: Key of the Postgres advisory lock that serialises creating shares.
ADMISSION_LOCK_KEY = 7_361_001


def lock_admission(db: Session) -> None:
    """Make "count the renders, then add one" atomic across API processes.

    On Postgres a transaction-level advisory lock is held until the caller
    commits (the share row is added in the same transaction). SQLite has a
    single writer already.
    """
    bind = db.get_bind()
    if bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": ADMISSION_LOCK_KEY})


def creator_gone_filter() -> Any:
    """SQL: the share's creator no longer exists, is inactive or left the workspace."""
    member = exists().where(
        WorkspaceMember.workspace_id == RunShare.workspace_id,
        WorkspaceMember.user_id == User.id,
    )
    alive = exists().where(
        User.id == RunShare.created_by,
        User.is_active.is_(True),
        or_(User.is_superuser.is_(True), member),
    )
    return or_(RunShare.created_by.is_(None), ~alive)


def revoke_orphans(db: Session, workspace_id: str | None = None) -> int:
    """Revoke the working links whose creator is gone (deletes their images, frees their cap)."""
    where: list[Any] = [*active_filter(), creator_gone_filter()]
    if workspace_id:
        where.append(RunShare.workspace_id == workspace_id)
    return revoke_shares(db, where)


def admit_render(db: Session, workspace_id: str) -> None:
    """Refuse a new share while the workspace (or the server) is already rendering."""
    s = get_settings()
    lock_admission(db)
    revoke_orphans(db, workspace_id)
    rendering = [RunShare.status == "rendering", RunShare.created_at > _stale_before()]
    mine = db.scalar(
        select(func.count())
        .select_from(RunShare)
        .where(RunShare.workspace_id == workspace_id, *rendering)
    )
    total = db.scalar(select(func.count()).select_from(RunShare).where(*rendering))
    if (mine or 0) >= 1 or (total or 0) >= s.share_render_global_cap:
        raise ApiError(
            429,
            "share_render_busy",
            "another link is still being prepared; try again in a minute",
            headers={"Retry-After": "60"},
        )
    used = db.scalar(
        select(func.coalesce(func.sum(RunShare.image_bytes), 0)).where(
            RunShare.workspace_id == workspace_id, *active_filter()
        )
    )
    if int(used or 0) >= s.share_max_bytes_per_workspace:
        raise ApiError(
            409,
            "share_storage_full",
            "this workspace's public links use all their space; turn one off to create another",
        )


# --------------------------------------------------------------------- jobs


def new_job(db: Session, share_id: str) -> Job:
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload={"share_id": share_id},
        max_attempts=1,
        queue=get_settings().share_render_queue,
    )
    db.add(job)
    db.flush()
    return job


def execute(share_id: str) -> tuple[bool, str]:
    """Render in a child process with the hard deadline; mark the share failed if it did not finish."""
    from pycaret_server.sharing import charts

    ok, reason = charts.run_isolated(share_id, get_settings().share_render_timeout_seconds)
    if not ok:
        _log.warning("share render of %s did not finish (%s)", share_id, reason)
        charts.mark_failed(share_id)
    return ok, reason


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="share_render"``."""
    share_id = (job.payload or {}).get("share_id")
    share = session.get(RunShare, share_id) if share_id else None
    if share is None:
        raise ValueError("share render job names no share")
    session.commit()  # no transaction stays open while the child draws
    ok, reason = execute(share.id)
    if not ok:
        raise RuntimeError(f"share render failed: {reason}")


def _run_inprocess(share_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status = "running"
            job.started_at = datetime.now(UTC)
            job.attempts += 1
            session.commit()
        try:
            ok, reason = execute(share_id)
        except Exception as exc:  # noqa: BLE001
            _log.exception("share render %s crashed", share_id)
            ok, reason = False, type(exc).__name__
        if job is not None:
            job.status = "succeeded" if ok else "failed"
            job.error = None if ok else reason
            job.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def submit(share_id: str, job_id: str | None) -> None:
    """Hand the render to the Redis queue, or one background thread as the fallback."""
    global _executor
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue=settings.share_render_queue, redis_url=settings.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; rendering in-process")
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pyc-share")
    _executor.submit(_run_inprocess, share_id, job_id)


# -------------------------------------------------------------------- purge


def revoke_shares(db: Session, where: list[Any], revoked_by: str | None = None) -> int:
    """Revoke every share matching ``where`` and drop its images now."""
    ids = list(db.scalars(select(RunShare.id).where(RunShare.revoked_at.is_(None), *where)).all())
    if not ids:
        return 0
    db.execute(delete(RunShareImage).where(RunShareImage.share_id.in_(ids)))
    db.execute(
        update(RunShare)
        .where(RunShare.id.in_(ids))
        .values(revoked_at=datetime.now(UTC), revoked_by=revoked_by, image_count=0, image_bytes=0)
    )
    return len(ids)


def purge(db: Session | None = None) -> dict[str, int]:
    """Delete the images of expired links, old revoked or expired rows, and fail stuck renders."""
    own = db is None
    session = db or get_session()
    try:
        s = get_settings()
        now = datetime.now(UTC)
        out = {"images": 0, "rows": 0, "stuck": 0, "orphans": 0}
        out["orphans"] = revoke_orphans(session)
        expired = list(
            session.scalars(
                select(RunShare.id).where(
                    RunShare.expires_at.is_not(None), RunShare.expires_at <= now
                )
            ).all()
        )
        if expired:
            res = session.execute(delete(RunShareImage).where(RunShareImage.share_id.in_(expired)))
            out["images"] = int(res.rowcount or 0)
            session.execute(
                update(RunShare)
                .where(RunShare.id.in_(expired))
                .values(image_count=0, image_bytes=0)
            )
        cutoff = now - timedelta(days=s.share_purge_after_days)
        old = list(
            session.scalars(
                select(RunShare.id).where(
                    (RunShare.revoked_at < cutoff)
                    | (RunShare.expires_at.is_not(None) & (RunShare.expires_at < cutoff))
                )
            ).all()
        )
        if old:
            session.execute(delete(RunShareImage).where(RunShareImage.share_id.in_(old)))
            session.execute(delete(RunShare).where(RunShare.id.in_(old)))
            out["rows"] = len(old)
        res = session.execute(
            update(RunShare)
            .where(RunShare.status == "rendering", RunShare.created_at < _stale_before())
            .values(status="failed")
        )
        out["stuck"] = int(res.rowcount or 0)
        session.commit()
        return out
    finally:
        if own:
            session.close()
