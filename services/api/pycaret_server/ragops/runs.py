"""Background runs (retrieval evaluation, session judges, simulations): one small worker pool."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.ragops.limits import caps_for
from pycaret_server.ragops.models import RagOpsRun

_log = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
_POOL: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-ragops")
    return _POOL


def session() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()()


def submit(app: Any, run_id: str) -> Any:
    return _pool().submit(execute, app, run_id)


def execute(app: Any, run_id: str) -> None:
    from pycaret_server.ragops import evaluation, sessions

    try:
        with session() as db:
            run = db.get(RagOpsRun, run_id)
            kind = run.kind if run is not None else None
        if kind == "retrieval_eval":
            evaluation.run_retrieval(app, run_id)
        elif kind == "session_judge":
            sessions.run_judge(app, run_id)
        elif kind == "simulation":
            sessions.run_simulation(app, run_id)
        elif kind == "redteam":
            from pycaret_server.ragops import redteam

            redteam.run(app, run_id)
    except Exception:  # noqa: BLE001 - a crash must still end the run
        _log.exception("ragops run %s failed", run_id)
        finish(run_id, "failed", "ragops_run_crashed")


def create(
    db: Session, *, workspace_id: str, user_id: str | None, kind: str, config: dict[str, Any], total: int,
    budget_micro: int, pipeline_id: str | None = None,
) -> RagOpsRun:  # fmt: skip
    caps = caps_for(db, workspace_id)
    active = db.scalar(
        select(func.count()).select_from(RagOpsRun).where(RagOpsRun.workspace_id == workspace_id, RagOpsRun.status.in_(ACTIVE))
    )
    if int(active or 0) >= caps.active_runs:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ragops_run_in_progress",
            "a run is still going: wait for it to finish or cancel it",
            max_active=caps.active_runs,
        )
    run = RagOpsRun(
        workspace_id=workspace_id, pipeline_id=pipeline_id, kind=kind, status="queued", config=config,
        total=total, budget_micro=budget_micro, created_by=user_id,
    )  # fmt: skip
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def budget_micro(db: Session, workspace_id: str, requested_usd: float | None) -> int:
    cap = caps_for(db, workspace_id).judge_budget_usd
    usd = min(float(requested_usd), cap) if requested_usd else min(1.0, cap)
    return int(max(usd, 0.01) * 1_000_000)


def view(r: RagOpsRun, *, detail: bool = True) -> dict[str, Any]:
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "pipeline_id": r.pipeline_id,
        "kind": r.kind,
        "status": r.status,
        "config": r.config,
        "progress": {"done": r.done, "failed": r.failed, "total": r.total},
        "budget_usd": round(r.budget_micro / 1_000_000, 4),
        "spent_usd": round(r.spent_micro / 1_000_000, 6),
        "error_code": r.error_code,
        "result": r.result if detail else ({"metrics": r.result.get("metrics")} if r.result else None),
        "created_by": r.created_by,
        "created_at": r.created_at,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
    }


def status_of(run_id: str) -> str | None:
    with session() as db:
        r = db.get(RagOpsRun, run_id)
        return r.status if r is not None else None


def start(run_id: str) -> dict[str, Any] | None:
    """Claim a queued run; returns its config, ids and budget (``None`` when it is not queued)."""
    with session() as db:
        r = db.get(RagOpsRun, run_id)
        if r is None or r.status != "queued":
            return None
        r.status, r.started_at = "running", datetime.now(UTC)
        db.commit()
        return {
            "config": dict(r.config), "workspace_id": r.workspace_id, "pipeline_id": r.pipeline_id,
            "user_id": r.created_by, "budget": r.budget_micro, "total": r.total,
        }  # fmt: skip


def progress(run_id: str, done: int, failed: int, spent: int) -> None:
    with session() as db:
        r = db.get(RagOpsRun, run_id)
        if r is not None:
            r.done, r.failed, r.spent_micro = done, failed, spent
            db.commit()


def finish(
    run_id: str, state: str, error: str | None = None, result: dict[str, Any] | None = None,
    done: int | None = None, failed: int | None = None, spent: int | None = None,
) -> None:  # fmt: skip
    with session() as db:
        r = db.get(RagOpsRun, run_id)
        if r is None or r.status in ("cancelled",) and state != "cancelled":
            return
        r.status, r.error_code, r.finished_at = state, error, datetime.now(UTC)
        if result is not None:
            r.result = result
        if done is not None:
            r.done = done
        if failed is not None:
            r.failed = failed
        if spent is not None:
            r.spent_micro = spent
        db.commit()


def final_state(done: int, failed: int, stopped: str | None) -> tuple[str, str | None]:
    if stopped == "cancelled":
        return "cancelled", None
    if stopped:
        return ("partial" if done else "failed"), stopped
    if not done:
        return "failed", "ragops_run_no_results"
    return ("partial" if failed else "succeeded"), None


def reap_stale(minutes: float = 120.0) -> int:
    """Runs left ``running`` by a crashed process end as failed."""
    cutoff = datetime.now(UTC) - timedelta(minutes=minutes)
    with session() as db:
        rows = db.scalars(select(RagOpsRun).where(RagOpsRun.status.in_(ACTIVE), RagOpsRun.updated_at < cutoff)).all()
        for r in rows:
            r.status, r.error_code, r.finished_at = "failed", "ragops_run_crashed", datetime.now(UTC)
        db.commit()
        return len(rows)
