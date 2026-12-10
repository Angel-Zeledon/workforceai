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
import threading
import time
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, select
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
<<<<<<< HEAD
    # Reproducibility (optional): the agent's Python, pip freeze and container image digest.
    python: str | None = Field(default=None, max_length=32)
    packages: list[str] = Field(default_factory=list, max_length=5000)
    image_digest: str | None = Field(default=None, max_length=80)
=======
    capabilities: list[str] = Field(default_factory=list, max_length=16)
    advertise_addr: str | None = Field(default=None, max_length=255)
>>>>>>> 1c18ab3cf (dltrain: accept capabilities and advertise_addr in the agent hello body)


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


#: Long polls held open right now in this process, per agent and per workspace.
_claims: dict[str, int] = {}
_claims_lock = threading.Lock()


def _enter_claim(agent: AgentPrincipal) -> None:
    s = get_settings()
    ka, kw = f"a:{agent.id}", f"w:{agent.workspace_id}"
    with _claims_lock:
        if _claims.get(ka, 0) >= s.agent_max_claims_per_agent or _claims.get(kw, 0) >= s.agent_max_claims_per_workspace:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "agent_claim_busy",
                "this agent already has the allowed number of waits open",
                headers={"Retry-After": "5"},
            )
        _claims[ka] = _claims.get(ka, 0) + 1
        _claims[kw] = _claims.get(kw, 0) + 1


def _leave_claim(agent: AgentPrincipal) -> None:
    with _claims_lock:
        for k in (f"a:{agent.id}", f"w:{agent.workspace_id}"):
            _claims[k] = max(0, _claims.get(k, 1) - 1)
            if not _claims[k]:
                del _claims[k]


@router.post("/claim")
async def agent_claim(agent: CurrentAgent, wait: int | None = None) -> Response:
    """Long poll: wait up to ``wait`` seconds for a job assigned to this agent.

    Returns 200 with the job (payload, signed data URL, signed upload URLs) or 204.
    The wait is a series of short database checks, so a waiting agent holds neither
    a thread nor a database connection. One agent may hold at most
    ``agent_max_claims_per_agent`` waits open (its workspace ``..._per_workspace``).
    """
    from fastapi.responses import JSONResponse

    _enter_claim(agent)
    try:
        limit = get_settings().agent_long_poll_seconds
        deadline = time.monotonic() + max(0, min(wait if wait is not None else limit, limit))
        while True:
            job = await run_in_threadpool(_claim_once, agent)
            if job is not None:
                return JSONResponse(job)
            if time.monotonic() >= deadline:
                return Response(status_code=status.HTTP_204_NO_CONTENT)
            await asyncio.sleep(1.0)
    finally:
        _leave_claim(agent)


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


class HpoReportBody(BaseModel):
    step: int = Field(ge=0, le=10**9)
    value: float


class HpoTellBody(BaseModel):
    state: Literal["complete", "pruned", "fail"] = "complete"
    values: Any = None
    metrics: dict[str, float] | None = None
    error: str | None = Field(default=None, max_length=300)


class HpoFinishBody(BaseModel):
    reason: str | None = Field(default=None, max_length=24)
    error: str | None = Field(default=None, max_length=300)


@router.post("/jobs/{job_id}/hpo/ask", dependencies=[BodyCap])
def agent_hpo_ask(job_id: str, agent: CurrentAgent, db: DbDep) -> dict:
    """Next candidate of the job's optimization study, or ``{trial: null, stop_reason}``."""
    from pycaret_server.agents import hpo_service

    return hpo_service.ask(db, agent, job_id)


@router.post("/jobs/{job_id}/hpo/trials/{trial_id}/report", dependencies=[BodyCap])
def agent_hpo_report(job_id: str, trial_id: str, body: HpoReportBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Intermediate value of a trial; ``should_prune: true`` means stop it and tell ``pruned``."""
    from pycaret_server.agents import hpo_service

    return hpo_service.report(db, agent, job_id, trial_id, body.step, body.value)


@router.post("/jobs/{job_id}/hpo/trials/{trial_id}/tell", dependencies=[BodyCap])
def agent_hpo_tell(job_id: str, trial_id: str, body: HpoTellBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Final result of a trial: finished (values), pruned or failed."""
    from pycaret_server.agents import hpo_service

    return hpo_service.tell(db, agent, job_id, trial_id, body.model_dump())


@router.post("/jobs/{job_id}/hpo/finish", dependencies=[BodyCap])
def agent_hpo_finish(job_id: str, body: HpoFinishBody, agent: CurrentAgent, db: DbDep) -> dict:
    """The worker has nothing more to run; the last one to finish settles the study."""
    from pycaret_server.agents import hpo_service

    return hpo_service.finish(db, agent, job_id, body.model_dump())


@router.get("/jobs/{job_id}/data")
def agent_data(
    job_id: str,
    agent: CurrentAgent,
    db: DbDep,
    exp: str | None = None,
    sig: str | None = None,
) -> StreamingResponse:
    """The dataset of the job, as the bytes the user uploaded. Signed, short-lived.

    The server looks up which file from the job itself; nothing in the request names a
    path. The file is streamed, never held in memory, and a job may download it
    ``agent_max_data_downloads`` times.
    """
    signing.verify(agent.id, job_id, "data", exp, sig)
    job = service.own_job(db, agent, job_id, ("trial", "hpo_worker"))
    if job.status != "running" or job.locked_by != f"agent:{agent.id}":
        raise service.not_found()
    path = (job.payload or {}).get("data_source_path")
    if not path:
        raise service.not_found()
    from pycaret_server.datasources.uploads import authorize_upload, open_upload

    if not authorize_upload(str(path), agent.workspace_id, db=db):
        raise service.not_found()
    if job.data_downloads >= get_settings().agent_max_data_downloads:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "agent_data_download_limit",
            "this job already downloaded its data the allowed number of times",
        )
    fp = open_upload({"path": str(path)}, workspace_id=agent.workspace_id, db=db)
    job.data_downloads += 1
    if job.data_downloads == 1:  # one audit row per job, however often it is fetched
        service.audit(db, agent.workspace_id, "agent.job.data", target_id=job.id, agent_id=agent.id)
    db.commit()

    def chunks():
        try:
            while block := fp.read(1 << 20):
                yield block
        finally:
            fp.close()

    return StreamingResponse(
        chunks(),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def _check_upload_target(agent: AgentPrincipal, job_id: str, kind: str, length: int) -> None:
    """Before one body byte is read: the job is this agent's, running, and the bytes fit.

    A replaced upload of the same kind frees its own bytes first, so retrying is free.
    """
    with _session_mod.session_factory() as db:
        job = service.own_job(db, agent, job_id)
        if job.status != "running" or job.locked_by != f"agent:{agent.id}":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "agent_job_not_active",
                "this job is not running on your agent any more",
            )
        old = db.scalar(
            select(func.coalesce(func.sum(AgentArtifact.size_bytes), 0)).where(
                AgentArtifact.job_id == job.id, AgentArtifact.kind == kind
            )
        )
        # Bytes other uploads of this workspace are still sending count against the quota
        # too, so several agents cannot all pass the check and then all fill the disk.
        with _reserve_lock:
            check_storage_left(
                db,
                agent.workspace_id,
                adding=max(0, length - int(old or 0)) + _inflight_bytes.get(agent.workspace_id, 0),
            )
            _inflight_bytes[agent.workspace_id] = _inflight_bytes.get(agent.workspace_id, 0) + length


def _store_artifact(agent: AgentPrincipal, job_id: str, kind: str, fh: Any, sha: str, size: int) -> dict:
    from pycaret_server.db import Experiment, Project, Run
    from pycaret_server.storage import get_object_store

    with _session_mod.session_factory() as db:
        job = service.own_job(db, agent, job_id)
        if job.status != "running" or job.locked_by != f"agent:{agent.id}":
            # The job ended (finished, cancelled, requeued) while the bytes were arriving.
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "agent_job_not_active",
                "this job is not running on your agent any more",
            )
        run = db.get(Run, job.run_id)
        assert run is not None
        exp = db.get(Experiment, run.experiment_id)
        proj = db.get(Project, exp.project_id) if exp is not None else None
        if proj is None or proj.workspace_id != agent.workspace_id:
            raise service.not_found()
        old = db.scalars(
            select(AgentArtifact).where(AgentArtifact.job_id == job.id, AgentArtifact.kind == kind)
        ).all()
        check_storage_left(
            db, agent.workspace_id, adding=max(0, size - sum(int(o.size_bytes) for o in old))
        )
        store = get_object_store()
        key = quarantine_key(
            agent.workspace_id, run.id, f"{(job.payload or {}).get('trial_id')}-{kind}-{uuid.uuid4().hex[:12]}.bin"
        )
        fh.seek(0)
        uri = store.put_file(key, fh)
        for o in old:
            service._delete_object(o.stored_path)  # noqa: SLF001
            db.delete(o)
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


#: Agents with an upload in flight in this process: one at a time each, and a server-wide cap.
_uploading: set[str] = set()
_uploading_lock = threading.Lock()
#: Declared bytes of the uploads in flight, per workspace (reserved against its quota).
_inflight_bytes: dict[str, int] = {}
_reserve_lock = threading.Lock()


def _release_bytes(workspace_id: str, length: int) -> None:
    with _reserve_lock:
        left = _inflight_bytes.get(workspace_id, 0) - length
        if left > 0:
            _inflight_bytes[workspace_id] = left
        else:
            _inflight_bytes.pop(workspace_id, None)


async def _spool_body(request: Any, tmp: Any, declared: int, cap: int) -> tuple[str, int]:
    """Write the request body to ``tmp``; ``(sha256 hex, bytes)``.

    One total deadline (``agent_upload_max_seconds``) and a floor on the rate once the
    grace period is over: a trickle cannot hold the connection, the agent's slot and a
    staging file for hours. An idle gap of more than a minute also ends it.
    """
    s = get_settings()
    sha = hashlib.sha256()
    total = 0
    started = time.monotonic()
    it = request.stream().__aiter__()

    def too_slow() -> ApiError:
        return ApiError(
            status.HTTP_408_REQUEST_TIMEOUT, "agent_upload_too_slow", "the upload is too slow or took too long"
        )

    while True:
        elapsed = time.monotonic() - started
        remaining = s.agent_upload_max_seconds - elapsed
        if remaining <= 0:
            raise too_slow()
        try:
            chunk = await asyncio.wait_for(it.__anext__(), timeout=min(remaining, 60.0))
        except StopAsyncIteration:
            break
        except TimeoutError as exc:
            raise too_slow() from exc
        total += len(chunk)
        if total > declared or total > cap:
            raise ApiError(413, "agent_upload_too_large", "the upload is too large", max_bytes=cap)
        sha.update(chunk)
        tmp.write(chunk)
        elapsed = time.monotonic() - started
        if elapsed > s.agent_upload_grace_seconds and total / max(elapsed, 1e-6) < s.agent_upload_min_bytes_per_second:
            raise too_slow()
    tmp.flush()
    return sha.hexdigest(), total


def _spool_dir() -> str:
    """Where an upload is staged: the artifact directory's own volume, never the system /tmp."""
    d = get_settings().artifact_dir / "agent-tmp"
    d.mkdir(parents=True, exist_ok=True)
    return str(d)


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
    ``onnx`` is checked in a background process after the result is finished.

    ``Content-Length`` is required: the workspace's storage quota is checked against it
    before any body byte is read, one upload per agent runs at a time, and the bytes are
    staged inside the artifact directory.
    """
    if kind not in ("model", "onnx"):
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_job_not_found", "job not found")
    signing.verify(agent.id, job_id, f"artifact:{kind}", exp, sig)
    s = get_settings()
    cap = s.agent_max_artifact_bytes if kind == "model" else s.agent_max_onnx_bytes
    cl = request.headers.get("content-length", "")
    if not cl.isdigit():
        raise ApiError(
            status.HTTP_411_LENGTH_REQUIRED, "agent_length_required", "the upload must declare its size"
        )
    if int(cl) > cap:
        raise ApiError(413, "agent_upload_too_large", "the upload is too large", max_bytes=cap)
    if int(cl) == 0:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
    from pycaret_server.agents.onnx_check import verify_mode

    if kind == "onnx" and verify_mode() == "off":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_onnx_not_available",
            "ONNX files from compute agents are not accepted on this server yet",
        )
    with _uploading_lock:
        if agent.id in _uploading or len(_uploading) >= s.agent_max_concurrent_uploads:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "agent_upload_busy",
                "this agent already has an upload in progress",
                headers={"Retry-After": "5"},
            )
        _uploading.add(agent.id)
    reserved = False
    try:
        await run_in_threadpool(_check_upload_target, agent, job_id, kind, int(cl))
        reserved = True
        with tempfile.NamedTemporaryFile(dir=await run_in_threadpool(_spool_dir)) as tmp:
            digest, total = await _spool_body(request, tmp, int(cl), cap)
            if total == 0:
                raise ApiError(status.HTTP_400_BAD_REQUEST, "agent_upload_empty", "the upload is empty")
            return await run_in_threadpool(_store_artifact, agent, job_id, kind, tmp, digest, total)
    finally:
        if reserved:
            _release_bytes(agent.workspace_id, int(cl))
        with _uploading_lock:
            _uploading.discard(agent.id)


@router.post("/jobs/{job_id}/finish", dependencies=[BodyCap])
def agent_finish(job_id: str, body: FinishBody, agent: CurrentAgent, db: DbDep) -> dict:
    """Send the result of a job (metrics, params, explanation, upload ids) or its failure."""
    return service.finish(db, agent, job_id, body.model_dump())


__all__ = ["router"]

