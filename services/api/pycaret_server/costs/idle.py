"""Idle-resource report: deployments nobody calls, notebooks nobody uses."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.costs.pricing import cost_micro, resolve_price
from pycaret_server.db import CostUsage, Deployment, Notebook, NotebookSession

DEFAULT_DEPLOYMENT_IDLE_DAYS = 7
DEFAULT_NOTEBOOK_IDLE_HOURS = 2.0
HOURS_PER_MONTH = 730.0


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=UTC))


def _spent(db: Session, kind: str, subject_id: str, since: datetime) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(CostUsage.cost_micro), 0)).where(
                CostUsage.subject_kind == kind,
                CostUsage.subject_id == subject_id,
                CostUsage.ended_at >= since,
            )
        )
        or 0
    )


def idle_report(
    db: Session,
    workspace_id: str,
    *,
    deployment_days: int = DEFAULT_DEPLOYMENT_IDLE_DAYS,
    notebook_hours: float = DEFAULT_NOTEBOOK_IDLE_HOURS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Active deployments with no traffic for ``deployment_days`` and notebooks idle ``notebook_hours``.

    Each row says how much the idle time already cost and what leaving it on costs per month.
    """
    now = _aware(now) or datetime.now(UTC)
    d_cut = now - timedelta(days=deployment_days)
    deployments: list[dict[str, Any]] = []
    dprice = resolve_price(db, workspace_id, "deployment")
    monthly = cost_micro(
        dprice, cpu_hours=dprice.default_cpu_cores * HOURS_PER_MONTH, gpu_hours=0,
        mem_gb_hours=dprice.default_mem_gb * HOURS_PER_MONTH,
    )
    for dep in db.scalars(
        select(Deployment).where(Deployment.workspace_id == workspace_id, Deployment.status == "active")
    ):
        last = _aware(dep.last_inference_at)
        since = _aware(dep.live_since) or _aware(dep.created_at)
        if since > d_cut:  # too young to judge
            continue
        if last is not None and last > d_cut:
            continue
        idle_since = last or since
        deployments.append(
            {
                "id": dep.id,
                "endpoint_slug": dep.endpoint_slug,
                "last_inference_at": last,
                "inference_count": dep.inference_count,
                "idle_days": round((now - idle_since).total_seconds() / 86400, 1),
                "cost_while_idle": _spent(db, "deployment", dep.id, idle_since) / 1e6,
                "monthly_cost": monthly / 1e6,
                "currency": dprice.currency,
            }
        )
    n_cut = now - timedelta(hours=notebook_hours)
    nprice = resolve_price(db, workspace_id, "notebook")
    n_monthly = cost_micro(
        nprice, cpu_hours=nprice.default_cpu_cores * HOURS_PER_MONTH, gpu_hours=0,
        mem_gb_hours=nprice.default_mem_gb * HOURS_PER_MONTH,
    )
    notebooks: list[dict[str, Any]] = []
    for sess in db.scalars(
        select(NotebookSession).where(
            NotebookSession.workspace_id == workspace_id,
            NotebookSession.status.in_(("starting", "running")),
        )
    ):
        active = _aware(sess.last_active_at) or _aware(sess.started_at) or _aware(sess.created_at)
        if active > n_cut:
            continue
        nb = db.get(Notebook, sess.notebook_id)
        notebooks.append(
            {
                "id": sess.id,
                "notebook_id": sess.notebook_id,
                "name": nb.name if nb else None,
                "user_id": sess.user_id,
                "last_active_at": _aware(sess.last_active_at),
                "idle_hours": round((now - active).total_seconds() / 3600, 1),
                "cost_while_idle": _spent(db, "notebook", sess.id, active) / 1e6,
                "monthly_cost": n_monthly / 1e6,
                "currency": nprice.currency,
            }
        )
    deployments.sort(key=lambda r: -r["idle_days"])
    notebooks.sort(key=lambda r: -r["idle_hours"])
    return {
        "deployment_idle_days": deployment_days,
        "notebook_idle_hours": notebook_hours,
        "deployments": deployments,
        "notebooks": notebooks,
        "potential_monthly_saving": round(
            sum(r["monthly_cost"] for r in deployments) + sum(r["monthly_cost"] for r in notebooks), 6
        ),
    }
