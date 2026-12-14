"""Compute agents score partitions of a large dataset (``/agent/scale/*``).

Same bearer token and workspace scoping as ``/agent/*`` (see ``agents/auth.py``). A task
is leased on claim, kept alive by heartbeats and finished by uploading Parquet predictions;
an agent that goes silent loses the lease and the sweeper (``scheduler.run_scale_sweep``)
queues the partition again. Only agents that advertise ``frameworks.scale_v1`` may claim.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.agents.auth import CurrentAgent
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.scale import agent_tasks

router = APIRouter(prefix="/agent/scale", tags=["compute-agent"])

DbDep = Annotated[Session, Depends(get_db)]

#: Largest Parquet predictions file an agent may upload for one partition.
MAX_OUTPUT_BYTES = 512 * 1024 * 1024


class FailBody(BaseModel):
    message: str = Field(default="", max_length=1000)


@router.post("/claim")
def scale_claim(agent: CurrentAgent, db: DbDep) -> Response:
    """Lease the next partition for this agent: 200 with the task, or 204 when there is none."""
    from fastapi.responses import JSONResponse

    task = agent_tasks.claim_next(db, agent)
    if task is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return JSONResponse(task)


@router.post("/tasks/{task_id}/heartbeat")
def scale_heartbeat(task_id: str, agent: CurrentAgent, db: DbDep) -> dict:
    """Extend the lease. ``cancel: true`` means stop: the task was requeued or finished."""
    return agent_tasks.heartbeat(db, agent, task_id)


@router.get("/tasks/{task_id}/input")
def scale_input(task_id: str, agent: CurrentAgent, db: DbDep) -> Response:
    """The partition's rows as Parquet."""
    return Response(
        agent_tasks.input_blob(db, agent, task_id),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/tasks/{task_id}/model")
def scale_model(task_id: str, agent: CurrentAgent, db: DbDep) -> Response:
    """The deployed model (a pickle) for an agent of the same workspace."""
    return Response(
        agent_tasks.model_blob(db, agent, task_id),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.put("/tasks/{task_id}/output")
async def scale_output(task_id: str, request: Request, agent: CurrentAgent, db: DbDep) -> dict:
    """Upload the predictions (Parquet, one row per input row); finishes the partition."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_OUTPUT_BYTES:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "agent_upload_too_large",
            "the upload is larger than allowed",
            max_bytes=MAX_OUTPUT_BYTES,
        )
    chunks: list[bytes] = []
    total = 0
    async for part in request.stream():
        total += len(part)
        if total > MAX_OUTPUT_BYTES:
            raise ApiError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "agent_upload_too_large",
                "the upload is larger than allowed",
                max_bytes=MAX_OUTPUT_BYTES,
            )
        chunks.append(part)
    return await run_in_threadpool(agent_tasks.accept_output, db, agent, task_id, b"".join(chunks))


@router.post("/tasks/{task_id}/fail")
def scale_fail(task_id: str, body: FailBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Report that scoring the partition failed on the agent."""
    return agent_tasks.report_failure(db, agent, task_id, body.message)
