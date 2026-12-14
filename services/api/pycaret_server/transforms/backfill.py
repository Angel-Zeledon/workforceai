"""Backfill: run models (or a DAG pipeline) once per date partition, a few at a time, with retries.

:func:`partitions` is pure. :func:`advance` moves a stored backfill forward (start pending
partitions up to the concurrency cap, collect finished ones, retry failures, close it) and is
safe to call again and again: a sweep calls it every few seconds, so a restart loses nothing.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.transforms.errors import TransformError
from pycaret_server.transforms.models import TransformBackfill, TransformRun

_log = logging.getLogger(__name__)
GRANULARITIES = ("hour", "day", "week", "month")
DEFAULT_PARAMS = {"start": "partition_start", "end": "partition_end", "key": "partition_key"}
_PARAM = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
FINISHED = ("succeeded", "failed", "partial", "cancelled")


def _parse(text: str, name: str) -> datetime:
    t = str(text).strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise TransformError("backfill_range_invalid", "dates look like 2025-01-31", field=name)


def _fmt(d: datetime, granularity: str) -> str:
    return d.strftime("%Y-%m-%dT%H:00") if granularity == "hour" else d.strftime("%Y-%m-%d")


def _month_start(d: datetime) -> datetime:
    return d.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _next_month(d: datetime) -> datetime:
    return (_month_start(d) + timedelta(days=32)).replace(day=1)


def partitions(start: str, end: str, granularity: str, *, cap: int) -> list[dict[str, str]]:
    """The partitions covering ``start`` .. ``end`` (both inclusive, UTC), oldest first.

    Each is ``{key, start, end}`` with ``end`` exclusive. Raises ``backfill_range_invalid`` for a
    bad range and ``backfill_too_many_partitions`` above ``cap``.
    """
    if granularity not in GRANULARITIES:
        raise TransformError("backfill_range_invalid", "granularity is hour, day, week or month", field="granularity")
    a, b = _parse(start, "start"), _parse(end, "end")
    if b < a:
        raise TransformError("backfill_range_invalid", "the end is before the start", field="end")
    step = {"hour": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(days=7)}.get(granularity)
    last = b + (timedelta(hours=1) if granularity == "hour" else timedelta(days=1))  # exclusive end of the range
    out: list[dict[str, str]] = []
    cur = a
    while cur < last:
        nxt = _next_month(cur) if granularity == "month" else cur + step  # type: ignore[operator]
        nxt = min(nxt, last)
        key = cur.strftime("%Y-%m") if granularity == "month" else _fmt(cur, granularity)
        out.append({"key": key, "start": _fmt(cur, granularity), "end": _fmt(nxt, granularity)})
        if len(out) > cap:
            raise TransformError(
                "backfill_too_many_partitions", "the range has more partitions than allowed", limit=cap
            )
        cur = nxt
    return out


def clean_param_names(raw: Any) -> dict[str, str]:
    names = dict(DEFAULT_PARAMS)
    if isinstance(raw, dict):
        for k in names:
            v = raw.get(k)
            if v is not None:
                if not isinstance(v, str) or not _PARAM.fullmatch(v):
                    raise TransformError("backfill_param_invalid", "a parameter name uses lowercase letters, digits and _", name=str(v)[:40])
                names[k] = v
    return names


def _run_status(db: Session, bf: TransformBackfill, part: dict[str, Any]) -> str | None:
    rid = part.get("run_id")
    if not rid:
        return None
    if bf.target_kind == "pipeline":
        from pycaret_server.pipedag.models import PipedagRun

        r = db.get(PipedagRun, rid)
        return r.status if r is not None else "failed"
    r2 = db.get(TransformRun, rid)
    return r2.status if r2 is not None else "failed"


def _start(db: Session, bf: TransformBackfill, part: dict[str, Any]) -> None:
    names = bf.param_names or DEFAULT_PARAMS
    values = {names["start"]: part["start"], names["end"]: part["end"], names["key"]: part["key"]}
    part["attempts"] = int(part.get("attempts", 0)) + 1
    try:
        if bf.target_kind == "pipeline":
            from pycaret_server.pipedag import engine
            from pycaret_server.pipedag import service as pipedag_service
            from pycaret_server.pipedag.models import PipedagPipeline

            p = db.get(PipedagPipeline, bf.pipeline_id or "")
            if p is None:
                raise TransformError("backfill_pipeline_missing", "the pipeline was deleted")
            run = pipedag_service.create_partition_run(
                db, p, {**(bf.extra_params or {}), **values}, user_id=bf.created_by, backfill_id=bf.id
            )
            part.update(run_id=run.id, status="running")
            engine.start_run(run.id)
        else:
            from pycaret_server.transforms import service

            run = service.create_run(
                db,
                bf.workspace_id,
                bf.created_by,
                dict(bf.selection or {}),
                variables={**(bf.extra_params or {}), "start": part["start"], "end": part["end"], "key": part["key"]},
                trigger="backfill",
                backfill_id=bf.id,
                partition_key=part["key"],
                enforce_quota=False,
            )
            part.update(run_id=run.id, status="running")
            service.start(run.id)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        _log.warning("backfill %s partition %s could not start: %s", bf.id, part.get("key"), type(exc).__name__)
        part.update(status="failed", error_code=getattr(exc, "code", None) or "backfill_partition_failed")


def advance(db: Session, backfill_id: str) -> str:
    """One step of a backfill; returns its status."""
    bf = db.get(TransformBackfill, backfill_id)
    if bf is None or bf.status != "running":
        return bf.status if bf is not None else "missing"
    parts = [dict(p) for p in (bf.partitions or [])]
    for p in parts:
        if p["status"] != "running":
            continue
        st = _run_status(db, bf, p)
        if st == "succeeded":
            p["status"] = "succeeded"
        elif st in ("failed", "partial", "cancelled"):
            if p.get("attempts", 0) <= int(bf.max_retries):
                p["status"] = "pending"  # retry
                p["retried"] = int(p.get("retried", 0)) + 1
            else:
                p["status"] = "failed"
                p["error_code"] = "backfill_partition_failed"
    running = sum(p["status"] == "running" for p in parts)
    room = max(0, int(bf.concurrency) - running)
    for p in parts:
        if room <= 0:
            break
        if p["status"] == "pending":
            _start(db, bf, p)
            room -= 1
    active = [p for p in parts if p["status"] in ("pending", "running")]
    bf.partitions = parts
    if not active:
        done = sum(p["status"] == "succeeded" for p in parts)
        bf.status = "succeeded" if done == len(parts) else ("failed" if done == 0 else "partial")
        bf.finished_at = datetime.now(UTC)
    db.commit()
    return bf.status


def cancel(db: Session, bf: TransformBackfill) -> None:
    """Stop starting partitions; the ones running finish on their own."""
    if bf.status != "running":
        return
    parts = [dict(p) for p in (bf.partitions or [])]
    for p in parts:
        if p["status"] == "pending":
            p["status"] = "cancelled"
    bf.partitions = parts
    bf.status, bf.finished_at = "cancelled", datetime.now(UTC)
    db.commit()


def sweep() -> int:
    """Advance every running backfill (called every few seconds by the scheduler)."""
    from pycaret_server.db import get_session

    n = 0
    with get_session() as db:
        ids = list(db.scalars(select(TransformBackfill.id).where(TransformBackfill.status == "running")))
    for bid in ids:
        with get_session() as db:
            try:
                advance(db, bid)
                n += 1
            except Exception:  # noqa: BLE001
                db.rollback()
                _log.exception("backfill %s could not advance", bid)
    return n


def day_of(d: date) -> str:  # pragma: no cover - tiny helper kept for callers formatting dates
    return d.isoformat()
