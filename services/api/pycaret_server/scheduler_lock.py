"""Leader lock for the in-process scheduler (several API replicas, one runs the jobs).

Every replica starts its own APScheduler from the same ``scheduled_jobs`` rows, so
without a lock a tick fires once per replica. The lock is a *lease*: one row in
``scheduler_leases`` that a process owns until ``expires_at``. Taking or renewing it
is a single compare-and-set (``UPDATE ... WHERE holder = me OR expires_at < now``,
or an ``INSERT`` when the row does not exist), which behaves the same on SQLite and
PostgreSQL. Every user-schedule tick goes through :func:`leader_gate`; a replica that
does not hold the lease skips the tick. A heartbeat job renews the lease while the
process lives; a clean shutdown releases it; a crash loses at most the lease time.

As a second line of defence a tick is also *claimed* (``scheduler_ticks``: unique per
job and time slot) so that two processes that briefly both believe they lead (clock
skew, a lease that expired during a long GC pause) still run the tick once.

If the lease tables are missing (a replica running ahead of its migration) the gate
fails open and logs a warning: a duplicate tick is better than no scheduling at all.
"""

from __future__ import annotations

import functools
import logging
import os
import socket
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, delete, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError

from pycaret_server.db import get_session
from pycaret_server.pipedag.models import SchedulerLease, SchedulerTick

_log = logging.getLogger(__name__)

LEASE_NAME = "scheduler"
LEASE_HEARTBEAT_JOB_ID = "system:scheduler-lease"
#: Width (seconds) of the time slot a tick is claimed in.
TICK_SLOT_SECONDS = 5

#: Unique per process (and per restart): host, pid and a random suffix.
PROCESS_ID = f"{socket.gethostname()[:40]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _now() -> datetime:
    return datetime.now(UTC)


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def enabled() -> bool:
    return bool(_settings().scheduler_leader_lock)


def lease_seconds() -> int:
    return int(_settings().scheduler_lease_seconds)


def acquire(
    name: str = LEASE_NAME,
    holder: str | None = None,
    ttl_seconds: int | None = None,
    *,
    now: datetime | None = None,
) -> bool:
    """Take or renew the lease ``name``; ``True`` when ``holder`` holds it afterwards."""
    holder = holder or PROCESS_ID
    ttl = ttl_seconds if ttl_seconds is not None else lease_seconds()
    now = now or _now()
    expires = now + timedelta(seconds=ttl)
    with get_session() as s:
        res = s.execute(
            update(SchedulerLease)
            .where(
                SchedulerLease.name == name,
                or_(SchedulerLease.holder == holder, SchedulerLease.expires_at < now),
            )
            .values(
                acquired_at=case((SchedulerLease.holder == holder, SchedulerLease.acquired_at), else_=now),
                holder=holder,
                expires_at=expires,
            )
        )
        if res.rowcount:
            s.commit()
            return True
        s.add(SchedulerLease(name=name, holder=holder, acquired_at=now, expires_at=expires))
        try:
            s.commit()
            return True
        except IntegrityError:
            s.rollback()
            return False


def release(name: str = LEASE_NAME, holder: str | None = None) -> bool:
    """Give the lease up (only if ``holder`` owns it); a standby takes over at its next tick."""
    holder = holder or PROCESS_ID
    with get_session() as s:
        res = s.execute(
            update(SchedulerLease)
            .where(SchedulerLease.name == name, SchedulerLease.holder == holder)
            .values(expires_at=_now() - timedelta(seconds=1))
        )
        s.commit()
        return bool(res.rowcount)


def current(name: str = LEASE_NAME, *, now: datetime | None = None) -> dict[str, Any]:
    """Who holds the lease: ``{holder, is_me, acquired_at, expires_at, active}``."""
    now = now or _now()
    with get_session() as s:
        row = s.get(SchedulerLease, name)
        if row is None:
            return {"holder": None, "is_me": False, "acquired_at": None, "expires_at": None, "active": False}
        exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
        acq = row.acquired_at if row.acquired_at.tzinfo else row.acquired_at.replace(tzinfo=UTC)
        active = exp > now
        return {
            "holder": row.holder,
            "is_me": row.holder == PROCESS_ID and active,
            "acquired_at": acq.isoformat(),
            "expires_at": exp.isoformat(),
            "active": active,
        }


def slot_for(now: datetime) -> str:
    ts = int(now.timestamp()) // TICK_SLOT_SECONDS * TICK_SLOT_SECONDS
    return str(ts)


def claim_tick(job_id: str, slot: str, holder: str | None = None) -> bool:
    """``True`` for the first claim of (job, slot); ``False`` for any later one."""
    with get_session() as s:
        s.add(SchedulerTick(job_id=job_id, slot=slot, holder=holder or PROCESS_ID, claimed_at=_now()))
        try:
            s.commit()
            return True
        except IntegrityError:
            s.rollback()
            return False


def prune_ticks(older_than_hours: int = 24) -> int:
    with get_session() as s:
        res = s.execute(delete(SchedulerTick).where(SchedulerTick.claimed_at < _now() - timedelta(hours=older_than_hours)))
        s.commit()
        return int(res.rowcount or 0)


def may_run(job_id: str, *, now: datetime | None = None) -> bool:
    """Whether this process runs the tick of ``job_id`` (leader + first claim of the slot)."""
    if not enabled():
        return True
    now = now or _now()
    try:
        if not acquire(now=now):
            _log.debug("scheduler: not the leader, skipping tick of %s", job_id)
            return False
        if not claim_tick(job_id, slot_for(now)):
            _log.info("scheduler: tick of %s already claimed in this slot, skipping", job_id)
            return False
    except (OperationalError, ProgrammingError):
        _log.warning("scheduler lease tables are missing; running the tick without a lock", exc_info=True)
        return True
    return True


def leader_gate(handler: Callable[..., None]) -> Callable[..., None]:
    """Wrap a scheduled-job handler so only the leader replica runs its ticks."""

    @functools.wraps(handler)
    def gated(job_id: str, *args: Any, **kwargs: Any) -> None:
        if may_run(job_id):
            handler(job_id, *args, **kwargs)

    return gated


def heartbeat() -> None:
    """Renew (or take) the lease; called by the heartbeat job so an idle leader keeps it."""
    if not enabled():
        return
    try:
        acquire()
        prune_ticks()
    except Exception:  # noqa: BLE001 - the next beat retries
        _log.warning("scheduler lease heartbeat failed", exc_info=True)


def schedule_heartbeat() -> None:
    """Register the heartbeat job (every third of the lease time)."""
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    if not enabled():
        return
    get_scheduler().add_job(
        heartbeat,
        IntervalTrigger(seconds=max(2, lease_seconds() // 3)),
        id=LEASE_HEARTBEAT_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    heartbeat()


def release_on_shutdown() -> None:
    if not enabled():
        return
    try:
        release()
    except Exception:  # noqa: BLE001
        _log.debug("could not release the scheduler lease", exc_info=True)


def state_for_tests() -> list[tuple[str, str]]:
    with get_session() as s:
        return [(r.name, r.holder) for r in s.scalars(select(SchedulerLease))]
