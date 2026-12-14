"""Row quarantine: rows that break a ``fail`` row-level rule are set aside, not lost.

A suite with ``quarantine_enabled`` stores, on every run, up to :data:`MAX_PER_RUN` of the rows
that break a ``fail``-severity row-level rule (null, type, range, allowed set, regex, cross
column, required-if, duplicate, formula), each with the rules it broke. The same rows are
not stored twice while they are open (same content hash). Feature streams use the same table
for rows refused at ingest. The stored table can be exported without those rows
(:func:`clean_frame`), so a model trains on the rows that passed.

The evaluation caps the open rows per workspace (``max_quarantined_rows``); rows past the cap
are counted on the run but not stored.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

import pandas as pd
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.dataval import rules
from pycaret_server.dataval.models import DataSuite, DataSuiteRun, QuarantinedRow
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

MAX_PER_RUN = 1000
MAX_COLUMNS = 60
MAX_TEXT = 500
STATUSES = ("open", "released", "discarded")


def cap(db: Session, workspace_id: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return getattr(limits, "max_quarantined_rows", None) if limits else None


def open_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(QuarantinedRow)
            .where(QuarantinedRow.workspace_id == workspace_id, QuarantinedRow.status == "open")
        )
        or 0
    )


def room(db: Session, workspace_id: str) -> int | None:
    """Rows that may still be stored (``None`` = no limit)."""
    c = cap(db, workspace_id)
    return None if c is None else max(0, c - open_count(db, workspace_id))


def plain_row(row: dict[str, Any]) -> dict[str, Any]:
    """A row as JSON: values made plain, long text cut, at most :data:`MAX_COLUMNS` columns."""
    from pycaret_server.featstore.definition import jsonable

    out: dict[str, Any] = {}
    for k, v in list(row.items())[:MAX_COLUMNS]:
        v = jsonable(v)
        out[str(k)[:120]] = v[:MAX_TEXT] if isinstance(v, str) else v
    return out


def row_hash(row: dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()  # noqa: S324 - not security


def store_rows(
    db: Session,
    *,
    workspace_id: str,
    suite_id: str,
    items: list[tuple[dict[str, Any], list[dict[str, Any]], int | None]],
    run_id: str | None = None,
    data_source_id: str | None = None,
    dataset_id: str | None = None,
    origin: str = "suite",
    stream_ingest_id: str | None = None,
) -> int:
    """Store ``(row, reasons, position)`` items (skipping open duplicates and rows past the cap).

    Returns how many were stored. Not committed.
    """
    if not items:
        return 0
    free = room(db, workspace_id)
    hashes = [row_hash(r) for r, _, _ in items]
    existing = set(
        db.scalars(
            select(QuarantinedRow.row_hash).where(
                QuarantinedRow.suite_id == suite_id,
                QuarantinedRow.status == "open",
                QuarantinedRow.row_hash.in_(set(hashes)),
            )
        ).all()
    )
    stored = 0
    seen: set[str] = set()
    for (row, reasons, pos), h in zip(items, hashes, strict=True):
        if h in existing or h in seen:
            continue
        if free is not None and stored >= free:
            break
        seen.add(h)
        db.add(
            QuarantinedRow(
                workspace_id=workspace_id,
                suite_id=suite_id,
                run_id=run_id,
                data_source_id=data_source_id,
                dataset_id=dataset_id,
                origin=origin,
                stream_ingest_id=stream_ingest_id,
                row_position=pos,
                row_hash=h,
                row=row,
                reasons=reasons,
                status="open",
            )
        )
        stored += 1
    return stored


def capture(
    db: Session, suite: DataSuite, run: DataSuiteRun, df: pd.DataFrame, *, dataset_id: str | None
) -> int:
    """Set aside the bad rows of ``df`` for ``run``; returns how many rows are bad (not only stored)."""
    items, total, _mask = rules.quarantine_plan(df, list(suite.rules or []), limit=MAX_PER_RUN)
    if not items:
        return 0
    prepared = []
    for it in items:
        row = plain_row(df.iloc[it["position"]].to_dict())
        prepared.append((row, it["reasons"], it["position"]))
    store_rows(
        db,
        workspace_id=suite.workspace_id,
        suite_id=suite.id,
        items=prepared,
        run_id=run.id,
        data_source_id=suite.data_source_id,
        dataset_id=dataset_id,
    )
    return total


def serialise(q: QuarantinedRow) -> dict[str, Any]:
    return {
        "id": q.id,
        "suite_id": q.suite_id,
        "run_id": q.run_id,
        "data_source_id": q.data_source_id,
        "dataset_id": q.dataset_id,
        "origin": q.origin,
        "stream_ingest_id": q.stream_ingest_id,
        "row_position": q.row_position,
        "row": q.row,
        "reasons": q.reasons,
        "status": q.status,
        "created_at": q.created_at.isoformat() if q.created_at else None,
    }


def clean_frame(df: pd.DataFrame, suite: DataSuite) -> tuple[pd.DataFrame, int]:
    """``df`` without the rows that break a ``fail`` row-level rule, and how many were removed."""
    _items, total, mask = rules.quarantine_plan(df, list(suite.rules or []), limit=0)
    if total == 0:
        return df, 0
    keep = ~mask.reindex(df.index, fill_value=False)
    return df[keep], int(total)


def check_clean_size(sampled: bool) -> None:
    if sampled:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_clean_too_large",
            "this table is too large to copy without its bad rows here; filter it first or use a smaller version",
        )
