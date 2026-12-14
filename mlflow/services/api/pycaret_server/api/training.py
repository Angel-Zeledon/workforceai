"""Training from code: environments, uploaded code, training jobs (tag ``training``).

  GET/POST   /workspaces/{ws}/training-environments    list every version / new version
  GET/DELETE /training-environments/{id}               detail / archive
  GET/PUT/DELETE /workspaces/{ws}/training-registry   the optional image registry (admin writes; the password is never returned)
  GET        /training-environments/{id}/builds        container images agents built or pulled for it (newest first, max 50)
  PUT        /workspaces/{ws}/training-code            upload a folder (zip or tar.gz body)
  GET/POST   /workspaces/{ws}/training-jobs            list / submit
  GET        /training-jobs/{id}                       detail (nodes, attempt, package)
  GET        /training-jobs/{id}/logs                  log lines after a cursor
  POST       /training-jobs/{id}/cancel                stop every node
  POST       /training-jobs/{id}/retry                 the same job again

Jobs run only on the workspace's own compute agents; see ``dltrain/jobs.py``.
"""

from __future__ import annotations

import hashlib
import tempfile
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role, require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import TrainingEnvironment, TrainingJob, get_db
from pycaret_server.dltrain import builds
from pycaret_server.dltrain import environments as envsvc
from pycaret_server.dltrain import jobs as jobsvc
from pycaret_server.dltrain import registry as regsvc
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["training"])

DbDep = Annotated[Session, Depends(get_db)]


# ------------------------------------------------------------------- schemas


class EnvironmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=128, description="Name shared by every version.")
    kind: Literal["pip", "conda", "image"] = Field(description="pip requirements, a conda environment file or a container image.")
    spec: str = Field(max_length=65536, description="requirements.txt text, environment.yml text or an image reference.")
    python_version: str | None = Field(default=None, max_length=16, description="For pip / conda, e.g. 3.12.")
    gpu: bool = Field(default=False, description="Jobs using it need a GPU (at least one per node).")
    description: str | None = Field(default=None, max_length=2000)


class RegistryIn(BaseModel):
    url: str = Field(max_length=255, description="host[:port][/path] without a scheme, e.g. registry.example.com/team.")
    username: str = Field(min_length=1, max_length=128)
    password: str | None = Field(default=None, max_length=4096, description="Token or password; omit to keep the stored one.")


class SourceIn(BaseModel):
    kind: Literal["git", "upload"]
    repository_id: str | None = Field(default=None, max_length=64)
    ref: str | None = Field(default=None, max_length=128, description="Branch, tag or commit.")
    bundle_id: str | None = Field(default=None, max_length=64)
    subdir: str | None = Field(default=None, max_length=512, description="Folder of the code to run from.")


class InputIn(BaseModel):
    name: str = Field(max_length=64, description="File name inside the input folder: <name>.csv")
    kind: Literal["dataset", "data_source"]
    id: str = Field(max_length=64)


class ResourcesIn(BaseModel):
    cpu: int | None = Field(default=None, ge=0, le=1024)
    memory_gb: float | None = Field(default=None, ge=0, le=65536)
    gpu_count: int = Field(default=0, ge=0, le=64)
    gpu_type: str | None = Field(default=None, max_length=64, description="Part of the GPU name, e.g. A100.")


class DistributionIn(BaseModel):
    kind: Literal["none", "torchrun"] = "none"
    nodes: int = Field(default=1, ge=1, le=64, description="Machines (one compute agent each).")
    processes_per_node: int | None = Field(default=None, ge=1, le=64, description="Usually one per GPU.")
    master_port: int = Field(default=29500, ge=1024, le=65535)


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=128, description="Registry model the package becomes a version of.")
    description: str | None = Field(default=None, max_length=2000)


class JobIn(BaseModel):
    project_id: str = Field(max_length=64)
    name: str = Field(min_length=1, max_length=128)
    source: SourceIn
    command: str = Field(min_length=1, max_length=4000, description="What to run, e.g. python train.py --epochs 3")
    environment_id: str | None = Field(default=None, max_length=64)
    inputs: list[InputIn] = Field(default_factory=list, max_length=20)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict, description="Plain environment variables (no secrets: use connections).")
    connection_ids: list[str] = Field(default_factory=list, max_length=10)
    resources: ResourcesIn = Field(default_factory=ResourcesIn)
    distribution: DistributionIn = Field(default_factory=DistributionIn)
    agent_ids: list[str] | None = Field(default=None, max_length=64, description="One agent per node; empty = pick.")
    max_retries: int = Field(default=0, ge=0, le=5)
    timeout_minutes: int = Field(default=240, ge=1, le=10080)
    register: RegisterIn | None = None
    compute: dict[str, Any] | None = Field(
        default=None,
        description="Managed compute (k8sexec): {pool_id?, spot: never|prefer|require, checkpoint: {enabled, interval_seconds}}.",
    )


# --------------------------------------------------------------- environments


@router.get("/workspaces/{workspace_id}/training-environments")
def list_environments(
    workspace_id: str, user: CurrentUser, db: DbDep, include_archived: bool = False
) -> list[dict[str, Any]]:
    """Every version of every environment of the workspace, newest first."""
    _require_access(user, db, workspace_id)
    q = select(TrainingEnvironment).where(TrainingEnvironment.workspace_id == workspace_id)
    if not include_archived:
        q = q.where(TrainingEnvironment.archived_at.is_(None))
    rows = db.scalars(q.order_by(TrainingEnvironment.name, TrainingEnvironment.version.desc())).all()
    return [envsvc.serialise(db, e) for e in rows]


@router.post("/workspaces/{workspace_id}/training-environments", status_code=status.HTTP_201_CREATED)
def create_environment(
    workspace_id: str, payload: EnvironmentIn, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    """Add a version. The same spec as the latest version returns that version (nothing new)."""
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(request, "training-env", workspace_id, 120, 3600)
    env, _created = envsvc.create_version(db, workspace_id, user.id, payload.model_dump())
    return envsvc.serialise(db, env)


@router.get("/training-environments/{environment_id}")
def get_environment(environment_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """One environment version."""
    env = envsvc.get_env(db, environment_id)
    _require_access(user, db, env.workspace_id)
    return envsvc.serialise(db, env)


@router.get("/training-environments/{environment_id}/builds")
def environment_builds(environment_id: str, user: CurrentUser, db: DbDep) -> list[dict[str, Any]]:
    """Images agents built (or pulled) for this version, with digest, source and use count. At most 50."""
    env = envsvc.get_env(db, environment_id)
    _require_access(user, db, env.workspace_id)
    return [builds.serialise_build(b) for b in builds.list_builds(db, env.id)]


@router.get("/workspaces/{workspace_id}/training-registry")
def get_registry(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """The workspace's image registry (``configured: false`` when there is none). Never the password."""
    _require_access(user, db, workspace_id)
    reg = regsvc.serialise(regsvc.get(db, workspace_id), db)
    return {"configured": reg is not None, **(reg or {})}


@router.put("/workspaces/{workspace_id}/training-registry")
def put_registry(
    workspace_id: str, payload: RegistryIn, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    """Set the registry agents push built environment images to (workspace admins)."""
    _require_admin(user, db, workspace_id)
    enforce_limit(request, "training-registry", workspace_id, 30, 3600)
    reg = regsvc.put(db, workspace_id, user.id, payload.model_dump())
    return {"configured": True, **(regsvc.serialise(reg, db) or {})}


@router.delete("/workspaces/{workspace_id}/training-registry", status_code=status.HTTP_204_NO_CONTENT)
def delete_registry(workspace_id: str, user: CurrentUser, db: DbDep) -> None:
    """Stop using a registry. Images already pushed stay where they are."""
    _require_admin(user, db, workspace_id)
    regsvc.delete(db, workspace_id, user.id)


@router.delete("/training-environments/{environment_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_environment(environment_id: str, user: CurrentUser, db: DbDep) -> None:
    """Archive a version (kept for the jobs that used it; not offered for new ones)."""
    env = envsvc.get_env(db, environment_id)
    require_workspace_writer(user, db, env.workspace_id)
    envsvc.archive(db, env)


# --------------------------------------------------------------------- code


@router.put("/workspaces/{workspace_id}/training-code", status_code=status.HTTP_201_CREATED)
async def upload_code(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: DbDep,
    filename: str = Query("code.zip", max_length=200),
) -> dict[str, Any]:
    """Upload a code folder as a zip or tar.gz (raw body). It is listed and stored, never run here."""
    s = get_settings()

    def check() -> None:
        require_workspace_writer(user, db, workspace_id)
        enforce_limit(request, "training-code", workspace_id, 60, 3600)
        from pycaret_server.billing.plans import check_storage_left

        cl = request.headers.get("content-length", "")
        if cl.isdigit():
            if int(cl) > s.dltrain_max_bundle_bytes:
                raise ApiError(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "training_upload_too_large",
                    "the file is larger than allowed",
                    max=s.dltrain_max_bundle_bytes,
                )
            check_storage_left(db, workspace_id, adding=int(cl))
        db.rollback()

    await run_in_threadpool(check)
    with tempfile.NamedTemporaryFile(dir=envsvc.spool_dir(), delete=False) as tmp:
        path = tmp.name
        size, sha = await _spool(request, tmp, s.dltrain_max_bundle_bytes)
    try:
        row = await run_in_threadpool(envsvc.store_bundle, db, workspace_id, user.id, filename, path, size, sha)
        return envsvc.serialise_bundle(row)
    finally:
        _unlink(path)


async def _spool(request: Request, tmp: Any, cap: int) -> tuple[int, str]:
    sha = hashlib.sha256()
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > cap:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "training_upload_too_large",
                "the file is larger than allowed",
                max=cap,
            )
        sha.update(chunk)
        tmp.write(chunk)
    if total == 0:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "training_upload_empty", "the upload is empty")
    tmp.flush()
    return total, sha.hexdigest()


def _unlink(path: str) -> None:
    import os

    try:
        os.unlink(path)
    except OSError:
        pass


# --------------------------------------------------------------------- jobs


def _job_for(db: Session, user: Any, job_id: str, role: str) -> TrainingJob:
    job = jobsvc.get_job(db, job_id)
    try:
        if job.project_id:
            require_project_role(db, user, job.project_id, role)  # type: ignore[arg-type]
        else:
            _require_access(user, db, job.workspace_id)
    except ApiError as err:
        if err.status_code == status.HTTP_404_NOT_FOUND:
            raise jobsvc.not_found() from err
        raise
    return job


@router.get("/workspaces/{workspace_id}/training-jobs")
def list_jobs(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    project_id: str | None = Query(None, max_length=64),
    status_: str | None = Query(None, alias="status", max_length=16),
    limit: int = Query(100, ge=1, le=500),
) -> list[dict[str, Any]]:
    """Training jobs of the workspace (or of one project), newest first."""
    _require_access(user, db, workspace_id)
    q = select(TrainingJob).where(TrainingJob.workspace_id == workspace_id)
    if project_id:
        require_project_role(db, user, project_id, "viewer")
        q = q.where(TrainingJob.project_id == project_id)
    if status_:
        q = q.where(TrainingJob.status == status_)
    rows = db.scalars(q.order_by(TrainingJob.created_at.desc()).limit(limit)).all()
    out = []
    for j in rows:
        if j.project_id and not project_id:
            try:
                require_project_role(db, user, j.project_id, "viewer")
            except ApiError:
                continue
        out.append(jobsvc.serialise(db, j))
    return out


@router.post("/workspaces/{workspace_id}/training-jobs", status_code=status.HTTP_201_CREATED)
def submit_job(
    workspace_id: str, payload: JobIn, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    """Run your code on the workspace's compute agents. Needs an online agent that can train jobs."""
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(request, "training-jobs", workspace_id, get_settings().rate_limit_training_jobs, 3600)
    job = jobsvc.submit(db, user, workspace_id, payload.model_dump())
    return jobsvc.serialise(db, job)


@router.get("/training-jobs/{job_id}")
def get_job(job_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """A training job: status of every node, attempt, GPU hours, the package it produced."""
    return jobsvc.serialise(db, _job_for(db, user, job_id, "viewer"))


@router.get("/training-jobs/{job_id}/logs")
def job_logs(
    job_id: str,
    user: CurrentUser,
    db: DbDep,
    after: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=2000),
) -> dict[str, Any]:
    """Log lines after ``after`` (pass back ``next``); ``done`` once the job ended and all were read."""
    job = _job_for(db, user, job_id, "viewer")
    return jobsvc.read_logs(db, job, after, limit)


@router.post("/training-jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Stop every node now; the agents end the process at their next heartbeat."""
    job = _job_for(db, user, job_id, "editor")
    require_workspace_writer(user, db, job.workspace_id)
    jobsvc.cancel(db, job, user.id)
    db.refresh(job)
    return jobsvc.serialise(db, job)


@router.post("/training-jobs/{job_id}/retry", status_code=status.HTTP_201_CREATED)
def retry_job(job_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Submit the same job again (same code reference, inputs and settings) as a new job."""
    job = _job_for(db, user, job_id, "editor")
    require_workspace_writer(user, db, job.workspace_id)
    if job.status in jobsvc.ACTIVE:
        raise ApiError(status.HTTP_409_CONFLICT, "training_job_active", "this training job is still running")
    enforce_limit(request, "training-jobs", job.workspace_id, get_settings().rate_limit_training_jobs, 3600)
    new = jobsvc.submit(db, user, job.workspace_id, jobsvc.retry_body(job), retry_of=job.id)
    return jobsvc.serialise(db, new)


__all__ = ["router"]
