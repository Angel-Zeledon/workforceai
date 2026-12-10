"""Foundation model catalog and fine-tuning.

Catalog (viewers read, writers import, admins deploy):
  GET    /workspaces/{ws}/foundation-models              curated open models with license, size, hardware
  GET    /workspaces/{ws}/foundation-models/lookup       license facts of any Hub model id
  GET    /workspaces/{ws}/foundation-models/{slug}       one model
  POST   /workspaces/{ws}/foundation-models/import       record a model in the registry
  POST   /workspaces/{ws}/foundation-models/{slug}/deploy  serve it through the gateway or a GPU agent
Fine-tuning:
  GET    /workspaces/{ws}/finetune/config                caps, usage, agents with GPUs, providers
  GET    /workspaces/{ws}/finetune/jobs                  POST same path (writer): start a job
  GET    /finetune/jobs/{id}                             DELETE same path (finished jobs)
  POST   /finetune/jobs/{id}/cancel | refresh | register | deploy | evaluate
  GET    /finetune/jobs/{id}/compare                     base vs fine-tuned, side by side

Weights stay on the compute agent (or at the provider); the server stores metrics, the loss curve and
a registry entry. A non-commercial model license must be acknowledged. Demo accounts cannot write.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import ComputeAgent, get_db
from pycaret_server.errors import ApiError
from pycaret_server.finetune import catalog, hub, service
from pycaret_server.finetune.models import FinetuneJob
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["finetune"])


class ImportBody(BaseModel):
    model: str = Field(min_length=1, max_length=200, description="Catalog slug or Hub id (owner/name).")
    name: str | None = Field(default=None, max_length=128, description="Registry name; defaults to the model name.")
    acknowledge_license: bool = False


class DeployBody(BaseModel):
    target: str = Field(description="gateway | agent")
    endpoint_name: str | None = Field(default=None, max_length=63)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=2048)
    server_kind: str = Field(default="vllm", max_length=24)
    agent_id: str | None = None
    port: int = Field(default=8000, ge=1024, le=65535)
    acknowledge_license: bool = False


class JobBody(BaseModel):
    mode: str = Field(description="classification | ner | llm_lora | llm_qlora | hosted")
    base_model: str = Field(min_length=1, max_length=200)
    data_source_id: str
    name: str | None = Field(default=None, max_length=80)
    config: dict[str, Any] = Field(default_factory=dict, description="Hyperparameters and column mapping.")
    agent_id: str | None = None
    provider_id: str | None = None
    register_as: str | None = Field(default=None, max_length=128)
    acknowledge_license: bool = False


class RegisterBody(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class JobDeployBody(BaseModel):
    endpoint_name: str = Field(min_length=1, max_length=63)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=2048)
    server_kind: str = Field(default="vllm", max_length=24)


class EvaluateBody(BaseModel):
    base_endpoint: str = Field(min_length=1, max_length=64)
    tuned_endpoint: str = Field(min_length=1, max_length=64)
    checks: list[dict[str, Any]] | None = None


def _reader(user: Any, db: Session, workspace_id: str) -> None:
    service.require_enabled()
    _require_access(user, db, workspace_id)


def _writer(user: Any, db: Session, workspace_id: str) -> None:
    service.require_enabled()
    require_workspace_writer(user, db, workspace_id)
    service.block_demo(user)


def _admin(user: Any, db: Session, workspace_id: str) -> None:
    service.require_enabled()
    _require_admin(user, db, workspace_id)
    service.block_demo(user)


def _job(db: Session, job_id: str) -> FinetuneJob:
    service.require_enabled()
    return service.get_job(db, job_id)


# ----------------------------------------------------------------- catalog


@router.get("/workspaces/{workspace_id}/foundation-models", summary="Foundation model catalog")
def list_models(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    kind: Annotated[str | None, Query(description="classifier | ner | embedding | llm | vision")] = None,
    task: str | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    commercial_only: bool = False,
    finetunable: bool = False,
    max_vram_gb: Annotated[float | None, Query(ge=0, le=2048)] = None,
) -> dict[str, Any]:
    """Curated open models with source, size, license (non-commercial ones flagged), tasks and the
    GPU memory they need to run and to fine-tune."""
    _reader(user, db, workspace_id)
    items = catalog.search(
        kind=kind, task=task, q=q, commercial_only=commercial_only, finetunable=finetunable,
        max_vram_gb=max_vram_gb,
    )
    return {
        "items": [m.to_dict() for m in items],
        "total": len(items),
        "checked_at": catalog.CATALOG_CHECKED_AT,
        "kinds": list(catalog.KINDS),
    }


@router.get("/workspaces/{workspace_id}/foundation-models/lookup", summary="License facts of a Hub model")
def lookup_model(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    hub_id: Annotated[str, Query(min_length=3, max_length=200)],
) -> dict[str, Any]:
    """Asks the model hub for the license and gated flag of ``owner/name`` (a model outside the catalog)."""
    _reader(user, db, workspace_id)
    enforce_limit(request, "finetune_hub", user.id, get_settings().finetune_hub_lookups_per_hour, 3600)
    known = catalog.by_hub_id(hub_id)
    if known is not None:
        return {**known.to_dict(), "in_catalog": True}
    facts = hub.lookup(hub_id)
    return {**facts, "in_catalog": False, "non_commercial": facts["commercial_use"] == "no"}


@router.get("/workspaces/{workspace_id}/foundation-models/{slug}", summary="One catalog model")
def get_model(
    workspace_id: str, slug: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _reader(user, db, workspace_id)
    m = catalog.get(slug)
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "finetune_model_not_found", "model not in the catalog",
                       model=slug[:80])
    return m.to_dict()


@router.post(
    "/workspaces/{workspace_id}/foundation-models/import",
    status_code=status.HTTP_201_CREATED,
    summary="Import a foundation model into the registry",
)
def import_model(
    workspace_id: str,
    body: ImportBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Records the model (source, license) as a registry version. No weights are downloaded by the server;
    a non-commercial license needs ``acknowledge_license: true``."""
    _writer(user, db, workspace_id)
    enforce_limit(request, "finetune_hub", user.id, get_settings().finetune_hub_lookups_per_hour, 3600)
    return service.import_model(db, user, workspace_id, body.model.strip(), ack=body.acknowledge_license,
                                name=body.name)


@router.post("/workspaces/{workspace_id}/foundation-models/{slug}/deploy", summary="Deploy a catalog model")
def deploy_model(
    workspace_id: str,
    slug: str,
    body: DeployBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """``target=gateway``: register the OpenAI-compatible server you run (vLLM, Ollama, ...) as a gateway
    endpoint. ``target=agent``: ask a GPU compute agent to start the server; connect it once it is up."""
    _admin(user, db, workspace_id)
    m = catalog.get(slug)
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "finetune_model_not_found", "model not in the catalog",
                       model=slug[:80])
    service.require_license_ack(
        {"commercial_use": m.commercial_use, "license": m.license, "hub_id": m.hub_id}, body.acknowledge_license
    )
    if m.kind != "llm":
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_deploy_unsupported",
                       "only language models can be deployed here", kind=m.kind)
    if body.target == "agent":
        return service.deploy_agent(db, workspace_id, m, body.agent_id, body.port)
    if body.target != "gateway":
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_deploy_target_invalid",
                       "target must be gateway or agent", target=body.target[:20])
    if not body.base_url or not body.endpoint_name:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_deploy_incomplete",
                       "give the server URL and a name for the endpoint")
    return service.deploy_gateway(
        db, user, workspace_id, model_name=m.hub_id, base_url=body.base_url, api_key=body.api_key,
        endpoint_name=body.endpoint_name, kind=body.server_kind,
    )


# ------------------------------------------------------------------ config


@router.get("/workspaces/{workspace_id}/finetune/config", summary="Fine-tuning: caps, agents, providers")
def finetune_config(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Caps and this month's usage, the workspace's compute agents (with their GPUs) and the
    OpenAI-compatible providers that can fine-tune hosted models."""
    _reader(user, db, workspace_id)
    from pycaret_server.agents.auth import status_of
    from pycaret_server.llm_endpoints.models import LlmProvider

    agents = [
        {
            "id": a.id,
            "name": a.name,
            "status": status_of(a),
            "gpus": list((a.info or {}).get("gpus") or []),
            "frameworks": dict((a.info or {}).get("frameworks") or {}),
        }
        for a in db.scalars(
            select(ComputeAgent).where(
                ComputeAgent.workspace_id == workspace_id, ComputeAgent.revoked_at.is_(None)
            )
        )
    ]
    providers = [
        {"id": p.id, "name": p.name, "kind": p.kind}
        for p in db.scalars(
            select(LlmProvider).where(
                LlmProvider.workspace_id == workspace_id,
                LlmProvider.enabled.is_(True),
                LlmProvider.protocol == "openai",
            )
        )
    ]
    return {**service.limits_view(db, workspace_id), "agents": agents, "providers": providers}


# -------------------------------------------------------------------- jobs


@router.get("/workspaces/{workspace_id}/finetune/jobs", summary="List fine-tuning jobs")
def list_jobs(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    _reader(user, db, workspace_id)
    q = select(FinetuneJob).where(
        FinetuneJob.workspace_id == workspace_id, FinetuneJob.deleted_at.is_(None)
    )
    if status_filter:
        q = q.where(FinetuneJob.status == status_filter)
    rows = db.scalars(q.order_by(FinetuneJob.created_at.desc()).limit(limit)).all()
    return {"items": [service.serialise(j) for j in rows]}


@router.post(
    "/workspaces/{workspace_id}/finetune/jobs",
    status_code=status.HTTP_201_CREATED,
    summary="Start a fine-tuning job",
)
def create_job(
    workspace_id: str,
    body: JobBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Fine-tune a base model on a data source. ``classification`` / ``ner`` / ``llm_lora`` / ``llm_qlora``
    run as a job on the GPU compute agent ``agent_id``; ``hosted`` uses the provider ``provider_id``. Counts
    against the evaluation's monthly fine-tuning jobs."""
    _writer(user, db, workspace_id)
    enforce_limit(request, "finetune_create", user.id, get_settings().finetune_create_per_hour, 3600)
    payload = body.model_dump()
    if body.mode == "hosted":
        job = service.create_hosted_job(db, user, workspace_id, payload)
    else:
        job = service.create_local_job(db, user, workspace_id, payload)
    return service.serialise(job, detail=True)


@router.get("/finetune/jobs/{job_id}", summary="One fine-tuning job")
def get_job(job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    job = _job(db, job_id)
    _require_access(user, db, job.workspace_id)
    return service.serialise(job, detail=True)


@router.post("/finetune/jobs/{job_id}/cancel", summary="Stop a fine-tuning job")
def cancel_job(job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    job = _job(db, job_id)
    _writer(user, db, job.workspace_id)
    return service.serialise(service.cancel(db, job), detail=True)


@router.post("/finetune/jobs/{job_id}/refresh", summary="Check a provider-hosted job")
def refresh_job(job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Asks the provider how a hosted job is doing; a no-op for compute-agent jobs."""
    job = _job(db, job_id)
    _require_access(user, db, job.workspace_id)
    return service.serialise(service.refresh(db, job), detail=True)


@router.delete("/finetune/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a finished job")
def delete_job(job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    """Removes the job from the list. It still counts in the month's usage."""
    job = _job(db, job_id)
    _writer(user, db, job.workspace_id)
    service.soft_delete(db, job)


@router.get("/finetune/jobs/{job_id}/compare", summary="Base vs fine-tuned, side by side")
def compare_job(job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Both models scored on the same eval split with the same metrics, plus sample answers."""
    job = _job(db, job_id)
    _require_access(user, db, job.workspace_id)
    return service.comparison(job)


@router.post("/finetune/jobs/{job_id}/register", summary="Register the fine-tuned model")
def register_job(
    job_id: str, body: RegisterBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    job = _job(db, job_id)
    _writer(user, db, job.workspace_id)
    from pycaret_server.model_names import clean_model_name

    v = service.register(db, job, clean_model_name(body.name), user_id=user.id)
    db.commit()
    return {"registered_model_id": v.registered_model_id, "version_id": v.id, "version": v.version}


@router.post("/finetune/jobs/{job_id}/deploy", summary="Serve a fine-tuned model through the gateway")
def deploy_job(
    job_id: str, body: JobDeployBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """A hosted job's model becomes an endpoint on the same provider; a self-trained model is served by
    the OpenAI-compatible server you run (give its URL)."""
    job = _job(db, job_id)
    _admin(user, db, job.workspace_id)
    if job.status != "succeeded":
        raise ApiError(status.HTTP_409_CONFLICT, "finetune_job_state",
                       f"the job is {job.status}, so this action does not apply", status_=job.status)
    if job.mode == "hosted":
        return service.deploy_gateway(
            db, user, job.workspace_id, model_name=job.provider_model or "", base_url=None, api_key=None,
            endpoint_name=body.endpoint_name, provider_id=job.provider_id,
        )
    if not body.base_url:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_deploy_incomplete",
                       "give the server URL and a name for the endpoint")
    return service.deploy_gateway(
        db, user, job.workspace_id, model_name=job.base_model.split("@")[0], base_url=body.base_url,
        api_key=body.api_key, endpoint_name=body.endpoint_name, kind=body.server_kind,
    )


@router.post("/finetune/jobs/{job_id}/evaluate", summary="Compare base and tuned with an LLM evaluation")
def evaluate_job(
    job_id: str,
    body: EvaluateBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """For a provider-hosted job: runs the LLM evaluation on the job's eval split for the base and the
    tuned gateway endpoints (deploy the tuned model first). Results appear in the LLM evaluation views."""
    job = _job(db, job_id)
    _writer(user, db, job.workspace_id)
    return service.evaluate_hosted(
        db, user, job, base_endpoint=body.base_endpoint, tuned_endpoint=body.tuned_endpoint,
        checks=body.checks, app=request.app,
    )
