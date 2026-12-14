"""Deploy where the customer runs: target connections, target deployments, GPU pools, edge export.

Route surface (all under ``/api/v1``, tag ``deploy-targets``):

- ``GET|POST /workspaces/{ws}/deploy-targets``; ``GET|PATCH|DELETE /deploy-targets/{id}``;
  ``POST /deploy-targets/{id}/test``
- ``GET|POST /deploy-targets/{id}/deployments``; ``GET /workspaces/{ws}/target-deployments``
- ``GET|DELETE /target-deployments/{id}``; ``POST /target-deployments/{id}/sync``
- ``POST /target-deployments/{id}/revisions`` (new model or canary), ``PUT .../traffic``,
  ``POST .../rollback``, ``PATCH .../scaling`` (autoscaling and resources)
- ``GET|POST /workspaces/{ws}/gpu-pools``; ``PATCH|DELETE /gpu-pools/{id}``
- ``GET /runs/{run}/trials/{trial}/edge-export`` (zip) and ``.../edge-export/preview`` (report)
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.deploytargets import edge, service
from pycaret_server.deploytargets.adapters import KIT_TARGET, METRICS_BY_KIND
from pycaret_server.deploytargets.models import DeployTarget, GpuPool, TargetDeployment, TargetRevision
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.exports.onnx_errors import OnnxNotSupportedError

router = APIRouter(tags=["deploy-targets"])

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,78}[A-Za-z0-9]$|^[A-Za-z0-9]$")
_POOL_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")


def _factory() -> Any:
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory


def _target(db: Session, target_id: str) -> DeployTarget:
    row = db.get(DeployTarget, target_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deploy_target_not_found", "deploy target not found")
    return row


def _td(db: Session, td_id: str) -> TargetDeployment:
    row = db.get(TargetDeployment, td_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "target_deployment_not_found", "target deployment not found")
    return row


def _name(value: Any) -> str:
    if not isinstance(value, str) or not _NAME_RE.match(value.strip()):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "deploy_target_name_invalid",
            "the name must be 1 to 80 letters, digits, spaces, dots, dashes or underscores",
        )
    return value.strip()


def _event(db: Session, request: Request | None, user: Any, action: str, ws: str, target_id: str, **payload: Any) -> None:
    record_event(
        db, action, request=request, user_id=user.id, workspace_id=ws, target_type="deploy_target", target_id=target_id, payload=payload or None
    )


def _limits(db: Session, ws: str) -> dict[str, Any]:
    c = service.caps(db, ws)
    return {
        **c,
        "targets": service._count(db, DeployTarget, ws),  # noqa: SLF001
        "deployments": service._count(db, TargetDeployment, ws),  # noqa: SLF001
        "ambient_credentials": get_settings().deploy_target_ambient_credentials,
    }


# ===================================================================== targets


@router.get("/workspaces/{workspace_id}/deploy-targets", summary="List the deploy targets")
def list_targets(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Connections to Kubernetes, SageMaker, Azure ML, Vertex AI and Cloud Run, with the caps."""
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(DeployTarget).where(DeployTarget.workspace_id == workspace_id).order_by(DeployTarget.name)
    ).all()
    counts = dict(
        db.execute(
            select(TargetDeployment.target_id, func.count()).where(TargetDeployment.workspace_id == workspace_id).group_by(TargetDeployment.target_id)
        ).all()
    )
    return {
        "items": [service.serialise_target(r, deployments=int(counts.get(r.id, 0))) for r in rows],
        "limits": _limits(db, workspace_id),
        "kinds": [
            {"kind": k, "kit_target": KIT_TARGET[k], "autoscale_metrics": list(METRICS_BY_KIND[k])}
            for k in ("kubernetes", "sagemaker", "azureml", "vertex", "cloudrun")
        ],
    }


@router.post(
    "/workspaces/{workspace_id}/deploy-targets",
    status_code=status.HTTP_201_CREATED,
    summary="Connect a deploy target",
)
def create_target(
    workspace_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Connect a place that runs containers.

    Body: ``{name, kind (kubernetes|sagemaker|azureml|vertex|cloudrun), config, credentials}``. The
    credentials (or ``"ambient"`` when the operator allows the server's own identity) are sealed and
    never returned. Workspace admins only. Evaluation cap: 402 ``deploy_target_limit_reached``.
    """
    _require_admin(user, db, workspace_id)
    payload = payload or {}
    c = service.caps(db, workspace_id)
    if c["max_deploy_targets"] is not None and service._count(db, DeployTarget, workspace_id) >= c["max_deploy_targets"]:  # noqa: SLF001
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "deploy_target_limit_reached",
            f"The evaluation allows {c['max_deploy_targets']} deploy target(s) per workspace. "
            "Remove one, or see the Usage page for your evaluation limits.",
            max=c["max_deploy_targets"],
        )
    name = _name(payload.get("name"))
    if db.scalar(select(DeployTarget.id).where(DeployTarget.workspace_id == workspace_id, DeployTarget.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "deploy_target_name_taken", "a deploy target with this name already exists")
    kind = payload.get("kind")
    config, secret = service.clean_connection(kind if isinstance(kind, str) else "", payload)
    row = DeployTarget(
        workspace_id=workspace_id,
        name=name,
        kind=kind,
        config=config,
        secret=service.seal(secret),
        status="unknown",
        created_by=user.id,
    )
    db.add(row)
    db.flush()
    _event(db, request, user, "deploy_target.create", workspace_id, row.id, kind=kind, name=name)
    db.commit()
    db.refresh(row)
    return service.serialise_target(row, deployments=0)


@router.get("/deploy-targets/{target_id}", summary="Get a deploy target")
def get_target(target_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    row = _target(db, target_id)
    _require_access(user, db, row.workspace_id)
    n = int(db.scalar(select(func.count()).select_from(TargetDeployment).where(TargetDeployment.target_id == row.id)) or 0)
    return service.serialise_target(row, deployments=n)


@router.patch("/deploy-targets/{target_id}", summary="Change a deploy target")
def patch_target(
    target_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Rename, change settings or replace the credentials (send ``credentials`` again to replace)."""
    row = _target(db, target_id)
    _require_admin(user, db, row.workspace_id)
    payload = payload or {}
    if "name" in payload:
        name = _name(payload["name"])
        if db.scalar(
            select(DeployTarget.id).where(
                DeployTarget.workspace_id == row.workspace_id, DeployTarget.name == name, DeployTarget.id != row.id
            )
        ):
            raise ApiError(status.HTTP_409_CONFLICT, "deploy_target_name_taken", "a deploy target with this name already exists")
        row.name = name
    if "config" in payload or "credentials" in payload:
        body = {"config": payload.get("config", row.config), "credentials": payload.get("credentials")}
        if "credentials" not in payload and row.secret:
            # keep the stored credentials: validate the config alone against them
            existing = service.unseal(row)
            cfg, _ = service.clean_connection(row.kind, {"config": body["config"], "credentials": existing})
            row.config = cfg
        else:
            cfg, secret = service.clean_connection(row.kind, body)
            row.config, row.secret = cfg, service.seal(secret)
        row.status, row.status_detail, row.checked_at = "unknown", None, None
    _event(db, request, user, "deploy_target.update", row.workspace_id, row.id, name=row.name)
    db.commit()
    db.refresh(row)
    return service.serialise_target(row)


@router.delete("/deploy-targets/{target_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a deploy target")
def delete_target(
    target_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    """Remove a connection no deployment uses (409 ``deploy_target_in_use`` otherwise)."""
    row = _target(db, target_id)
    _require_admin(user, db, row.workspace_id)
    if db.scalar(select(TargetDeployment.id).where(TargetDeployment.target_id == row.id).limit(1)):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deploy_target_in_use",
            "models are still deployed to this target; remove them first",
        )
    _event(db, request, user, "deploy_target.delete", row.workspace_id, row.id, name=row.name)
    db.delete(row)
    db.commit()


@router.post("/deploy-targets/{target_id}/test", summary="Test a deploy target connection")
def test_target(target_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Call the platform with the stored credentials: ``{ok, detail, identity}`` or the coded failure."""
    row = _target(db, target_id)
    _require_admin(user, db, row.workspace_id)
    return service.test_target(db, row)


# ===================================================================== deployments


@router.get("/workspaces/{workspace_id}/target-deployments", summary="List the models deployed to targets")
def list_workspace_deployments(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(TargetDeployment).where(TargetDeployment.workspace_id == workspace_id).order_by(TargetDeployment.created_at.desc())
    ).all()
    return {"items": [service.serialise_deployment(db, r, revisions=False) for r in rows], "limits": _limits(db, workspace_id)}


@router.get("/deploy-targets/{target_id}/deployments", summary="List the models deployed to a target")
def list_target_deployments(target_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    row = _target(db, target_id)
    _require_access(user, db, row.workspace_id)
    rows = db.scalars(
        select(TargetDeployment).where(TargetDeployment.target_id == row.id).order_by(TargetDeployment.name)
    ).all()
    return {"items": [service.serialise_deployment(db, r) for r in rows]}


@router.post(
    "/deploy-targets/{target_id}/deployments",
    status_code=status.HTTP_201_CREATED,
    summary="Deploy a model to a target",
)
def create_target_deployment(
    target_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Apply the deployment kit's container (or a vLLM LLM) to the target.

    Body: ``{name, engine (kit|vllm|image), registered_model_version_id | trial_id, image, env?,
    resources? {cpu, memory_mb, gpu_count, gpu_type, instance_type}, autoscale? {min_replicas,
    max_replicas, metric (cpu|rps|concurrency|gpu|none), target, scale_to_zero}, gpu_pool_id?,
    vllm? {model, max_model_len, dtype, quantization}, monitor?, emergency_override?}``. The
    independent-validation gate applies (409 ``validation_required``); the apply runs in the
    background and ``state`` follows (``deploying`` then ``ready`` or ``failed``).
    """
    target = _target(db, target_id)
    _require_admin(user, db, target.workspace_id)
    payload = payload or {}
    td, rev = service.create_deployment(db, target=target, user=user, payload=payload, session_factory=_factory())
    monitor = service.register_monitoring(db, td, user, request) if payload.get("monitor") else None
    _event(db, request, user, "deploy_target.deploy", td.workspace_id, target.id, deployment=td.name, engine=td.engine)
    db.commit()
    service.submit(_factory(), td.id)
    db.expire_all()
    out = service.serialise_deployment(db, db.get(TargetDeployment, td.id))
    if monitor is not None:
        out["monitor"] = monitor
    return out


@router.get("/target-deployments/{deployment_id}", summary="Get a model deployed to a target")
def get_target_deployment(deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    td = _td(db, deployment_id)
    _require_access(user, db, td.workspace_id)
    return service.serialise_deployment(db, td)


@router.post("/target-deployments/{deployment_id}/sync", summary="Sync the status from the target")
def sync_target_deployment(deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Read the state, URL and traffic from the target now."""
    td = _td(db, deployment_id)
    require_workspace_writer(user, db, td.workspace_id)
    service.sync_one(db, td, force=True)
    return service.serialise_deployment(db, td)


@router.post(
    "/target-deployments/{deployment_id}/revisions",
    status_code=status.HTTP_201_CREATED,
    summary="Roll out a new revision",
)
def add_revision(
    deployment_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """A new model version (or image) on the same endpoint. ``traffic_percent`` below 100 is a canary."""
    td = _td(db, deployment_id)
    _require_admin(user, db, td.workspace_id)
    rev = service.add_revision(db, td=td, user=user, payload=payload or {})
    _event(db, request, user, "deploy_target.revision", td.workspace_id, td.target_id, deployment=td.name, seq=rev.seq, percent=rev.percent)
    db.commit()
    service.submit(_factory(), td.id)
    db.expire_all()
    return service.serialise_deployment(db, db.get(TargetDeployment, td.id))


@router.put("/target-deployments/{deployment_id}/traffic", summary="Move traffic between revisions")
def put_traffic(
    deployment_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """``{traffic: {revision_id: percent}}`` adding up to 100; more traffic to a model passes the gates."""
    td = _td(db, deployment_id)
    _require_admin(user, db, td.workspace_id)
    payload = payload or {}
    service.set_traffic(db, td=td, user=user, traffic=payload.get("traffic"), payload=payload)
    _event(db, request, user, "deploy_target.traffic", td.workspace_id, td.target_id, deployment=td.name)
    db.commit()
    service.submit(_factory(), td.id)
    db.expire_all()
    return service.serialise_deployment(db, db.get(TargetDeployment, td.id))


@router.post("/target-deployments/{deployment_id}/rollback", summary="Roll back to an earlier revision")
def rollback_target_deployment(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    payload: dict[str, Any] | None = None,
) -> dict:
    """All traffic back to ``to_revision_id`` (the revision before the current one by default)."""
    td = _td(db, deployment_id)
    require_workspace_writer(user, db, td.workspace_id)
    dest = service.rollback(db, td=td, user=user, to_revision_id=(payload or {}).get("to_revision_id"))
    _event(db, request, user, "deploy_target.rollback", td.workspace_id, td.target_id, deployment=td.name, seq=dest.seq)
    db.commit()
    service._fire("deploy_target.rolled_back", td, {"revision_id": dest.id})  # noqa: SLF001
    service.submit(_factory(), td.id)
    db.expire_all()
    return service.serialise_deployment(db, db.get(TargetDeployment, td.id))


@router.patch("/target-deployments/{deployment_id}/scaling", summary="Change autoscaling and resources")
def patch_scaling(
    deployment_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """``{autoscale?, resources?, gpu_pool_id?}``: the platform applies the settings to the target."""
    td = _td(db, deployment_id)
    _require_admin(user, db, td.workspace_id)
    service.change_scaling(db, td=td, payload=payload or {})
    _event(db, request, user, "deploy_target.scaling", td.workspace_id, td.target_id, deployment=td.name)
    db.commit()
    service.submit(_factory(), td.id)
    db.expire_all()
    return service.serialise_deployment(db, db.get(TargetDeployment, td.id))


@router.delete(
    "/target-deployments/{deployment_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a model from a target"
)
def delete_target_deployment(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    forget: Annotated[bool, Query()] = False,
) -> None:
    """Delete the endpoint on the target and then the record. ``forget=true`` drops only the record."""
    td = _td(db, deployment_id)
    _require_admin(user, db, td.workspace_id)
    _event(db, request, user, "deploy_target.undeploy", td.workspace_id, td.target_id, deployment=td.name, forget=forget)
    if forget:
        db.delete(td)
        db.commit()
        return
    td.state, td.state_detail = "deleting", None
    db.commit()
    service.submit(_factory(), td.id, "teardown")


# ===================================================================== serving runtime -> Kubernetes


@router.post("/serving-runtimes/{runtime_id}/apply-to-target", summary="Apply a serving runtime to a Kubernetes target")
def apply_runtime_to_target(
    runtime_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Apply the runtime's manifests (Deployment, Service, HPA or KEDA scaler) to a Kubernetes target.

    Body ``{target_id, image?}``. A vLLM runtime passes the validation gate first (its
    ``engine_config.registered_model_version_id``, when it serves a registered model).
    """
    import yaml

    from pycaret_server.deploytargets.spec import TargetError, clean_image
    from pycaret_server.serving_ops import manifests
    from pycaret_server.serving_ops.models import ServingRuntime

    rt = db.get(ServingRuntime, runtime_id)
    if rt is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found")
    _require_admin(user, db, rt.workspace_id)
    payload = payload or {}
    target = _target(db, payload.get("target_id") if isinstance(payload.get("target_id"), str) else "")
    if target.workspace_id != rt.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deploy_target_not_found", "deploy target not found")
    if target.kind != "kubernetes":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deploy_target_kind_mismatch",
            "serving runtimes can be applied to a Kubernetes target only",
        )
    if rt.engine == "vllm":
        ver = (rt.engine_config or {}).get("registered_model_version_id")
        model = service.resolve_model(db, rt.workspace_id, {"registered_model_version_id": ver} if ver else {})
        service.gate(db, workspace_id=rt.workspace_id, model=model, user=user, action="target_deploy", payload=payload)
    pool = service.get_pool(db, rt.workspace_id, rt.gpu_pool_id)
    image = clean_image(payload["image"]) if payload.get("image") else "ghcr.io/mymlflow/api:latest"
    docs = [d for d in yaml.safe_load_all(manifests.kubernetes(rt, image=image, node_selector=(pool.node_selector if pool else None))) if d]
    try:
        applied = service.adapter_for(target).apply_documents(docs)
    except TargetError as exc:
        raise service.raise_api(exc) from exc
    _event(db, request, user, "deploy_target.apply_runtime", rt.workspace_id, target.id, runtime=rt.name)
    db.commit()
    return {"target_id": target.id, "namespace": (target.config or {}).get("namespace"), "applied": applied}


@router.get("/serving-runtimes/{runtime_id}/llm", summary="Gateway settings of a vLLM runtime")
def runtime_llm(runtime_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """What to put in the LLM gateway so callers reach this vLLM runtime with the OpenAI API."""
    from pycaret_server.deploytargets import vllm
    from pycaret_server.serving_ops import launcher, manifests
    from pycaret_server.serving_ops.models import ServingRuntime

    rt = db.get(ServingRuntime, runtime_id)
    if rt is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found")
    _require_access(user, db, rt.workspace_id)
    if rt.engine != "vllm":
        raise ApiError(status.HTTP_409_CONFLICT, "serving_runtime_not_vllm", "this runtime is not a vLLM runtime")
    served = (rt.engine_config or {}).get("served_model_name") or rt.name
    base = f"http://{manifests.k8s_name(rt)}:{vllm.PORT}"
    return {
        "provider": vllm.gateway_provider(base, served),
        "served_model_name": served,
        "model": (rt.engine_config or {}).get("model"),
        "runtime_url": launcher.runtime_url(rt.id, rt.name),
    }


# ===================================================================== gpu pools


def _pool(db: Session, pool_id: str) -> GpuPool:
    row = db.get(GpuPool, pool_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "gpu_pool_not_found", "GPU pool not found")
    return row


def _pool_fields(db: Session, row: GpuPool, payload: dict[str, Any], *, creating: bool) -> None:
    if "name" in payload or creating:
        name = payload.get("name")
        if not isinstance(name, str) or not _POOL_NAME_RE.match(name):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "gpu_pool_name_invalid",
                "the name must be 1 to 40 lowercase letters, digits or dashes",
            )
        if db.scalar(
            select(GpuPool.id).where(GpuPool.workspace_id == row.workspace_id, GpuPool.name == name, GpuPool.id != (row.id or ""))
        ):
            raise ApiError(status.HTTP_409_CONFLICT, "gpu_pool_name_taken", "a GPU pool with this name already exists")
        row.name = name
    if "accelerator" in payload or creating:
        acc = payload.get("accelerator")
        if not isinstance(acc, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", acc):
            raise ApiError(status.HTTP_400_BAD_REQUEST, "gpu_pool_invalid", "the accelerator is not valid", field="accelerator")
        row.accelerator = acc
    if "gpu_capacity" in payload or creating:
        cap = payload.get("gpu_capacity")
        if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= 4096:
            raise ApiError(status.HTTP_400_BAD_REQUEST, "gpu_pool_invalid", "gpu_capacity must be from 1 to 4096", field="gpu_capacity")
        limit = service.caps(db, row.workspace_id)["max_gpu_pool_gpus"]
        if limit is not None and cap > limit:
            raise ApiError(
                status.HTTP_402_PAYMENT_REQUIRED,
                "gpu_pool_limit_reached",
                f"The evaluation allows up to {limit} GPU(s) in a pool. "
                "Lower the capacity, or see the Usage page for your evaluation limits.",
                max=limit,
            )
        if row.id and cap < service.pool_used(db, row.id):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "gpu_pool_exhausted",
                f"The GPU pool {row.name} has {max(0, row.gpu_capacity - service.pool_used(db, row.id))} of {row.gpu_capacity} GPUs free; this needs {service.pool_used(db, row.id)}.",
                pool=row.name,
                free=0,
                capacity=cap,
                needed=service.pool_used(db, row.id),
            )
        row.gpu_capacity = cap
    if "node_selector" in payload or creating:
        row.node_selector = service.clean_node_selector(payload.get("node_selector"))


@router.get("/workspaces/{workspace_id}/gpu-pools", summary="List the GPU pools")
def list_pools(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(select(GpuPool).where(GpuPool.workspace_id == workspace_id).order_by(GpuPool.name)).all()
    return {"items": [service.serialise_pool(db, r) for r in rows], "limits": {"max_gpu_pool_gpus": service.caps(db, workspace_id)["max_gpu_pool_gpus"]}}


@router.post("/workspaces/{workspace_id}/gpu-pools", status_code=status.HTTP_201_CREATED, summary="Create a GPU pool")
def create_pool(
    workspace_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """A named group of GPU nodes (``{name, accelerator, gpu_capacity, node_selector?}``) runtimes draw from."""
    _require_admin(user, db, workspace_id)
    row = GpuPool(workspace_id=workspace_id, name="", accelerator="", gpu_capacity=1, created_by=user.id)
    _pool_fields(db, row, payload or {}, creating=True)
    db.add(row)
    db.commit()
    db.refresh(row)
    return service.serialise_pool(db, row)


@router.patch("/gpu-pools/{pool_id}", summary="Change a GPU pool")
def patch_pool(pool_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    row = _pool(db, pool_id)
    _require_admin(user, db, row.workspace_id)
    _pool_fields(db, row, payload or {}, creating=False)
    db.commit()
    db.refresh(row)
    return service.serialise_pool(db, row)


@router.delete("/gpu-pools/{pool_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a GPU pool")
def delete_pool(pool_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    row = _pool(db, pool_id)
    _require_admin(user, db, row.workspace_id)
    if service.pool_used(db, row.id):
        raise ApiError(status.HTTP_409_CONFLICT, "gpu_pool_in_use", "runtimes or deployments still draw GPUs from this pool")
    db.delete(row)
    db.commit()


# ===================================================================== edge export


def _edge_context(run_id: str, trial_id: str, user: Any, db: Session) -> Any:
    from pycaret_server.api.runs import _trial_access
    from pycaret_server.exports import build_export_context

    r, t = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if not t.stored_path:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "trial_has_no_stored_pipeline_older_runs",
            "trial has no stored pipeline (older runs predate trial-level artifacts)",
        )
    try:
        return build_export_context(r, t, db)
    except FileNotFoundError as exc:
        raise ApiError(
            status.HTTP_410_GONE, "trial_pipeline_file_no_longer_exists_on", "trial pipeline file no longer exists on disk"
        ) from exc


def _edge_api_error(exc: Exception) -> ApiError:
    if isinstance(exc, OnnxNotSupportedError):
        return from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc)
    assert isinstance(exc, edge.EdgeError)
    code = exc.code
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, exc.message, **exc.params)


@router.get("/runs/{run_id}/trials/{trial_id}/edge-export/preview", summary="Preview a quantized edge export")
def edge_preview(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    quantization: Annotated[str, Query(pattern="^(none|dynamic_int8|dynamic_uint8)$")] = "dynamic_int8",
) -> dict:
    """Size before and after quantization and how the quantized model agrees with the original."""
    ctx = _edge_context(run_id, trial_id, user, db)
    db.close()
    try:
        _ref, _out, report = edge.prepare(ctx, quantization=quantization, accept_mismatch=True)
    except (OnnxNotSupportedError, edge.EdgeError) as exc:
        raise _edge_api_error(exc) from exc
    return {**report, "accepted": report.get("parity", {}).get("passed", True)}


@router.get("/runs/{run_id}/trials/{trial_id}/edge-export", summary="Download an edge bundle")
def edge_export(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    quantization: Annotated[str, Query(pattern="^(none|dynamic_int8|dynamic_uint8)$")] = "dynamic_int8",
    ort_format: Annotated[bool, Query()] = False,
    accept_mismatch: Annotated[bool, Query()] = False,
) -> Response:
    """A zip for devices: the (quantized) ONNX model, manifest, ``run_edge.py`` and requirements."""
    ctx = _edge_context(run_id, trial_id, user, db)
    model_id = ctx.model_id
    db.close()
    try:
        body, report = edge.build(ctx, quantization=quantization, ort_format=ort_format, accept_mismatch=accept_mismatch)
    except (OnnxNotSupportedError, edge.EdgeError) as exc:
        raise _edge_api_error(exc) from exc
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in model_id) or "trial"
    return Response(
        content=body,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe}_edge.zip"',
            "X-Edge-Size-Before": str(report["size_before"]),
            "X-Edge-Size-After": str(report["size_after"]),
        },
    )
