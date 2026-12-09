"""Tamper-evident audit log: a hash chain over the rows written after the migration.

Every new ``audit_logs`` row is linked to the previous row of its *scope* (the workspace id, or
``_global`` for events without a workspace): ``entry_hash = SHA-256(canonical JSON of the row's
fields + scope + seq + prev_hash)``. Editing or deleting a row in the middle of a scope breaks the
chain from that row on; :func:`verify_scope` finds the first break.

Limits (also in the docs): rows written before the migration are not chained (the chain starts at
the first row written after it); deleting the newest rows (the tail) cannot be seen from the chain
alone, which is why evidence packs record the chain head in their signed manifest; the audit
retention job deletes the oldest rows, so verification starts at the first row that is left.

The link is made in a ``before_flush`` hook on every Session, so it covers the middleware,
``record_event`` and the modules that add an ``AuditLog`` themselves. On Postgres a transaction
advisory lock per scope serialises the writers.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, func, select, text
from sqlalchemy.orm import Session

from pycaret_server.db.models import AuditLog
from pycaret_server.safe_json import finite

GLOBAL_SCOPE = "_global"
CHAIN_VERSION = 1
_BATCH = 2000


def _utc(value: datetime) -> datetime:
    """``value`` in UTC (SQLite and MySQL hand back naive datetimes: they are UTC)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _ts(value: datetime | None) -> str:
    """Fixed-format UTC text of a timestamp, to the second.

    Whole seconds only: MySQL DATETIME columns drop fractions, and the hash must survive a
    round trip through any supported database.
    """
    return "" if value is None else _utc(value).strftime("%Y-%m-%dT%H:%M:%S")


def _payload(value: Any) -> Any:
    """The payload as the database stores it (non-finite numbers become null)."""
    if value is None:
        return None
    try:
        return json.loads(json.dumps(finite(value), default=str, allow_nan=False))
    except (TypeError, ValueError):
        return {"_unhashable": True}


def entry_hash(row: AuditLog, scope: str, seq: int, prev_hash: str | None, actor: str | None) -> str:
    """SHA-256 (hex) of the canonical form of ``row`` and its place in the chain."""
    body = {
        "v": CHAIN_VERSION,
        "id": row.id,
        "scope": scope,
        "seq": seq,
        "prev": prev_hash or "",
        "actor": actor or "",
        "action": row.action,
        "method": row.method,
        "path": row.path,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "status_code": row.status_code,
        "payload": _payload(row.payload),
        "ip": row.ip_address,
        "agent": row.user_agent,
        "at": _ts(row.created_at),
    }
    blob = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _tail(conn: Any, scope: str) -> tuple[int, str | None]:
    row = conn.execute(
        select(AuditLog.chain_seq, AuditLog.entry_hash)
        .where(AuditLog.chain_scope == scope, AuditLog.chain_seq.is_not(None))
        .order_by(AuditLog.chain_seq.desc())
        .limit(1)
    ).first()
    return (int(row[0]), row[1]) if row else (0, None)


def _lock(conn: Any, scope: str) -> None:
    """Serialise writers of one chain: advisory lock on Postgres, write lock up front on SQLite."""
    if conn.dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:s))"), {"s": f"audit:{scope}"})
    elif conn.dialect.name == "sqlite":
        raw = conn.connection.driver_connection
        if not getattr(raw, "in_transaction", True):
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            except Exception:  # noqa: BLE001 - best effort; the unique index still guards the chain
                pass


@event.listens_for(Session, "before_flush")
def _link_new_rows(session: Session, flush_context: Any, instances: Any) -> None:  # noqa: ARG001
    pending = [o for o in session.new if isinstance(o, AuditLog) and o.entry_hash is None]
    if not pending:
        return
    for o in pending:
        if o.id is None:
            o.id = str(uuid.uuid4())
        if o.created_at is None:
            o.created_at = datetime.now(UTC)
    pending.sort(key=lambda o: (_utc(o.created_at), o.id))
    conn = session.connection()
    tails: dict[str, tuple[int, str | None]] = {}
    for o in pending:
        scope = o.workspace_id or GLOBAL_SCOPE
        if scope not in tails:
            _lock(conn, scope)
            tails[scope] = _tail(conn, scope)
        seq, prev = tails[scope]
        seq += 1
        actor = o.user_id
        o.chain_scope, o.chain_seq, o.prev_hash, o.chain_actor = scope, seq, prev, actor
        o.entry_hash = entry_hash(o, scope, seq, prev, actor)
        tails[scope] = (seq, o.entry_hash)


def head(db: Session, scope: str) -> dict[str, Any] | None:
    """``{"seq", "hash"}`` of the newest chained row of ``scope`` (None when none)."""
    seq, h = _tail(db.connection(), scope)
    return {"seq": seq, "hash": h} if seq else None


def verify_scope(db: Session, scope: str) -> dict[str, Any]:
    """Walk the chain of ``scope`` and report the first break.

    ``status``: ``ok`` | ``broken`` | ``empty`` (no chained rows). ``verified_from_seq`` is the first
    row that is left (older rows may have been removed by the retention window); a gap or a
    changed row after it is a break.
    """
    unchained = int(
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.chain_seq.is_(None),
                (AuditLog.workspace_id == scope)
                if scope != GLOBAL_SCOPE
                else AuditLog.workspace_id.is_(None),
            )
        )
        or 0
    )
    out: dict[str, Any] = {
        "scope": scope,
        "status": "empty",
        "entries": 0,
        "verified_from_seq": None,
        "head": None,
        "first_bad": None,
        "unchained_rows": unchained,
    }
    last_seq: int | None = None
    last_hash: str | None = None
    q = (
        select(AuditLog)
        .where(AuditLog.chain_scope == scope, AuditLog.chain_seq.is_not(None))
        .order_by(AuditLog.chain_seq)
        .execution_options(yield_per=_BATCH)
    )
    for row in db.scalars(q):
        out["entries"] += 1
        seq = int(row.chain_seq)
        reason = None
        if last_seq is None:
            out["verified_from_seq"] = seq
        elif seq != last_seq + 1:
            reason = "gap"
        elif row.prev_hash != last_hash:
            reason = "link_mismatch"
        if reason is None and entry_hash(row, scope, seq, row.prev_hash, row.chain_actor) != row.entry_hash:
            reason = "hash_mismatch"
        if reason is not None:
            out["status"] = "broken"
            out["first_bad"] = {"seq": seq, "id": row.id, "reason": reason}
            out["head"] = {"seq": last_seq, "hash": last_hash} if last_seq else None
            return out
        last_seq, last_hash = seq, row.entry_hash
    if last_seq is not None:
        out["status"] = "ok"
        out["head"] = {"seq": last_seq, "hash": last_hash}
    return out
