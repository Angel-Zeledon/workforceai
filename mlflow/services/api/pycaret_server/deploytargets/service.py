"""Deploy targets: connections, target deployments, revisions, traffic, rollback, sync.

Rules that hold everywhere in this module:

* Every promotion (a first deploy, a new revision, more traffic to a model, a re-activation by
  rollback) goes through :func:`pycaret_server.validation.require_validated`; while workspace
  approvals are on, a model that was not approved cannot receive traffic either (rollbacks to a
  model that already served are exempt, like in-house rollbacks).
* Nothing mutates a revision: a rollback re-applies the stored spec of an earlier one.
* The orchestration talks to adapters only through :mod:`pycaret_server.deploytargets.spec`.
* Credentials are sealed with Fernet and never leave the server (not in answers, logs or audit).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import model_approvals, validation
from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.db import RegisteredModel, RegisteredModelVersion, Trial
from pycaret_server.deploytargets import adapters, vllm
from pycaret_server.deploytargets.adapters import KIT_TARGET, METRICS_BY_KIND
from pycaret_server.deploytargets.models import (
    TARGET_KINDS,
    DeployTarget,
    GpuPool,
    TargetDeployment,
    TargetRevision,
)
from pycaret_server.deploytargets.spec import (
    MAX_LIVE_REVISIONS,
    ENGINES,
    RevisionSpec,
    Seen,
    SlotWanted,
    TargetError,
    Wanted,
    clean_autoscale,
    clean_env,
    clean_image,
    clean_name,
    clean_resources,
    split_percent,
)
from pycaret_server.errors import ApiError
from pycaret_server.security.egress import EgressBlockedError, check_url

_log = logging.getLogger("pycaret.deploytargets")

#: Kinds that can reach zero replicas.
SCALE_TO_ZERO = {"cloudrun": True, "kubernetes": "kserve"}
#: Platform name the external-deployment (monitoring) registration uses for each kind.
MONITOR_PLATFORM = {
    "kubernetes": "kubernetes",
    "sagemaker": "aws-sagemaker",
    "azureml": "other",
    "vertex": "other",
    "cloudrun": "gcp-cloudrun",
}

_REGION_RE = re.compile(r"^[a-z]{2,4}(-[a-z0-9]+){1,3}$")
_ROLE_RE = re.compile(r"^arn:aws[a-z-]*:iam::\d{12}:role/[\w+=,.@/-]{1,512}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_K8S_NS_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_PROJECT_RE = re.compile(r"^[a-z][a-z0-9-]{4,60}[a-z0-9]$")
_INSTANCE_RE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")


def _now() -> datetime:
    return datetime.now(UTC)


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, code, message, **params)


# ===================================================================== caps


def caps(db: Session, workspace_id: str) -> dict[str, Any]:
    """Volume caps of this workspace (``None`` = no cap)."""
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    if limits is None:
        return {k: None for k in ("max_deploy_targets", "max_target_deployments", "max_target_replicas", "max_gpu_pool_gpus")}
    return {
        "max_deploy_targets": limits.max_deploy_targets,
        "max_target_deployments": limits.max_target_deployments,
        "max_target_replicas": limits.max_target_replicas,
        "max_gpu_pool_gpus": limits.max_gpu_pool_gpus,
    }


def _count(db: Session, model: Any, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(model.workspace_id == workspace_id)) or 0)


# ===================================================================== targets


def _text(raw: dict[str, Any], key: str, rx: re.Pattern[str], *, required: bool = True, max_len: int = 200) -> str | None:
    v = raw.get(key)
    if v in (None, ""):
        if required:
            raise _bad("deploy_target_config_invalid", f"{key} is required", field=key)
        return None
    if not isinstance(v, str) or len(v) > max_len or not rx.match(v):
        raise _bad("deploy_target_config_invalid", f"{key} is not valid", field=key)
    return v


def clean_connection(kind: str, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(config, secret)`` of a connection; ``secret`` is empty for ambient credentials."""
    if kind not in TARGET_KINDS:
        raise _bad("deploy_target_kind_invalid", "kind must be kubernetes, sagemaker, azureml, vertex or cloudrun")
    cfg_in = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    cred_in = payload.get("credentials") if isinstance(payload.get("credentials"), dict) else {}
    ambient = payload.get("credentials") == "ambient"
    config: dict[str, Any] = {}
    secret: dict[str, Any] = {}

    def need_secret(*keys: str) -> None:
        for k in keys:
            v = cred_in.get(k)
            if not isinstance(v, str) or not v.strip() or len(v) > 8000:
                raise _bad("deploy_target_config_invalid", f"{k} is required", field=k)
            secret[k] = v.strip()

    if kind == "kubernetes":
        api_server = cfg_in.get("api_server")
        if api_server or not ambient:
            if not isinstance(api_server, str):
                raise _bad("deploy_target_config_invalid", "api_server is required", field="api_server")
            try:
                check_url(api_server, schemes=("https",), resolve_host=False)
            except EgressBlockedError as exc:
                raise _bad("deploy_target_url_blocked", "this server address is not allowed", detail=str(exc)) from exc
            config["api_server"] = api_server.rstrip("/")
        config["namespace"] = _text(cfg_in, "namespace", _K8S_NS_RE, required=False, max_len=63) or "default"
        mode = cfg_in.get("mode") or "deployment"
        if mode not in ("deployment", "kserve"):
            raise _bad("deploy_target_config_invalid", "mode must be deployment or kserve", field="mode")
        config["mode"] = mode
        ca = cfg_in.get("ca_cert")
        if ca:
            if not isinstance(ca, str) or "BEGIN CERTIFICATE" not in ca or len(ca) > 20_000:
                raise _bad("deploy_target_config_invalid", "ca_cert is not valid", field="ca_cert")
            config["ca_cert"] = ca
        if not ambient:
            need_secret("token")
    elif kind == "sagemaker":
        config["region"] = _text(cfg_in, "region", _REGION_RE, max_len=30)
        config["execution_role_arn"] = _text(cfg_in, "execution_role_arn", _ROLE_RE, max_len=600)
        if cfg_in.get("instance_type"):
            config["instance_type"] = _text(cfg_in, "instance_type", _INSTANCE_RE, max_len=60)
        if not ambient:
            need_secret("access_key_id", "secret_access_key")
            if cred_in.get("session_token"):
                need_secret("session_token")
    elif kind == "azureml":
        config["subscription_id"] = _text(cfg_in, "subscription_id", _UUID_RE, max_len=36)
        config["resource_group"] = _text(cfg_in, "resource_group", _LABEL_RE, max_len=90)
        config["workspace_name"] = _text(cfg_in, "workspace_name", _LABEL_RE, max_len=64)
        if cfg_in.get("instance_type"):
            config["instance_type"] = _text(cfg_in, "instance_type", _INSTANCE_RE, max_len=60)
        if not ambient:
            need_secret("tenant_id", "client_id", "client_secret")
    else:  # vertex | cloudrun
        config["project"] = _text(cfg_in, "project", _PROJECT_RE, max_len=63)
        config["region"] = _text(cfg_in, "region", _REGION_RE, max_len=30)
        if kind == "vertex" and cfg_in.get("machine_type"):
            config["machine_type"] = _text(cfg_in, "machine_type", _INSTANCE_RE, max_len=60)
        if not ambient:
            need_secret("service_account_json")
            try:
                info = json.loads(secret["service_account_json"])
                if not isinstance(info, dict) or info.get("type") != "service_account":
                    raise ValueError
            except ValueError as exc:
                raise _bad("deploy_target_config_invalid", "service_account_json is not valid", field="service_account_json") from exc
    if ambient and not get_settings().deploy_target_ambient_credentials:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deploy_target_ambient_disabled",
            "this connection has no stored credentials and the server's own credentials are not enabled",
        )
    return config, secret


def seal(secret: dict[str, Any]) -> str | None:
    return encrypt(json.dumps(secret)) if secret else None


def unseal(row: DeployTarget) -> dict[str, Any]:
    if not row.secret:
        return {}
    try:
        data = json.loads(decrypt(row.secret))
    except Exception as exc:  # noqa: BLE001 - key rotated or row damaged
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deploy_target_credentials_unreadable",
            "the stored credentials cannot be read; enter them again",
        ) from exc
    return data if isinstance(data, dict) else {}


def serialise_target(row: DeployTarget, *, deployments: int | None = None) -> dict[str, Any]:
    cfg = dict(row.config or {})
    cfg.pop("ca_cert", None)
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "name": row.name,
        "kind": row.kind,
        "config": cfg,
        "credentials": "stored" if row.secret else "ambient",
        "status": row.status,
        "status_detail": row.status_detail,
        "checked_at": row.checked_at.isoformat() if row.checked_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "kit_target": KIT_TARGET[row.kind],
        "autoscale_metrics": list(METRICS_BY_KIND[row.kind]),
        "scale_to_zero": _can_zero(row.kind, row.config or {}),
        "partial_traffic": row.kind != "kubernetes" or (row.config or {}).get("mode") == "kserve",
        "deployments": deployments,
    }


def _can_zero(kind: str, config: dict[str, Any]) -> bool:
    rule = SCALE_TO_ZERO.get(kind)
    return rule is True or (rule is not None and config.get("mode") == rule)


def adapter_for(row: DeployTarget) -> Any:
    return adapters.get_adapter(row.kind, dict(row.config or {}), unseal(row))


def raise_api(exc: TargetError) -> ApiError:
    """The coded API error of an adapter failure."""
    code = exc.code
    http = {
        "deploy_target_sdk_missing": status.HTTP_501_NOT_IMPLEMENTED,
        "deploy_target_ambient_disabled": status.HTTP_409_CONFLICT,
        "deploy_target_split_unsupported": status.HTTP_409_CONFLICT,
        "target_autoscale_unsupported": status.HTTP_409_CONFLICT,
        "deploy_target_config_invalid": status.HTTP_400_BAD_REQUEST,
    }.get(code, status.HTTP_502_BAD_GATEWAY)
    return ApiError(http, code, exc.message, **exc.params)


def test_target(db: Session, row: DeployTarget) -> dict[str, Any]:
    """Probe the connection and remember the result."""
    try:
        res = adapter_for(row).check()
        row.status, row.status_detail = "ok", (res.detail or "")[:300] or None
        out = {"ok": True, "detail": res.detail, "identity": res.identity}
    except TargetError as exc:
        row.status = "error"
        row.status_detail = (exc.params.get("detail") or exc.message)[:300]
        out = {"ok": False, "code": exc.code, "detail": row.status_detail, **{k: v for k, v in exc.params.items() if k != "detail"}}
    except ApiError as exc:
        row.status, row.status_detail = "error", str(exc.detail)[:300]
        out = {"ok": False, "code": exc.code, "detail": row.status_detail}
    row.checked_at = _now()
    db.commit()
    return out


# ===================================================================== gpu pools


def pool_used(db: Session, pool_id: str, *, exclude_deployment: str | None = None, exclude_runtime: str | None = None) -> int:
    """GPUs reserved from a pool: ``gpus * max replicas`` of its target deployments and runtimes."""
    from pycaret_server.serving_ops.models import ServingRuntime

    used = 0
    for td in db.scalars(select(TargetDeployment).where(TargetDeployment.gpu_pool_id == pool_id)):
        if td.id == exclude_deployment:
            continue
        used += int((td.resources or {}).get("gpu_count") or 0) * int((td.autoscale or {}).get("max_replicas") or 1)
    for rt in db.scalars(select(ServingRuntime).where(ServingRuntime.gpu_pool_id == pool_id)):
        if rt.id == exclude_runtime:
            continue
        used += int(rt.gpu_count or 0) * int(rt.max_replicas or 1)
    return used


def require_pool_room(
    db: Session, pool: GpuPool, needed: int, *, exclude_deployment: str | None = None, exclude_runtime: str | None = None
) -> None:
    used = pool_used(db, pool.id, exclude_deployment=exclude_deployment, exclude_runtime=exclude_runtime)
    if used + needed > pool.gpu_capacity:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "gpu_pool_exhausted",
            f"The GPU pool {pool.name} has {max(0, pool.gpu_capacity - used)} of {pool.gpu_capacity} GPUs free; this needs {needed}.",
            pool=pool.name,
            free=max(0, pool.gpu_capacity - used),
            capacity=pool.gpu_capacity,
            needed=needed,
        )


def get_pool(db: Session, workspace_id: str, pool_id: str | None) -> GpuPool | None:
    if not pool_id:
        return None
    pool = db.get(GpuPool, pool_id)
    if pool is None or pool.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "gpu_pool_not_found", "GPU pool not found")
    return pool


def serialise_pool(db: Session, pool: GpuPool) -> dict[str, Any]:
    used = pool_used(db, pool.id)
    return {
        "id": pool.id,
        "workspace_id": pool.workspace_id,
        "name": pool.name,
        "accelerator": pool.accelerator,
        "gpu_capacity": pool.gpu_capacity,
        "gpus_used": used,
        "gpus_free": max(0, pool.gpu_capacity - used),
        "node_selector": pool.node_selector or {},
        "created_at": pool.created_at.isoformat() if pool.created_at else None,
    }


def clean_node_selector(value: Any) -> dict[str, str] | None:
    if value in (None, {}):
        return None
    if not isinstance(value, dict) or len(value) > 8:
        raise _bad("gpu_pool_invalid", "node_selector must be an object of at most 8 labels", field="node_selector")
    out: dict[str, str] = {}
    for k, v in value.items():
        if not isinstance(k, str) or not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,253}", k) or not re.fullmatch(r"[A-Za-z0-9._-]{0,63}", v):
            raise _bad("gpu_pool_invalid", "node_selector must be an object of at most 8 labels", field="node_selector")
        out[k] = v
    return out


# ===================================================================== models + gates


def resolve_model(db: Session, workspace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The platform model a revision serves: ``{pipeline_id, version_id, trial_id, label}`` (all optional)."""
    vid = payload.get("registered_model_version_id")
    tid = payload.get("trial_id")
    out: dict[str, Any] = {"pipeline_id": None, "version_id": None, "trial_id": None, "label": None}
    if vid:
        v = db.get(RegisteredModelVersion, vid) if isinstance(vid, str) else None
        m = db.get(RegisteredModel, v.registered_model_id) if v is not None else None
        if v is None or m is None or m.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "model_version_not_found", "model version not found")
        out.update(version_id=v.id, trial_id=v.trial_id, label=f"{m.name} v{v.version}")
        t = db.get(Trial, v.trial_id) if v.trial_id else None
        out["pipeline_id"] = t.fitted_pipeline_id if t is not None else None
        return out
    if tid:
        t = db.get(Trial, tid) if isinstance(tid, str) else None
        if t is None or t.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found_in_this_workspace", "trial not found in this workspace")
        pid, vid2 = validation.resolve_subject(db, pipeline_id=t.fitted_pipeline_id)
        out.update(trial_id=t.id, pipeline_id=pid, version_id=vid2, label=t.model_id)
    return out


def gate(
    db: Session,
    *,
    workspace_id: str,
    model: dict[str, Any],
    user: Any,
    action: str,
    payload: dict[str, Any] | None = None,
    rollback: bool = False,
    override_since: datetime | None = None,
) -> None:
    """The independent-validation gate, then the approval gate, for putting a model in front of traffic."""
    validation.require_validated(
        db,
        workspace_id=workspace_id,
        pipeline_id=model.get("pipeline_id"),
        version_id=model.get("version_id"),
        actor=user,
        action=action,
        rollback=rollback,
        override=validation.override_from(payload),
        override_since=override_since,
        label=model.get("label"),
    )
    if (
        not rollback
        and model_approvals.is_required(db, workspace_id)
        and model.get("pipeline_id")
        and not model_approvals.model_is_approved(db, workspace_id, model["pipeline_id"])
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "target_model_not_approved",
            "this workspace requires approval: ask for approval before this model receives traffic on a target",
        )


# ===================================================================== specs


def _gpu_selector(pool: GpuPool | None) -> dict[str, str]:
    return dict(pool.node_selector or {}) if pool is not None else {}


def build_spec(
    db: Session,
    td: TargetDeployment,
    payload: dict[str, Any],
    model: dict[str, Any],
    pool: GpuPool | None,
    seq: int,
) -> RevisionSpec:
    """The container of one revision, from the request and the deployment's resources."""
    res = td.resources or {}
    env = clean_env(payload.get("env"))
    labels = {"mymlflow.io/deployment": td.name, "mymlflow.io/revision": str(seq)}
    if model.get("version_id"):
        labels["mymlflow.io/model-version"] = str(model["version_id"])[:63]
    common = {
        "cpu": float(res.get("cpu") or 1.0),
        "memory_mb": int(res.get("memory_mb") or 2048),
        "gpu_count": int(res.get("gpu_count") or 0),
        "gpu_type": res.get("gpu_type") or (pool.accelerator if pool is not None else None),
        "instance_type": res.get("instance_type"),
        "node_selector": _gpu_selector(pool),
        "labels": labels,
    }
    if td.engine == "vllm":
        if not common["gpu_count"]:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "target_vllm_needs_gpu", "the vLLM engine needs at least one GPU")
        cfg = vllm.clean_config(payload.get("vllm"), gpu_count=common["gpu_count"])
        image = clean_image(payload["image"]) if payload.get("image") else vllm.default_image()
        return RevisionSpec(
            image=image,
            port=vllm.PORT,
            health_path=vllm.HEALTH_PATH,
            predict_path=vllm.API_PATH,
            env=env,
            args=vllm.container_args(cfg, served_name=td.name, gpu_count=common["gpu_count"]),
            **common,
        )
    image = clean_image(payload.get("image"))
    return RevisionSpec(image=image, env=env, **common)


# ===================================================================== apply / sync


_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()
_active: set[str] = set()
_active_lock = threading.Lock()


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="deploy-target")
        return _executor


def shutdown() -> None:
    global _executor
    with _executor_lock:
        if _executor is not None:
            _executor.shutdown(wait=False, cancel_futures=True)
        _executor = None


def is_active(td_id: str) -> bool:
    with _active_lock:
        return td_id in _active


def submit(session_factory: Any, td_id: str, op: str = "apply") -> None:
    """Run ``apply`` / ``teardown`` of a target deployment off the request (or inline for tests)."""
    with _active_lock:
        if td_id in _active:
            return
        _active.add(td_id)

    def run() -> None:
        try:
            with session_factory() as db:
                if op == "teardown":
                    teardown(db, td_id)
                else:
                    apply(db, td_id)
        except Exception:  # noqa: BLE001 - the state of the row already tells people
            _log.exception("target deployment %s: %s crashed", td_id, op)
        finally:
            with _active_lock:
                _active.discard(td_id)

    if get_settings().deploy_target_run_inline:
        run()
    else:
        _pool().submit(run)


def live_revisions(db: Session, td_id: str) -> list[TargetRevision]:
    return list(
        db.scalars(
            select(TargetRevision)
            .where(TargetRevision.target_deployment_id == td_id, TargetRevision.state == "live")
            .order_by(TargetRevision.seq)
        )
    )


def all_revisions(db: Session, td_id: str) -> list[TargetRevision]:
    return list(
        db.scalars(
            select(TargetRevision).where(TargetRevision.target_deployment_id == td_id).order_by(TargetRevision.seq.desc())
        )
    )


def wanted_of(db: Session, td: TargetDeployment) -> Wanted:
    revs = live_revisions(db, td.id)
    if not revs:
        raise ApiError(status.HTTP_409_CONFLICT, "target_deployment_no_revision", "this deployment has no live revision")
    return Wanted(
        name=td.name,
        slots=[SlotWanted(f"v{r.seq}", RevisionSpec.from_json(r.spec), int(r.percent)) for r in revs],
        autoscale=dict(td.autoscale),
        engine=td.engine,
    )


def _store_seen(db: Session, td: TargetDeployment, seen: Seen) -> None:
    remote = dict(seen.remote or {})
    remote["_seen"] = {
        "slots": {
            k: {
                "state": s.state,
                "percent": s.percent,
                "ready_replicas": s.ready_replicas,
                "desired_replicas": s.desired_replicas,
                "detail": s.detail,
            }
            for k, s in seen.slots.items()
        }
    }
    remote["_announced"] = (td.remote or {}).get("_announced")
    td.remote = remote
    td.endpoint_url = seen.url or td.endpoint_url
    td.last_sync_at = _now()
    if seen.state == "missing":
        td.state, td.state_detail = "failed", "the resource is gone from the target"
    elif seen.state in ("ready", "deploying", "failed"):
        td.state = seen.state
        td.state_detail = (seen.detail or None) and str(seen.detail)[:500]
    if td.state == "ready":
        # A ready deployment whose slots disagree with what is wanted is only partly applied.
        wanted_pct = {f"v{r.seq}": int(r.percent) for r in live_revisions(db, td.id)}
        seen_pct = {k: int(s.percent or 0) for k, s in seen.slots.items() if s.percent is not None}
        if seen_pct and any(seen_pct.get(k, 0) != v for k, v in wanted_pct.items()):
            td.state, td.state_detail = "degraded", "the traffic on the target differs from what is wanted"


def _fire(event: str, td: TargetDeployment, extra: dict[str, Any] | None = None) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(
            event,
            {
                "workspace_id": td.workspace_id,
                "target_deployment_id": td.id,
                "name": td.name,
                "target_id": td.target_id,
                "state": td.state,
                "endpoint_url": td.endpoint_url,
                **(extra or {}),
            },
        )
    except Exception:  # noqa: BLE001 - notifications never fail a deploy
        _log.debug("webhook %s not fired", event, exc_info=True)


def _announce(td: TargetDeployment) -> None:
    """Fire ``deploy_target.deployed`` once per revision that became ready."""
    if td.state == "ready" and (td.remote or {}).get("_announced") != td.current_revision_id:
        td.remote = {**(td.remote or {}), "_announced": td.current_revision_id}
        _fire("deploy_target.deployed", td, {"revision_id": td.current_revision_id})


def apply(db: Session, td_id: str) -> None:
    """Make the target match the deployment's live revisions."""
    td = db.get(TargetDeployment, td_id)
    if td is None or td.state == "deleting":
        return
    target = db.get(DeployTarget, td.target_id)
    if target is None:
        return
    try:
        wanted = wanted_of(db, td)
        seen = adapter_for(target).reconcile(wanted, dict(td.remote or {}))
        _store_seen(db, td, seen)
    except TargetError as exc:
        td.state = "failed"
        td.state_detail = f"{exc.code}: {exc.params.get('detail') or exc.message}"[:500]
        td.last_sync_at = _now()
    except ApiError as exc:
        td.state, td.state_detail = "failed", f"{exc.code}: {exc.detail}"[:500]
        td.last_sync_at = _now()
    _announce(td)
    db.commit()
    if td.state == "failed":
        _fire("deploy_target.failed", td, {"detail": td.state_detail})


def teardown(db: Session, td_id: str) -> None:
    td = db.get(TargetDeployment, td_id)
    if td is None:
        return
    target = db.get(DeployTarget, td.target_id)
    try:
        if target is not None:
            adapter_for(target).teardown(td.name, dict(td.remote or {}))
    except TargetError as exc:
        td.state = "failed"
        td.state_detail = f"{exc.code}: {exc.params.get('detail') or exc.message}"[:500]
        db.commit()
        return
    except ApiError as exc:
        td.state, td.state_detail = "failed", f"{exc.code}: {exc.detail}"[:500]
        db.commit()
        return
    db.delete(td)
    db.commit()


def sync_one(db: Session, td: TargetDeployment, *, force: bool = False) -> TargetDeployment:
    """Read the status from the target; finish what a restart or a slow target left half done."""
    if td.state in ("deleting",) or is_active(td.id):
        return td
    if (
        not force
        and td.last_sync_at is not None
        and (_now() - _aware(td.last_sync_at)).total_seconds() < get_settings().deploy_target_sync_seconds
    ):
        return td
    target = db.get(DeployTarget, td.target_id)
    if target is None:
        return td
    try:
        adapter = adapter_for(target)
        seen = adapter.observe(td.name, dict(td.remote or {}))
        _store_seen(db, td, seen)
        if getattr(adapter, "converges", False) and td.state in ("deploying", "degraded"):
            seen = adapter.reconcile(wanted_of(db, td), dict(td.remote or {}))
            _store_seen(db, td, seen)
        _announce(td)
    except TargetError as exc:
        td.state_detail = f"{exc.code}: {exc.params.get('detail') or exc.message}"[:500]
        td.last_sync_at = _now()
        if td.state == "ready":
            td.state = "degraded"
    except ApiError as exc:
        td.state_detail = f"{exc.code}: {exc.detail}"[:500]
        td.last_sync_at = _now()
    db.commit()
    return td


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def sync_all(session_factory: Any) -> dict[str, int]:
    """Serving tick: sync a batch of the oldest-synced deployments (each one in its own session)."""
    synced = 0
    with session_factory() as db:
        ids = list(
            db.scalars(
                select(TargetDeployment.id)
                .where(TargetDeployment.state.in_(("ready", "deploying", "degraded", "failed")))
                .order_by(TargetDeployment.last_sync_at.asc().nulls_first())
                .limit(get_settings().deploy_target_sync_batch)
            )
        )
    for td_id in ids:
        with session_factory() as db:
            td = db.get(TargetDeployment, td_id)
            if td is None:
                continue
            stale_apply = (
                td.state == "deploying"
                and not is_active(td.id)
                and td.updated_at is not None
                and _now() - _aware(td.updated_at) > timedelta(minutes=3)
                and not (td.remote or {}).get("_seen")
            )
            if stale_apply:
                submit(session_factory, td.id)
                synced += 1
                continue
            before = td.last_sync_at
            sync_one(db, td)
            synced += int(td.last_sync_at != before)
    return {"synced": synced}


# ===================================================================== serialisation


def serialise_revision(r: TargetRevision) -> dict[str, Any]:
    spec = dict(r.spec or {})
    return {
        "id": r.id,
        "seq": r.seq,
        "slot": f"v{r.seq}",
        "label": r.label,
        "pipeline_id": r.pipeline_id,
        "registered_model_version_id": r.registered_model_version_id,
        "trial_id": r.trial_id,
        "image": spec.get("image"),
        "args": spec.get("args") or [],
        "env_names": sorted((spec.get("env") or {}).keys()),
        "percent": r.percent,
        "state": r.state,
        "note": r.note,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def serialise_deployment(db: Session, td: TargetDeployment, *, revisions: bool = True) -> dict[str, Any]:
    target = db.get(DeployTarget, td.target_id)
    seen = ((td.remote or {}).get("_seen") or {}).get("slots") or {}
    revs = all_revisions(db, td.id) if revisions else []
    out = {
        "id": td.id,
        "workspace_id": td.workspace_id,
        "target_id": td.target_id,
        "target_name": target.name if target else None,
        "target_kind": target.kind if target else None,
        "name": td.name,
        "engine": td.engine,
        "state": td.state,
        "state_detail": td.state_detail,
        "endpoint_url": td.endpoint_url,
        "autoscale": td.autoscale,
        "resources": td.resources,
        "gpu_pool_id": td.gpu_pool_id,
        "current_revision_id": td.current_revision_id,
        "external_deployment_id": td.external_deployment_id,
        "last_sync_at": td.last_sync_at.isoformat() if td.last_sync_at else None,
        "created_at": td.created_at.isoformat() if td.created_at else None,
        "observed": seen,
    }
    if revisions:
        out["revisions"] = [serialise_revision(r) for r in revs]
    return out


# ===================================================================== operations


def _validate_autoscale_for(target: DeployTarget, autoscale: dict[str, Any]) -> None:
    allowed = METRICS_BY_KIND[target.kind]
    if target.kind == "kubernetes" and (target.config or {}).get("mode") == "kserve":
        allowed = ("cpu", "rps", "concurrency", "none")
    if autoscale["metric"] not in allowed:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "target_autoscale_unsupported",
            f"{target.kind} cannot scale on {autoscale['metric']}",
            kind=target.kind,
            field="metric",
        )
    if autoscale["scale_to_zero"] and not _can_zero(target.kind, target.config or {}):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "target_autoscale_unsupported",
            f"{target.kind} cannot scale to zero",
            kind=target.kind,
            field="scale_to_zero",
        )


def _gpu_need(resources: dict[str, Any], autoscale: dict[str, Any]) -> int:
    return int(resources.get("gpu_count") or 0) * int(autoscale.get("max_replicas") or 1)


def create_deployment(
    db: Session, *, target: DeployTarget, user: Any, payload: dict[str, Any], session_factory: Any
) -> tuple[TargetDeployment, TargetRevision]:
    ws = target.workspace_id
    c = caps(db, ws)
    if c["max_target_deployments"] is not None and _count(db, TargetDeployment, ws) >= c["max_target_deployments"]:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "target_deployment_limit_reached",
            f"The evaluation allows {c['max_target_deployments']} model(s) on deploy targets per workspace. "
            "Remove one, or see the Usage page for your evaluation limits.",
            max=c["max_target_deployments"],
        )
    name = clean_name(payload.get("name"))
    if db.scalar(select(TargetDeployment.id).where(TargetDeployment.target_id == target.id, TargetDeployment.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "target_deployment_name_taken", "a deployment with this name already exists on this target")
    engine = payload.get("engine") or "kit"
    if engine not in ENGINES:
        raise _bad("target_engine_invalid", "engine must be kit, vllm or image")
    if engine == "kit" and not (payload.get("registered_model_version_id") or payload.get("trial_id")):
        raise _bad("target_model_required", "choose the model to deploy (a registered version or a trial)")
    pool = get_pool(db, ws, payload.get("gpu_pool_id"))
    resources = clean_resources(payload.get("resources"))
    if engine == "vllm" and not resources["gpu_count"]:
        resources["gpu_count"] = 1
    autoscale = clean_autoscale(payload.get("autoscale"), max_replicas_cap=c["max_target_replicas"])
    _validate_autoscale_for(target, autoscale)
    if pool is not None:
        require_pool_room(db, pool, _gpu_need(resources, autoscale))
    model = resolve_model(db, ws, payload)
    gate(db, workspace_id=ws, model=model, user=user, action="target_deploy", payload=payload)
    td = TargetDeployment(
        workspace_id=ws,
        target_id=target.id,
        name=name,
        engine=engine,
        state="pending",
        autoscale=autoscale,
        resources=resources,
        gpu_pool_id=pool.id if pool else None,
        created_by=user.id,
        remote={},
    )
    db.add(td)
    db.flush()
    spec = build_spec(db, td, payload, model, pool, 1)
    rev = TargetRevision(
        target_deployment_id=td.id,
        workspace_id=ws,
        seq=1,
        pipeline_id=model["pipeline_id"],
        registered_model_version_id=model["version_id"],
        trial_id=model["trial_id"],
        label=model["label"] or (spec.args[1] if engine == "vllm" and len(spec.args) > 1 else None),
        spec=spec.to_json(),
        percent=100,
        state="live",
        note=(payload.get("note") or None) and str(payload["note"])[:300],
        created_by=user.id,
    )
    db.add(rev)
    db.flush()
    td.current_revision_id = rev.id
    td.state = "deploying"
    return td, rev


def add_revision(
    db: Session, *, td: TargetDeployment, user: Any, payload: dict[str, Any]
) -> TargetRevision:
    """A new revision of ``td``; ``traffic_percent`` below 100 makes it a canary."""
    if td.state == "deleting":
        raise ApiError(status.HTTP_409_CONFLICT, "target_deployment_deleting", "this deployment is being deleted")
    percent = split_percent(payload.get("traffic_percent", 100))
    target = db.get(DeployTarget, td.target_id)
    if percent < 100 and target is not None and target.kind == "kubernetes" and (target.config or {}).get("mode") != "kserve":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deploy_target_split_unsupported",
            "plain Kubernetes switches all traffic at once",
            kind="kubernetes",
        )
    model = resolve_model(db, td.workspace_id, payload)
    if td.engine == "kit" and not model["version_id"] and not model["trial_id"]:
        raise _bad("target_model_required", "choose the model to deploy (a registered version or a trial)")
    gate(db, workspace_id=td.workspace_id, model=model, user=user, action="target_revision", payload=payload)
    pool = db.get(GpuPool, td.gpu_pool_id) if td.gpu_pool_id else None
    last = db.scalar(select(func.max(TargetRevision.seq)).where(TargetRevision.target_deployment_id == td.id)) or 0
    spec = build_spec(db, td, payload, model, pool, last + 1)
    live = live_revisions(db, td.id)
    holder = max(live, key=lambda r: r.percent, default=None)  # the revision that has the traffic now
    for r in live:
        r.percent = 0
    if holder is not None and percent < 100:
        holder.percent = 100 - percent  # the share the newcomer does not take stays where it was
    rev = TargetRevision(
        target_deployment_id=td.id,
        workspace_id=td.workspace_id,
        seq=last + 1,
        pipeline_id=model["pipeline_id"],
        registered_model_version_id=model["version_id"],
        trial_id=model["trial_id"],
        label=model["label"],
        spec=spec.to_json(),
        percent=percent,
        state="live",
        note=(payload.get("note") or None) and str(payload["note"])[:300],
        created_by=user.id,
    )
    db.add(rev)
    db.flush()
    _retire_extra(db, td, keep_id=rev.id)
    td.current_revision_id = rev.id
    td.state, td.state_detail = "deploying", None
    return rev


def _retire_extra(db: Session, td: TargetDeployment, *, keep_id: str) -> None:
    """At most two revisions stay on the target: the one that was just set, and one more.

    The oldest revision that has no traffic and is not ``keep_id`` goes first; a retired
    revision can still be rolled back to (its spec is stored; the adapter recreates it).
    """
    live = live_revisions(db, td.id)
    while len(live) > MAX_LIVE_REVISIONS:
        victim = next((r for r in live if r.id != keep_id and r.percent == 0), None)
        if victim is None:
            victim = next(r for r in live if r.id != keep_id)
            other = next(r for r in live if r.id not in (victim.id, keep_id))
            other.percent += victim.percent
        victim.state, victim.percent = "retired", 0
        live = [r for r in live if r.id != victim.id]


def set_traffic(
    db: Session, *, td: TargetDeployment, user: Any, traffic: Any, payload: dict[str, Any]
) -> None:
    """Move traffic between the live revisions: ``{revision_id: percent}`` adding up to 100."""
    if not isinstance(traffic, dict) or not traffic:
        raise _bad("target_traffic_invalid", "traffic must be whole percentages that add up to 100")
    live = {r.id: r for r in live_revisions(db, td.id)}
    if set(traffic) - set(live):
        raise ApiError(status.HTTP_404_NOT_FOUND, "target_revision_not_found", "revision not found in this deployment")
    values: dict[str, int] = {}
    for rid, pct in traffic.items():
        if isinstance(pct, bool) or not isinstance(pct, int | float) or pct != int(pct) or not 0 <= pct <= 100:
            raise _bad("target_traffic_invalid", "traffic must be whole percentages that add up to 100")
        values[rid] = int(pct)
    for rid in set(live) - set(values):
        values[rid] = 0
    if sum(values.values()) != 100:
        raise _bad("target_traffic_invalid", "traffic must be whole percentages that add up to 100")
    target = db.get(DeployTarget, td.target_id)
    if (
        target is not None
        and target.kind == "kubernetes"
        and (target.config or {}).get("mode") != "kserve"
        and any(0 < v < 100 for v in values.values())
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deploy_target_split_unsupported",
            "plain Kubernetes switches all traffic at once",
            kind="kubernetes",
        )
    for rid, pct in values.items():
        r = live[rid]
        if pct > r.percent:  # more requests to this model: it must pass the gates
            model = {
                "pipeline_id": r.pipeline_id,
                "version_id": r.registered_model_version_id,
                "label": r.label,
            }
            gate(
                db,
                workspace_id=td.workspace_id,
                model=model,
                user=user,
                action="target_traffic",
                payload=payload,
                rollback=r.seq < max(x.seq for x in live.values()),
            )
    for rid, pct in values.items():
        live[rid].percent = pct
    td.state, td.state_detail = "deploying", None


def rollback(db: Session, *, td: TargetDeployment, user: Any, to_revision_id: str | None) -> TargetRevision:
    """Send all traffic back to an earlier revision (the one before the current by default)."""
    revs = all_revisions(db, td.id)  # newest first
    cur = db.get(TargetRevision, td.current_revision_id) if td.current_revision_id else None
    if to_revision_id:
        dest = next((r for r in revs if r.id == to_revision_id), None)
        if dest is None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "target_revision_not_found", "revision not found in this deployment")
    else:
        dest = next((r for r in revs if cur is not None and r.seq < cur.seq), None)
        if dest is None:
            raise ApiError(status.HTTP_409_CONFLICT, "target_nothing_to_roll_back", "there is no earlier revision to go back to")
    model = {"pipeline_id": dest.pipeline_id, "version_id": dest.registered_model_version_id, "label": dest.label}
    gate(db, workspace_id=td.workspace_id, model=model, user=user, action="target_rollback", rollback=True)
    for r in live_revisions(db, td.id):
        r.percent = 0
    dest.state, dest.percent = "live", 100
    dest.note = (dest.note or "")[:250] or None
    db.flush()
    _retire_extra(db, td, keep_id=dest.id)
    td.current_revision_id = dest.id
    td.state, td.state_detail = "deploying", None
    return dest


def change_scaling(
    db: Session, *, td: TargetDeployment, payload: dict[str, Any]
) -> None:
    """Change the autoscaling settings and/or resources; the next apply carries them to the target."""
    target = db.get(DeployTarget, td.target_id)
    c = caps(db, td.workspace_id)
    autoscale = td.autoscale
    resources = td.resources
    if "autoscale" in payload:
        autoscale = clean_autoscale({**td.autoscale, **(payload["autoscale"] or {})}, max_replicas_cap=c["max_target_replicas"])
        if target is not None:
            _validate_autoscale_for(target, autoscale)
    if "resources" in payload:
        resources = clean_resources({**td.resources, **(payload["resources"] or {})})
    pool = db.get(GpuPool, td.gpu_pool_id) if td.gpu_pool_id else None
    if "gpu_pool_id" in payload:
        pool = get_pool(db, td.workspace_id, payload["gpu_pool_id"])
    if pool is not None:
        require_pool_room(db, pool, _gpu_need(resources, autoscale), exclude_deployment=td.id)
    td.autoscale, td.resources = autoscale, resources
    td.gpu_pool_id = pool.id if pool else None
    # The live revisions carry the resources in their spec: new specs for the same models.
    for r in live_revisions(db, td.id):
        spec = RevisionSpec.from_json(r.spec)
        spec.cpu, spec.memory_mb = float(resources["cpu"]), int(resources["memory_mb"])
        spec.gpu_count = int(resources["gpu_count"])
        spec.gpu_type = resources.get("gpu_type") or (pool.accelerator if pool else None)
        spec.instance_type = resources.get("instance_type")
        spec.node_selector = _gpu_selector(pool)
        r.spec = spec.to_json()
    td.state, td.state_detail = "deploying", None


def register_monitoring(db: Session, td: TargetDeployment, user: Any, request: Any = None) -> dict[str, Any] | None:
    """Register the deployment for monitoring (an external deployment); the ingestion key is returned once."""
    from pycaret_server.api import external_deployments as ext_api

    target = db.get(DeployTarget, td.target_id)
    rev = db.get(TargetRevision, td.current_revision_id) if td.current_revision_id else None
    if target is None or rev is None:
        return None
    ref = None if rev.trial_id else {"name": rev.label or td.name, "version": str(rev.seq), "uri": (rev.spec or {}).get("image"), "framework": td.engine}
    ext, key = ext_api.register(
        db,
        user=user,
        workspace_id=td.workspace_id,
        name=f"{target.name}/{td.name}"[:128],
        platform=MONITOR_PLATFORM.get(target.kind, "other"),
        url=td.endpoint_url,
        trial_id=rev.trial_id,
        model_ref=ref,
    )
    td.external_deployment_id = ext.id
    return {"id": ext.id, "key": key, "key_prefix": ext.key_prefix}


def new_id() -> str:
    return str(uuid.uuid4())
