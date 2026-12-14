"""Automatic feature engineering jobs: create, run, cancel, read, keep.

A search is a ``jobs`` row of kind ``autofe`` (no table of its own). The row's
``payload`` carries the request, the progress and, when done, the result; its
``correlation_id`` is the workspace id so "one at a time per workspace" is one
query. Cancelling sets ``status='cancelled'``; the running search reads that
between candidates and folds and stops.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, Job
from pycaret_server.db.session import get_session
from pycaret_server.errors import coded_params
from pycaret_server.safe_json import finite

_log = logging.getLogger(__name__)

JOB_KIND = "autofe"
ACTIVE = ("queued", "running")
_executor: ThreadPoolExecutor | None = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-autofe")
    return _executor


# ----------------------------------------------------------------- limits


def default_limits() -> dict[str, Any]:
    s = get_settings()
    return {
        "sample_rows": s.autofe_sample_rows,
        "max_sample_rows": s.autofe_max_sample_rows,
        "max_candidates": s.autofe_max_candidates,
        "max_candidates_hard": 60,
        "time_budget_seconds": s.autofe_time_seconds,
        "max_time_budget_seconds": s.autofe_max_time_seconds,
        "max_cells": s.autofe_max_cells,
        "max_columns": s.autofe_max_columns,
        "min_rows": 100,
    }


def resolve_limits(
    body: dict[str, Any], plan_trial_seconds: float | None
) -> dict[str, Any]:
    """The limits one job runs with: the request, clamped to the caps and the plan."""
    s = get_settings()
    rows = int(body.get("sample_rows") or s.autofe_sample_rows)
    cands = int(body.get("max_candidates") or s.autofe_max_candidates)
    secs = float(body.get("time_budget_seconds") or s.autofe_time_seconds)
    cap = float(s.autofe_max_time_seconds)
    if plan_trial_seconds:
        cap = min(cap, float(plan_trial_seconds))
    return {
        "sample_rows": max(100, min(rows, s.autofe_max_sample_rows)),
        "max_candidates": max(1, min(cands, s.autofe_max_candidates, 60)),
        "time_budget_seconds": max(5.0, min(secs, cap)),
        "max_cells": s.autofe_max_cells,
        "max_columns": s.autofe_max_columns,
    }


# ------------------------------------------------------------------ rows


def active_job(db: Session, workspace_id: str) -> Job | None:
    """A queued or running search of the workspace that is not stale."""
    from pycaret_server.billing import plans

    cutoff = plans._fresh_cutoff()  # noqa: SLF001
    return db.scalars(
        select(Job)
        .where(
            Job.kind == JOB_KIND,
            Job.correlation_id == workspace_id,
            Job.status.in_(ACTIVE),
            Job.updated_at >= cutoff,
        )
        .limit(1)
    ).first()


def new_job(db: Session, payload: dict[str, Any]) -> Job:
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload=payload,
        max_attempts=1,
        correlation_id=payload["workspace_id"],
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def submit(job_id: str) -> None:
    """Redis queue when configured, else the in-process pool."""
    settings = get_settings()
    if settings.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    _get_executor().submit(_run_inprocess, job_id)


def _run_inprocess(job_id: str) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None or job.status != "queued":
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        job.attempts += 1
        session.commit()
        try:
            handle_job(job, session)
            final, error = "succeeded", None
        except Exception as exc:  # noqa: BLE001
            final, error = "failed", f"{type(exc).__name__}: {exc}"
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status != "cancelled")
            .values(status=final, error=error, finished_at=datetime.now(UTC))
            .execution_options(synchronize_session=False)
        )
        session.commit()
    finally:
        session.close()


# -------------------------------------------------------------- execution


def _clean(value: Any) -> Any:
    import numpy as np

    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, np.generic):
        return _clean(value.item())
    return finite(value)


def _save(session: Session, job: Job, **changes: Any) -> None:
    job.payload = {**(job.payload or {}), **changes}
    session.commit()


CHUNK_ROWS = 50_000


def reservoir_sample(chunks: Any, keep: int, seed: int) -> tuple[Any, int]:
    """A uniform random sample of ``keep`` rows from an iterable of frames.

    Returns ``(sample, total_rows)``. Only one chunk and the sample are in
    memory at a time. Every row gets a seeded random key and the ``keep``
    smallest keys survive, so the result is deterministic and uniform.
    """
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(seed)
    kept: pd.DataFrame | None = None
    keys = np.empty(0)
    total = 0
    for chunk in chunks:
        total += len(chunk)
        k = rng.random(len(chunk))
        pool = chunk if kept is None else pd.concat([kept, chunk], ignore_index=True)
        allk = np.concatenate([keys, k])
        if len(pool) > keep:
            idx = np.argpartition(allk, keep - 1)[:keep]
            idx.sort()
            pool, allk = pool.iloc[idx].reset_index(drop=True), allk[idx]
        kept, keys = pool.reset_index(drop=True), allk
    return (kept if kept is not None else pd.DataFrame()), total


def load_frame(session: Session, ds: DataSource, keep_rows: int, seed: int = 0) -> tuple[Any, int]:
    """``(sample, total_rows)``: at most ``keep_rows`` rows, read without loading the table.

    CSV and Parquet uploads are streamed in chunks and reservoir-sampled, so a
    large file never sits in memory whole. Other sources are read by their
    driver, which already caps the rows it returns (database queries are
    limited to ``sql_query_max_rows``, uploads to the cell cap).
    """
    import io

    from pycaret_server.api.connections import resolve_datasource_read
    from pycaret_server.datasources import get_driver

    config, secret = resolve_datasource_read(session, ds)
    driver = get_driver(ds.kind)
    if ds.kind in ("csv_upload", "parquet_upload"):
        import pandas as pd

        blob = driver._read_bytes(config)  # noqa: SLF001
        if ds.kind == "csv_upload":
            chunks = pd.read_csv(io.BytesIO(blob), chunksize=CHUNK_ROWS)
        else:
            import pyarrow.parquet as pq

            pf = pq.ParquetFile(io.BytesIO(blob))
            chunks = (b.to_pandas() for b in pf.iter_batches(batch_size=CHUNK_ROWS))
        return reservoir_sample(chunks, keep_rows, seed)
    df = driver.read_full(config=config, secret_value=secret)
    total = len(df)
    if total > keep_rows:
        df = df.sample(n=keep_rows, random_state=seed).reset_index(drop=True)
    return df, total


def handle_job(job: Job, session: Session) -> None:
    """Run the search of ``job`` (worker handler and in-process path)."""
    from pycaret.core.errors import ConfigurationError
    from pycaret.steps.autofe_search import AutoFeCancelled, AutoFeLimits, search

    p = dict(job.payload or {})
    job_id = job.id
    last = {"t": 0.0, "phase": ""}

    def cancelled() -> bool:
        status = session.scalar(select(Job.status).where(Job.id == job_id))
        return status == "cancelled"

    def checkpoint() -> None:
        if cancelled():
            raise AutoFeCancelled

    def progress(done: int, total: int, phase: str) -> None:
        import time

        now = time.monotonic()
        if phase == last["phase"] and now - last["t"] < 0.4 and done < total:
            return
        last.update(t=now, phase=phase)
        if not cancelled():
            _save(session, job, progress={"done": done, "total": total, "phase": phase})

    try:
        ds = session.get(DataSource, p["data_source_id"])
        if ds is None or ds.workspace_id != p["workspace_id"]:
            raise ConfigurationError(
                "the dataset is no longer available",
                code="autofe_failed",
                reason="data source not found",
            )
        progress(0, 1, "loading")
        lim = AutoFeLimits(**p["limits"])
        df, total_rows = load_frame(session, ds, lim.sample_rows, lim.seed)
        result = search(
            df,
            p["target"],
            p.get("task"),
            lim,
            existing_steps=p.get("existing_steps") or [],
            kinds=p.get("kinds") or None,
            checkpoint=checkpoint,
            progress=progress,
            rows_total=total_rows,
        )
        out = _clean(result.to_dict())
        out["feature_columns"] = [c for c in df.columns if c != p["target"]]
        if cancelled():
            return
        _save(session, job, result=out, progress={"done": 1, "total": 1, "phase": "done"})
    except AutoFeCancelled:
        _save(session, job, progress={**(p.get("progress") or {}), "phase": "cancelled"})
    except Exception as exc:  # noqa: BLE001
        code, params = coded_params(exc)
        if not code:
            _log.exception("automatic feature engineering job %s failed", job_id)
            code, params = "autofe_failed", {"reason": f"{type(exc).__name__}: {exc}"[:300]}
        _save(session, job, error={"code": code, "message": str(exc)[:500], "params": params})
        raise


# ---------------------------------------------------------------- reading


def step_names(steps: list[dict[str, Any]]) -> set[str]:
    return {str(s.get("id")) for s in steps}


def serialise(job: Job, *, with_result: bool = True) -> dict[str, Any]:
    p = job.payload or {}
    out: dict[str, Any] = {
        "id": job.id,
        "project_id": p.get("project_id"),
        "data_source_id": p.get("data_source_id"),
        "target": p.get("target"),
        "task": p.get("task"),
        "status": job.status,
        "progress": p.get("progress") or {"done": 0, "total": 0, "phase": "queued"},
        "limits": p.get("limits"),
        "error": p.get("error"),
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "created_by": p.get("created_by"),
    }
    if with_result:
        out["result"] = p.get("result")
    elif p.get("result"):
        r = p["result"]
        out["summary"] = {
            "baseline_score": r.get("baseline_score"),
            "combined_gain": r.get("combined_gain"),
            "helpful": sum(1 for c in r.get("candidates", []) if c.get("status") == "helps"),
        }
    return out


def unique_step_ids(steps: list[dict[str, Any]], taken: set[str]) -> list[dict[str, Any]]:
    """Copies of ``steps`` whose ids do not clash with ``taken`` (or each other)."""
    out = []
    used = set(taken)
    for s in steps:
        base = re.sub(r"_\d+$", "", str(s.get("id") or "autofe")) if str(s.get("id")) in used else str(s.get("id") or "autofe")
        sid, n = base, 1
        while sid in used:
            n += 1
            sid = f"{base}_{n}"
        used.add(sid)
        out.append({**s, "id": sid})
    return out
