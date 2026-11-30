"""The protocol compute agents speak (``/api/v1/agent/*``).

Only an agent token (``Authorization: Bearer mlfa_...``) opens these routes, and
an agent token opens nothing else. The agent connects outbound, long-polls for
work, and every job route re-checks that the job is assigned to it.

  POST /agent/hello                          report hardware, get intervals
  POST /agent/claim                          long poll for the next job
  POST /agent/jobs/{id}/heartbeat            lease + progress; answers ``cancel``
  POST /agent/jobs/{id}/events               engine events -> the run's log
  GET  /agent/jobs/{id}/data                 the dataset (signed URL)
  PUT  /agent/jobs/{id}/artifacts/{kind}     upload ``model`` or ``onnx`` (signed URL)
  POST /agent/jobs/{id}/finish               the result, or the failure
"""

from __future__ import annotations

import asyncio
import hashlib
import tempfile
import time
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.agents import service, signing
from pycaret_server.agents.auth import AgentPrincipal, CurrentAgent
from pycaret_server.agents.trust import quarantine_key
from pycaret_server.billing.plans import check_storage_left
from pycaret_server.config import get_settings
from pycaret_server.db import AgentArtifact, get_db
from pycaret_server.db import session as _session_mod
from pycaret_server.errors import ApiError

router = APIRouter(prefix="/agent", tags=["compute-agent"])

DbDep = Annotated[Session, Depends(get_db)]


def _cap_body(request: Request) -> None:
    """Refuse a JSON body far beyond what any result needs, before it is parsed."""
    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > 4 * get_settings().agent_max_json_bytes:
        raise ApiError(413, "agent_result_too_large", "the request is too large", what="request")


BodyCap = Depends(_cap_body)


class HelloBody(BaseModel):
    version: str | None = Field(default=None, max_length=32)
    os: str | None = Field(default=None, max_length=64)
    hostname: str | None = Field(default=None, max_length=64)
    cpu_count: int | None = Field(default=None, ge=0, le=100_000)
    ram_gb: float | None = Field(default=None, ge=0, le=1_000_000)
    gpus: list[dict[str, Any]] = Field(default_factory=list, max_length=16)
    frameworks: dict[str, bool] = Field(default_factory=dict)


class HeartbeatBody(BaseModel):
    progress: str | None = Field(default=None, max_length=300)


class EventsBody(BaseModel):
    events: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class FinishBody(BaseModel):
    status: Literal["succeeded", "failed"]
    metrics: dict[str, Any] | None = None
    params: dict[str, Any] | None = None
    explain: dict[str, Any] | None = None
    duration_ms: float | None = None
    error: str | None = Field(default=None, max_length=4000)
    error_code: str | None = Field(default=None, max_length=64)
    error_params: dict[str, Any] | None = None
    artifacts: dict[str, Any] | None = None


@router.post("/hello", dependencies=[BodyCap])
def agent_hello(body: HelloBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Report hardware and receive the polling / heartbeat intervals and size limits."""
    return service.hello(db, agent, body.model_dump())


@router.post("/claim")
async def agent_claim(agent: CurrentAgent, wait: int | None = None) -> Response:
    """Long poll: wait up to ``wait`` seconds for a job assigned to this agent.

    Returns 200 with the job (payload, signed data URL, signed upload URLs) or 204.
    The wait is a series of short database checks, so a waiting agent holds neither
    a thread nor a database connection.
    """
    from fastapi.responses import JSONResponse

    limit = get_settings().agent_long_poll_seconds
    deadline = time.monotonic() + max(0, min(wait if wait is not None else limit, limit))
    while True:
        job = await run_in_threadpool(_claim_once, agent)
        if job is not None:
            return JSONResponse(job)
        if time.monotonic() >= deadline:
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        await asyncio.sleep(1.0)


def _claim_once(agent: AgentPrincipal) -> dict | None:
    with _session_mod.session_factory() as db:
        return service.try_claim(db, agent)


@router.post("/jobs/{job_id}/heartbeat", dependencies=[BodyCap])
def agent_heartbeat(job_id: str, body: HeartbeatBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Extend the job's lease. ``cancel: true`` means stop: it was cancelled, failed or reassigned."""
    return service.heartbeat(db, agent, job_id, body.progress)


@router.post("/jobs/{job_id}/events", dependencies=[BodyCap])
def agent_events(job_id: str, body: EventsBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Append engine events to the run's event log (and its live stream)."""
    return {"accepted": service.post_events(db, agent, job_id, body.events)}


@router.get("/jobs/{job_id}/data")
def agent_data(
    job_id: str,
    agent: CurrentAgent,
    db: DbDep,
    exp: str | None = None,
    sig: str | None = None,
) -> Response:
    """The dataset of the job, as the bytes the user uploaded. Signed, short-lived.

    The server looks up which file from the job itself; nothing in the request names a path.
    """
    signing.verify(agent.id, job_id, "data", exp, sig)
    job = service.own_job(db, agent, job_id)
    if job.status != "running" or job.locked_by != f"agent:{agent.id}":
        raise service.not_found()
    path = (job.payload or {}).get("data_source_path")
    if not path:
        raise service.not_found()
    from pycaret_server.datasources.uploads import authorize_upload, read_upload_bytes

    if not authorize_upload(str(path), agent.workspace_id, db=db):
        raise service.not_found()
    blob = read_upload_bytes({"path": str(path)}, workspace_id=agent.workspace_id, db=db)
    service.audit(db, agent.workspace_id, "agent.job.data", target_id=job.id, agent_id=agent.id,
                  payload={"bytes": len(blob)})
    db.commit()
    return Response(
        blob,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def _check_upload_target(agent: AgentPrincipal, job_id: str) -> None:
    with _session_mod.session_factory() as db:
        job = service.own_job(db, agent, job_id)
        if job.status != "running" or job.locked_by != f"agent:{agent.id}":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "agent_job_not_active",
                "this job is not running on your agent any more",
            )


def _store_artifact(agent: AgentPrincipal, job_id: str, kind: str, fh: Any, sha: str, size: int) -> dict:
    from pycaret_server.db import Experiment, Project, Run
    from pycaret_server.storage import get_object_store

    with _session_mod.session_factory() as db:
        job = service.own_job(db, agent, job_id)
        run = db.get(Run, job.run_id)
        assert run is not None
        exp = db.get(Experiment, run.experiment_id)
        proj = db.get(Project, exp.project_id) if exp is not None else None
        if proj is None or proj.workspace_id != agent.workspace_id:
            raise service.not_found()
        check_storage_left(db, agent.workspace_id, adding=size)
        store = get_object_store()
        key = quarantine_key(
            agent.workspace_id, run.id, f"{(job.payload or {}).get('trial_id')}-{kind}-{uuid.uuid4().hex[:12]}.bin"
        )
        fh.seek(0)
        uri = store.put_file(key, fh)
        for old in db.query(AgentArtifact).filter(AgentArtifact.job_id == job.id, AgentArtifact.kind == kind):
            try:
                store.delete(old.stored_path)
            except Exception:  # noqa: BLE001
                pass
            db.delete(old)
        art = AgentArtifact(
            workspace_id=agent.workspace_id,
            agent_id=agent.id,
            job_id=job.id,
            trial_id=(job.payload or {}).get("trial_id"),
            kind=kind,
            status="quarantined" if kind == "model" else "unverified",
            stored_path=uri,
            sha256=sha,
            size_bytes=size,
        )
        db.add(art)
        service.audit(db, agent.workspace_id, "agent.job.upload", target_id=job.id,
                      agent_id=agent.id, payload={"kind": kind, "bytes": size})
        db.commit()
        return {"artifact_id": art.id, "sha256": sha, "size_bytes": size}


@router.put("/jobs/{job_id}/artifacts/{kind}")
async def agent_upload(
    job_id: str,
    kind: str,
    request: Request,
    agent: CurrentAgent,
    exp: str | None = None,
    sig: str | None = None,
) -> dict:
    """Stream a result file. ``model`` is quarantined and never loaded by the server;
    ``onnx`` is verified in an isolated process when the result is finished.
    """
    if kind not in ("model", "onnx"):
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_job_not_found", "job not found")
    signing.verify(agent.id, job_id, f"artifact:{kind}", exp, sig)
    s = get_settings()
    cap = s.agent_max_artifact_bytes if kind == "model" else s.agent_max_onnx_bytes
    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > cap:
        raise ApiError(413, "agent_upload_too_large", "the upload is too large", max_bytes=cap)
    await run_in_threadpool(_check_upload_target, agent, job_id)
    sha = hashlib.sha256()
    total = 0
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as tmp:
        async for chunk in request.stream():
            total += len(chunk)
            if total > cap:
                raise ApiError(413, "agent_upload_too_large", "the upload is too large", max_bytes=cap)
            sha.update(chunk)
            tmp.write(chunk)
        if total == 0:
            raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
        return await run_in_threadpool(_store_artifact, agent, job_id, kind, tmp, sha.hexdigest(), total)


@router.post("/jobs/{job_id}/finish", dependencies=[BodyCap])
def agent_finish(job_id: str, body: FinishBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Send the result of a job (metrics, params, explanation, upload ids) or its failure."""
    return service.finish(db, agent, job_id, body.model_dump())


__all__ = ["router"]

