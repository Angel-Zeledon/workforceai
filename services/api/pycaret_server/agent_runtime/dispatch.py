"""Start and queue agent runs: ``Job(kind="agent_run")`` on the existing queue.

Redis list when ``PYCARET_RUNS_BACKEND=redis`` (the worker process runs it), a small thread
pool in the API process otherwise. A run is queued again after each approval decision; each
queueing is its own Job row, the run row holds the state.
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtRun, AgentRtVersion
from pycaret_server.config import get_settings
from pycaret_server.db import Job, get_session

_log = logging.getLogger(__name__)
JOB_KIND = "agent_run"
_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=get_settings().agentrt_workers, thread_name_prefix="pyc-agentrt"
            )
        return _executor


def start_run(
    db: Session,
    agent: AgentRtAgent,
    version: AgentRtVersion,
    user: Any,
    run_input: Any,
    *,
    trigger: dict[str, Any] | None = None,
) -> AgentRtRun:
    """Create the run row (``queued``) and queue it. ``trigger`` records what started it."""
    run = AgentRtRun(
        workspace_id=agent.workspace_id,
        agent_id=agent.id,
        version_id=version.id,
        version=version.version,
        status="queued",
        input=run_input,
        initiated_by=user.id,
        trigger=trigger or {"kind": "manual"},
        trace_id=os.urandom(16).hex(),
        root_span_id=os.urandom(8).hex(),
    )
    db.add(run)
    db.flush()
    enqueue(db, run)
    return run


def enqueue(db: Session, run: AgentRtRun) -> None:
    q = Job(kind=JOB_KIND, status="queued", payload={"run_id": run.id}, max_attempts=1)
    db.add(q)
    db.flush()
    run.job_id = q.id
    db.commit()
    submit(run.id, q.id)


def submit(run_id: str, job_id: str | None) -> Future | None:
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _pool().submit(run_inprocess, run_id, job_id)


def run_inprocess(run_id: str, job_id: str | None) -> None:
    from pycaret_server.agent_runtime.executor import execute

    session = get_session()
    try:
        q = session.get(Job, job_id) if job_id else None
        if q is not None:
            q.status = "running"
            q.started_at = datetime.now(UTC)
            q.attempts += 1
            session.commit()
        try:
            final = execute(run_id)
        except Exception:  # noqa: BLE001
            _log.exception("agent run %s crashed", run_id)
            final = "failed"
        if q is not None:
            q.status = "failed" if final == "failed" else "succeeded"
            q.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="agent_run"``."""
    from pycaret_server.agent_runtime.executor import execute

    run_id = (job.payload or {}).get("run_id")
    if not run_id or session.get(AgentRtRun, run_id) is None:
        raise ValueError("job payload does not name an agent run")
    execute(run_id)
