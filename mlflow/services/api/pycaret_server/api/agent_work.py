"""Agent protocol for training jobs, package serving and batch scoring (``/api/v1/agent/work``).

Agent token only (``Authorization: Bearer mlfa_...``); every route re-checks that the
job is assigned to the calling agent. Downloads and uploads also need a signed,
short-lived URL handed out in the claim answer.

  GET  /agent/work/{id}/files/{resource}   code | input:<name> | package | batch-input (signed)
  POST /agent/work/{id}/heartbeat          lease, GPU time, ``ready``; answers ``cancel``
  POST /agent/work/{id}/logs               stdout / stderr lines of a training job
  PUT  /agent/work/{id}/uploads/{kind}     package (training job, rank 0) | batch_output (signed)
  POST /agent/work/{id}/finish             succeeded | failed (+ exit code, rows, ``preempted``)
  PUT  /agent/work/{id}/checkpoint         training job on a pool, rank 0: the latest checkpoint (tar.gz)
  GET  /agent/work/{id}/checkpoint         the latest checkpoint of the job (resume after preemption)
  POST /agent/work/{id}/requests?wait=     serving: next relayed predictions (long poll)
  POST /agent/work/{id}/requests/{rid}     serving: the answer to one of them
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.agents import signing
from pycaret_server.agents.auth import AgentPrincipal, CurrentAgent
from pycaret_server.api.agent_protocol import (
    BodyCap,
    _spool_body,
    _spool_dir,
    _uploading,
    _uploading_lock,
)
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.db import session as _session_mod
from pycaret_server.dltrain import agent_side
from pycaret_server.errors import ApiError

router = APIRouter(prefix="/agent/work", tags=["compute-agent"])

DbDep = Annotated[Session, Depends(get_db)]


class WorkHeartbeat(BaseModel):
    progress: str | None = Field(default=None, max_length=300)
    #: Serving: the model is loaded and answers requests.
    ready: bool | None = None
    #: Training: the container image the job runs in (ref, digest, source, ...); checked by dltrain.builds.
    image: dict[str, Any] | None = None


class LogLine(BaseModel):
    stream: Literal["stdout", "stderr"] = "stdout"
    text: str = Field(default="", max_length=8000)
    ts: float | None = None


class LogsBody(BaseModel):
    lines: list[LogLine] = Field(default_factory=list, max_length=500)


class WorkFinish(BaseModel):
    status: Literal["succeeded", "failed"]
    exit_code: int | None = Field(default=None, ge=-1023, le=1023)
    error: str | None = Field(default=None, max_length=4000)
    rows: int | None = Field(default=None, ge=0)
    #: ``preempted``: a pool node's pod is being taken away (SIGTERM before a spot reclaim).
    reason: Literal["preempted"] | None = None
    image: dict[str, Any] | None = None


class Answer(BaseModel):
    predictions: list[Any] | None = Field(default=None, max_length=100_000)
    error: str | None = Field(default=None, max_length=2000)


@router.get("/{job_id}/files/{resource}")
def work_file(
    job_id: str, resource: str, agent: CurrentAgent, db: DbDep,
    exp: str | None = None, sig: str | None = None,
) -> StreamingResponse:
    """The job's code, an input, the model package or the batch input; streamed."""
    signing.verify(agent.id, job_id, resource, exp, sig)
    fp, media = agent_side.open_file(db, agent, job_id, resource)

    def chunks():
        try:
            while block := fp.read(1 << 20):
                yield block
        finally:
            fp.close()

    return StreamingResponse(
        chunks(), media_type=media, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    )


@router.post("/{job_id}/heartbeat", dependencies=[BodyCap])
def work_heartbeat(job_id: str, body: WorkHeartbeat, agent: CurrentAgent, db: DbDep) -> dict:
    """Keep the lease; ``cancel: true`` means stop now (cancelled, timed out or replaced)."""
    return agent_side.heartbeat(db, agent, job_id, body.model_dump())


@router.post("/{job_id}/logs", dependencies=[BodyCap])
def work_logs(job_id: str, body: LogsBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Append stdout / stderr lines of a training job (bounded per job and per workspace day)."""
    return {"accepted": agent_side.post_logs(db, agent, job_id, [ln.model_dump() for ln in body.lines])}


def _check(agent: AgentPrincipal, job_id: str, kind: str, length: int) -> None:
    with _session_mod.session_factory() as db:
        agent_side.check_upload(db, agent, job_id, kind, length)


def _store(agent: AgentPrincipal, job_id: str, kind: str, fh: Any, sha: str, size: int) -> dict:
    with _session_mod.session_factory() as db:
        return agent_side.store_upload(db, agent, job_id, kind, fh, sha, size)


@router.put("/{job_id}/uploads/{kind}")
async def work_upload(
    job_id: str, kind: str, request: Request, agent: CurrentAgent,
    exp: str | None = None, sig: str | None = None,
) -> dict:
    """Stream the job's output: ``package`` (a tar of the output folder) or ``batch_output`` (CSV).

    Quarantined like every agent upload: the server lists a package and reads its JSON
    manifest; it never opens the model files.
    """
    if kind not in ("package", "batch_output"):
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_job_not_found", "job not found")
    signing.verify(agent.id, job_id, f"upload:{kind}", exp, sig)
    s = get_settings()
    cl = request.headers.get("content-length", "")
    if not cl.isdigit():
        raise ApiError(status.HTTP_411_LENGTH_REQUIRED, "agent_length_required", "the upload must declare its size")
    if int(cl) == 0:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
    with _uploading_lock:
        if agent.id in _uploading or len(_uploading) >= s.agent_max_concurrent_uploads:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "agent_upload_busy",
                "this agent already has an upload in progress",
                headers={"Retry-After": "5"},
            )
        _uploading.add(agent.id)
    try:
        await run_in_threadpool(_check, agent, job_id, kind, int(cl))
        with tempfile.NamedTemporaryFile(dir=await run_in_threadpool(_spool_dir)) as tmp:
            digest, total = await _spool_body(request, tmp, int(cl), s.dltrain_max_package_bytes)
            if total == 0:
                raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
            return await run_in_threadpool(_store, agent, job_id, kind, tmp, digest, total)
    finally:
        with _uploading_lock:
            _uploading.discard(agent.id)


def _check_ckpt(agent: AgentPrincipal, job_id: str, length: int) -> None:
    from pycaret_server.compute import checkpoints

    with _session_mod.session_factory() as db:
        checkpoints.check_upload(db, agent, job_id, length)


def _store_ckpt(agent: AgentPrincipal, job_id: str, fh: Any, sha: str, size: int) -> dict:
    from pycaret_server.compute import checkpoints

    with _session_mod.session_factory() as db:
        return checkpoints.store(db, agent, job_id, fh, sha, size)


@router.put("/{job_id}/checkpoint")
async def work_checkpoint_put(job_id: str, request: Request, agent: CurrentAgent) -> dict:
    """Store the job's latest checkpoint (a tar.gz of ``MLFLOW_CHECKPOINT_DIR``); replaces the previous one.

    Only rank 0 of a training job on a compute pool with checkpoints on. The archive is kept
    under the quarantine prefix and is never opened by the server.
    """
    s = get_settings()
    cl = request.headers.get("content-length", "")
    if not cl.isdigit():
        raise ApiError(status.HTTP_411_LENGTH_REQUIRED, "agent_length_required", "the upload must declare its size")
    if int(cl) == 0:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
    with _uploading_lock:
        if agent.id in _uploading or len(_uploading) >= s.agent_max_concurrent_uploads:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "agent_upload_busy",
                "this agent already has an upload in progress",
                headers={"Retry-After": "5"},
            )
        _uploading.add(agent.id)
    try:
        await run_in_threadpool(_check_ckpt, agent, job_id, int(cl))
        with tempfile.NamedTemporaryFile(dir=await run_in_threadpool(_spool_dir)) as tmp:
            digest, total = await _spool_body(request, tmp, int(cl), s.k8s_checkpoint_max_bytes)
            if total == 0:
                raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
            return await run_in_threadpool(_store_ckpt, agent, job_id, tmp, digest, total)
    finally:
        with _uploading_lock:
            _uploading.discard(agent.id)


@router.get("/{job_id}/checkpoint")
def work_checkpoint_get(job_id: str, agent: CurrentAgent, db: DbDep) -> StreamingResponse:
    """The job's latest checkpoint, for the next attempt to resume from (404 when none)."""
    from pycaret_server.compute import checkpoints

    fp = checkpoints.open_latest(db, agent, job_id)

    def chunks():
        try:
            while block := fp.read(1 << 20):
                yield block
        finally:
            fp.close()

    return StreamingResponse(
        chunks(), media_type="application/gzip",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{job_id}/finish", dependencies=[BodyCap])
def work_finish(job_id: str, body: WorkFinish, agent: CurrentAgent, db: DbDep) -> dict:
    """The node's (or serving / batch job's) result. A failed training node may trigger a retry."""
    return agent_side.finish(db, agent, job_id, body.model_dump())


def _next(agent: AgentPrincipal, job_id: str) -> list[dict] | None:
    with _session_mod.session_factory() as db:
        return agent_side.next_requests(db, agent, job_id)


@router.post("/{job_id}/requests")
async def work_requests(job_id: str, agent: CurrentAgent, wait: int | None = None) -> Response:
    """Long poll for relayed predictions: 200 ``{requests: [...]}``, 204 when none, 410 when stopped."""
    limit = min(max(0, wait if wait is not None else 20), 25)
    deadline = time.monotonic() + limit
    while True:
        got = await run_in_threadpool(_next, agent, job_id)
        if got is None:
            return Response(status_code=status.HTTP_410_GONE)
        if got:
            return JSONResponse({"requests": got})
        if time.monotonic() >= deadline:
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        await asyncio.sleep(0.1)


@router.post("/{job_id}/requests/{request_id}", dependencies=[BodyCap])
def work_answer(job_id: str, request_id: str, body: Answer, agent: CurrentAgent, db: DbDep) -> dict:
    """The predictions (or the error) for one relayed request."""
    agent_side.answer(db, agent, job_id, request_id, body.model_dump())
    return {"ok": True}


__all__ = ["router"]
