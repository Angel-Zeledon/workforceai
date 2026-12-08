"""Workspace opt-out list for marketing profiling (GDPR Article 21(2)-(3)).

A person who objects to direct marketing, profiling included, must not be
profiled for that purpose any more; keeping a suppression list is the accepted
way to remember it. The list holds salted hashes of an email or a business id,
never the clear value.

Every output that leaves the product with one row per person calls
:func:`filter_frame` (a table) or :func:`mask_rows` (spreadsheet cells) right
before it is delivered, so the rule lives in one place:

* scheduled prediction lists and their CSV link   (``pred_schedules/runner.py``)
* batch predictions                                (``batch_predictions.py``)
* the prediction-records export                    (``compliance/records.py``)
* the Sheets / Excel functions                     (``api/deployments.py``)
* any CRM / connection push that is added later    (call :func:`filter_frame` first)

Each call that removes rows writes one audit row (``source`` and count).
This is documentation and tooling support, not legal advice.
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import SuppressionEntry, SuppressionExclusion

_log = logging.getLogger(__name__)

MAX_ENTRIES_PER_REQUEST = 5000
MAX_ENTRIES_PER_WORKSPACE = 200_000
MAX_KEY_LENGTH = 254

#: Column names that carry a person's email or business id.
ID_COLUMN = re.compile(
    r"(^|[^a-z])(e-?mail|correo|customer[_ ]?id|client[_ ]?id|contact[_ ]?id|"
    r"cliente[_ ]?id|id[_ ]?cliente|business[_ ]?id|user[_ ]?id)([^a-z]|$)",
    re.IGNORECASE,
)


def normalise_key(value: Any) -> str | None:
    """Canonical text of an email or id: trimmed, lower case; ``None`` when empty or too long."""
    if value is None or (isinstance(value, float) and value != value):
        return None
    text = str(value).strip().lower()
    if not text or len(text) > MAX_KEY_LENGTH:
        return None
    return text


def hash_key(workspace_id: str, value: Any) -> str | None:
    """Salted SHA-256 of the normalised value (the salt is the workspace id)."""
    key = normalise_key(value)
    if key is None:
        return None
    return hashlib.sha256(f"{workspace_id}:{key}".encode()).hexdigest()


class NoIdentityColumn(Exception):
    """An output has no column that can be checked against a non-empty opt-out list."""

    def __init__(self, source: str, available: list[str]) -> None:
        super().__init__(
            f"{source}: none of the columns holds an email or customer id; "
            "map the identity columns in the opt-out list settings"
        )
        self.source = source
        self.available = available[:20]


MAX_CONFIGURED_COLUMNS = 10


def clean_columns(values: Any) -> list[str] | None:
    """A cleaned identity-column list (up to 10 names of up to 128 chars), or ``None`` if invalid."""
    if values is None:
        return []
    if not isinstance(values, list) or len(values) > MAX_CONFIGURED_COLUMNS:
        return None
    out: list[str] = []
    for v in values:
        if not isinstance(v, str) or not v.strip() or len(v.strip()) > 128:
            return None
        if v.strip() not in out:
            out.append(v.strip())
    return out


def configured_columns(db: Session, workspace_id: str) -> list[str]:
    """The workspace's identity columns; empty means name auto-detection."""
    from pycaret_server.db import Workspace

    ws = db.get(Workspace, workspace_id)
    cols = (ws.config or {}).get("opt_out_columns") if ws is not None else None
    return [str(c) for c in cols] if isinstance(cols, list) else []


def set_columns(db: Session, workspace_id: str, columns: list[str]) -> None:
    """Save the identity columns (empty list = auto-detect). Does not commit."""
    from pycaret_server.db import Workspace

    ws = db.get(Workspace, workspace_id)
    if ws is None:
        return
    cfg = dict(ws.config or {})
    if columns:
        cfg["opt_out_columns"] = columns
    else:
        cfg.pop("opt_out_columns", None)
    ws.config = cfg


def resolve_columns(names: Any, configured: list[str]) -> list[str]:
    """The columns of ``names`` to check: the configured ones, else the ones named like an id."""
    names = [str(n) for n in names]
    if configured:
        return [c for c in configured if c in names]
    return id_columns(names)


def id_columns(columns: Any) -> list[str]:
    """The column names that look like an email or an id."""
    return [str(c) for c in columns if ID_COLUMN.search(str(c))]


def hashes(db: Session, workspace_id: str) -> frozenset[str]:
    return frozenset(
        db.scalars(
            select(SuppressionEntry.key_hash).where(SuppressionEntry.workspace_id == workspace_id)
        )
    )


def count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(SuppressionEntry)
            .where(SuppressionEntry.workspace_id == workspace_id)
        )
        or 0
    )


def add(db: Session, workspace_id: str, values: list[Any]) -> tuple[int, int]:
    """``(added, ignored)``: duplicates and empty values are ignored. Does not commit."""
    have = hashes(db, workspace_id)
    seen: set[str] = set()
    added = 0
    for v in values:
        h = hash_key(workspace_id, v)
        if h is None or h in have or h in seen:
            continue
        seen.add(h)
        db.add(SuppressionEntry(workspace_id=workspace_id, key_hash=h))
        added += 1
    return added, len(values) - added


def remove(db: Session, workspace_id: str, values: list[Any]) -> int:
    """Take people off the list (the objection was withdrawn). Does not commit."""
    wanted = {h for v in values if (h := hash_key(workspace_id, v))}
    if not wanted:
        return 0
    rows = db.scalars(
        select(SuppressionEntry).where(
            SuppressionEntry.workspace_id == workspace_id, SuppressionEntry.key_hash.in_(wanted)
        )
    ).all()
    for r in rows:
        db.delete(r)
    return len(rows)


def excluded_total(db: Session, workspace_id: str) -> int:
    """Rows left out of outputs so far (the audit count)."""
    return int(
        db.scalar(
            select(func.coalesce(func.sum(SuppressionExclusion.rows_excluded), 0)).where(
                SuppressionExclusion.workspace_id == workspace_id
            )
        )
        or 0
    )


def record(workspace_id: str, source: str, rows: int) -> None:
    """One audit row, written in its own session so a failed output keeps the count honest."""
    if rows <= 0:
        return
    from pycaret_server.db import session as sess_mod

    try:
        with sess_mod.session_factory() as s:
            s.add(SuppressionExclusion(workspace_id=workspace_id, source=source[:40], rows_excluded=rows))
            s.commit()
    except Exception:  # noqa: BLE001 - the audit never blocks the output
        _log.warning("could not record the opt-out exclusion", exc_info=True)


def _mask(frame_cols: dict[str, list[Any]], listed: frozenset[str], workspace_id: str, n: int) -> list[bool]:
    hit = [False] * n
    for values in frame_cols.values():
        for i, v in enumerate(values):
            if not hit[i]:
                h = hash_key(workspace_id, v)
                hit[i] = h is not None and h in listed
    return hit


def filter_frame(
    db: Session,
    workspace_id: str,
    df: pd.DataFrame,
    *,
    source: str,
    columns: list[str] | None = None,
    audit: bool = True,
) -> tuple[pd.DataFrame, int]:
    """``(table without opted-out people, rows removed)``.

    ``columns`` are the id/email columns to check; by default every column whose
    name looks like an email or an id. A table with none is returned untouched.
    """
    listed = hashes(db, workspace_id)
    if not listed or df.empty:
        return df, 0
    cols = [c for c in (columns if columns is not None else resolve_columns(df.columns, configured_columns(db, workspace_id))) if c in df.columns]
    if not cols:
        raise NoIdentityColumn(source, [str(c) for c in df.columns])
    hit = _mask({c: df[c].tolist() for c in cols}, listed, workspace_id, len(df))
    n = sum(hit)
    if n == 0:
        return df, 0
    if audit:
        record(workspace_id, source, n)
    keep = pd.Series([not h for h in hit], index=df.index)
    return df[keep].reset_index(drop=True), n


def mask_rows(
    db: Session,
    workspace_id: str,
    headers: list[Any],
    rows: list[list[Any]],
    *,
    source: str,
) -> list[int]:
    """Indexes of spreadsheet ``rows`` that belong to an opted-out person (and audits them)."""
    listed = hashes(db, workspace_id)
    if not listed or not rows:
        return []
    wanted = set(resolve_columns(headers, configured_columns(db, workspace_id)))
    idx = [i for i, h in enumerate(headers) if str(h) in wanted]
    if not idx:
        raise NoIdentityColumn(source, [str(h) for h in headers])
    out = [
        n
        for n, row in enumerate(rows)
        if any(
            i < len(row) and (h := hash_key(workspace_id, row[i])) is not None and h in listed
            for i in idx
        )
    ]
    record(workspace_id, source, len(out))
    return out
