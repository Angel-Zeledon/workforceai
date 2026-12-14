"""Cluster connections and pools: validation, evaluation caps, the client factory, views.

Writes are for workspace admins (checked by the router). A kubeconfig is encrypted at
rest (``crypto.encrypt``) and never returned; in-cluster connections need the operator's
``PYCARET_K8S_ALLOW_IN_CLUSTER=1``.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.compute import k8s
from pycaret_server.compute.models import (
    NODE_ACTIVE,
    PURPOSES,
    ComputeCluster,
    ComputePool,
    ComputePoolNode,
)
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,63}$")
_NS_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@\-]{0,255}$")
_LABEL_KEY_RE = re.compile(r"^([a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?/)?[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?$")
_LABEL_VALUE_RE = re.compile(r"^([A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?)?$")
_GPU_RESOURCE_RE = re.compile(r"^[a-z0-9.\-]{1,200}/[a-z0-9.\-]{1,60}$")
TOLERATION_KEYS = {"key", "operator", "value", "effect", "tolerationSeconds"}


def _now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------ errors


def _invalid(code: str, field: str, reason: str) -> ApiError:
    if code == "compute_cluster_invalid":
        return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "compute_cluster_invalid",
                        f"the cluster connection is not valid: {reason}", field=field, reason=reason)
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "compute_pool_invalid",
                    f"the pool is not valid: {reason}", field=field, reason=reason)


def cluster_not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "compute_cluster_not_found", "cluster connection not found")


def pool_not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "compute_pool_not_found", "compute pool not found")


def _limit(limit: str, current: int, max_: int) -> ApiError:
    return ApiError(
        status.HTTP_402_PAYMENT_REQUIRED,
        "compute_limit_reached",
        f"this workspace already has {current} of the {max_} {limit} the evaluation allows",
        limit=limit,
        current=current,
        max=max_,
    )


def _caps(db: Session, ws_id: str) -> Any:
    from pycaret_server.billing import plans

    return plans._workspace_limits(db, ws_id)[1]  # noqa: SLF001


def cap(db: Session, ws_id: str, name: str) -> int | None:
    limits = _caps(db, ws_id)
    return getattr(limits, name, None) if limits is not None else None


# ------------------------------------------------------------- client factory

_factory_lock = threading.Lock()
_factory: Callable[[ComputeCluster], Any] | None = None
_memory: dict[str, k8s.MemoryKube] = {}


def set_client_factory(fn: Callable[[ComputeCluster], Any] | None) -> None:
    """Tests (and embedders) replace how a cluster row becomes a client."""
    global _factory
    with _factory_lock:
        _factory = fn
        _memory.clear()


def memory_cluster(cluster_id: str, namespace: str = "default") -> k8s.MemoryKube:
    with _factory_lock:
        if cluster_id not in _memory:
            _memory[cluster_id] = k8s.MemoryKube(namespace)
        return _memory[cluster_id]


def kube_config(cluster: ComputeCluster) -> k8s.KubeConfig:
    from pycaret_server.crypto import decrypt

    if cluster.kind == "in_cluster":
        if not get_settings().k8s_allow_in_cluster:
            raise k8s.KubeError(0, "in_cluster_disabled", "in-cluster connections are turned off on this server")
        return k8s.load_in_cluster(cluster.namespace)
    text = decrypt(cluster.kubeconfig_enc or "")
    return k8s.parse_kubeconfig(text, context=cluster.context, namespace=cluster.namespace)


def client_for(cluster: ComputeCluster) -> Any:
    """A :class:`k8s.KubeClient` (or the in-memory fake) for ``cluster``. Close it after use."""
    with _factory_lock:
        fn = _factory
    if fn is not None:
        return fn(cluster)
    if get_settings().k8s_fake:
        return memory_cluster(cluster.id, cluster.namespace)
    return k8s.KubeClient(kube_config(cluster))


# ------------------------------------------------------------------ clusters


def get_cluster(db: Session, cluster_id: str, ws_id: str | None = None) -> ComputeCluster:
    c = db.get(ComputeCluster, cluster_id)
    if c is None or (ws_id is not None and c.workspace_id != ws_id):
        raise cluster_not_found()
    return c


def _clean_name(raw: Any, code: str) -> str:
    name = str(raw or "").strip()
    if not _NAME_RE.match(name):
        raise _invalid(code, "name", "use 1 to 64 letters, digits, spaces, dots, dashes or underscores")
    return name


def _namespace(raw: Any) -> str:
    ns = str(raw or "mymlflow-compute").strip()
    if not _NS_RE.match(ns):
        raise _invalid("compute_cluster_invalid", "namespace", "the namespace must be a DNS label (a-z, 0-9, -)")
    return ns


def _kubeconfig(raw: Any, context: str | None, namespace: str) -> str:
    text = str(raw or "")
    if not text.strip() or len(text) > 256 * 1024:
        raise _invalid("compute_cluster_invalid", "kubeconfig", "paste a kubeconfig of at most 256 KB")
    try:
        k8s.parse_kubeconfig(text, context=context, namespace=namespace)
    except k8s.KubeError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "compute_kubeconfig_invalid",
            f"the kubeconfig cannot be used: {exc.message}", reason=exc.reason,
        ) from exc
    return text


def create_cluster(db: Session, user: Any, ws_id: str, body: dict[str, Any]) -> ComputeCluster:
    from pycaret_server.crypto import encrypt

    name = _clean_name(body.get("name"), "compute_cluster_invalid")
    kind = body.get("kind")
    ns = _namespace(body.get("namespace"))
    context = str(body.get("context") or "").strip()[:128] or None
    mx = cap(db, ws_id, "max_compute_clusters")
    n = int(db.scalar(select(func.count()).select_from(ComputeCluster).where(ComputeCluster.workspace_id == ws_id)) or 0)
    if mx is not None and n >= mx:
        raise _limit("cluster connections", n, mx)
    if db.scalar(select(ComputeCluster.id).where(ComputeCluster.workspace_id == ws_id, ComputeCluster.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "compute_cluster_exists", "a cluster connection with this name exists")
    row = ComputeCluster(workspace_id=ws_id, name=name, namespace=ns, context=context, status="unknown",
                         created_by=getattr(user, "id", None))
    if kind == "in_cluster":
        if not get_settings().k8s_allow_in_cluster:
            raise ApiError(
                status.HTTP_403_FORBIDDEN, "compute_in_cluster_disabled",
                "this server does not lend its own Kubernetes access; paste a kubeconfig instead",
            )
        row.kind = "in_cluster"
    elif kind == "kubeconfig":
        row.kind = "kubeconfig"
        row.kubeconfig_enc = encrypt(_kubeconfig(body.get("kubeconfig"), context, ns))
    else:
        raise _invalid("compute_cluster_invalid", "kind", "kind must be in_cluster or kubeconfig")
    db.add(row)
    db.flush()
    _audit(db, ws_id, getattr(user, "id", None), "compute.cluster.create", "compute_cluster", row.id,
           {"kind": row.kind, "namespace": ns})
    db.commit()
    db.refresh(row)
    return row


def update_cluster(db: Session, user: Any, row: ComputeCluster, body: dict[str, Any]) -> ComputeCluster:
    from pycaret_server.crypto import encrypt

    if "name" in body and body["name"] is not None:
        row.name = _clean_name(body["name"], "compute_cluster_invalid")
    if body.get("namespace") is not None:
        row.namespace = _namespace(body["namespace"])
    if "context" in body:
        row.context = str(body.get("context") or "").strip()[:128] or None
    if body.get("kubeconfig"):
        if row.kind != "kubeconfig":
            raise _invalid("compute_cluster_invalid", "kubeconfig", "this connection uses the server's own access")
        row.kubeconfig_enc = encrypt(_kubeconfig(body["kubeconfig"], row.context, row.namespace))
    row.status = "unknown"
    _audit(db, row.workspace_id, getattr(user, "id", None), "compute.cluster.update", "compute_cluster", row.id, None)
    db.commit()
    db.refresh(row)
    return row


def delete_cluster(db: Session, user: Any, row: ComputeCluster) -> None:
    pools = int(db.scalar(select(func.count()).select_from(ComputePool).where(ComputePool.cluster_id == row.id)) or 0)
    if pools:
        raise ApiError(status.HTTP_409_CONFLICT, "compute_cluster_in_use",
                       f"{pools} pools use this cluster; delete them first", pools=pools)
    _audit(db, row.workspace_id, getattr(user, "id", None), "compute.cluster.delete", "compute_cluster", row.id, None)
    db.delete(row)
    db.commit()


def check_cluster(db: Session, row: ComputeCluster) -> dict[str, Any]:
    """Reach the cluster, read its version and check the executor's permissions."""
    missing: list[str] = []
    try:
        with client_for(row) as kc:
            ver = kc.version()
            for verb, res, group in k8s.REQUIRED_PERMISSIONS:
                if not kc.can(verb, res, group):
                    missing.append(f"{verb} {res}")
        row.server_version = str((ver or {}).get("gitVersion") or "")[:64] or None
        row.status = "ok" if not missing else "error"
        row.status_detail = ("missing permissions: " + ", ".join(missing))[:300] if missing else None
    except k8s.KubeError as exc:
        row.status = "error"
        row.status_detail = f"{exc.reason}: {exc.message}"[:300]
    row.checked_at = _now()
    db.commit()
    return {"status": row.status, "detail": row.status_detail, "server_version": row.server_version,
            "missing_permissions": missing}


def cluster_view(row: ComputeCluster, pools: int = 0) -> dict[str, Any]:
    return {
        "id": row.id, "workspace_id": row.workspace_id, "name": row.name, "kind": row.kind,
        "namespace": row.namespace, "context": row.context, "status": row.status,
        "status_detail": row.status_detail, "server_version": row.server_version,
        "checked_at": row.checked_at, "created_at": row.created_at, "pools": pools,
    }


# --------------------------------------------------------------------- pools


def get_pool(db: Session, pool_id: str, ws_id: str | None = None) -> ComputePool:
    p = db.get(ComputePool, pool_id)
    if p is None or (ws_id is not None and p.workspace_id != ws_id):
        raise pool_not_found()
    return p


def _num(body: dict[str, Any], key: str, default: float, lo: float, hi: float, *, whole: bool = False) -> Any:
    v = body.get(key, default)
    if v is None:
        v = default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise _invalid("compute_pool_invalid", key, f"{key} must be a number")
    if whole and int(v) != v:
        raise _invalid("compute_pool_invalid", key, f"{key} must be a whole number")
    if not lo <= float(v) <= hi:
        raise _invalid("compute_pool_invalid", key, f"{key} must be between {lo:g} and {hi:g}")
    return int(v) if whole else float(v)


def _selector(raw: Any) -> dict[str, str]:
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict) or len(raw) > 20:
        raise _invalid("compute_pool_invalid", "node_selector", "at most 20 node labels")
    out = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not _LABEL_KEY_RE.match(k) or not isinstance(v, str) or not _LABEL_VALUE_RE.match(v):
            raise _invalid("compute_pool_invalid", "node_selector", "node labels are key: value Kubernetes labels")
        out[k] = v
    return out


def _tolerations(raw: Any) -> list[dict[str, Any]]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or len(raw) > 20:
        raise _invalid("compute_pool_invalid", "tolerations", "at most 20 tolerations")
    out = []
    for t in raw:
        if not isinstance(t, dict) or set(t) - TOLERATION_KEYS:
            raise _invalid("compute_pool_invalid", "tolerations", "a toleration has key, operator, value, effect")
        op = t.get("operator", "Equal")
        eff = t.get("effect")
        if op not in ("Equal", "Exists") or eff not in (None, "", "NoSchedule", "PreferNoSchedule", "NoExecute"):
            raise _invalid("compute_pool_invalid", "tolerations", "operator is Equal or Exists; effect a taint effect")
        clean: dict[str, Any] = {"operator": op}
        if t.get("key"):
            if not isinstance(t["key"], str) or not _LABEL_KEY_RE.match(t["key"]):
                raise _invalid("compute_pool_invalid", "tolerations", "the toleration key is not a valid label key")
            clean["key"] = t["key"]
        if t.get("value") not in (None, ""):
            if op == "Exists" or not isinstance(t["value"], str) or not _LABEL_VALUE_RE.match(t["value"]):
                raise _invalid("compute_pool_invalid", "tolerations", "the toleration value is not valid")
            clean["value"] = t["value"]
        if eff:
            clean["effect"] = eff
        if t.get("tolerationSeconds") is not None:
            sec = t["tolerationSeconds"]
            if isinstance(sec, bool) or not isinstance(sec, int) or not 0 <= sec <= 86400:
                raise _invalid("compute_pool_invalid", "tolerations", "tolerationSeconds is 0 to 86400")
            clean["tolerationSeconds"] = sec
        out.append(clean)
    return out


def _apply_pool(db: Session, row: ComputePool, body: dict[str, Any], *, creating: bool) -> None:
    def has(k: str) -> bool:
        return creating or k in body

    if has("name"):
        row.name = _clean_name(body.get("name"), "compute_pool_invalid")
    if has("purposes"):
        purposes = body.get("purposes") or ["training", "automl"]
        if not isinstance(purposes, list) or not purposes or any(p not in PURPOSES for p in purposes):
            raise _invalid("compute_pool_invalid", "purposes", "purposes are training, automl, notebooks, serving")
        row.purposes = sorted(set(purposes))
    if has("image"):
        image = str(body.get("image") or "").strip() or None
        if image and not _IMAGE_RE.match(image):
            raise _invalid("compute_pool_invalid", "image", "the image is a registry reference like repo/name:tag")
        row.image = image
    if has("cpu"):
        row.cpu = _num(body, "cpu", 2.0, 0.1, 256)
    if has("memory_gb"):
        row.memory_gb = _num(body, "memory_gb", 8.0, 0.25, 4096)
    if has("gpu_count"):
        row.gpu_count = _num(body, "gpu_count", 0, 0, 16, whole=True)
        mx = cap(db, row.workspace_id, "max_pool_gpus")
        if mx is not None and row.gpu_count > mx:
            raise _limit("GPUs per pool node", row.gpu_count, mx)
    if has("gpu_type"):
        gt = str(body.get("gpu_type") or "").strip()
        if len(gt) > 64 or (gt and not all(ch.isprintable() for ch in gt)):
            raise _invalid("compute_pool_invalid", "gpu_type", "the GPU type is a short name like A100")
        row.gpu_type = gt or None
    if has("gpu_resource"):
        gr = str(body.get("gpu_resource") or "nvidia.com/gpu").strip()
        if not _GPU_RESOURCE_RE.match(gr):
            raise _invalid("compute_pool_invalid", "gpu_resource", "the GPU resource looks like nvidia.com/gpu")
        row.gpu_resource = gr
    if has("node_selector"):
        row.node_selector = _selector(body.get("node_selector"))
    if has("tolerations"):
        row.tolerations = _tolerations(body.get("tolerations"))
    if has("spot"):
        row.spot = bool(body.get("spot"))
    if has("spot_provider"):
        from pycaret_server.compute.manifests import SPOT_PRESETS

        sp = body.get("spot_provider") or ("generic" if row.spot else None)
        if sp is not None and sp not in SPOT_PRESETS:
            raise _invalid("compute_pool_invalid", "spot_provider", "spot provider is gke, eks, aks or generic")
        row.spot_provider = sp
    if has("priority_class"):
        pc = str(body.get("priority_class") or "").strip()
        if pc and not _NS_RE.match(pc):
            raise _invalid("compute_pool_invalid", "priority_class", "the priority class is a DNS name")
        row.priority_class = pc or None
    if has("min_nodes"):
        row.min_nodes = _num(body, "min_nodes", 0, 0, 100, whole=True)
    if has("max_nodes"):
        row.max_nodes = _num(body, "max_nodes", 2, 1, 500, whole=True)
    if row.min_nodes > row.max_nodes:
        raise _invalid("compute_pool_invalid", "min_nodes", "the minimum cannot be above the maximum")
    if has("idle_seconds"):
        row.idle_seconds = _num(body, "idle_seconds", 600, 0, 7 * 86400, whole=True)
    if has("grace_seconds"):
        row.grace_seconds = _num(body, "grace_seconds", 60, 0, 3600, whole=True)
    if has("max_queue_seconds"):
        row.max_queue_seconds = _num(body, "max_queue_seconds", 3600, 60, 7 * 86400, whole=True)
    if has("price_per_hour"):
        pph = body.get("price_per_hour")
        row.price_per_hour = None if pph is None else _num(body, "price_per_hour", 0, 0, 10_000)
    if has("enabled"):
        row.enabled = True if body.get("enabled") is None else bool(body.get("enabled"))


def create_pool(db: Session, user: Any, ws_id: str, body: dict[str, Any]) -> ComputePool:
    cluster = get_cluster(db, str(body.get("cluster_id") or ""), ws_id)
    mx = cap(db, ws_id, "max_compute_pools")
    n = int(db.scalar(select(func.count()).select_from(ComputePool).where(ComputePool.workspace_id == ws_id)) or 0)
    if mx is not None and n >= mx:
        raise _limit("compute pools", n, mx)
    row = ComputePool(workspace_id=ws_id, cluster_id=cluster.id, created_by=getattr(user, "id", None),
                      min_nodes=0, max_nodes=2)
    _apply_pool(db, row, body, creating=True)
    if db.scalar(select(ComputePool.id).where(ComputePool.workspace_id == ws_id, ComputePool.name == row.name)):
        raise ApiError(status.HTTP_409_CONFLICT, "compute_pool_exists", "a pool with this name exists")
    db.add(row)
    db.flush()
    _audit(db, ws_id, getattr(user, "id", None), "compute.pool.create", "compute_pool", row.id,
           {"cluster_id": cluster.id, "gpu_count": row.gpu_count, "spot": row.spot})
    db.commit()
    db.refresh(row)
    return row


def update_pool(db: Session, user: Any, row: ComputePool, body: dict[str, Any]) -> ComputePool:
    if "cluster_id" in body and body["cluster_id"] and body["cluster_id"] != row.cluster_id:
        row.cluster_id = get_cluster(db, str(body["cluster_id"]), row.workspace_id).id
    _apply_pool(db, row, body, creating=False)
    _audit(db, row.workspace_id, getattr(user, "id", None), "compute.pool.update", "compute_pool", row.id,
           {"fields": sorted(k for k in body if k != "cluster_id")})
    db.commit()
    db.refresh(row)
    return row


def delete_pool(db: Session, user: Any, row: ComputePool) -> None:
    from pycaret_server.compute import scaler

    busy = int(db.scalar(select(func.count()).select_from(ComputePoolNode).where(
        ComputePoolNode.pool_id == row.id, ComputePoolNode.status.in_(NODE_ACTIVE),
        ComputePoolNode.job_id.is_not(None))) or 0)
    if busy:
        raise ApiError(status.HTTP_409_CONFLICT, "compute_pool_busy",
                       f"{busy} nodes of this pool are running work; wait or cancel it first", nodes=busy)
    scaler.stop_all_nodes(db, row, "pool deleted")
    _audit(db, row.workspace_id, getattr(user, "id", None), "compute.pool.delete", "compute_pool", row.id, None)
    db.delete(row)
    db.commit()


def pool_view(db: Session, row: ComputePool) -> dict[str, Any]:
    counts = dict(db.execute(
        select(ComputePoolNode.status, func.count()).where(
            ComputePoolNode.pool_id == row.id, ComputePoolNode.status.in_(NODE_ACTIVE)
        ).group_by(ComputePoolNode.status)
    ).all())
    queued = pending_count(db, row.id)
    return {
        "id": row.id, "workspace_id": row.workspace_id, "cluster_id": row.cluster_id, "name": row.name,
        "purposes": list(row.purposes or []), "image": row.image, "cpu": row.cpu, "memory_gb": row.memory_gb,
        "gpu_count": row.gpu_count, "gpu_type": row.gpu_type, "gpu_resource": row.gpu_resource,
        "node_selector": dict(row.node_selector or {}), "tolerations": list(row.tolerations or []),
        "spot": row.spot, "spot_provider": row.spot_provider, "priority_class": row.priority_class,
        "min_nodes": row.min_nodes, "max_nodes": row.max_nodes, "idle_seconds": row.idle_seconds,
        "grace_seconds": row.grace_seconds, "max_queue_seconds": row.max_queue_seconds,
        "price_per_hour": row.price_per_hour, "enabled": row.enabled, "created_at": row.created_at,
        "nodes": {k: int(v) for k, v in counts.items()},
        "nodes_active": int(sum(counts.values())),
        "queued": queued,
    }


def pending_count(db: Session, pool_id: str) -> int:
    from pycaret_server.db import Job

    rows = db.scalars(select(Job).where(Job.queue == "pool", Job.status == "queued", Job.agent_id.is_(None))).all()
    return sum(1 for j in rows if str((j.requested_resources or {}).get("pool_id") or "") == pool_id)


def node_view(n: ComputePoolNode) -> dict[str, Any]:
    return {
        "id": n.id, "pool_id": n.pool_id, "agent_id": n.agent_id, "k8s_name": n.k8s_name, "status": n.status,
        "job_id": n.job_id, "project_id": n.project_id, "reason": n.reason, "spot": n.spot,
        "cpu": n.cpu, "memory_gb": n.memory_gb, "gpu_count": n.gpu_count,
        "launched_at": n.launched_at, "ready_at": n.ready_at, "last_busy_at": n.last_busy_at,
        "stopped_at": n.stopped_at,
    }


def usable_pool(db: Session, ws_id: str, pool_id: str, purpose: str) -> ComputePool:
    """The pool a piece of work asks for, checked: same workspace, enabled, right purpose."""
    pool = get_pool(db, pool_id, ws_id)
    if not pool.enabled or purpose not in (pool.purposes or []):
        raise ApiError(
            status.HTTP_409_CONFLICT, "compute_pool_unusable",
            f"the pool {pool.name!r} is turned off or does not take {purpose} work",
            pool=pool.name, purpose=purpose,
        )
    return pool


def pool_fits(pool: ComputePool, res: dict[str, Any]) -> bool:
    """Does one node of ``pool`` cover a job's per-node resource request?"""
    need_gpu = int(res.get("gpu_count") or 0)
    if need_gpu > int(pool.gpu_count):
        return False
    want = str(res.get("gpu_type") or "").lower()
    if need_gpu and want and want not in str(pool.gpu_type or "").lower():
        return False
    if res.get("cpu") and float(res["cpu"]) > float(pool.cpu):
        return False
    if res.get("memory_gb") and float(res["memory_gb"]) > float(pool.memory_gb):
        return False
    return True


def pick_pool(db: Session, ws_id: str, purpose: str, res: dict[str, Any], *, spot: str = "never") -> ComputePool:
    """The pool for work that did not name one: fitting, enabled, right purpose.

    ``spot="require"`` only spot pools; ``prefer`` spot first; then the lowest price
    estimate, then the smallest node that fits (least waste).
    """
    rows = db.scalars(select(ComputePool).where(ComputePool.workspace_id == ws_id, ComputePool.enabled.is_(True))).all()
    ok = [p for p in rows if purpose in (p.purposes or []) and pool_fits(p, res)]
    if spot == "require":
        ok = [p for p in ok if p.spot]
    if not ok:
        raise ApiError(
            status.HTTP_409_CONFLICT, "compute_no_matching_pool",
            "no compute pool of this workspace fits what the work asks for",
            purpose=purpose, spot=spot,
        )
    ok.sort(key=lambda p: (
        0 if (spot == "prefer" and p.spot) else 1,
        p.price_per_hour if p.price_per_hour is not None else float("inf"),
        p.gpu_count, p.cpu, p.memory_gb,
    ))
    return ok[0]


def _audit(db: Session, ws_id: str, user_id: str | None, action: str, target_type: str, target: str,
           payload: dict[str, Any] | None) -> None:
    from pycaret_server.db import AuditLog

    db.add(AuditLog(
        workspace_id=ws_id, user_id=user_id, action=action[:64], method="SYSTEM" if user_id is None else "API",
        path=f"compute/{action}"[:512], target_type=target_type, target_id=target, status_code=200,
        payload=payload or None,
    ))
