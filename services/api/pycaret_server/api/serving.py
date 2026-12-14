"""Model serving: dedicated runtimes, rollouts, SLOs, async and streaming inference.

Route surface (all under ``/api/v1``, tag ``serving``):

- ``GET|POST /workspaces/{ws}/serving-runtimes``; ``GET|PATCH|DELETE /serving-runtimes/{id}``;
  ``GET /serving-runtimes/{id}/health``; ``POST /serving-runtimes/{id}/start|stop``;
  ``GET /serving-runtimes/{id}/manifests``; ``POST /serving-runtimes/{id}/predict``
  (multi-model endpoint: ``{model: <endpoint slug>, rows}``)
- ``GET|PUT /deployments/{id}/serving`` (where it runs, batching, SLO)
- ``GET|POST /deployments/{id}/rollouts``; ``POST /rollouts/{id}/{pause|resume|advance|rollback}``
- ``POST /deployments/{slug}/predict-async``; ``GET /async-predictions/{id}``;
  ``GET /deployments/{id}/async-predictions``
- ``GET|POST /deployments/{id}/stream-consumers``; ``PATCH|DELETE /stream-consumers/{id}``
- ``POST /deployments/{id}/load-test``
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import challengers, model_approvals, validation
from pycaret_server.api.deployments import (
    _authorise_prediction,
    _anonymous_denied,
    _deployment_schema,
    _example_row,
    _execute_prediction,
    _get_internal_deployment,
)
from pycaret_server.api.project_access import is_workspace_admin, require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.deps import OptionalUser
from pycaret_server.billing import plans
from pycaret_server.billing.account_limits import check_endpoint_predictions
from pycaret_server.config import get_settings
from pycaret_server.crypto import encrypt
from pycaret_server.db import Deployment, DeploymentChallenger, Pipeline, get_db
from pycaret_server.deploytargets import service as target_service
from pycaret_server.deploytargets import vllm
from pycaret_server.deploytargets.spec import clean_image
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.serving_ops import async_predict, gateway, launcher, loadtest, manifests, rollouts, slo
from pycaret_server.serving_ops.models import (
    AsyncPrediction,
    DeploymentRollout,
    DeploymentServing,
    ServingRuntime,
    StreamConsumer,
)
from pycaret_server.serving_ops.streams import consumer as stream_consumer
from pycaret_server.serving_ops.streams.sources import SourceUnavailable, kafka_available

router = APIRouter(tags=["serving"])

NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")
STREAM_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
AUTOSCALE_METRICS = ("cpu", "rps", "latency", "none")


def _iso(dt: Any) -> str | None:
    return rollouts._iso(dt)


# ===================================================================== limits


def _caps(db: Session, workspace_id: str) -> dict[str, Any]:
    """Volume caps of this workspace (``None`` = no cap)."""
    settings = get_settings()
    _plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is None:
        return {
            "max_serving_runtimes": None,
            "max_runtime_replicas": None,
            "max_stream_consumers": settings.stream_max_consumers_self_hosted,
            "max_async_pending": settings.async_predict_max_pending,
            "max_load_test_requests": settings.load_test_max_requests,
        }
    def lower(cap: int | None, ceiling: int) -> int:
        return ceiling if cap is None else min(cap, ceiling)

    return {
        "max_serving_runtimes": limits.max_serving_runtimes,
        "max_runtime_replicas": limits.max_runtime_replicas,
        "max_stream_consumers": lower(limits.max_stream_consumers, settings.stream_max_consumers_self_hosted),
        "max_async_pending": lower(limits.max_async_pending, settings.async_predict_max_pending),
        "max_load_test_requests": lower(limits.max_load_test_requests, settings.load_test_max_requests),
    }


# ===================================================================== runtimes


def _get_runtime(db: Session, runtime_id: str) -> ServingRuntime:
    rt = db.get(ServingRuntime, runtime_id)
    if rt is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found")
    return rt


def _runtime_deployments(db: Session, rt: ServingRuntime) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Deployment.id, Deployment.endpoint_slug, Deployment.status)
        .join(DeploymentServing, DeploymentServing.deployment_id == Deployment.id)
        .where(DeploymentServing.runtime_id == rt.id, DeploymentServing.mode == "dedicated")
        .order_by(Deployment.endpoint_slug)
    ).all()
    return [{"id": i, "endpoint_slug": s, "status": st} for i, s, st in rows]


def serialise_runtime(db: Session, rt: ServingRuntime) -> dict[str, Any]:
    return {
        "id": rt.id,
        "workspace_id": rt.workspace_id,
        "name": rt.name,
        "min_replicas": rt.min_replicas,
        "max_replicas": rt.max_replicas,
        "scale_to_zero": rt.scale_to_zero,
        "autoscale_metric": rt.autoscale_metric,
        "autoscale_target": rt.autoscale_target,
        "gpu": rt.gpu,
        "gpu_count": rt.gpu_count,
        "cpu": rt.cpu,
        "memory_mb": rt.memory_mb,
        "max_models": rt.max_models,
        "engine": rt.engine,
        "engine_config": rt.engine_config,
        "gpu_pool_id": rt.gpu_pool_id,
        "compute_pool_id": rt.compute_pool_id,
        "status": rt.status,
        "status_detail": rt.status_detail,
        "checked_at": _iso(rt.checked_at),
        "created_at": _iso(rt.created_at),
        "compute_pool_id": rt.compute_pool_id,
        "deployments": _runtime_deployments(db, rt),
    }


def _num(payload: dict, key: str, lo: float, hi: float, *, integer: bool = False) -> Any:
    v = payload.get(key)
    if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi or (
        integer and v != int(v)
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "serving_value_out_of_range",
            f"{key} must be a number from {lo:g} to {hi:g}",
            field=key,
            min=lo,
            max=hi,
        )
    return int(v) if integer else float(v)


def _apply_runtime_fields(db: Session, rt: ServingRuntime, payload: dict, *, creating: bool) -> None:
    settings = get_settings()
    caps = _caps(db, rt.workspace_id)
    if "name" in payload or creating:
        name = payload.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "serving_runtime_name_invalid",
                "the name must be 1 to 40 lowercase letters, digits or dashes",
            )
        taken = db.scalar(
            select(ServingRuntime.id).where(
                ServingRuntime.workspace_id == rt.workspace_id,
                ServingRuntime.name == name,
                ServingRuntime.id != (rt.id or ""),
            )
        )
        if taken:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "serving_runtime_name_taken",
                "a serving runtime with this name already exists in this workspace",
            )
        rt.name = name
    if "min_replicas" in payload:
        rt.min_replicas = _num(payload, "min_replicas", 0, 100, integer=True)
    if "max_replicas" in payload:
        rt.max_replicas = _num(payload, "max_replicas", 1, 100, integer=True)
    if "scale_to_zero" in payload:
        rt.scale_to_zero = bool(payload.get("scale_to_zero"))
    if "autoscale_metric" in payload:
        m = payload.get("autoscale_metric")
        if m not in AUTOSCALE_METRICS:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "serving_autoscale_metric_invalid",
                "autoscale_metric must be cpu, rps, latency or none",
            )
        rt.autoscale_metric = m
    if "autoscale_target" in payload:
        rt.autoscale_target = (
            None if payload.get("autoscale_target") is None else _num(payload, "autoscale_target", 1, 100_000)
        )
    if "gpu" in payload:
        rt.gpu = bool(payload.get("gpu"))
    if "gpu_count" in payload:
        rt.gpu_count = _num(payload, "gpu_count", 0, 8, integer=True)
    if "cpu" in payload:
        rt.cpu = _num(payload, "cpu", 0.1, 64)
    if "memory_mb" in payload:
        rt.memory_mb = _num(payload, "memory_mb", 128, 262_144, integer=True)
    if "max_models" in payload:
        rt.max_models = _num(payload, "max_models", 1, settings.serving_runtime_max_models, integer=True)
    if "engine" in payload:
        if payload.get("engine") not in ("standard", "vllm"):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "serving_engine_invalid",
                "engine must be standard or vllm",
            )
        rt.engine = payload["engine"]
    if rt.engine == "vllm":
        rt.gpu = True
        if not rt.gpu_count:
            rt.gpu_count = 1
        if "engine_config" in payload or not rt.engine_config:
            rt.engine_config = vllm.clean_config(payload.get("engine_config"), gpu_count=int(rt.gpu_count))
            raw_img = (payload.get("engine_config") or {}).get("image")
            if raw_img:
                rt.engine_config = {**rt.engine_config, "image": clean_image(raw_img)}
            raw_ver = (payload.get("engine_config") or {}).get("registered_model_version_id")
            if raw_ver:
                rt.engine_config = {**rt.engine_config, "registered_model_version_id": str(raw_ver)[:36]}
    elif "engine" in payload:
        rt.engine_config = None
    if "gpu_pool_id" in payload:
        pool = target_service.get_pool(db, rt.workspace_id, payload.get("gpu_pool_id"))
        rt.gpu_pool_id = pool.id if pool else None
    if rt.gpu and not rt.gpu_count:
        rt.gpu_count = 1
    if not rt.gpu:
        rt.gpu_count = 0
    if rt.scale_to_zero:
        rt.min_replicas = 0
    elif rt.min_replicas < 1:
        rt.min_replicas = 1
    if rt.max_replicas < max(1, rt.min_replicas):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "serving_replicas_invalid",
            "max_replicas must be at least min_replicas",
        )
    if rt.gpu_pool_id:
        pool = target_service.get_pool(db, rt.workspace_id, rt.gpu_pool_id)
        target_service.require_pool_room(
            db, pool, int(rt.gpu_count or 0) * int(rt.max_replicas), exclude_runtime=rt.id
        )
    cap = caps["max_runtime_replicas"]
    if cap is not None and rt.max_replicas > cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "serving_replicas_limit",
            f"The evaluation allows up to {cap} replica(s) per serving runtime. "
            "Lower the replicas, or see the Usage page for your evaluation limits.",
            max=cap,
        )


@router.get("/workspaces/{workspace_id}/serving-runtimes", summary="List the serving runtimes")
def list_runtimes(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Dedicated serving runtimes of a workspace, how this server runs them, and the caps."""
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ServingRuntime).where(ServingRuntime.workspace_id == workspace_id).order_by(ServingRuntime.name)
    ).all()
    caps = _caps(db, workspace_id)
    return {
        "items": [serialise_runtime(db, rt) for rt in rows],
        "launcher": launcher.launcher_kind(),
        "limits": {
            "max_serving_runtimes": caps["max_serving_runtimes"],
            "max_runtime_replicas": caps["max_runtime_replicas"],
            "gpu_allowed": True,
            "runtimes": len(rows),
        },
    }


@router.post(
    "/workspaces/{workspace_id}/serving-runtimes",
    status_code=status.HTTP_201_CREATED,
    summary="Create a serving runtime",
)
def create_runtime(
    workspace_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """A dedicated runtime (own process / container group) deployments can be moved to.

    Body: ``{name, min_replicas?, max_replicas?, scale_to_zero?, autoscale_metric?
    (cpu|rps|latency|none), autoscale_target?, gpu?, gpu_count?, cpu?, memory_mb?,
    max_models?}``. Workspace admins only. Evaluation cap: 402 ``serving_runtime_limit_reached``.
    """
    _require_admin(user, db, workspace_id)
    payload = payload or {}
    caps = _caps(db, workspace_id)
    count = int(
        db.scalar(select(func.count()).select_from(ServingRuntime).where(ServingRuntime.workspace_id == workspace_id))
        or 0
    )
    cap = caps["max_serving_runtimes"]
    if cap is not None and count >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "serving_runtime_limit_reached",
            f"The evaluation allows {cap} serving runtime(s) per workspace. "
            "Remove one, or see the Usage page for your evaluation limits.",
            max=cap,
        )
    rt = ServingRuntime(
        workspace_id=workspace_id,
        name="",
        min_replicas=1,
        max_replicas=1,
        scale_to_zero=False,
        autoscale_metric="cpu",
        gpu=False,
        gpu_count=0,
        cpu=1.0,
        memory_mb=1024,
        max_models=min(20, get_settings().serving_runtime_max_models),
        status="unknown",
        created_by=user.id,
    )
    _apply_runtime_fields(db, rt, payload, creating=True)
    db.add(rt)
    db.commit()
    db.refresh(rt)
    return serialise_runtime(db, rt)


@router.get("/serving-runtimes/{runtime_id}", summary="Get a serving runtime")
def get_runtime(runtime_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """One runtime with the deployments it serves."""
    rt = _get_runtime(db, runtime_id)
    _require_access(user, db, rt.workspace_id)
    return serialise_runtime(db, rt)


@router.patch("/serving-runtimes/{runtime_id}", summary="Change a serving runtime")
def patch_runtime(
    runtime_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Change scaling, resources or the name (admins). Applied manifests must be re-applied."""
    rt = _get_runtime(db, runtime_id)
    _require_admin(user, db, rt.workspace_id)
    _apply_runtime_fields(db, rt, payload or {}, creating=False)
    db.commit()
    db.refresh(rt)
    return serialise_runtime(db, rt)


@router.delete(
    "/serving-runtimes/{runtime_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a serving runtime"
)
def delete_runtime(runtime_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    """Delete a runtime no deployment uses (409 ``serving_runtime_in_use`` otherwise)."""
    rt = _get_runtime(db, runtime_id)
    _require_admin(user, db, rt.workspace_id)
    if _runtime_deployments(db, rt):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "serving_runtime_in_use",
            "deployments still run on this serving runtime; move them first",
        )
    if launcher.launcher_kind() == "process":
        launcher.get_launcher().stop(rt.id)
    db.delete(rt)
    db.commit()


@router.get("/serving-runtimes/{runtime_id}/health", summary="Check a serving runtime")
def runtime_health(runtime_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Live readiness: ``{status, ready, models_loaded, detail, checked_at}``."""
    rt = _get_runtime(db, runtime_id)
    _require_access(user, db, rt.workspace_id)
    info = gateway.probe(rt)
    rt.status = info["status"]
    rt.status_detail = info.get("detail")
    rt.checked_at = rollouts._now()
    db.commit()
    return {**info, "checked_at": _iso(rt.checked_at)}


def _require_process_launcher() -> None:
    if launcher.launcher_kind() != "process":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "serving_launcher_external",
            "this server's runtimes are run by the operator (containers or pods); start them there",
        )


@router.post("/serving-runtimes/{runtime_id}/start", summary="Start a serving runtime")
def start_runtime(runtime_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Start the runtime's local process (servers with the ``process`` launcher)."""
    rt = _get_runtime(db, runtime_id)
    _require_admin(user, db, rt.workspace_id)
    if rt.engine == "vllm":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "serving_vllm_needs_container",
            "a vLLM runtime runs as a container on a GPU node; apply its manifests or send it to a deploy target",
        )
    _require_process_launcher()
    launcher.get_launcher().ensure(rt.id, name=rt.name, max_models=rt.max_models)
    rt.status = "starting"
    db.commit()
    return serialise_runtime(db, rt)


@router.post("/serving-runtimes/{runtime_id}/stop", summary="Stop a serving runtime")
def stop_runtime(runtime_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Stop the runtime's local process; its deployments answer in-process when allowed."""
    rt = _get_runtime(db, runtime_id)
    _require_admin(user, db, rt.workspace_id)
    _require_process_launcher()
    launcher.get_launcher().stop(rt.id)
    rt.status = "stopped"
    db.commit()
    return serialise_runtime(db, rt)


def _controlled(db: Session, rt: ServingRuntime) -> bool:
    from pycaret_server.ops_fleet.autoscale import is_controlled

    return is_controlled(db, rt.id)


@router.get("/serving-runtimes/{runtime_id}/manifests", summary="Get a runtime's manifests")
def runtime_manifests(
    runtime_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(pattern="^(kubernetes|compose)$")] = "kubernetes",  # noqa: A002
) -> dict:
    """Kubernetes (Deployment, Service, HPA or KEDA ScaledObject) or Compose YAML."""
    rt = _get_runtime(db, runtime_id)
    _require_access(user, db, rt.workspace_id)
    ext = "yaml"
    pool = target_service.get_pool(db, rt.workspace_id, rt.gpu_pool_id)
    return {
        "format": format,
        "filename": f"serving-{rt.name}-{format}.{ext}",
        "content": manifests.render(
            rt, format, node_selector=(pool.node_selector if pool else None), controller=_controlled(db, rt)
        ),
    }


@router.post("/serving-runtimes/{runtime_id}/predict", summary="Predict through a multi-model runtime")
def predict_on_runtime(
    runtime_id: str,
    payload: dict[str, Any],
    request: Request,
    user: OptionalUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Multi-model endpoint: ``{model: <endpoint slug>, rows: [...]}``.

    ``model`` must be a deployment that runs on this runtime; the call is otherwise the
    deployment's own predict (same access mode, answer, logging and limits).
    """
    rt = db.get(ServingRuntime, runtime_id)
    slug = (payload or {}).get("model")
    if user is None:
        raise _anonymous_denied()
    d = (
        db.scalar(select(Deployment).where(Deployment.endpoint_slug == slug))
        if isinstance(slug, str) and slug
        else None
    )
    cfg = gateway.serving_config(db, d.id) if d is not None else None
    if (
        rt is None
        or d is None
        or d.status == "external"
        or d.workspace_id != rt.workspace_id
        or cfg is None
        or cfg.mode != "dedicated"
        or cfg.runtime_id != rt.id
    ):
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "serving_model_not_on_runtime",
            "no deployment with this name runs on this serving runtime",
        )
    body = {k: v for k, v in payload.items() if k != "model"}
    return _execute_prediction(d=d, payload=body, user=user, db=db, request=request)


# ===================================================================== deployment serving


def _config_row(db: Session, d: Deployment) -> DeploymentServing:
    cfg = gateway.serving_config(db, d.id)
    if cfg is None:
        cfg = DeploymentServing(
            deployment_id=d.id,
            workspace_id=d.workspace_id,
            mode="in_process",
            fallback_in_process=True,
            batching_enabled=False,
            batch_max_rows=256,
            batch_window_ms=10,
            slo_window_seconds=900,
            slo_state="off",
        )
        db.add(cfg)
        db.flush()
    return cfg


def _config_block(cfg: DeploymentServing | None) -> dict[str, Any]:
    return {
        "mode": cfg.mode if cfg else "in_process",
        "runtime_id": cfg.runtime_id if cfg else None,
        "fallback_in_process": cfg.fallback_in_process if cfg else True,
        "batching": {
            "enabled": cfg.batching_enabled if cfg else False,
            "max_rows": cfg.batch_max_rows if cfg else 256,
            "window_ms": cfg.batch_window_ms if cfg else 10,
        },
        "slo": {
            "p95_ms": cfg.slo_p95_ms if cfg else None,
            "error_rate": cfg.slo_error_rate if cfg else None,
            "window_seconds": cfg.slo_window_seconds if cfg else 900,
        },
    }


def serving_status(db: Session, d: Deployment) -> dict[str, Any]:
    cfg = gateway.serving_config(db, d.id)
    rt = db.get(ServingRuntime, cfg.runtime_id) if cfg is not None and cfg.runtime_id else None
    r = rollouts.latest_rollout(db, d.id)
    return {
        "deployment_id": d.id,
        "config": _config_block(cfg),
        "runtime": serialise_runtime(db, rt) if rt is not None else None,
        "slo": slo.status_block(db, cfg, d.id),
        "rollout": rollouts.serialise(r) if r is not None else None,
        "last_load_test": cfg.last_load_test if cfg is not None else None,
        "launcher": launcher.launcher_kind(),
    }


@router.get("/deployments/{deployment_id}/serving", summary="Get how a deployment is served")
def get_serving(deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Where it runs (in-process or a dedicated runtime), batching, SLO state, rollout."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return serving_status(db, d)


@router.put("/deployments/{deployment_id}/serving", summary="Change how a deployment is served")
def put_serving(
    deployment_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Partial update: ``{mode (in_process|dedicated), runtime_id, fallback_in_process,
    batching: {enabled, max_rows, window_ms}, slo: {p95_ms, error_rate, window_seconds}}``.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    payload = payload or {}
    cfg = _config_row(db, d)
    if "mode" in payload:
        if payload["mode"] not in ("in_process", "dedicated"):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "serving_mode_invalid",
                "mode must be in_process or dedicated",
            )
        cfg.mode = payload["mode"]
    if "runtime_id" in payload:
        rid = payload.get("runtime_id")
        if rid is None:
            cfg.runtime_id = None
        else:
            rt = db.get(ServingRuntime, rid) if isinstance(rid, str) else None
            if rt is None or rt.workspace_id != d.workspace_id:
                raise ApiError(status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found")
            cfg.runtime_id = rt.id
    if cfg.mode == "dedicated" and not cfg.runtime_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "serving_runtime_required",
            "choose the serving runtime this deployment runs on",
        )
    if "fallback_in_process" in payload:
        cfg.fallback_in_process = bool(payload.get("fallback_in_process"))
    b = payload.get("batching")
    if isinstance(b, dict):
        if "enabled" in b:
            cfg.batching_enabled = bool(b.get("enabled"))
        if "max_rows" in b:
            cfg.batch_max_rows = _num(b, "max_rows", 1, 10_000, integer=True)
        if "window_ms" in b:
            cfg.batch_window_ms = _num(b, "window_ms", 0, 1000, integer=True)
    s = payload.get("slo")
    if isinstance(s, dict):
        if "p95_ms" in s:
            cfg.slo_p95_ms = None if s.get("p95_ms") is None else _num(s, "p95_ms", 1, 600_000)
        if "error_rate" in s:
            cfg.slo_error_rate = None if s.get("error_rate") is None else _num(s, "error_rate", 0, 1)
        if "window_seconds" in s:
            cfg.slo_window_seconds = _num(s, "window_seconds", 60, 86_400, integer=True)
        if cfg.slo_p95_ms is None and cfg.slo_error_rate is None:
            cfg.slo_state = "off"
            cfg.slo_breached_at = None
        elif cfg.slo_state == "off":
            cfg.slo_state = "no_data"
    cfg.updated_by = user.id
    db.commit()
    return serving_status(db, d)


# ===================================================================== rollouts


def _get_rollout(db: Session, rollout_id: str) -> DeploymentRollout:
    r = db.get(DeploymentRollout, rollout_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rollout_not_found", "rollout not found")
    return r


def _require_rollout_admin(user: Any, db: Session, d: Deployment) -> None:
    """A rollout changes the champion: workspace admins only.

    With workspace approvals on, the challenger itself must be approved
    (``model_approvals.require_approved_for_traffic``, checked by the callers that move
    traffic); decisions 2026-12-09.
    """
    require_workspace_writer(user, db, d.workspace_id)
    if not is_workspace_admin(db, user, d.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "rollout_admins_only",
            "only workspace admins can run a rollout; others can ask for a promotion",
        )


@router.get("/deployments/{deployment_id}/rollouts", summary="List the rollouts")
def list_rollouts(deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Rollouts of a deployment, newest first (at most 50)."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(DeploymentRollout)
        .where(DeploymentRollout.deployment_id == d.id)
        .order_by(DeploymentRollout.created_at.desc())
        .limit(50)
    ).all()
    return {"items": [rollouts.serialise(r) for r in rows]}


@router.post(
    "/deployments/{deployment_id}/rollouts",
    status_code=status.HTTP_201_CREATED,
    summary="Start a rollout",
)
def start_rollout(
    deployment_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Canary or blue/green rollout of a challenger, with automatic rollback.

    Body: ``{challenger_id, strategy (canary|blue_green), steps? ([10, 25, 50]),
    step_seconds? (600), guard?: {max_error_rate, max_p95_ms, min_requests}}``.
    """
    d = _get_internal_deployment(db, deployment_id)
    _require_rollout_admin(user, db, d)
    payload = payload or {}
    cid = payload.get("challenger_id")
    c = db.get(DeploymentChallenger, cid) if isinstance(cid, str) else None
    if c is None or c.deployment_id != d.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "challenger_not_found", "challenger not found")
    strategy = payload.get("strategy") or "canary"
    if strategy not in rollouts.STRATEGIES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "rollout_strategy_invalid",
            "strategy must be canary or blue_green",
        )
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "rollout_deployment_not_active",
            "the deployment must be active to roll out a model",
        )
    model_approvals.require_approved_for_traffic(db, d, c.pipeline_id)
    # Same independent-validation gate as a direct challenger promotion (the rollout ends in one).
    validation.require_validated(
        db,
        workspace_id=d.workspace_id,
        pipeline_id=c.pipeline_id,
        version_id=c.registered_model_version_id,
        actor=user,
        deployment=d,
        action="rollout",
        rollback=bool(c.former_champion),
        override=validation.override_from(payload),
        label=c.label,
    )
    _max_ch, max_split = challengers.plan_caps(db, d.workspace_id)
    steps = rollouts.clean_steps(payload.get("steps"), max_split) if strategy == "canary" else []
    step_seconds = rollouts.clean_step_seconds(payload.get("step_seconds"))
    cfg = gateway.serving_config(db, d.id)
    guard = rollouts.clean_guard(
        payload.get("guard"),
        cfg.slo_p95_ms if cfg is not None else None,
        cfg.slo_error_rate if cfg is not None else None,
    )
    r = rollouts.start(
        db, d, c, actor_id=user.id, strategy=strategy, steps=steps, step_seconds=step_seconds, guard=guard
    )
    rollouts._fire("deployment.rollout_started", d, r)
    return rollouts.serialise(r)


@router.post("/rollouts/{rollout_id}/{action}", summary="Pause, resume, advance or roll back")
def rollout_action(
    rollout_id: str, action: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """``pause`` | ``resume`` | ``advance`` (skip the rest of the bake time) | ``rollback``.

    Pausing and rolling back are safety actions any writer may take; resuming and
    advancing move traffic to the new model, so they are for workspace admins.
    """
    r = _get_rollout(db, rollout_id)
    d = _get_internal_deployment(db, r.deployment_id)
    if action in ("pause", "rollback"):
        require_workspace_writer(user, db, d.workspace_id)
    else:
        _require_rollout_admin(user, db, d)
    if action in ("resume", "advance"):
        # More traffic to the new model: still approved (approvals on) and validated
        # (an override given at start counts).
        model_approvals.require_approved_for_traffic(db, d, r.challenger_pipeline_id)
        validation.require_validated(
            db,
            workspace_id=d.workspace_id,
            pipeline_id=r.challenger_pipeline_id,
            actor=user,
            deployment=d,
            action=f"rollout_{action}",
            override_since=r.created_at,
        )
    if action == "pause":
        r = rollouts.pause(db, r)
    elif action == "resume":
        r = rollouts.resume(db, r)
    elif action == "advance":
        if r.state not in ("running", "verifying"):
            raise ApiError(status.HTTP_409_CONFLICT, "rollout_not_active", "this rollout has already finished")
        r = rollouts.advance(db, r, force=True)
    elif action == "rollback":
        if r.state not in rollouts.ACTIVE_STATES:
            raise ApiError(status.HTTP_409_CONFLICT, "rollout_not_active", "this rollout has already finished")
        r = rollouts.rollback(db, r, reason="manual")
    else:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "rollout_action_unknown",
            "the action must be pause, resume, advance or rollback",
        )
    return rollouts.serialise(r)


# ===================================================================== async


@router.post(
    "/deployments/{endpoint_slug}/predict-async",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a prediction",
)
def predict_async(
    endpoint_slug: str,
    payload: dict[str, Any],
    request: Request,
    user: OptionalUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Queue ``{rows, callback_url?}``; poll ``status_url`` or receive a signed callback.

    The callback is a POST of the finished request with
    ``X-Mymlflow-Signature: sha256=<HMAC-SHA256 of the body with callback_secret>``.
    Workspace members (session or API key) only; up to ``async_predict_max_rows`` rows.
    """
    if user is None:
        raise _anonymous_denied()
    d = db.scalar(select(Deployment).where(Deployment.endpoint_slug == endpoint_slug))
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    member = _authorise_prediction(request, db, user, d)
    if not member:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "async_predict_members_only",
            "queued predictions are for members of the deployment's workspace",
        )
    settings = get_settings()
    enforce_limit(
        request, "predict-async", user.id, settings.rate_limit_async_predict, settings.rate_limit_async_predict_window_seconds
    )
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    from pycaret_server.images.deployment import image_features_of
    from pycaret_server.texts.deployment import text_features_of

    if image_features_of(db, d) is not None or text_features_of(db, d) is not None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "async_predict_tabular_only",
            "queued predictions take table rows; use the online route for images and text",
        )
    rows = (payload or {}).get("rows")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "payload_must_include_a_non_empty_rows",
            "payload must include a non-empty 'rows' list",
        )
    if len(rows) > settings.async_predict_max_rows:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "async_predict_too_many_rows",
            f"a queued prediction may hold at most {settings.async_predict_max_rows} rows",
            max=settings.async_predict_max_rows,
        )
    callback_url = (payload or {}).get("callback_url")
    if callback_url is not None:
        if not isinstance(callback_url, str) or len(callback_url) > 2000:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "async_callback_url_invalid",
                "callback_url must be an https or http URL",
            )
        from pycaret_server.security.destinations import require_public_destination

        require_public_destination(callback_url)
    cap = _caps(db, d.workspace_id)["max_async_pending"]
    pending = async_predict.pending_count(db, d.workspace_id)
    if pending >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "async_predict_queue_full",
            f"this workspace already has {pending} queued predictions (at most {cap}); wait for some to finish",
            headers={"Retry-After": "30"},
            pending=pending,
            max=cap,
        )
    check_endpoint_predictions(db, d.workspace_id, len(rows))
    a, secret = async_predict.create(db, d, rows, callback_url=callback_url, user_id=user.id)
    async_predict.submit(a.id, a.job_id)
    return {
        "id": a.id,
        "status": "queued",
        "status_url": f"/api/v1/async-predictions/{a.id}",
        "callback_secret": secret,
    }


@router.get("/async-predictions/{async_id}", summary="Get a queued prediction")
def get_async_prediction(async_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Status, and the answer once ``succeeded`` (kept ``async_predict_ttl_hours``)."""
    a = db.get(AsyncPrediction, async_id)
    if a is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "async_prediction_not_found", "queued prediction not found")
    _require_access(user, db, a.workspace_id)
    return async_predict.serialise(a)


@router.get("/deployments/{deployment_id}/async-predictions", summary="List queued predictions")
def list_async_predictions(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    """Newest queued predictions of a deployment (without their answers)."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(AsyncPrediction)
        .where(AsyncPrediction.deployment_id == d.id)
        .order_by(AsyncPrediction.created_at.desc())
        .limit(limit)
    ).all()
    return {"items": [async_predict.serialise(a, with_result=False) for a in rows]}


# ===================================================================== streams


def serialise_consumer(c: StreamConsumer) -> dict[str, Any]:
    cfg = dict(c.config or {})
    return {
        "id": c.id,
        "deployment_id": c.deployment_id,
        "name": c.name,
        "kind": c.kind,
        "input": cfg.get("input"),
        "output": cfg.get("output"),
        "group": cfg.get("group"),
        "start": cfg.get("start") or "latest",
        "max_batch": cfg.get("max_batch"),
        "max_per_second": cfg.get("max_per_second"),
        "hosts": cfg.get("hosts"),
        "has_secret": bool(c.secret),
        "enabled": c.enabled,
        "state": c.state,
        "processed_messages": c.processed_messages,
        "processed_rows": c.processed_rows,
        "error_count": c.error_count,
        "last_error": c.last_error,
        "last_message_at": _iso(c.last_message_at),
        "created_at": _iso(c.created_at),
    }


def _get_consumer(db: Session, consumer_id: str) -> StreamConsumer:
    c = db.get(StreamConsumer, consumer_id)
    if c is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "stream_consumer_not_found", "stream consumer not found")
    return c


def _stream_name(payload: dict, key: str, *, required: bool) -> str | None:
    v = payload.get(key)
    if v in (None, "") and not required:
        return None
    if not isinstance(v, str) or not STREAM_NAME_RE.match(v):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "stream_name_invalid",
            f"{key} must be 1 to 200 letters, digits, dots, dashes, colons or underscores",
            field=key,
        )
    return v


def _source_error(exc: SourceUnavailable) -> ApiError:
    """The coded 4xx of a broker address refused at save time."""
    if exc.code == "stream_host_not_allowed":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "stream_host_not_allowed",
            "this broker address is not allowed on this server; ask the operator to allow it",
        )
    return ApiError(
        status.HTTP_400_BAD_REQUEST,
        "stream_url_invalid",
        "the broker address is not valid: redis://host:6379/0 for Redis, host:9092 for Kafka",
    )


def _limits_block(db: Session, workspace_id: str) -> dict[str, Any]:
    n = int(
        db.scalar(select(func.count()).select_from(StreamConsumer).where(StreamConsumer.workspace_id == workspace_id))
        or 0
    )
    return {"max_stream_consumers": _caps(db, workspace_id)["max_stream_consumers"], "consumers": n}


@router.get("/deployments/{deployment_id}/stream-consumers", summary="List the stream consumers")
def list_consumers(deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Consumers that score messages from Redis Streams or Kafka with this deployment."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(StreamConsumer).where(StreamConsumer.deployment_id == d.id).order_by(StreamConsumer.created_at)
    ).all()
    return {
        "items": [serialise_consumer(c) for c in rows],
        "limits": _limits_block(db, d.workspace_id),
        "platform_available": get_settings().runs_backend == "redis",
        "kafka_available": kafka_available(),
    }


@router.post(
    "/deployments/{deployment_id}/stream-consumers",
    status_code=status.HTTP_201_CREATED,
    summary="Add a stream consumer",
)
def create_consumer(
    deployment_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Body: ``{name, kind (platform|redis_streams|kafka), input, output?, group?, start?,
    max_batch?, max_per_second?, url? (Redis), hosts? (Kafka), username?, password?,
    security_protocol?}``. Created stopped; enable it with PATCH ``{enabled: true}``.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    payload = payload or {}
    settings = get_settings()
    lim = _limits_block(db, d.workspace_id)
    if lim["max_stream_consumers"] is not None and lim["consumers"] >= lim["max_stream_consumers"]:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "stream_consumer_limit_reached",
            f"This workspace may have {lim['max_stream_consumers']} stream consumer(s). "
            "Remove one, or see the Usage page for your evaluation limits.",
            max=lim["max_stream_consumers"],
        )
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "stream_consumer_name_invalid",
            "give the consumer a name of 1 to 80 characters",
        )
    kind = payload.get("kind")
    if kind not in stream_consumer.KINDS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "stream_kind_invalid",
            "kind must be platform, redis_streams or kafka",
        )
    if kind == "platform" and settings.runs_backend != "redis":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "stream_backend_unavailable",
            "this server has no Redis for platform streams; use an external broker",
        )
    if kind == "kafka" and not kafka_available():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "stream_kafka_unavailable",
            "Kafka is not installed on this server (server extra 'kafka')",
        )
    start = payload.get("start") or "latest"
    if start not in stream_consumer.STARTS:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "stream_start_invalid", "start must be latest or earliest")
    config: dict[str, Any] = {
        "input": _stream_name(payload, "input", required=True),
        "output": _stream_name(payload, "output", required=False),
        "group": _stream_name(payload, "group", required=False),
        "start": start,
        "max_batch": _num(payload, "max_batch", 1, settings.stream_max_batch, integer=True)
        if payload.get("max_batch") is not None
        else min(50, settings.stream_max_batch),
        "max_per_second": _num(payload, "max_per_second", 1, settings.stream_max_per_second, integer=True)
        if payload.get("max_per_second") is not None
        else min(50, settings.stream_max_per_second),
    }
    secret: str | None = None
    try:
        if kind == "redis_streams":
            url = payload.get("url")
            if not isinstance(url, str):
                raise SourceUnavailable("stream_url_invalid", "missing url")
            from pycaret_server.serving_ops.streams.hosts import check_broker_url

            check_broker_url("redis_streams", url, resolve=False)
            secret = url
        elif kind == "kafka":
            hosts = payload.get("hosts")
            if not isinstance(hosts, str) or len(hosts) > 2000:
                raise SourceUnavailable("stream_url_invalid", "missing hosts")
            from pycaret_server.serving_ops.streams.hosts import check_broker_url

            check_broker_url("kafka", hosts, resolve=False)
            config["hosts"] = hosts
            proto = payload.get("security_protocol")
            if proto is not None and proto not in stream_consumer.SECURITY_PROTOCOLS:
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "stream_security_protocol_invalid",
                    "security_protocol must be PLAINTEXT, SSL, SASL_PLAINTEXT or SASL_SSL",
                )
            config["security_protocol"] = proto
            username = payload.get("username")
            if isinstance(username, str) and username:
                config["username"] = username[:200]
            password = payload.get("password")
            if isinstance(password, str) and password:
                secret = password
    except SourceUnavailable as exc:
        raise _source_error(exc) from exc
    c = StreamConsumer(
        deployment_id=d.id,
        workspace_id=d.workspace_id,
        name=name.strip(),
        kind=kind,
        config=config,
        secret=encrypt(secret) if secret else None,
        enabled=False,
        state="stopped",
        processed_messages=0,
        processed_rows=0,
        error_count=0,
        created_by=user.id,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return serialise_consumer(c)


@router.patch("/stream-consumers/{consumer_id}", summary="Change a stream consumer")
def patch_consumer(
    consumer_id: str, payload: dict[str, Any], user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """``name``, ``output``, ``max_batch``, ``max_per_second``, ``enabled`` (start / stop)."""
    c = _get_consumer(db, consumer_id)
    require_workspace_writer(user, db, c.workspace_id)
    payload = payload or {}
    settings = get_settings()
    cfg = dict(c.config or {})
    if "name" in payload:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "stream_consumer_name_invalid",
                "give the consumer a name of 1 to 80 characters",
            )
        c.name = name.strip()
    if "output" in payload:
        cfg["output"] = _stream_name(payload, "output", required=False)
    if "max_batch" in payload:
        cfg["max_batch"] = _num(payload, "max_batch", 1, settings.stream_max_batch, integer=True)
    if "max_per_second" in payload:
        cfg["max_per_second"] = _num(payload, "max_per_second", 1, settings.stream_max_per_second, integer=True)
    c.config = cfg
    if "enabled" in payload:
        c.enabled = bool(payload.get("enabled"))
        if c.enabled:
            c.last_error = None
            if c.state == "error":
                c.state = "stopped"
        else:
            c.state = "stopped"
    db.commit()
    db.refresh(c)
    return serialise_consumer(c)


@router.delete(
    "/stream-consumers/{consumer_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a stream consumer"
)
def delete_consumer(consumer_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    """Delete a consumer (a running one stops within a few seconds)."""
    c = _get_consumer(db, consumer_id)
    require_workspace_writer(user, db, c.workspace_id)
    db.delete(c)
    db.commit()


# ===================================================================== load test


@router.post("/deployments/{deployment_id}/load-test", summary="Load test a deployment")
def load_test(
    deployment_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """``{requests (100), concurrency (4), rows?}`` -> p50 / p95 / p99 latency and throughput.

    Calls the deployment's model directly (in-process or its runtime); nothing is logged
    and nothing counts toward the monthly volume. Rate limited; capped per account.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    settings = get_settings()
    payload = payload or {}
    cap = _caps(db, d.workspace_id)["max_load_test_requests"]
    n = payload.get("requests", 100)
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "serving_value_out_of_range",
            f"requests must be a number from 1 to {cap}",
            field="requests",
            min=1,
            max=cap,
        )
    if n > cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "load_test_requests_limit",
            f"A load test may send at most {cap} requests on this account. "
            "Lower the count, or see the Usage page for your evaluation limits.",
            max=cap,
        )
    conc = payload.get("concurrency", 4)
    if isinstance(conc, bool) or not isinstance(conc, int) or not 1 <= conc <= settings.load_test_max_concurrency:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "serving_value_out_of_range",
            f"concurrency must be a number from 1 to {settings.load_test_max_concurrency}",
            field="concurrency",
            min=1,
            max=settings.load_test_max_concurrency,
        )
    if d.status != "active" or not d.pipeline_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    pipe = db.get(Pipeline, d.pipeline_id)
    if pipe is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    rows = payload.get("rows")
    if rows is None:
        example = _example_row(_deployment_schema(db, d))
        rows = [example] if example else None
    if not isinstance(rows, list) or not rows or len(rows) > 100 or not all(isinstance(r, dict) for r in rows):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "load_test_rows_invalid",
            "send 1 to 100 example rows in 'rows' (this model has no stored example)",
        )
    enforce_limit(
        request, "load-test", d.workspace_id, settings.rate_limit_load_test, settings.rate_limit_load_test_window_seconds
    )
    target = gateway.resolve(db, d)
    slug, path = d.endpoint_slug, pipe.stored_path
    report = loadtest.run(
        lambda: target.predict(slug, path, rows),
        requests=n,
        concurrency=conc,
        backend="runtime" if target.dedicated else "in_process",
    )
    report["rows_per_request"] = len(rows)
    cfg = _config_row(db, d)
    cfg.last_load_test = report
    db.commit()
    return report
