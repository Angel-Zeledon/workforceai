"""Record keeping of predictions: what is stored, for how long, and the export.

Every prediction already writes a ``PredictionLog`` row (see
``api/deployments.py``). This module adds the per-deployment choices of the
EU compliance pack: keep inputs and/or outputs or not, mask personal-data
columns before anything is stored, delete rows after a retention period, and
export the rows (capped, streamed).
"""

from __future__ import annotations

import csv
import io
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.compliance import suppression
from pycaret_server.db import Deployment, DeploymentCompliance, PredictionLog

_log = logging.getLogger(__name__)

MASK = "***"
MAX_MASKED_COLUMNS = 50
MAX_COLUMN_NAME = 128
CHUNK = 1000
PRUNE_BATCH = 5000
EXPORT_FORMATS = ("csv", "jsonl")


def settings_for(db: Session, deployment_id: str) -> DeploymentCompliance | None:
    return db.scalar(
        select(DeploymentCompliance).where(DeploymentCompliance.deployment_id == deployment_id)
    )


MAX_MASK_DEPTH = 20


def _mask_value(value: Any, wanted: set[str], path: str, depth: int) -> Any:
    """``value`` with masked keys replaced at any depth (key name or dotted path)."""
    if depth > MAX_MASK_DEPTH:
        return MASK  # too deep to inspect: never let it through unmasked
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            name = str(k).strip().lower()
            here = f"{path}.{name}" if path else name
            out[k] = MASK if (name in wanted or here in wanted) else _mask_value(v, wanted, here, depth + 1)
        return out
    if isinstance(value, list):
        return [_mask_value(v, wanted, path, depth + 1) for v in value]
    return value


def mask_rows(rows: list[Any], masked: list[str] | None) -> list[Any]:
    """Copies of ``rows`` with the masked columns replaced by ``***``.

    A masked name matches a key at any depth of nested objects and lists
    (case-insensitive); a dotted name such as ``address.street`` matches that path.
    """
    if not masked:
        return rows
    wanted = {str(c).strip().lower() for c in masked}
    return [r if not isinstance(r, dict) else _mask_value(r, wanted, "", 0) for r in rows]


def stored_inputs(db: Session, deployment_id: str, rows: list[Any]) -> list[Any] | None:
    """The request rows a log keeps under the deployment's choices (None = keep nothing)."""
    cfg = settings_for(db, deployment_id)
    if cfg is None:
        return rows
    if not cfg.rk_inputs:
        return None
    return mask_rows(rows, cfg.rk_masked_columns)


def stored_outputs(db: Session, deployment_id: str, preds: list[Any]) -> list[Any] | None:
    cfg = settings_for(db, deployment_id)
    if cfg is not None and not cfg.rk_outputs:
        return None
    return preds


def clean_columns(raw: Any) -> list[str] | None:
    """Deduplicated column names, or None when ``raw`` is not a list of short strings."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_MASKED_COLUMNS:
        return None
    seen: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, str):
            return None
        name = item.strip()
        if not name or len(name) > MAX_COLUMN_NAME:
            return None
        seen.setdefault(name.lower(), name)
    return list(seen.values())


def retention_cap(db: Session, workspace_id: str) -> int:
    """Most days a deployment of this workspace may keep records."""
    from pycaret_server.billing import plans
    from pycaret_server.config import get_settings

    cap = get_settings().record_retention_max_days
    _plan, limits = plans._workspace_limits(db, workspace_id)
    plan_cap = getattr(limits, "max_record_retention_days", None) if limits else None
    return min(cap, plan_cap) if plan_cap else cap


# ---------------------------------------------------------------- retention


def prune_expired(db: Session, now: datetime | None = None) -> int:
    """Delete log rows older than each deployment's retention; return how many."""
    now = now or datetime.now(UTC)
    total = 0
    configs = db.execute(
        select(DeploymentCompliance.deployment_id, DeploymentCompliance.rk_retention_days).where(
            DeploymentCompliance.rk_retention_days.isnot(None)
        )
    ).all()
    for dep_id, days in configs:
        cutoff = now - timedelta(days=int(days))
        while True:
            ids = db.scalars(
                select(PredictionLog.id)
                .where(PredictionLog.deployment_id == dep_id, PredictionLog.created_at < cutoff)
                .limit(PRUNE_BATCH)
            ).all()
            if not ids:
                break
            db.execute(delete(PredictionLog).where(PredictionLog.id.in_(ids)))
            db.commit()
            total += len(ids)
        # Business ids kept to match real outcomes follow the same retention.
        from pycaret_server.db import PredictionOutcome, ScoredRow

        db.execute(
            delete(ScoredRow).where(ScoredRow.deployment_id == dep_id, ScoredRow.scored_at < cutoff)
        )
        db.execute(
            delete(PredictionOutcome).where(
                PredictionOutcome.deployment_id == dep_id, PredictionOutcome.observed_at < cutoff
            )
        )
        db.commit()
    return total


def run_retention() -> None:
    """Scheduler entry point (own session; the next tick retries on failure)."""
    from pycaret_server.db import session as sess_mod

    try:
        with sess_mod.session_factory() as db:
            n = prune_expired(db)
        if n:
            _log.info("record retention: deleted %d prediction records", n)
    except Exception:  # noqa: BLE001
        _log.exception("record retention failed")


# ------------------------------------------------------------------- export

CSV_COLUMNS = ["created_at", "request_id", "status", "n_rows", "latency_ms", "user_id", "input", "output", "error"]


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def _record(log: PredictionLog, masked: list[str] | None) -> dict[str, Any]:
    request = mask_rows(log.request_sample, masked) if isinstance(log.request_sample, list) else log.request_sample
    return {
        "created_at": _iso(log.created_at),
        "request_id": log.request_id,
        "status": log.status,
        "n_rows": log.n_rows,
        "latency_ms": log.latency_ms,
        "user_id": log.user_id,
        "input": request,
        "output": log.response_sample,
        "error": log.error,
    }


def export_stream(
    deployment_id: str,
    fmt: str,
    *,
    since: datetime | None,
    until: datetime | None,
    limit: int,
) -> Iterator[bytes]:
    """The records as ``csv`` or ``jsonl`` bytes, oldest first, at most ``limit`` rows.

    Opens its own session (the request's is closed before streaming) and reads
    in chunks, so memory stays flat whatever the size. Masking is applied again
    on the way out, so rows stored before a column was masked do not leak it.
    """
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        cfg = settings_for(db, deployment_id)
        masked = list(cfg.rk_masked_columns or []) if cfg else []
        stmt = (
            select(PredictionLog)
            .where(PredictionLog.deployment_id == deployment_id)
            .order_by(PredictionLog.created_at.asc(), PredictionLog.id.asc())
            .limit(limit)
            .execution_options(yield_per=CHUNK)
        )
        if since is not None:
            stmt = stmt.where(PredictionLog.created_at >= since)
        if until is not None:
            stmt = stmt.where(PredictionLog.created_at < until)
        buf = io.StringIO()
        writer = csv.writer(buf) if fmt == "csv" else None
        if writer is not None:
            writer.writerow(CSV_COLUMNS)
            yield buf.getvalue().encode("utf-8")
            buf.seek(0)
            buf.truncate()
        dep = db.get(Deployment, deployment_id)
        listed = suppression.hashes(db, dep.workspace_id) if dep else frozenset()
        configured = suppression.configured_columns(db, dep.workspace_id) if listed else []
        left_out = 0
        for log in db.scalars(stmt):
            if listed and _opted_out(log.request_sample, dep.workspace_id, listed, configured):
                left_out += 1
                continue
            rec = _record(log, masked)
            if writer is not None:
                writer.writerow(
                    [
                        json.dumps(rec[c], default=str, ensure_ascii=False)
                        if c in ("input", "output") and rec[c] is not None
                        else _cell(rec[c])
                        for c in CSV_COLUMNS
                    ]
                )
                yield buf.getvalue().encode("utf-8")
                buf.seek(0)
                buf.truncate()
            else:
                yield (json.dumps(rec, default=str, ensure_ascii=False) + "\n").encode("utf-8")
        if dep is not None:
            suppression.record(dep.workspace_id, "records", left_out)


def _cell(value: Any) -> str:
    """CSV cell; text starting with a formula character is neutralised."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") and text else text


def _opted_out(
    sample: Any, workspace_id: str, listed: frozenset[str], configured: list[str] | None = None
) -> bool:
    """True when an id or email column of the stored input belongs to an opted-out person."""
    rows = sample if isinstance(sample, list) else [sample]
    for row in rows:
        if not isinstance(row, dict):
            continue
        for name in suppression.resolve_columns(row, configured or []):
            h = suppression.hash_key(workspace_id, row[name])
            if h is not None and h in listed:
                return True
    return False


def check_identity(
    db: Session, dep: Deployment, since: datetime | None, until: datetime | None
) -> None:
    """Raise :class:`suppression.NoIdentityColumn` when the opt-out list is not empty and the
    stored inputs of the range carry no column that can be matched against it."""
    if not suppression.hashes(db, dep.workspace_id):
        return
    stmt = select(PredictionLog.request_sample).where(
        PredictionLog.deployment_id == dep.id, PredictionLog.request_sample.is_not(None)
    )
    if since is not None:
        stmt = stmt.where(PredictionLog.created_at >= since)
    if until is not None:
        stmt = stmt.where(PredictionLog.created_at < until)
    sample = db.scalar(stmt.order_by(PredictionLog.created_at.desc()).limit(1))
    if sample is None:
        return
    configured = suppression.configured_columns(db, dep.workspace_id)
    rows = sample if isinstance(sample, list) else [sample]
    keys = [k for r in rows if isinstance(r, dict) for k in r]
    if not suppression.resolve_columns(keys, configured):
        raise suppression.NoIdentityColumn("records", [str(k) for k in keys])

