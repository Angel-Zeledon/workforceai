"""Notebook servers and serving runtimes run directly on a compute pool's cluster.

Pool nodes (agents) run training and AutoML; a pod cannot start Docker containers, so a
notebook server or a serving runtime on a pool is created as its own Kubernetes objects:

* **notebooks** (``PYCARET_NOTEBOOK_SERVER_RUNTIME=kubernetes``): Secret (environment) +
  PVC (home) + Pod + ClusterIP Service + NetworkPolicy, through :class:`KubeNotebookLauncher`
  (the same ``start`` / ``stop`` / ``is_alive`` interface as the Docker launcher). The
  notebook proxy reaches ``<name>.<namespace>.svc.cluster.local:8888``: the API must run in
  the same cluster (or route to it). The NetworkPolicy admits only pods labelled
  ``app=mlfes-api``.
* **serving runtimes** with ``compute_pool_id``: Deployment + Service (+ HPA) through
  :func:`deploy_runtime`; the gateway reaches ``serving-<name>.<namespace>.svc...:8040``.
  The runtime's environment Secret (``mymlflow-serving-env``: database URL, storage) is the
  operator's, exactly like the Helm chart: it must exist in the pool's namespace.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.compute import k8s
from pycaret_server.compute import manifests as mf
from pycaret_server.compute.models import ComputeCluster, ComputePool
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

_log = logging.getLogger("pycaret.compute.workloads")

HANDLE_PREFIX = "k8s"


def svc_host(name: str, namespace: str) -> str:
    return f"{name}.{namespace}.svc.cluster.local"


def _pool_and_cluster(db: Session, pool_id: str) -> tuple[ComputePool, ComputeCluster]:
    pool = db.get(ComputePool, pool_id)
    cluster = db.get(ComputeCluster, pool.cluster_id) if pool is not None else None
    if pool is None or cluster is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "compute_pool_not_found", "compute pool not found")
    return pool, cluster


# ------------------------------------------------------------------ notebooks


class KubeNotebookLauncher:
    """Starts notebook servers on a pool. Handle: ``k8s:<pool id>:<pod name>``."""

    def __init__(self, session_factory: Any, pool_id: str | None = None) -> None:
        self._sf = session_factory
        self.pool_id = pool_id

    @staticmethod
    def parse(handle: str) -> tuple[str, str] | None:
        parts = str(handle or "").split(":", 2)
        if len(parts) != 3 or parts[0] != HANDLE_PREFIX:
            return None
        return parts[1], parts[2]

    def start(self, spec: Any) -> dict[str, Any]:
        from pycaret_server.compute.service import client_for

        if not self.pool_id:
            raise RuntimeError("no compute pool picked for this notebook server")
        with self._sf() as db:
            pool, cluster = _pool_and_cluster(db, self.pool_id)
            objs = mf.notebook_server(pool, spec, storage_gi=get_settings().k8s_notebook_storage_gi)
            ns = cluster.namespace
            with client_for(cluster) as kc:
                for obj in objs:
                    try:
                        kc.create(obj)
                    except k8s.KubeError as exc:
                        if exc.status != 409 or obj["kind"] != "PersistentVolumeClaim":
                            raise RuntimeError(f"{exc.reason}: {exc.message}") from exc
                        # The home volume survives a stop: reused on the next start.
            name = objs[2]["metadata"]["name"]
        from pycaret_server.notebooks import runtime as rt

        return {"handle": f"{HANDLE_PREFIX}:{pool.id}:{name}", "upstream": f"{svc_host(name, ns)}:{rt.INTERNAL_PORT}"}

    def stop(self, handle: str) -> None:
        from pycaret_server.compute.service import client_for

        parsed = self.parse(handle)
        if parsed is None:
            return
        pool_id, name = parsed
        with self._sf() as db:
            try:
                _pool, cluster = _pool_and_cluster(db, pool_id)
            except ApiError:
                return
            with client_for(cluster) as kc:
                for kind, n in (("Pod", name), ("Service", name), ("NetworkPolicy", name),
                                ("Secret", f"{name}-env"[:63])):
                    try:
                        kc.delete(kind, n)
                    except k8s.KubeError:
                        _log.info("could not delete %s %s", kind, n, exc_info=True)

    def is_alive(self, handle: str) -> bool:
        from pycaret_server.compute.service import client_for

        parsed = self.parse(handle)
        if parsed is None:
            return False
        pool_id, name = parsed
        with self._sf() as db:
            try:
                _pool, cluster = _pool_and_cluster(db, pool_id)
            except ApiError:
                return False
            try:
                with client_for(cluster) as kc:
                    pod = kc.get("Pod", name)
            except k8s.KubeError:
                return True  # unknown: do not stop a server on a transient API error
        return pod is not None and ((pod.get("status") or {}).get("phase") in ("Pending", "Running"))


def notebook_pool(db: Session, ws_id: str, pool_id: str | None, cpu: float, memory_mb: int, gpu: int) -> ComputePool:
    from pycaret_server.compute import service as csvc

    if pool_id:
        pool = csvc.usable_pool(db, ws_id, pool_id, "notebooks")
        if not csvc.pool_fits(pool, {"cpu": cpu, "memory_gb": memory_mb / 1024, "gpu_count": gpu}):
            raise ApiError(
                status.HTTP_409_CONFLICT, "compute_pool_too_small",
                f"a node of the pool {pool.name!r} has fewer CPUs, less memory or fewer GPUs than the job asks for",
                pool=pool.name,
            )
        return pool
    return csvc.pick_pool(db, ws_id, "notebooks", {"cpu": cpu, "memory_gb": memory_mb / 1024, "gpu_count": gpu})


# ------------------------------------------------------------------ serving runtimes

_urls: dict[str, str | None] = {}
_urls_lock = threading.Lock()


def deploy_runtime(db: Session, rt: Any) -> dict[str, Any]:
    """Create / update the runtime's Deployment, Service (and HPA) on its pool."""
    from pycaret_server.compute.service import client_for, usable_pool

    if not rt.compute_pool_id:
        raise ApiError(status.HTTP_409_CONFLICT, "compute_pool_unusable",
                       "this serving runtime has no compute pool", pool="", purpose="serving")
    pool = usable_pool(db, rt.workspace_id, rt.compute_pool_id, "serving")
    cluster = db.get(ComputeCluster, pool.cluster_id)
    s = get_settings()
    image = s.k8s_agent_image or s.notebook_server_image
    from pycaret_server.ops_fleet.autoscale import is_controlled
    from pycaret_server.serving_ops.manifests import TOKEN_SECRET, k8s_name

    controlled = is_controlled(db, rt.id)
    objs = mf.serving_runtime(pool, rt, image=pool.image or image, controller=controlled)
    token = s.serving_runtime_token.get_secret_value() if s.serving_runtime_token is not None else ""
    with client_for(cluster) as kc:
        if token:
            kc.apply({"apiVersion": "v1", "kind": "Secret",
                      "metadata": {"name": TOKEN_SECRET, "labels": dict(mf.MANAGED_BY)},
                      "type": "Opaque", "stringData": {"token": token}})
        for obj in objs:
            if controlled and obj["kind"] == "Deployment":
                # Re-applying must not undo what the autoscaler chose (including 0).
                live = kc.get("Deployment", obj["metadata"]["name"])
                if live is not None:
                    obj["spec"]["replicas"] = int((live.get("spec") or {}).get("replicas") or 0)
            kc.apply(obj)
        if controlled:  # a former HPA would fight the controller
            try:
                kc.delete("HorizontalPodAutoscaler", k8s_name(rt))
            except k8s.KubeError:
                _log.info("could not delete the HPA of runtime %s", rt.id, exc_info=True)
    names = [f"{o['kind']}/{o['metadata']['name']}" for o in objs]
    from pycaret_server.serving_ops.manifests import PORT

    url = f"http://{svc_host(k8s_name(rt), cluster.namespace)}:{PORT}"
    with _urls_lock:
        _urls[rt.id] = url
    rt.status, rt.status_detail = "deploying", None
    db.commit()
    return {"objects": names, "url": url, "token_secret": bool(token)}


def undeploy_runtime(db: Session, rt: Any) -> int:
    from pycaret_server.compute.service import client_for
    from pycaret_server.serving_ops.manifests import k8s_name

    with _urls_lock:
        _urls.pop(rt.id, None)
    if not rt.compute_pool_id:
        return 0
    pool, cluster = _pool_and_cluster(db, rt.compute_pool_id)
    n = 0
    with client_for(cluster) as kc:
        for kind in ("HorizontalPodAutoscaler", "Service", "Deployment"):
            try:
                n += int(kc.delete(kind, k8s_name(rt)))
            except k8s.KubeError:
                _log.info("could not delete %s of runtime %s", kind, rt.id, exc_info=True)
    return n


def runtime_pool_url(runtime_id: str) -> str | None:
    """The in-cluster URL of a runtime that runs on a pool (``None`` = not on a pool)."""
    with _urls_lock:
        if runtime_id in _urls:
            return _urls[runtime_id]
    from pycaret_server.db.session import get_session
    from pycaret_server.serving_ops.manifests import PORT, k8s_name
    from pycaret_server.serving_ops.models import ServingRuntime

    url = None
    try:
        with get_session() as db:
            rt = db.get(ServingRuntime, runtime_id)
            if rt is not None and rt.compute_pool_id:
                pool = db.get(ComputePool, rt.compute_pool_id)
                cluster = db.get(ComputeCluster, pool.cluster_id) if pool is not None else None
                if cluster is not None:
                    url = f"http://{svc_host(k8s_name(rt), cluster.namespace)}:{PORT}"
    except Exception:  # noqa: BLE001 - the gateway falls back to the configured template
        _log.exception("could not resolve the pool URL of runtime %s", runtime_id)
        return None
    with _urls_lock:
        _urls[runtime_id] = url
    return url


def forget_runtime(runtime_id: str) -> None:
    with _urls_lock:
        _urls.pop(runtime_id, None)
