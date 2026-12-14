"""Managed compute: Kubernetes cluster connections, compute pools, nodes, project quotas.

  GET    /workspaces/{ws}/compute                               any member: clusters, pools, caps
  POST   /workspaces/{ws}/compute/clusters                      admin (kubeconfig stored encrypted)
  PATCH  /workspaces/{ws}/compute/clusters/{id}                 admin
  DELETE /workspaces/{ws}/compute/clusters/{id}                 admin (409 while pools use it)
  POST   /workspaces/{ws}/compute/clusters/{id}/check           admin: reach it, check permissions
  GET    /workspaces/{ws}/compute/pools                         any member
  POST   /workspaces/{ws}/compute/pools                         admin
  PATCH  /workspaces/{ws}/compute/pools/{id}                    admin
  DELETE /workspaces/{ws}/compute/pools/{id}                    admin (409 while nodes run work)
  GET    /workspaces/{ws}/compute/pools/{id}/nodes              any member
  GET    /workspaces/{ws}/compute/pools/{id}/queue              any member: work waiting, and why
  POST   /workspaces/{ws}/compute/pools/{id}/scale-down         admin: stop idle nodes now
  GET    /workspaces/{ws}/compute/pools/{id}/manifest           admin: the node Job, token redacted
  GET    /workspaces/{ws}/compute/usage                         any member: quotas + usage per project
  GET    /projects/{p}/compute-quota                            project viewer
  PUT    /projects/{p}/compute-quota                            workspace admin
  DELETE /projects/{p}/compute-quota                            workspace admin (back to defaults)
  PUT    /workspaces/{ws}/compute/serving/{runtime}             admin: run a serving runtime on a pool
  DELETE /workspaces/{ws}/compute/serving/{runtime}             admin: remove it from the pool
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.compute import manifests as mf
from pycaret_server.compute import quotas as qt
from pycaret_server.compute import scaler
from pycaret_server.compute import service as svc
from pycaret_server.compute.models import NODE_ACTIVE, ComputeCluster, ComputePool, ComputePoolNode
from pycaret_server.config import get_settings
from pycaret_server.db import Project, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["managed-compute"])
DbDep = Annotated[Session, Depends(get_db)]


class ClusterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=64)
    #: ``in_cluster`` (the server's own service account, when allowed) or ``kubeconfig``.
    kind: Literal["in_cluster", "kubeconfig"] | None = None
    #: A kubeconfig with a token or client certificate (no exec / auth plugins, no file paths).
    kubeconfig: str | None = Field(default=None, max_length=262_144)
    context: str | None = Field(default=None, max_length=128)
    namespace: str | None = Field(default=None, max_length=63)


class PoolBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cluster_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=64)
    purposes: list[Literal["training", "automl", "notebooks", "serving"]] | None = None
    image: str | None = Field(default=None, max_length=255)
    cpu: float | None = None
    memory_gb: float | None = None
    gpu_count: int | None = None
    gpu_type: str | None = Field(default=None, max_length=64)
    gpu_resource: str | None = Field(default=None, max_length=128)
    node_selector: dict[str, str] | None = None
    tolerations: list[dict[str, Any]] | None = None
    spot: bool | None = None
    spot_provider: Literal["gke", "eks", "aks", "generic"] | None = None
    priority_class: str | None = Field(default=None, max_length=63)
    min_nodes: int | None = None
    max_nodes: int | None = None
    idle_seconds: int | None = None
    grace_seconds: int | None = None
    max_queue_seconds: int | None = None
    price_per_hour: float | None = None
    enabled: bool | None = None


class QuotaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    priority: Literal["low", "normal", "high"] = "normal"
    max_cpu: float | None = None
    max_memory_gb: float | None = None
    max_gpus: int | None = None
    max_concurrent_jobs: int | None = None
    trial_cpu: int | None = None
    trial_memory_gb: float | None = None
    max_concurrent_trials: int | None = None


class ServingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pool_id: str = Field(min_length=1, max_length=36)


def _cluster(db: Session, ws: str, cid: str) -> ComputeCluster:
    return svc.get_cluster(db, cid, ws)


def _pool(db: Session, ws: str, pid: str) -> ComputePool:
    return svc.get_pool(db, pid, ws)


def _pool_counts(db: Session, ws: str) -> dict[str, int]:
    return dict(db.execute(select(ComputePool.cluster_id, func.count()).where(ComputePool.workspace_id == ws)
                           .group_by(ComputePool.cluster_id)).all())


@router.get("/workspaces/{workspace_id}/compute")
def overview(workspace_id: str, user: CurrentUser, db: DbDep) -> dict:
    """Clusters, pools, the workspace's caps and what the server allows (in-cluster access)."""
    _require_access(user, db, workspace_id)
    s = get_settings()
    counts = _pool_counts(db, workspace_id)
    clusters = db.scalars(select(ComputeCluster).where(ComputeCluster.workspace_id == workspace_id)
                          .order_by(ComputeCluster.created_at)).all()
    pools = db.scalars(select(ComputePool).where(ComputePool.workspace_id == workspace_id)
                       .order_by(ComputePool.created_at)).all()
    return {
        "clusters": [svc.cluster_view(c, counts.get(c.id, 0)) for c in clusters],
        "pools": [svc.pool_view(db, p) for p in pools],
        "limits": {k: svc.cap(db, workspace_id, k) for k in
                   ("max_compute_clusters", "max_compute_pools", "max_pool_nodes", "max_pool_gpus")},
        "server": {
            "in_cluster_allowed": bool(s.k8s_allow_in_cluster),
            "api_url_configured": bool(s.k8s_agent_url or s.public_base_url),
            "notebook_runtime": s.notebook_server_runtime,
            "spot_providers": sorted(mf.SPOT_PRESETS),
        },
    }


# ------------------------------------------------------------------ clusters


@router.post("/workspaces/{workspace_id}/compute/clusters", status_code=status.HTTP_201_CREATED)
def create_cluster(workspace_id: str, body: ClusterBody, user: CurrentUser, db: DbDep) -> dict:
    """Connect a Kubernetes cluster. The kubeconfig is checked, then stored encrypted; never returned."""
    _require_admin(user, db, workspace_id)
    row = svc.create_cluster(db, user, workspace_id, body.model_dump(exclude_unset=True))
    return svc.cluster_view(row)


@router.patch("/workspaces/{workspace_id}/compute/clusters/{cluster_id}")
def update_cluster(workspace_id: str, cluster_id: str, body: ClusterBody, user: CurrentUser, db: DbDep) -> dict:
    _require_admin(user, db, workspace_id)
    row = svc.update_cluster(db, user, _cluster(db, workspace_id, cluster_id), body.model_dump(exclude_unset=True))
    return svc.cluster_view(row, _pool_counts(db, workspace_id).get(row.id, 0))


@router.delete("/workspaces/{workspace_id}/compute/clusters/{cluster_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cluster(workspace_id: str, cluster_id: str, user: CurrentUser, db: DbDep) -> None:
    _require_admin(user, db, workspace_id)
    svc.delete_cluster(db, user, _cluster(db, workspace_id, cluster_id))


@router.post("/workspaces/{workspace_id}/compute/clusters/{cluster_id}/check")
def check_cluster(workspace_id: str, cluster_id: str, user: CurrentUser, db: DbDep) -> dict:
    """Reach the cluster, read its version and check the permissions the executor needs."""
    _require_admin(user, db, workspace_id)
    return svc.check_cluster(db, _cluster(db, workspace_id, cluster_id))


# ------------------------------------------------------------------ pools


@router.get("/workspaces/{workspace_id}/compute/pools")
def list_pools(workspace_id: str, user: CurrentUser, db: DbDep) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(select(ComputePool).where(ComputePool.workspace_id == workspace_id)
                      .order_by(ComputePool.created_at)).all()
    return [svc.pool_view(db, p) for p in rows]


@router.post("/workspaces/{workspace_id}/compute/pools", status_code=status.HTTP_201_CREATED)
def create_pool(workspace_id: str, body: PoolBody, user: CurrentUser, db: DbDep) -> dict:
    """A pool of nodes the platform launches on demand (``min_nodes=0`` scales to zero)."""
    _require_admin(user, db, workspace_id)
    return svc.pool_view(db, svc.create_pool(db, user, workspace_id, body.model_dump(exclude_unset=True)))


@router.patch("/workspaces/{workspace_id}/compute/pools/{pool_id}")
def update_pool(workspace_id: str, pool_id: str, body: PoolBody, user: CurrentUser, db: DbDep) -> dict:
    _require_admin(user, db, workspace_id)
    row = svc.update_pool(db, user, _pool(db, workspace_id, pool_id), body.model_dump(exclude_unset=True))
    return svc.pool_view(db, row)


@router.delete("/workspaces/{workspace_id}/compute/pools/{pool_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pool(workspace_id: str, pool_id: str, user: CurrentUser, db: DbDep) -> None:
    _require_admin(user, db, workspace_id)
    svc.delete_pool(db, user, _pool(db, workspace_id, pool_id))


@router.get("/workspaces/{workspace_id}/compute/pools/{pool_id}/nodes")
def list_nodes(workspace_id: str, pool_id: str, user: CurrentUser, db: DbDep, include_stopped: bool = False) -> list[dict]:
    """The pool's nodes (active ones; ``include_stopped`` adds the last 50 that ended)."""
    _require_access(user, db, workspace_id)
    pool = _pool(db, workspace_id, pool_id)
    rows = list(scaler.active_nodes(db, pool.id))
    if include_stopped:
        rows += list(db.scalars(select(ComputePoolNode).where(
            ComputePoolNode.pool_id == pool.id, ComputePoolNode.status.not_in(NODE_ACTIVE))
            .order_by(ComputePoolNode.created_at.desc()).limit(50)).all())
    return [svc.node_view(n) for n in rows]


@router.get("/workspaces/{workspace_id}/compute/pools/{pool_id}/queue")
def pool_queue(workspace_id: str, pool_id: str, user: CurrentUser, db: DbDep) -> list[dict]:
    """Work waiting for a node of the pool, in arrival order, with the reason it waits."""
    _require_access(user, db, workspace_id)
    pool = _pool(db, workspace_id, pool_id)
    out = []
    names: dict[str, str] = {}
    for j in scaler.pool_jobs(db, pool.id):
        r = scaler.rr(j)
        pid = r.get("project_id")
        if pid and pid not in names:
            p = db.get(Project, pid)
            names[pid] = p.name if p is not None else ""
        out.append({
            "job_id": j.id, "kind": j.kind, "created_at": j.created_at, "project_id": pid,
            "project_name": names.get(pid or "", None), "priority": qt.priority_of(db, pid),
            "wait": r.get("wait"), "gang_size": int(r.get("gang_size") or 1),
            "training_job_id": (j.payload or {}).get("training_job_id"),
            "run_id": j.run_id,
        })
    return out


@router.post("/workspaces/{workspace_id}/compute/pools/{pool_id}/scale-down")
def scale_down(workspace_id: str, pool_id: str, user: CurrentUser, db: DbDep) -> dict:
    """Stop the pool's idle nodes now (down to ``min_nodes``)."""
    _require_admin(user, db, workspace_id)
    return {"stopped": scaler.scale_down_now(db, _pool(db, workspace_id, pool_id))}


@router.get("/workspaces/{workspace_id}/compute/pools/{pool_id}/manifest")
def pool_manifest(workspace_id: str, pool_id: str, user: CurrentUser, db: DbDep) -> dict:
    """What a node of the pool looks like in Kubernetes (Secret + Job), the token redacted."""
    _require_admin(user, db, workspace_id)
    pool = _pool(db, workspace_id, pool_id)
    objs = mf.pool_node(pool, node_id="preview", name=mf.dns_name("mlfa", pool.id[:8], suffix="preview"),
                        image=scaler._image(pool), api_url=scaler._api_url() or "https://mymlflow.example",
                        idle_exit_seconds=max(60, int(pool.idle_seconds) + 120))
    return {"objects": mf.redacted(objs)}


# ------------------------------------------------------------------ quotas and usage


@router.get("/workspaces/{workspace_id}/compute/usage")
def usage(workspace_id: str, user: CurrentUser, db: DbDep) -> dict:
    """Per project: its quota (priority, limits), what it holds now and what waits."""
    _require_access(user, db, workspace_id)
    return qt.workspace_usage(db, workspace_id)


def _project(db: Session, user: Any, project_id: str, *, admin: bool) -> Project:
    from pycaret_server.api.project_access import require_project_role

    project = require_project_role(db, user, project_id, "viewer")
    if admin:
        _require_admin(user, db, project.workspace_id)
    return project


@router.get("/projects/{project_id}/compute-quota")
def get_quota(project_id: str, user: CurrentUser, db: DbDep) -> dict:
    project = _project(db, user, project_id, admin=False)
    view = qt.quota_view(qt.get_quota(db, project.id), project.id)
    u = qt.pool_usage(db, project.id)
    view["usage"] = {"cpu": u.cpu, "memory_gb": u.memory_gb, "gpus": u.gpus, "jobs": u.jobs, "nodes": u.nodes,
                     "local_trials": qt.running_trials(db, project.id)}
    return view


@router.put("/projects/{project_id}/compute-quota")
def put_quota(project_id: str, body: QuotaBody, user: CurrentUser, db: DbDep) -> dict:
    """Priority and limits of the project on compute pools, and per trial on this server's workers."""
    project = _project(db, user, project_id, admin=True)
    row = qt.put_quota(db, user, project, body.model_dump())
    return qt.quota_view(row, project.id)


@router.delete("/projects/{project_id}/compute-quota", status_code=status.HTTP_204_NO_CONTENT)
def delete_quota(project_id: str, user: CurrentUser, db: DbDep) -> None:
    project = _project(db, user, project_id, admin=True)
    qt.delete_quota(db, user, project)


# ------------------------------------------------------------------ serving runtimes on a pool


def _runtime(db: Session, ws: str, runtime_id: str) -> Any:
    from pycaret_server.serving_ops.models import ServingRuntime

    rt = db.get(ServingRuntime, runtime_id)
    if rt is None or rt.workspace_id != ws:
        raise ApiError(status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found")
    return rt


@router.put("/workspaces/{workspace_id}/compute/serving/{runtime_id}")
def deploy_serving(workspace_id: str, runtime_id: str, body: ServingBody, user: CurrentUser, db: DbDep) -> dict:
    """Run the serving runtime on a pool of the workspace (Deployment + Service + HPA)."""
    from pycaret_server.compute import workloads

    _require_admin(user, db, workspace_id)
    rt = _runtime(db, workspace_id, runtime_id)
    pool = svc.usable_pool(db, workspace_id, body.pool_id, "serving")
    rt.compute_pool_id = pool.id
    db.flush()
    out = workloads.deploy_runtime(db, rt)
    svc._audit(db, workspace_id, user.id, "compute.serving.deploy", "serving_runtime", rt.id, {"pool_id": pool.id})
    db.commit()
    return out


@router.delete("/workspaces/{workspace_id}/compute/serving/{runtime_id}", status_code=status.HTTP_204_NO_CONTENT)
def undeploy_serving(workspace_id: str, runtime_id: str, user: CurrentUser, db: DbDep) -> None:
    from pycaret_server.compute import workloads

    _require_admin(user, db, workspace_id)
    rt = _runtime(db, workspace_id, runtime_id)
    workloads.undeploy_runtime(db, rt)
    rt.compute_pool_id = None
    svc._audit(db, workspace_id, user.id, "compute.serving.undeploy", "serving_runtime", rt.id, None)
    db.commit()
    workloads.forget_runtime(rt.id)

