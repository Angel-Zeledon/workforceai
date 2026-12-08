"""Audit export (CSV / JSON lines) and per-workspace retention (Team plan).

What a workspace admin sees is the rows of that workspace plus the sign-in
events (``auth.*``) of its members; see :func:`workspace_scope`. Exports stream
in keyset batches so a large log never sits in memory, and stop at a hard cap.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, exists, func, or_, select

from pycaret_server import audit
from pycaret_server.db import AuditLog, User, Workspace, WorkspaceMember
from pycaret_server.db import session as _session_mod

log = logging.getLogger(__name__)

RETENTION_KEY = "audit_retention_days"
RETENTION_MIN_DAYS = 30
RETENTION_MAX_DAYS = 3650
BATCH = 500
COLUMNS = (
    "id",
    "created_at",
    "workspace_id",
    "user_id",
    "user_email",
    "action",
    "method",
    "path",
    "target_type",
    "target_id",
    "status_code",
    "ip_address",
    "user_agent",
    "payload",
)


#: Sign-in events (no workspace) a workspace admin may see for its members.
SIGNIN_ACTIONS = ("auth.login.success", "auth.login.failure", "auth.sso.login.success", "auth.sso.login.failure")


def workspace_scope(workspace_id: str):
    """Rows a workspace admin may read: its own, and its members' sign-in events since they joined.

    Never other ``auth.*`` rows (password changes, key management, request bodies) and
    never anything from before the user became a member of this workspace.
    """
    joined = (
        select(WorkspaceMember.user_id, WorkspaceMember.created_at)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .subquery()
    )
    return or_(
        AuditLog.workspace_id == workspace_id,
        and_(
            AuditLog.workspace_id.is_(None),
            AuditLog.action.in_(SIGNIN_ACTIONS),
            exists().where(joined.c.user_id == AuditLog.user_id, AuditLog.created_at >= joined.c.created_at),
        ),
    )


def filtered(workspace_id: str, *, action, user_id, since, until):
    conds = [workspace_scope(workspace_id)]
    if action:
        conds.append(AuditLog.action == action)
    if user_id:
        conds.append(AuditLog.user_id == user_id)
    if since:
        conds.append(AuditLog.created_at >= since)
    if until:
        conds.append(AuditLog.created_at <= until)
    return and_(*conds)


def _safe_cell(value: object) -> str:
    """Text for a CSV cell; a leading formula character is neutralised."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _record(row: AuditLog, email: str | None) -> dict:
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "workspace_id": row.workspace_id,
        "user_id": row.user_id,
        "user_email": email,
        "action": row.action,
        "method": row.method,
        "path": row.path,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "status_code": row.status_code,
        "ip_address": row.ip_address,
        "user_agent": row.user_agent,
        "payload": row.payload,
    }


def stream(where, fmt: str, max_rows: int) -> Iterator[bytes]:
    """The export body, ``max_rows`` rows at most, newest first (own DB session)."""
    factory = _session_mod.session_factory
    header = io.StringIO()
    writer = csv.writer(header)
    if fmt == "csv":
        writer.writerow(COLUMNS)
        yield header.getvalue().encode("utf-8")
    sent = 0
    cursor: tuple[datetime, str] | None = None
    with factory() as db:
        while sent < max_rows:
            stmt = select(AuditLog).where(where)
            if cursor is not None:
                at, last_id = cursor
                stmt = stmt.where(
                    or_(AuditLog.created_at < at, and_(AuditLog.created_at == at, AuditLog.id > last_id))
                )
            rows = db.scalars(
                stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.asc()).limit(
                    min(BATCH, max_rows - sent)
                )
            ).all()
            if not rows:
                return
            ids = {r.user_id for r in rows if r.user_id}
            emails = (
                dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all())
                if ids
                else {}
            )
            buf = io.StringIO()
            w = csv.writer(buf)
            for r in rows:
                rec = _record(r, emails.get(r.user_id) if r.user_id else None)
                if fmt == "csv":
                    w.writerow(
                        [
                            _safe_cell(json.dumps(rec[c], default=str, separators=(",", ":")))
                            if c == "payload" and rec[c] is not None
                            else _safe_cell(rec[c])
                            for c in COLUMNS
                        ]
                    )
                else:
                    buf.write(json.dumps(rec, default=str, separators=(",", ":")) + "\n")
            sent += len(rows)
            last = rows[-1]
            cursor = (last.created_at, last.id)
            yield buf.getvalue().encode("utf-8")
            if len(rows) < BATCH:
                return


def count_rows(db, where) -> int:
    return int(db.scalar(select(func.count()).select_from(AuditLog).where(where)) or 0)


def retention_days(ws: Workspace) -> int | None:
    value = (ws.config or {}).get(RETENTION_KEY)
    return int(value) if isinstance(value, int) and value > 0 else None


def apply_retention(now: datetime | None = None) -> int:
    """Delete rows older than each workspace's window; one ``audit.purge`` event per workspace."""
    now = now or datetime.now(UTC)
    total = 0
    with _session_mod.session_factory() as db:
        for ws in db.scalars(select(Workspace)).all():
            days = retention_days(ws)
            if days is None:
                continue
            cutoff = now - timedelta(days=days)
            res = db.execute(
                delete(AuditLog).where(AuditLog.workspace_id == ws.id, AuditLog.created_at < cutoff)
            )
            n = res.rowcount or 0
            if n:
                audit.record_event(
                    db,
                    "audit.purge",
                    workspace_id=ws.id,
                    target_type="workspace",
                    target_id=ws.id,
                    payload={"deleted": n, "older_than": cutoff.isoformat(), "days": days},
                )
                total += n
            db.commit()
    return total
