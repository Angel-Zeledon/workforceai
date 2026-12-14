"""Per-project compute quotas: priority, CPU / memory / GPU / concurrency limits, usage.

A project without a row has normal priority and no project limit (workspace caps still
apply). The pool scaler reads :func:`admits` before it starts a gang; the local worker
reads :func:`trial_limits_for_project` before a trial runs (``trial_limits``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.compute.models import NODE_ACTIVE, ComputePoolNode, ProjectComputeQuota
from pycaret_server.errors import ApiError

PRIORITIES = ("low", "normal", "high")
PRIORITY_RANK = {"low": 0, "normal": 1, "high": 2}


@dataclass(frozen=True)
class Usage:
    cpu: float = 0.0
    memory_gb: float = 0.0
    gpus: int = 0
    jobs: int = 0
    nodes: int = 0


@dataclass(frozen=True)
class Need:
    cpu: float
    memory_gb: float
    gpus: int
    nodes: int = 1


def get_quota(db: Session, project_id: str) -> ProjectComputeQuota | None:
    return db.scalar(select(ProjectComputeQuota).where(ProjectComputeQuota.project_id == project_id))


def priority_of(db: Session, project_id: str | None, cache: dict[str, str] | None = None) -> str:
    if not project_id:
        return "normal"
    if cache is not None and project_id in cache:
        return cache[project_id]
    q = get_quota(db, project_id)
    p = q.priority if q is not None else "normal"
    if cache is not None:
        cache[project_id] = p
    return p


def _invalid(field: str, reason: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "compute_quota_invalid",
                    f"the quota is not valid: {reason}", field=field, reason=reason)


def _opt(body: dict[str, Any], key: str, lo: float, hi: float, *, whole: bool = False) -> Any:
    v = body.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise _invalid(key, f"{key} must be a number or empty")
    if whole and int(v) != v:
        raise _invalid(key, f"{key} must be a whole number")
    if not lo <= float(v) <= hi:
        raise _invalid(key, f"{key} must be between {lo:g} and {hi:g}")
    return int(v) if whole else float(v)


def put_quota(db: Session, user: Any, project: Any, body: dict[str, Any]) -> ProjectComputeQuota:
    prio = body.get("priority") or "normal"
    if prio not in PRIORITIES:
        raise _invalid("priority", "priority is low, normal or high")
    row = get_quota(db, project.id)
    if row is None:
        row = ProjectComputeQuota(project_id=project.id, workspace_id=project.workspace_id)
        db.add(row)
    row.priority = prio
    row.max_cpu = _opt(body, "max_cpu", 0.1, 100_000)
    row.max_memory_gb = _opt(body, "max_memory_gb", 0.25, 1_000_000)
    row.max_gpus = _opt(body, "max_gpus", 0, 10_000, whole=True)
    row.max_concurrent_jobs = _opt(body, "max_concurrent_jobs", 0, 10_000, whole=True)
    row.trial_cpu = _opt(body, "trial_cpu", 1, 1024, whole=True)
    row.trial_memory_gb = _opt(body, "trial_memory_gb", 0.25, 4096)
    row.max_concurrent_trials = _opt(body, "max_concurrent_trials", 1, 10_000, whole=True)
    row.updated_by = getattr(user, "id", None)
    from pycaret_server.compute.service import _audit

    _audit(db, project.workspace_id, getattr(user, "id", None), "compute.quota.set", "project", project.id,
           {"priority": prio})
    db.commit()
    db.refresh(row)
    return row


def delete_quota(db: Session, user: Any, project: Any) -> None:
    row = get_quota(db, project.id)
    if row is not None:
        from pycaret_server.compute.service import _audit

        _audit(db, project.workspace_id, getattr(user, "id", None), "compute.quota.delete", "project",
               project.id, None)
        db.delete(row)
        db.commit()


def quota_view(row: ProjectComputeQuota | None, project_id: str) -> dict[str, Any]:
    if row is None:
        return {"project_id": project_id, "priority": "normal", "max_cpu": None, "max_memory_gb": None,
                "max_gpus": None, "max_concurrent_jobs": None, "trial_cpu": None, "trial_memory_gb": None,
                "max_concurrent_trials": None, "is_default": True}
    return {"project_id": project_id, "priority": row.priority, "max_cpu": row.max_cpu,
            "max_memory_gb": row.max_memory_gb, "max_gpus": row.max_gpus,
            "max_concurrent_jobs": row.max_concurrent_jobs, "trial_cpu": row.trial_cpu,
            "trial_memory_gb": row.trial_memory_gb, "max_concurrent_trials": row.max_concurrent_trials,
            "is_default": False}


# ------------------------------------------------------------------- usage


def pool_usage(db: Session, project_id: str) -> Usage:
    """What the project's busy pool nodes hold now (CPU, memory, GPUs, distinct jobs)."""
    from pycaret_server.db import Job

    nodes = db.scalars(select(ComputePoolNode).where(
        ComputePoolNode.project_id == project_id, ComputePoolNode.status.in_(NODE_ACTIVE),
        ComputePoolNode.job_id.is_not(None),
    )).all()
    keys: set[str] = set()
    for n in nodes:
        j = db.get(Job, n.job_id) if n.job_id else None
        keys.add(str((j.correlation_id if j is not None else None) or n.job_id))
    return Usage(
        cpu=round(sum(n.cpu for n in nodes), 3),
        memory_gb=round(sum(n.memory_gb for n in nodes), 3),
        gpus=int(sum(n.gpu_count for n in nodes)),
        jobs=len(keys),
        nodes=len(nodes),
    )


def admits(quota: ProjectComputeQuota | None, used: Usage, need: Need) -> str | None:
    """``None`` when ``need`` fits the project's quota on top of ``used``; else the limit hit."""
    if quota is None:
        return None
    if quota.max_cpu is not None and used.cpu + need.cpu * need.nodes > quota.max_cpu + 1e-9:
        return "cpu"
    if quota.max_memory_gb is not None and used.memory_gb + need.memory_gb * need.nodes > quota.max_memory_gb + 1e-9:
        return "memory"
    if quota.max_gpus is not None and used.gpus + need.gpus * need.nodes > quota.max_gpus:
        return "gpus"
    if quota.max_concurrent_jobs is not None and used.jobs + 1 > quota.max_concurrent_jobs:
        return "jobs"
    return None


def running_trials(db: Session, project_id: str) -> int:
    """Trials of the project training now on this installation's workers (not on agents)."""
    from pycaret_server.db import Experiment, Trial

    return int(db.scalar(
        select(func.count()).select_from(Trial).join(Experiment, Experiment.id == Trial.experiment_id).where(
            Experiment.project_id == project_id, Trial.status == "running", Trial.agent_id.is_(None),
        )
    ) or 0)


def gpu_hours_this_month(db: Session, project_id: str) -> float:
    from pycaret_server.db import TrainingJob

    now = datetime.now(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    secs = db.scalar(select(func.coalesce(func.sum(TrainingJob.gpu_seconds), 0.0)).where(
        TrainingJob.project_id == project_id, TrainingJob.created_at >= start))
    return round(float(secs or 0.0) / 3600.0, 2)


def workspace_usage(db: Session, ws_id: str) -> dict[str, Any]:
    """Per project: quota, what pool nodes hold, trials running locally, queued pool work."""
    from pycaret_server.compute.service import cap
    from pycaret_server.db import Job, Project

    projects = db.scalars(select(Project).where(Project.workspace_id == ws_id).order_by(Project.name)).all()
    queued_by_project: dict[str, int] = {}
    for j in db.scalars(select(Job).where(Job.queue == "pool", Job.status == "queued", Job.agent_id.is_(None))).all():
        rr = j.requested_resources or {}
        if rr.get("workspace_id") == ws_id and rr.get("project_id"):
            queued_by_project[rr["project_id"]] = queued_by_project.get(rr["project_id"], 0) + 1
    rows = []
    for p in projects:
        u = pool_usage(db, p.id)
        rows.append({
            "project_id": p.id, "project_name": p.name,
            "quota": quota_view(get_quota(db, p.id), p.id),
            "usage": {"cpu": u.cpu, "memory_gb": u.memory_gb, "gpus": u.gpus, "jobs": u.jobs, "nodes": u.nodes,
                      "local_trials": running_trials(db, p.id), "gpu_hours_month": gpu_hours_this_month(db, p.id)},
            "queued": queued_by_project.get(p.id, 0),
        })
    nodes = int(db.scalar(select(func.count()).select_from(ComputePoolNode).where(
        ComputePoolNode.workspace_id == ws_id, ComputePoolNode.status.in_(NODE_ACTIVE))) or 0)
    return {"workspace_id": ws_id, "projects": rows, "nodes_active": nodes,
            "max_pool_nodes": cap(db, ws_id, "max_pool_nodes")}
