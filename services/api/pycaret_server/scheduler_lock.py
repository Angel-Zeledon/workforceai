"""Leader lock for the in-process scheduler (several API replicas, one runs the jobs).

Every replica starts its own APScheduler from the same ``scheduled_jobs`` rows, so
without a lock a tick fires once per replica. The lock is a *lease*: one row in
``scheduler_leases`` that a process owns until ``expires_at``. Taking or renewing it
is a single compare-and-set (``UPDATE ... WHERE holder = me OR expires_at < now``,
or an ``INSERT`` when the row does not exist), which behaves the same on SQLite and
PostgreSQL; with a Redis URL configured the same lease lives in Redis (see ``leader``). Every user-schedule tick goes through :func:`leader_gate`; a replica that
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
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError, ProgrammingError

from pycaret_server import leader
from pycaret_server.db import get_session
from pycaret_server.pipedag.models import SchedulerLease, SchedulerTick

_log = logging.getLogger(__name__)

LEASE_NAME = "scheduler"
LEASE_HEARTBEAT_JOB_ID = "system:scheduler-lease"
#: Width (seconds) of the time slot a tick is claimed in.
TICK_SLOT_SECONDS = 2

#: Unique per process (and per restart): host, pid and a random suffix.
PROCESS_ID = leader.PROCESS_ID


def _now() -> datetime:
    return datetime.now(UTC)


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def enabled() -> bool:
    return bool(_settings().scheduler_leader_lock)


def lease_seconds() -> int:
    return int(_settings().scheduler_lease_seconds)


def renew_interval() -> int:
    """Seconds between renewals: the setting, else a third of the lease (never above half)."""
    ttl = lease_seconds()
    configured = int(getattr(_settings(), "scheduler_lease_renew_seconds", 0) or 0)
    return max(1, min(configured or ttl // 3, ttl // 2))


_state_lock = threading.Lock()
_leading: dict[str, bool] = {}


def _note(name: str, leading: bool) -> None:
    """Log (once per change) that this process gained or lost the lease ``name``."""
    with _state_lock:
        prev = _leading.get(name)
        _leading[name] = leading
    if prev is None and not leading:
        return
    if leading and not prev:
        _log.info("scheduler: this process (%s) is now the leader for %r", PROCESS_ID, name)
    elif prev and not leading:
        _log.warning("scheduler: this process (%s) lost the leadership of %r", PROCESS_ID, name)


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
    backend = leader.get_backend()
    if now is not None and isinstance(backend, leader.DbLeaderBackend):
        ok = backend.acquire(name, holder, ttl, now=now)
    else:
        ok = backend.acquire(name, holder, ttl)
    if holder == PROCESS_ID:
        _note(name, ok)
    return ok


def release(name: str = LEASE_NAME, holder: str | None = None) -> bool:
    """Give the lease up (only if ``holder`` owns it); a standby takes over at its next tick."""
    holder = holder or PROCESS_ID
    ok = leader.get_backend().release(name, holder)
    if holder == PROCESS_ID:
        _note(name, False)
    return ok


def current(name: str = LEASE_NAME, *, now: datetime | None = None) -> dict[str, Any]:
    """Who holds the lease: ``{holder, is_me, acquired_at, expires_at, active, epoch, backend}``."""
    now = now or _now()
    backend = leader.get_backend()
    empty = {
        "holder": None,
        "is_me": False,
        "acquired_at": None,
        "expires_at": None,
        "active": False,
        "epoch": None,
        "backend": backend.kind,
    }
    if not isinstance(backend, leader.DbLeaderBackend):
        h = backend.holder(name)
        return {**empty, "holder": h, "is_me": h == PROCESS_ID, "active": h is not None}
    with get_session() as s:
        row = s.get(SchedulerLease, name)
        if row is None:
            return empty
        exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
        acq = row.acquired_at if row.acquired_at.tzinfo else row.acquired_at.replace(tzinfo=UTC)
        active = exp > now
        return {
            "holder": row.holder,
            "is_me": row.holder == PROCESS_ID and active,
            "acquired_at": acq.isoformat(),
            "expires_at": exp.isoformat(),
            "active": active,
            "epoch": row.epoch,
            "backend": backend.kind,
        }


def slot_for(now: datetime) -> str:
    ts = int(now.timestamp()) // TICK_SLOT_SECONDS * TICK_SLOT_SECONDS
    return str(ts)


def claim_tick(job_id: str, slot: str, holder: str | None = None) -> bool:
    """``True`` for the first claim of (job, slot); ``False`` for any later one."""
    return leader.get_backend().claim(f"{job_id}|{slot}", holder or PROCESS_ID, 3600)


def prune_ticks(older_than_hours: int = 24) -> int:
    if not isinstance(leader.get_backend(), leader.DbLeaderBackend):
        return 0  # redis claim keys expire on their own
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
        if isinstance(leader.get_backend(), leader.DbLeaderBackend):
            _log.warning("scheduler lease tables are missing; running the tick without a lock", exc_info=True)
            return True
        _log.warning("scheduler: leader store unreachable, skipping tick of %s", job_id, exc_info=True)
        return False
    except Exception:  # noqa: BLE001 - redis down: at-most-once beats a duplicate
        _log.warning("scheduler: leader store unreachable, skipping tick of %s", job_id, exc_info=True)
        return False
    return True


def leader_gate(handler: Callable[..., None]) -> Callable[..., None]:
    """Wrap a scheduled-job handler so only the leader replica runs its ticks."""

    @functools.wraps(handler)
    def gated(job_id: str, *args: Any, **kwargs: Any) -> None:
        if may_run(job_id):
            handler(job_id, *args, **kwargs)

    gated._leader_gated = True  # type: ignore[attr-defined]
    return gated


#: Jobs every replica must run for itself (they act on replica-local state).
#: ``system:scheduled-jobs-reconcile`` (platform) only re-reads ``scheduled_jobs`` into
#: this process's APScheduler, so a replica that takes the lease over is already current.
REPLICA_LOCAL_JOB_IDS = frozenset({"serving_tick", "system:scheduled-jobs-reconcile"})


def gate_scheduler_job(func: Callable[..., Any], job_id: str) -> Callable[..., Any]:
    """Gate any APScheduler callable (user or system job) on leadership; idempotent."""
    if getattr(func, "_leader_gated", False) or job_id in REPLICA_LOCAL_JOB_IDS or job_id == LEASE_HEARTBEAT_JOB_ID:
        return func

    @functools.wraps(func)
    def gated(*args: Any, **kwargs: Any) -> Any:
        if may_run(job_id):
            return func(*args, **kwargs)
        return None

    gated._leader_gated = True  # type: ignore[attr-defined]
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
        IntervalTrigger(seconds=renew_interval()),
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
