"""CPU / memory / concurrency limits for AutoML and HPO trials trained on this installation.

A pool node gets hard limits from Kubernetes (``resources.limits``). Trials trained by the
server's own workers (the in-process executor or a Redis worker) share a machine, so the
limits are applied here, per trial:

* **CPU** — native thread pools (BLAS / OpenMP) are capped with ``threadpoolctl`` and the
  ``n_jobs`` the engine starts is clamped (:func:`cpu_cap`, read by the orchestrator);
* **memory** — a watchdog samples the process RSS once a second; past the limit (above
  what the process held when the trial started) the trial stops with ``trial_memory_limit``.
  In the in-process executor several trials share one process, so it is an estimate: a
  dedicated worker (one trial at a time) measures exactly;
* **concurrency** — at most ``max_concurrent_trials`` trials of the project train at once;
  the others wait for a slot up to ``trial_slot_wait_seconds`` (then ``trial_slot_timeout``).

The project's quota (``project_compute_quotas``) wins over the installation defaults
(``PYCARET_TRIAL_CPU_LIMIT`` / ``PYCARET_TRIAL_MEMORY_GB``); the lower of the two applies.
"""

from __future__ import annotations

import contextvars
import ctypes
import logging
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from pycaret_server.config import get_settings

_log = logging.getLogger("pycaret.compute.trial_limits")

_cpu: contextvars.ContextVar[int | None] = contextvars.ContextVar("pycaret_trial_cpu", default=None)
_local_running: dict[str, int] = {}
_local_lock = threading.Lock()
SLOT_POLL_SECONDS = 2.0


class TrialLimitError(Exception):
    """A trial stopped by a project / installation limit; ``code`` is the stored failure code."""

    code = "trial_limit"


class TrialMemoryExceeded(TrialLimitError, MemoryError):
    code = "trial_memory_limit"

    def __init__(self, limit_gb: float) -> None:
        self.limit_gb = limit_gb
        super().__init__(f"stopped: the trial used more than {limit_gb:g} GB of memory, its project's limit")


class TrialSlotTimeout(TrialLimitError, TimeoutError):
    code = "trial_slot_timeout"

    def __init__(self, waited: float) -> None:
        super().__init__(
            f"not trained: the project already ran its maximum number of trials at once for "
            f"{max(1, round(waited / 60))} min"
        )


class _MemInterrupted(BaseException):
    """Delivered to the training thread (a ``BaseException`` no per-candidate handler swallows)."""


@dataclass(frozen=True)
class Limits:
    cpu: int | None = None
    memory_gb: float | None = None
    max_concurrent: int | None = None

    @property
    def empty(self) -> bool:
        return self.cpu is None and self.memory_gb is None and self.max_concurrent is None


def _lower(a: float | None, b: float | None) -> float | None:
    vals = [v for v in (a, b) if v is not None]
    return min(vals) if vals else None


def resolve(db: object, project_id: str | None) -> Limits:
    """The limits that apply to a trial of ``project_id`` (installation defaults + quota)."""
    s = get_settings()
    q = None
    if project_id:
        from pycaret_server.compute.quotas import get_quota

        q = get_quota(db, project_id)  # type: ignore[arg-type]
    cpu = _lower(s.trial_cpu_limit, q.trial_cpu if q is not None else None)
    mem = _lower(s.trial_memory_gb, q.trial_memory_gb if q is not None else None)
    return Limits(
        cpu=int(cpu) if cpu is not None else None,
        memory_gb=float(mem) if mem is not None else None,
        max_concurrent=(q.max_concurrent_trials if q is not None else None),
    )


def cpu_cap() -> int | None:
    """CPUs the trial running in this context may use (``None`` = no limit)."""
    return _cpu.get()


def clamp_n_jobs(n_jobs: object) -> object:
    """``n_jobs`` bounded by the trial's CPU limit (``-1`` and ``None`` included)."""
    cap = cpu_cap()
    if cap is None:
        return n_jobs
    if n_jobs is None or isinstance(n_jobs, bool) or not isinstance(n_jobs, int) or n_jobs < 0 or n_jobs > cap:
        return cap
    return n_jobs


def rss_bytes() -> int:
    try:
        import psutil  # type: ignore[import-not-found]

        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001 - psutil is optional
        pass
    try:
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except Exception:  # noqa: BLE001
        return 0


# ------------------------------------------------------------------ slots


def _wait_slot(project_id: str, limit: int, wait_s: float) -> None:
    """Take one of the project's ``limit`` trial slots; raise after ``wait_s`` without one.

    Counted twice: trials running in this process (exact) and trials marked running in the
    database by every worker (the other processes). A trial is marked running only after
    it got its slot, so the database count never includes the caller.
    """
    from pycaret_server.compute.quotas import running_trials
    from pycaret_server.db.session import get_session

    start = time.monotonic()
    while True:
        with _local_lock:
            mine = _local_running.get(project_id, 0)
            if mine < limit:
                try:
                    with get_session() as s:
                        others = running_trials(s, project_id)
                except Exception:  # noqa: BLE001 - never block training on a counting error
                    others = 0
                if max(mine, others) < limit:
                    _local_running[project_id] = mine + 1
                    return
        if time.monotonic() - start >= wait_s:
            raise TrialSlotTimeout(time.monotonic() - start)
        time.sleep(SLOT_POLL_SECONDS)


def _release_slot(project_id: str) -> None:
    with _local_lock:
        n = _local_running.get(project_id, 0) - 1
        if n <= 0:
            _local_running.pop(project_id, None)
        else:
            _local_running[project_id] = n


# ------------------------------------------------------------------ the guard


@contextmanager
def applied(limits: Limits, project_id: str | None = None, *, interval: float = 1.0) -> Iterator[None]:
    """Run the block (one trial) under ``limits``; raises a :class:`TrialLimitError` subclass."""
    if limits.empty:
        yield
        return
    slot = False
    if limits.max_concurrent and project_id:
        _wait_slot(project_id, int(limits.max_concurrent), float(get_settings().trial_slot_wait_seconds))
        slot = True
    token = _cpu.set(limits.cpu)
    pools = None
    if limits.cpu:
        try:
            from threadpoolctl import threadpool_limits

            pools = threadpool_limits(limits=int(limits.cpu))
        except Exception:  # noqa: BLE001 - threadpoolctl comes with scikit-learn; never fail on it
            pools = None
    ident = threading.get_ident()
    state = {"fired": False, "done": False}
    lock = threading.Lock()
    halt = threading.Event()
    watcher = None
    if limits.memory_gb:
        base = rss_bytes()
        cap = int(limits.memory_gb * (1 << 30))

        def watch() -> None:
            while not halt.wait(interval):
                used = rss_bytes() - base
                if used > cap:
                    with lock:
                        if state["done"]:
                            return
                        state["fired"] = True
                        ctypes.pythonapi.PyThreadState_SetAsyncExc(
                            ctypes.c_ulong(ident), ctypes.py_object(_MemInterrupted))
                    return

        watcher = threading.Thread(target=watch, daemon=True, name="pyc-trial-memory")
        watcher.start()

    def settle() -> None:
        halt.set()
        with lock:
            state["done"] = True
            if state["fired"]:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(ident), None)

    try:
        try:
            yield
        finally:
            settle()
    except _MemInterrupted:
        settle()
        raise TrialMemoryExceeded(float(limits.memory_gb or 0)) from None
    except MemoryError as exc:
        if limits.memory_gb and not isinstance(exc, TrialLimitError):
            raise TrialMemoryExceeded(float(limits.memory_gb)) from exc
        raise
    finally:
        _cpu.reset(token)
        if pools is not None:
            try:
                pools.unregister()
            except Exception:  # noqa: BLE001
                pass
        if slot and project_id:
            _release_slot(project_id)
    if state["fired"]:
        raise TrialMemoryExceeded(float(limits.memory_gb or 0))


# ------------------------------------------------------------------ wiring


def _job_project(job_id: str) -> str | None:
    from pycaret_server.db import Experiment, Job, Run
    from pycaret_server.db.session import get_session

    with get_session() as s:
        job = s.get(Job, job_id)
        if job is None or not job.run_id:
            return None
        run = s.get(Run, job.run_id)
        exp = s.get(Experiment, run.experiment_id) if run is not None else None
        return exp.project_id if exp is not None else None


def limits_for_job(job_id: str) -> tuple[Limits, str | None]:
    from pycaret_server.db.session import get_session

    pid = _job_project(job_id)
    with get_session() as s:
        return resolve(s, pid), pid


def fail_job_with(job_id: str, exc: TrialLimitError) -> None:
    """Record a limit failure (coded) on the trial, its job and its run."""
    from pycaret_server.agents import service as agent_svc
    from pycaret_server.db import Job
    from pycaret_server.db.session import get_session

    with get_session() as s:
        job = s.get(Job, job_id)
        if job is not None:
            agent_svc.fail_job(s, job, exc.code, str(exc))
