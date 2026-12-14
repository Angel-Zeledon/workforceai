"""Notebook jobs: a parameterised run of a notebook on a compute agent (papermill-style), stored output.

The API never executes the notebook. ``submit_run`` mints a short-lived key for the run, queues a
``run_notebook`` command for an online agent of the workspace and records a ``NotebookRun``; the agent
downloads the input (``GET /agent/notebooks/commands/{id}/input``), runs it with papermill, uploads the
executed ``.ipynb`` (``PUT .../output``) and reports back. Schedules use ``ScheduledJob(kind="notebook_run")``.

Interface for the DAG pipelines (wave12 PIPEDAG): a ``kind: "notebook"`` step calls :func:`submit_run`
and waits for the run's ``status`` to leave ``queued`` / ``running``; ``output_uri`` is the executed notebook.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.config import get_settings
from pycaret_server.db import ApiKey, Notebook, NotebookCommand, NotebookRun
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import content as nbc
from pycaret_server.notebooks import servers, versions

ACTIVE_RUN = ("queued", "running")
TERMINAL_RUN = ("succeeded", "failed", "cancelled")


def _now() -> datetime:
    return datetime.now(UTC)


def submit_run(
    db: Session,
    *,
    nb: Notebook,
    user_id: str,
    parameters: dict[str, Any] | None = None,
    version: int | None = None,
    agent_id: str | None = None,
    trigger: str = "manual",
    schedule_id: str | None = None,
    request: Any = None,
) -> NotebookRun:
    servers.require_enabled()
    s = get_settings()
    try:
        params = nbc.clean_parameters(parameters, max_bytes=s.notebook_job_max_parameters_bytes)
    except nbc.NotebookContentError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "notebook_parameters_invalid",
            f"the parameters are not valid: {exc}", reason=str(exc),
        ) from exc
    ver = versions.get(db, nb.id, version) if version is not None else versions.latest_or_import(db, nb)
    if ver is None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_not_saved", "save the notebook once before running it"
        )
    agent = servers._pick_agent(db, nb.workspace_id, agent_id)
    servers.check_run_cap(db, nb.workspace_id)
    run = NotebookRun(
        workspace_id=nb.workspace_id, notebook_id=nb.id, version=ver.version, agent_id=agent.id,
        status="queued", trigger=trigger, parameters=params or None, schedule_id=schedule_id,
        error_cells=0, created_by=user_id,
    )
    db.add(run)
    db.flush()
    key, plaintext = servers.mint_key(
        db, user_id=user_id, workspace_id=nb.workspace_id, name=f"notebook-run:{run.id}",
        ttl_seconds=s.notebook_job_max_seconds + 600, access="full",
    )
    servers.count_run(db, nb.workspace_id)
    cmd = servers.enqueue_command(
        db, agent_id=agent.id, workspace_id=nb.workspace_id, kind="run_notebook", run_id=run.id,
        payload={
            "run_id": run.id, "notebook_id": nb.id, "version": ver.version, "kernel": nb.kernel,
            "parameters": params, "timeout_seconds": s.notebook_job_max_seconds,
            "max_output_bytes": s.notebook_job_max_output_bytes,
            "env": {"MLFLOW_ES_API_KEY": plaintext, "MLFLOW_ES_WORKSPACE_ID": nb.workspace_id,
                    **({"MLFLOW_ES_URL": s.public_base_url} if s.public_base_url else {})},
        },
    )
    audit.record_event(
        db, "notebook.run.submit", request=request, user_id=user_id, workspace_id=nb.workspace_id,
        target_type="notebook_run", target_id=run.id,
        payload={"notebook_id": nb.id, "version": ver.version, "trigger": trigger,
                 "agent_id": agent.id, "command_id": cmd.id},
    )
    db.commit()
    db.refresh(run)
    return run


def input_notebook(db: Session, run: NotebookRun) -> dict[str, Any]:
    """The notebook the agent executes: the pinned version with the parameters injected."""
    ver = versions.get(db, run.notebook_id, int(run.version or 0))
    return nbc.inject_parameters(versions.load(ver), run.parameters or {})


def mark_running(db: Session, run: NotebookRun) -> None:
    if run.status == "queued":
        run.status = "running"
        run.started_at = _now()
        db.commit()


def finish_run(
    db: Session,
    run: NotebookRun,
    *,
    ok: bool,
    error: str | None = None,
    error_cells: int = 0,
    duration_ms: float | None = None,
    output_uri: str | None = None,
    output_sha256: str | None = None,
    output_bytes: int | None = None,
) -> None:
    if run.status in TERMINAL_RUN:
        return
    run.status = "succeeded" if ok else "failed"
    run.error = (error or "")[:2000] or None
    run.error_cells = int(error_cells or 0)
    run.duration_ms = duration_ms
    run.finished_at = _now()
    if output_uri:
        run.output_uri, run.output_sha256, run.output_bytes = output_uri, output_sha256, output_bytes
    _revoke_run_key(db, run.id)
    audit.record_event(
        db, "notebook.run.finish", user_id=run.created_by, workspace_id=run.workspace_id,
        target_type="notebook_run", target_id=run.id, payload={"status": run.status},
    )
    db.commit()


def cancel_run(db: Session, run: NotebookRun) -> NotebookRun:
    if run.status in TERMINAL_RUN:
        return run
    for cmd in db.scalars(
        select(NotebookCommand).where(
            NotebookCommand.run_id == run.id, NotebookCommand.status.in_(("queued", "claimed"))
        )
    ).all():
        cmd.status = "failed"
        cmd.error = "cancelled"
        cmd.payload_enc = None
        cmd.finished_at = _now()
    run.status = "cancelled"
    run.finished_at = _now()
    _revoke_run_key(db, run.id)
    db.commit()
    return run


def _revoke_run_key(db: Session, run_id: str) -> None:
    for key in db.scalars(select(ApiKey).where(ApiKey.name == f"notebook-run:{run_id}")).all():
        if key.revoked_at is None:
            key.revoked_at = _now()


def view(run: NotebookRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "workspace_id": run.workspace_id,
        "notebook_id": run.notebook_id,
        "version": run.version,
        "agent_id": run.agent_id,
        "status": run.status,
        "trigger": run.trigger,
        "parameters": run.parameters or {},
        "schedule_id": run.schedule_id,
        "has_output": bool(run.output_uri),
        "output_sha256": run.output_sha256,
        "output_bytes": run.output_bytes,
        "error_cells": run.error_cells,
        "error": run.error,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "duration_ms": run.duration_ms,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "created_by": run.created_by,
    }


def sweep_stale(db: Session, now: datetime | None = None) -> int:
    """Fail runs that outlived the job cap plus a grace (agent vanished)."""
    now = now or _now()
    cap = get_settings().notebook_job_max_seconds + 900
    n = 0
    for run in db.scalars(select(NotebookRun).where(NotebookRun.status.in_(ACTIVE_RUN))).all():
        created = run.created_at if run.created_at.tzinfo else run.created_at.replace(tzinfo=UTC)
        if (now - created).total_seconds() > cap + get_settings().agent_queue_timeout_seconds:
            run.status = "failed"
            run.error = "the agent never finished this run"
            run.finished_at = now
            _revoke_run_key(db, run.id)
            n += 1
    if n:
        db.commit()
    return n
