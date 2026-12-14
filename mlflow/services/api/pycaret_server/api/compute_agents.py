"""Compute agents of a workspace: add, list, rotate the token, revoke.

  GET    /workspaces/{ws}/compute-agents                    any member
  POST   /workspaces/{ws}/compute-agents                    admin; token shown once
  POST   /workspaces/{ws}/compute-agents/{id}/rotate-token  admin; the old token dies at once
  DELETE /workspaces/{ws}/compute-agents/{id}               admin; revokes, active jobs fail
  GET    /runs/{run}/trials/{trial}/agent-artifacts         what the agent uploaded (viewer)
  GET    /runs/{run}/trials/{trial}/agent-artifacts/{id}/download   verified ONNX only

The agent side of the protocol is in ``agent_protocol.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agents import service
from pycaret_server.agents.auth import mint_token, status_of
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_agent_limit
from pycaret_server.config import get_settings
from pycaret_server.db import AgentArtifact, ComputeAgent, Job, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["compute-agents"])

DbDep = Annotated[Session, Depends(get_db)]


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128, description="A name you will recognise, e.g. 'GPU box'")

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = "".join(ch for ch in v if ch.isprintable()).strip()
        if not v:
            raise ValueError("name must not be empty")
        return v


class AgentGpu(BaseModel):
    name: str = ""
    memory_gb: float | None = None


class ComputeAgentRead(BaseModel):
    id: str
    workspace_id: str
    name: str
    #: ``online`` | ``offline`` | ``revoked``
    status: str
    token_prefix: str
    last_seen_at: datetime | None
    created_at: datetime
    token_rotated_at: datetime | None
    revoked_at: datetime | None
    version: str | None = None
    os: str | None = None
    hostname: str | None = None
    cpu_count: int | None = None
    ram_gb: float | None = None
    gpus: list[AgentGpu] = []
    frameworks: dict[str, bool] = {}
    has_gpu: bool = False
    active_jobs: int = 0
    #: Work beyond AutoML trials: ``custom_train`` (training jobs), ``pkg_serve`` (model packages).
    capabilities: list[str] = []
    #: Address other agents reach this one on (multi-machine training).
    advertise_addr: str | None = None


class ComputeAgentCreated(ComputeAgentRead):
    """Returned once on create and on rotate: the token is never shown again."""

    token: str
    #: What to run on Linux / macOS: writes a private env file, then starts the container.
    command: str
    #: The same for Windows PowerShell.
    command_windows: str
    #: The env file's own lines, for those who prefer to make it by hand.
    env_file: str


def _base_url(request: Request) -> str:
    s = get_settings()
    if not s.public_base_url:
        if s.environment == "prod":
            # The Host header is not a trustworthy place to learn our own address from.
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "public_base_url_required",
                "the server's public address is not configured (PYCARET_PUBLIC_BASE_URL)",
            )
        return str(request.base_url).rstrip("/")
    return s.public_base_url.rstrip("/")


def agent_image() -> str:
    """The image the command names: the operator's setting, else this server's own version tag."""
    s = get_settings()
    if s.agent_docker_image:
        return s.agent_docker_image
    from pycaret_server import __version__

    return f"mlflow-es/api:{__version__}"


_RUN = (
    "docker run -d --name mlflow-agent --restart unless-stopped --no-healthcheck "
    "--cap-drop ALL --security-opt no-new-privileges "
    "--read-only --tmpfs /tmp:rw,size=2g -e HOME=/tmp --memory 8g --cpus 4 "
    "--env-file mlflow-agent.env "
)


def _commands(request: Request, token: str) -> dict[str, str]:
    """Copy-paste commands. The token goes into a private file, not onto the command line
    (shell history, ``ps`` and ``docker inspect`` would all keep it)."""
    url = _base_url(request)
    env_file = f"MLFLOW_AGENT_URL={url}\nMLFLOW_AGENT_TOKEN={token}\n"
    image = agent_image()
    posix = (
        "umask 077\n"
        "cat > mlflow-agent.env <<'EOF'\n"
        f"{env_file}"
        "EOF\n"
        f"{_RUN}{image} agent"
    )
    windows = (
        'Set-Content -Encoding ascii -Path mlflow-agent.env -Value '
        f'"MLFLOW_AGENT_URL={url}","MLFLOW_AGENT_TOKEN={token}"' + "\n"
        'icacls mlflow-agent.env /inheritance:r /grant:r "$($env:USERNAME):(R,W)"' + "\n"
        f"{_RUN}{image} agent"
    )
    return {"command": posix, "command_windows": windows, "env_file": env_file}


def _serialise(db: Session, a: ComputeAgent) -> ComputeAgentRead:
    info: dict[str, Any] = a.info or {}
    active = db.scalar(
        select(func.count()).select_from(Job).where(
            Job.agent_id == a.id, Job.status.in_(("queued", "running"))
        )
    )
    gpus = [AgentGpu(**{"name": g.get("name", ""), "memory_gb": g.get("memory_gb")}) for g in info.get("gpus") or []]
    return ComputeAgentRead(
        id=a.id,
        workspace_id=a.workspace_id,
        name=a.name,
        status=status_of(a),
        token_prefix=a.token_prefix,
        last_seen_at=a.last_seen_at,
        created_at=a.created_at,
        token_rotated_at=a.token_rotated_at,
        revoked_at=a.revoked_at,
        version=info.get("version") or None,
        os=info.get("os") or None,
        hostname=info.get("hostname") or None,
        cpu_count=info.get("cpu_count") or None,
        ram_gb=info.get("ram_gb"),
        gpus=gpus,
        frameworks=dict(info.get("frameworks") or {}),
        has_gpu=bool(gpus),
        active_jobs=int(active or 0),
        capabilities=[str(c) for c in info.get("capabilities") or []],
        advertise_addr=info.get("advertise_addr") or None,
    )


def _agent_of(db: Session, ws_id: str, agent_id: str) -> ComputeAgent:
    a = db.get(ComputeAgent, agent_id)
    if a is None or a.workspace_id != ws_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "compute_agent_not_found", "compute agent not found")
    return a


def _workspace(db: Session, ws_id: str) -> Workspace:
    ws = db.get(Workspace, ws_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


@router.get("/workspaces/{workspace_id}/compute-agents", response_model=list[ComputeAgentRead])
def list_agents(workspace_id: str, user: CurrentUser, db: DbDep) -> list[ComputeAgentRead]:
    """The workspace's agents (revoked ones included, newest first) with status and hardware."""
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ComputeAgent)
        .where(ComputeAgent.workspace_id == workspace_id)
        .order_by(ComputeAgent.created_at.desc())
    ).all()
    return [_serialise(db, a) for a in rows]


@router.post(
    "/workspaces/{workspace_id}/compute-agents",
    response_model=ComputeAgentCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_agent(
    workspace_id: str, payload: AgentCreate, request: Request, user: CurrentUser, db: DbDep
) -> ComputeAgentCreated:
    """Register a machine. The token and the command to run are returned **once**."""
    _require_admin(user, db, workspace_id)
    _workspace(db, workspace_id)
    enforce_limit(request, "agent-create", user.id, 20, 3600)
    check_agent_limit(db, workspace_id)
    token, prefix, token_hash = mint_token()
    a = ComputeAgent(
        workspace_id=workspace_id,
        name=payload.name,
        token_hash=token_hash,
        token_prefix=prefix,
        created_by=user.id,
    )
    db.add(a)
    db.flush()
    service.audit(db, workspace_id, "compute_agent.created", target_type="compute_agent",
                  target_id=a.id, payload={"by": user.id, "name": payload.name})
    db.commit()
    db.refresh(a)
    return ComputeAgentCreated(**_serialise(db, a).model_dump(), token=token, **_commands(request, token))


@router.post(
    "/workspaces/{workspace_id}/compute-agents/{agent_id}/rotate-token",
    response_model=ComputeAgentCreated,
)
def rotate_token(
    workspace_id: str, agent_id: str, request: Request, user: CurrentUser, db: DbDep
) -> ComputeAgentCreated:
    """Issue a new token. The old one stops working immediately; restart the agent with the new one."""
    _require_admin(user, db, workspace_id)
    a = _agent_of(db, workspace_id, agent_id)
    if a.revoked_at is not None:
        raise ApiError(status.HTTP_409_CONFLICT, "compute_agent_revoked", "this compute agent was removed")
    enforce_limit(request, "agent-rotate", user.id, 30, 3600)
    token, prefix, token_hash = mint_token()
    a.token_hash, a.token_prefix = token_hash, prefix
    a.token_rotated_at = datetime.now(UTC)
    service.audit(db, workspace_id, "compute_agent.rotated", target_type="compute_agent",
                  target_id=a.id, payload={"by": user.id})
    db.commit()
    db.refresh(a)
    return ComputeAgentCreated(**_serialise(db, a).model_dump(), token=token, **_commands(request, token))


@router.delete("/workspaces/{workspace_id}/compute-agents/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_agent(workspace_id: str, agent_id: str, user: CurrentUser, db: DbDep) -> None:
    """Revoke an agent: its token dies at once and its queued / running jobs fail."""
    _require_admin(user, db, workspace_id)
    a = _agent_of(db, workspace_id, agent_id)
    if a.revoked_at is None:
        a.revoked_at = datetime.now(UTC)
        service.audit(db, workspace_id, "compute_agent.revoked", target_type="compute_agent",
                      target_id=a.id, payload={"by": user.id})
        db.commit()
        service.fail_agent_jobs(db, a.id, "agent_revoked", "the compute agent was removed")


# ------------------------------------------------- what an agent trial keeps


def _agent_trial(run_id: str, trial_id: str, user, db: Session):
    from pycaret_server.api.runs import _trial_access

    return _trial_access(run_id, trial_id, user, db, "viewer")


@router.get("/runs/{run_id}/trials/{trial_id}/agent-artifacts")
def list_agent_artifacts(run_id: str, trial_id: str, user: CurrentUser, db: DbDep) -> list[dict]:
    """The files the compute agent sent for this trial and what became of each.

    The model itself is ``quarantined``: it stays as a file nobody on the server opens.
    ONNX is ``verified`` (parsed safely, downloadable), ``rejected`` or ``unverified``.
    """
    _agent_trial(run_id, trial_id, user, db)
    rows = db.scalars(
        select(AgentArtifact).where(AgentArtifact.trial_id == trial_id).order_by(AgentArtifact.created_at)
    ).all()
    return [
        {"id": r.id, "kind": r.kind, "status": r.status, "size_bytes": int(r.size_bytes),
         "sha256": r.sha256, "detail": r.detail, "created_at": r.created_at}
        for r in rows
    ]


@router.get("/runs/{run_id}/trials/{trial_id}/agent-artifacts/{artifact_id}/download")
def download_agent_artifact(
    run_id: str, trial_id: str, artifact_id: str, user: CurrentUser, db: DbDep
) -> StreamingResponse:
    """Download a verified ONNX graph an agent produced. Quarantined models are not served."""
    _agent_trial(run_id, trial_id, user, db)
    art = db.get(AgentArtifact, artifact_id)
    if art is None or art.trial_id != trial_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "agent_artifact_not_found", "file not found")
    if art.kind != "onnx" or art.status != "verified":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_artifact_not_downloadable",
            "only a verified ONNX file can be downloaded; the model itself stays on your agent",
        )
    from pycaret_server.storage import get_object_store

    fp = get_object_store().open(art.stored_path)

    def gen():
        try:
            while chunk := fp.read(1 << 20):
                yield chunk
        finally:
            fp.close()

    return StreamingResponse(
        gen(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="model-{trial_id[:8]}.onnx"',
            "X-Content-Type-Options": "nosniff",
        },
    )


__all__ = ["router"]
