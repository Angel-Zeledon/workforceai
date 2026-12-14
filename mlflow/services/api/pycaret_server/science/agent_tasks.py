"""Sweep points on the user's own compute agents (``/agent/science/*``).

An agent that advertises ``frameworks.science_v1`` claims one point of an ``agents`` sweep of its
workspace with a lease, runs the same bounded child on its machine and posts back the metrics
(data only: numbers). An agent that goes silent loses the lease and the point is leased again.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.science import sweeps
from pycaret_server.science.models import ScienceSweep, ScienceSweepPoint

SCIENCE_V1 = "science_v1"
MAX_ATTEMPTS = 3


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "science_not_found", "task not found", what="task")


def speaks_science(db: Session, agent_id: str) -> bool:
    from pycaret_server.db import ComputeAgent

    row = db.get(ComputeAgent, agent_id)
    return bool(((row.info or {}).get("frameworks") or {}).get(SCIENCE_V1)) if row is not None else False


def claim_next(db: Session, agent: Any) -> dict[str, Any] | None:
    if not speaks_science(db, agent.id):
        raise ApiError(status.HTTP_409_CONFLICT, "science_unsupported", "this agent does not support science tasks; update it",
                       detail="This agent does not support science tasks; update it.",
                       detail_es="Este agente no admite tareas de ciencia; actualízalo.")
    lease = get_settings().science_sweep_lease_seconds
    now = _now()
    sweep_ids = db.scalars(
        select(ScienceSweep.id).where(
            ScienceSweep.workspace_id == agent.workspace_id, ScienceSweep.backend == "agents",
            ScienceSweep.status.in_(("queued", "running")), ScienceSweep.cancel_requested.is_(False),
        )
    ).all()
    if not sweep_ids:
        return None
    cands = db.scalars(
        select(ScienceSweepPoint)
        .where(
            ScienceSweepPoint.sweep_id.in_(sweep_ids),
            or_(ScienceSweepPoint.status == "queued",
                (ScienceSweepPoint.status == "running") & (ScienceSweepPoint.lease_expires_at < now)),
        )
        .order_by(ScienceSweepPoint.created_at, ScienceSweepPoint.idx)
        .limit(5)
    ).all()
    for p in cands:
        if p.attempts >= MAX_ATTEMPTS:
            sweeps.finish_point(db, p, metrics=None, error={"code": "science_tool_failed", "detail": "no agent finished this point", "detail_es": "ningún agente terminó este punto"})
            continue
        res = db.execute(
            update(ScienceSweepPoint)
            .where(ScienceSweepPoint.id == p.id, ScienceSweepPoint.status == p.status, ScienceSweepPoint.attempts == p.attempts)
            .values(status="running", attempts=p.attempts + 1, runner=f"agent:{agent.name}"[:80], agent_id=agent.id,
                    lease_expires_at=now + timedelta(seconds=lease))
        )
        db.commit()
        if res.rowcount:
            db.refresh(p)
            sw = db.get(ScienceSweep, p.sweep_id)
            if sw is not None and sw.status == "queued":
                sw.status = "running"
                db.commit()
            assert sw is not None
            from pycaret_server.science.service import seconds_cap

            return {
                "task_id": p.id, "sweep_id": sw.id, "index": p.idx, "tool": sw.tool,
                "params": sweeps.point_params(sw, p), "seconds": seconds_cap(db, sw.workspace_id),
                "lease_seconds": lease, "heartbeat_interval_seconds": max(5, lease // 6),
            }
    return None


def _mine(db: Session, agent: Any, task_id: str) -> ScienceSweepPoint:
    p = db.get(ScienceSweepPoint, task_id)
    sw = db.get(ScienceSweep, p.sweep_id) if p is not None else None
    if p is None or sw is None or sw.workspace_id != agent.workspace_id or p.agent_id != agent.id:
        raise _not_found()
    return p


def heartbeat(db: Session, agent: Any, task_id: str) -> dict[str, Any]:
    p = _mine(db, agent, task_id)
    sw = db.get(ScienceSweep, p.sweep_id)
    if p.status != "running" or (sw is not None and sw.cancel_requested):
        return {"cancel": True}
    p.lease_expires_at = _now() + timedelta(seconds=get_settings().science_sweep_lease_seconds)
    db.commit()
    return {"cancel": False}


def accept_result(db: Session, agent: Any, task_id: str, metrics: dict[str, Any]) -> dict[str, Any]:
    p = _mine(db, agent, task_id)
    if p.status == "running":
        sweeps.finish_point(db, p, metrics=metrics, error=None)
    return {"status": p.status}


def fail(db: Session, agent: Any, task_id: str, code: str, detail: str, detail_es: str) -> dict[str, Any]:
    p = _mine(db, agent, task_id)
    if p.status == "running":
        sweeps.finish_point(db, p, metrics=None, error={"code": code[:40], "detail": detail[:400], "detail_es": detail_es[:400]})
    return {"status": p.status}
