"""Measure and price compute: trials (when they end), notebook sessions and deployments (by day).

Rows are written with the price in force at that moment, so changing a price never rewrites
history. Everything is best-effort for the caller: a failure here must never stop a training.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.costs.pricing import Price, cost_micro, resolve_price
from pycaret_server.db import (
    ComputeAgent,
    CostUsage,
    Deployment,
    Experiment,
    Notebook,
    NotebookSession,
    Project,
    ReproRecord,
    Run,
    Trial,
)

_log = logging.getLogger(__name__)

#: A deployment or notebook is accrued back at most this far (a first read of an old install).
BACKFILL_DAYS = 35


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _n_jobs(snapshot: dict[str, Any], cpu_count: float) -> float:
    pp = snapshot.get("plan_params") or {}
    sp = snapshot.get("setup_params") or {}
    n = pp.get("n_jobs", sp.get("n_jobs"))
    if isinstance(n, bool) or not isinstance(n, int) or n == 0:
        return cpu_count
    if n < 0:  # sklearn: -1 = every core, -2 = all but one
        return max(1.0, cpu_count + 1 + n)
    return float(min(n, cpu_count)) if cpu_count else float(n)


def trial_resources(db: Session, trial: Trial, run: Run | None) -> dict[str, float]:
    """Cores, GPUs and memory a trial held: from its hardware record, else the host's."""
    snap = (run.snapshot if run else None) or {}
    rec = db.scalar(
        select(ReproRecord).where(
            ReproRecord.run_id == trial.run_id, ReproRecord.trial_id == trial.id
        )
    )
    hw = (rec.hardware if rec else None) or {}
    if trial.origin == "agent" and not hw and trial.agent_id:
        ag = db.get(ComputeAgent, trial.agent_id)
        info = (ag.info if ag else None) or {}
        hw = {"cpu_count": info.get("cpu_count"), "memory_gb": info.get("ram_gb"),
              "gpu_count": len(info.get("gpus") or [])}
    cpu_count = float(hw.get("cpu_count") or os.cpu_count() or 1)
    cores = _n_jobs(snap, cpu_count)
    uses_gpu = bool((snap.get("setup_params") or {}).get("use_gpu") or (snap.get("plan_params") or {}).get("use_gpu"))
    gpus = 1.0 if uses_gpu and (hw.get("gpu_count") or 0) > 0 else 0.0
    mem = None
    if trial.origin != "agent":
        from pycaret_server.repro.fingerprint import peak_rss_gb

        mem = peak_rss_gb()
    return {"cpu_cores": cores, "gpu_count": gpus, "mem_gb": float(mem) if mem else 0.0}


def _scope(db: Session, run: Run | None, experiment_id: str | None) -> tuple[str | None, str | None]:
    exp = db.get(Experiment, experiment_id) if experiment_id else None
    return (exp.project_id if exp else None), experiment_id


def _upsert(db: Session, row: CostUsage) -> CostUsage:
    """Insert a final row; a trial already priced keeps its first price (history is not rewritten)."""
    existing = db.scalar(
        select(CostUsage).where(
            CostUsage.subject_kind == row.subject_kind,
            CostUsage.subject_id == row.subject_id,
            CostUsage.bucket == row.bucket,
        )
    )
    if existing is not None:
        return existing
    db.add(row)
    db.commit()
    return row


def _row(
    workspace_id: str, *, kind: str, subject_id: str, bucket: str, price: Price,
    started: datetime | None, ended: datetime, seconds: float, cores: float, gpus: float,
    mem_gb: float, source: str, project_id: str | None = None, experiment_id: str | None = None,
    run_id: str | None = None, user_id: str | None = None,
) -> CostUsage:
    hours = max(0.0, seconds) / 3600.0
    cpu_h, gpu_h, mem_h = cores * hours, gpus * hours, mem_gb * hours
    return CostUsage(
        workspace_id=workspace_id, project_id=project_id, experiment_id=experiment_id,
        run_id=run_id, user_id=user_id, subject_kind=kind, subject_id=subject_id, bucket=bucket,
        target=price.target, started_at=started, ended_at=ended, seconds=max(0.0, seconds),
        cpu_cores=cores, gpu_count=gpus, mem_gb=mem_gb, cpu_hours=cpu_h, gpu_hours=gpu_h,
        mem_gb_hours=mem_h,
        cost_micro=cost_micro(price, cpu_hours=cpu_h, gpu_hours=gpu_h, mem_gb_hours=mem_h),
        currency=price.currency, source=source,
    )


def record_trial_usage(db: Session, trial: Trial) -> CostUsage | None:
    """Price a finished trial: its wall time times the cores / GPUs / memory it held."""
    if trial.duration_ms is None and not (trial.started_at and trial.finished_at):
        return None
    seconds = (
        trial.duration_ms / 1000.0
        if trial.duration_ms is not None
        else (_aware(trial.finished_at) - _aware(trial.started_at)).total_seconds()
    )
    run = db.get(Run, trial.run_id) if trial.run_id else None
    target = f"agent:{trial.agent_id}" if trial.origin == "agent" and trial.agent_id else "server"
    price = resolve_price(db, trial.workspace_id, target)
    res = trial_resources(db, trial, run)
    if not res["mem_gb"]:
        res["mem_gb"] = price.default_mem_gb if trial.origin != "agent" else 0.0
    project_id, experiment_id = _scope(db, run, trial.experiment_id)
    ended = _aware(trial.finished_at) or datetime.now(UTC)
    row = _row(
        trial.workspace_id, kind="trial", subject_id=trial.id, bucket="final", price=price,
        started=_aware(trial.started_at), ended=ended, seconds=seconds, cores=res["cpu_cores"],
        gpus=res["gpu_count"], mem_gb=res["mem_gb"],
        source="agent" if trial.origin == "agent" else "worker", project_id=project_id,
        experiment_id=experiment_id, run_id=trial.run_id, user_id=run.created_by if run else None,
    )
    saved = _upsert(db, row)
    try:
        from pycaret_server.costs.budgets import evaluate_budgets

        evaluate_budgets(db, trial.workspace_id)
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.warning("budget evaluation failed", exc_info=True)
    return saved


# ------------------------------------------------------------------ always-on resources


def day_slices(start: datetime, end: datetime) -> list[tuple[str, datetime, datetime]]:
    """Split ``[start, end)`` at UTC midnights: ``(YYYY-MM-DD, from, to)``."""
    start, end = _aware(start), _aware(end)
    if end <= start:
        return []
    out = []
    cur = start
    while cur < end:
        nxt = min(end, (cur + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0))
        out.append((cur.strftime("%Y-%m-%d"), cur, nxt))
        cur = nxt
    return out


def _accrue_interval(
    db: Session, workspace_id: str, *, kind: str, subject_id: str, start: datetime, end: datetime,
    price: Price, source: str, **attrs: Any,
) -> int:
    """Upsert one row per UTC day of ``[start, end)``; returns how many rows were written."""
    n = 0
    floor = datetime.now(UTC) - timedelta(days=BACKFILL_DAYS)
    for bucket, a, b in day_slices(max(_aware(start), floor), end):
        row = _row(
            workspace_id, kind=kind, subject_id=subject_id, bucket=bucket, price=price,
            started=a, ended=b, seconds=(b - a).total_seconds(), cores=price.default_cpu_cores,
            gpus=0.0, mem_gb=price.default_mem_gb, source=source, **attrs,
        )
        existing = db.scalar(
            select(CostUsage).where(
                CostUsage.subject_kind == kind, CostUsage.subject_id == subject_id,
                CostUsage.bucket == bucket,
            )
        )
        # A slice that already reaches ``b`` is final (a closed day) or current: nothing to do.
        if existing is not None and _aware(existing.ended_at) >= b:
            continue
        if existing is None:
            db.add(row)
            db.commit()
        else:
            _overwrite(db, existing, row)
        n += 1
    return n


def _overwrite(db: Session, existing: CostUsage, row: CostUsage) -> None:
    for col in (
        "target", "started_at", "ended_at", "seconds", "cpu_cores", "gpu_count", "mem_gb",
        "cpu_hours", "gpu_hours", "mem_gb_hours", "cost_micro", "currency", "project_id",
        "experiment_id", "user_id",
    ):
        setattr(existing, col, getattr(row, col))
    db.commit()


def accrue_always_on(db: Session, workspace_id: str | None = None, *, now: datetime | None = None) -> dict[str, int]:
    """Price the running time of deployments and notebook sessions up to ``now`` (idempotent)."""
    now = _aware(now) or datetime.now(UTC)
    written = {"deployments": 0, "notebooks": 0}
    prices: dict[tuple[str, str], Price] = {}

    def price_for(ws: str, target: str) -> Price:
        if (ws, target) not in prices:
            prices[(ws, target)] = resolve_price(db, ws, target)
        return prices[(ws, target)]

    dq = select(Deployment).where(Deployment.status == "active")
    if workspace_id:
        dq = dq.where(Deployment.workspace_id == workspace_id)
    for dep in db.scalars(dq):
        start = _aware(dep.live_since) or _aware(dep.created_at)
        project_id = experiment_id = run_id = None
        if dep.trial_id:
            t = db.get(Trial, dep.trial_id)
            if t is not None:
                run_id = t.run_id
                experiment_id = t.experiment_id
                exp = db.get(Experiment, experiment_id) if experiment_id else None
                project_id = exp.project_id if exp else None
        written["deployments"] += _accrue_interval(
            db, dep.workspace_id, kind="deployment", subject_id=dep.id, start=start, end=now,
            price=price_for(dep.workspace_id, "deployment"), source="serving",
            project_id=project_id, experiment_id=experiment_id, run_id=run_id, user_id=dep.created_by,
        )
    sq = select(NotebookSession).where(NotebookSession.started_at.is_not(None))
    if workspace_id:
        sq = sq.where(NotebookSession.workspace_id == workspace_id)
    cutoff = now - timedelta(days=BACKFILL_DAYS)
    for sess in db.scalars(sq):
        end = _aware(sess.stopped_at) or (now if sess.status in ("starting", "running") else None)
        if end is None or end < cutoff:
            continue
        nb = db.get(Notebook, sess.notebook_id)
        written["notebooks"] += _accrue_interval(
            db, sess.workspace_id, kind="notebook", subject_id=sess.id, start=_aware(sess.started_at),
            end=min(end, now), price=price_for(sess.workspace_id, "notebook"), source="serving",
            project_id=nb.project_id if nb else None, user_id=sess.user_id,
        )
    return written
