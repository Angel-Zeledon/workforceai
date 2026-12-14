"""The update log of a live document: append, read since, compact, reset.

Every function takes the caller's session and does not commit (the caller owns the transaction).
Rows are opaque bytes: nothing here decodes a CRDT update.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.collab import limits
from pycaret_server.collab.models import CollabDoc, CollabUpdate
from pycaret_server.db import Notebook
from pycaret_server.errors import ApiError


@dataclass
class State:
    """What a connecting client needs: an optional snapshot, then the updates after it."""

    epoch: int
    head: int
    reset: bool = False
    snapshot: tuple[int, bytes] | None = None
    updates: list[tuple[int, bytes, str | None]] = field(default_factory=list)


def get_doc(db: Session, notebook_id: str) -> CollabDoc | None:
    return db.get(CollabDoc, notebook_id)


def open_doc(db: Session, nb: Notebook) -> CollabDoc:
    """The notebook's live document, created on first use (this is where the evaluation cap bites)."""
    doc = db.get(CollabDoc, nb.id)
    if doc is not None:
        return doc
    limits.check_new_doc(db, nb.workspace_id)
    doc = CollabDoc(
        notebook_id=nb.id, workspace_id=nb.workspace_id, epoch=1, next_seq=1, snapshot_seq=0, total_bytes=0
    )
    db.add(doc)
    db.flush()
    return doc


def head(doc: CollabDoc) -> int:
    return int(doc.next_seq) - 1


def is_empty(doc: CollabDoc) -> bool:
    return int(doc.next_seq) <= 1


def read(db: Session, doc: CollabDoc, *, since: int, epoch: int | None) -> State:
    """Updates a client with ``since`` (and ``epoch``) still needs; a stale epoch starts it from scratch."""
    stale = epoch is not None and epoch != doc.epoch
    since = 0 if stale else max(0, since)
    state = State(epoch=int(doc.epoch), head=head(doc), reset=stale)
    snap_seq = int(doc.snapshot_seq)
    floor = since
    if snap_seq and since < snap_seq:
        row = db.get(CollabUpdate, (doc.notebook_id, snap_seq))
        if row is not None:
            state.snapshot = (snap_seq, bytes(row.data))
            floor = snap_seq
    rows = db.execute(
        select(CollabUpdate.seq, CollabUpdate.data, CollabUpdate.created_by)
        .where(CollabUpdate.notebook_id == doc.notebook_id, CollabUpdate.seq > floor)
        .order_by(CollabUpdate.seq)
    ).all()
    state.updates = [(int(s), bytes(d), by) for s, d, by in rows]
    return state


def append(db: Session, doc: CollabDoc, data: bytes, user_id: str | None) -> int:
    """Store one update and return its ``seq``; raises 413 past the document's size cap."""
    ceiling = limits.max_doc_bytes(db, doc.workspace_id)
    if int(doc.total_bytes) + len(data) > ceiling:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "collab_doc_too_large",
            f"This live document reached its size limit of {ceiling // 1024} KB. "
            "Save a version and start a fresh live document.",
            cap_kb=ceiling // 1024,
        )
    seq = int(doc.next_seq)
    db.add(CollabUpdate(notebook_id=doc.notebook_id, seq=seq, kind="update", data=data, created_by=user_id))
    doc.next_seq = seq + 1
    doc.total_bytes = int(doc.total_bytes) + len(data)
    doc.updated_at = datetime.now(UTC)
    db.flush()
    return seq


def log_length(db: Session, doc: CollabDoc) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(CollabUpdate).where(CollabUpdate.notebook_id == doc.notebook_id)
        )
        or 0
    )


def compact(db: Session, doc: CollabDoc, *, upto: int, data: bytes, user_id: str | None) -> bool:
    """Replace every row up to ``upto`` by one snapshot row holding ``data``.

    ``data`` must be the full state of a client that had applied every update up to ``upto``; the
    socket only passes the ``upto`` that client really reached. Returns ``False`` when ``upto`` is
    not a point of this log (already compacted past it, or ahead of the head).
    """
    if upto < int(doc.snapshot_seq) or upto > head(doc) or upto < 1:
        return False
    db.execute(delete(CollabUpdate).where(CollabUpdate.notebook_id == doc.notebook_id, CollabUpdate.seq <= upto))
    db.add(CollabUpdate(notebook_id=doc.notebook_id, seq=upto, kind="snapshot", data=data, created_by=user_id))
    doc.snapshot_seq = upto
    db.flush()
    doc.total_bytes = int(
        db.scalar(
            select(func.coalesce(func.sum(func.length(CollabUpdate.data)), 0)).where(
                CollabUpdate.notebook_id == doc.notebook_id
            )
        )
        or 0
    )
    doc.updated_at = datetime.now(UTC)
    return True


def reset(db: Session, doc: CollabDoc) -> int:
    """Forget the log (a version was restored): bump the epoch so every client starts over."""
    db.execute(delete(CollabUpdate).where(CollabUpdate.notebook_id == doc.notebook_id))
    doc.epoch = int(doc.epoch) + 1
    doc.next_seq = 1
    doc.snapshot_seq = 0
    doc.total_bytes = 0
    doc.updated_at = datetime.now(UTC)
    db.flush()
    return int(doc.epoch)
