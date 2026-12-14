"""Hand a transform run to the worker queue (Redis) or to a small in-process pool.

Same pattern as the other job kinds: with ``runs_backend = redis`` the run goes to the worker
process (``pycaret-server worker``); otherwise to two background threads, so a run never blocks
a request. Tests switch on :func:`set_inline` to run synchronously.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from pycaret_server.config import get_settings
from pycaret_server.db import Job, get_session

_log = logging.getLogger(__name__)
JOB_KIND = "transform_run"
_inline = False
_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def set_inline(flag: bool) -> None:
    global _inline
    _inline = flag


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-transform")
        return _executor


def submit(run_id: str) -> None:
    from pycaret_server.transforms import runner

    if _inline:
        runner.execute_run(run_id)
        return
    s = get_settings()
    job_id: str | None = None
    if s.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            with get_session() as db:
                job = Job(kind=JOB_KIND, status="queued", payload={"run_id": run_id}, max_attempts=1, queue="default")
                db.add(job)
                db.commit()
                job_id = job.id
            enqueue_job(job_id, queue="default", redis_url=s.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running the models in-process")
    _pool().submit(_safe, run_id)


def _safe(run_id: str) -> None:
    from pycaret_server.transforms import runner

    try:
        runner.execute_run(run_id)
    except Exception:  # noqa: BLE001
        _log.exception("transform run %s crashed", run_id)


def handle_job(job: Job, session) -> None:  # noqa: ANN001
    """Worker handler for ``kind="transform_run"``."""
    from pycaret_server.transforms import runner

    run_id = (job.payload or {}).get("run_id")
    if not run_id:
        raise ValueError("transform job names no run")
    session.commit()
    runner.execute_run(run_id)
    job.finished_at = datetime.now(UTC)
