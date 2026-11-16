"""Redact secrets already in audit_logs; add users.token_version, sessions.rotated_at.

Revision ID: a3522c874369
Revises: c4e7a2d9b1f3
Create Date: 2026-11-15 11:00:00.000000+00:00

Security package sau.

- AU-1: the audit middleware used to persist workspace secret values,
  webhook signing secrets, Slack-style webhook URLs and connection
  headers in clear. Existing rows are rewritten with the same rules the
  middleware now applies (frozen here, so later edits to
  ``pycaret_server.redaction`` cannot change what this revision did).
  Legacy rows holding a scalar body as ``{"_value": <raw>}`` are redacted
  too. The redaction is one-way: downgrade does not (cannot) restore it,
  and re-running it is a no-op (every output is a fixed point).
- AU-3: ``users.token_version`` (int, default 0). Access tokens carry it as
  the ``tv`` claim and must match; password change / reset and
  refresh-token reuse bump it. Tokens minted before this revision have no
  ``tv`` and count as 0, so nobody is logged out by the upgrade.
- AU-8: ``sessions.rotated_at``, set only when a refresh token is exchanged.
  Reuse detection fires only for rotated rows, never for sessions revoked
  by logout, password change or reset.
"""

from __future__ import annotations

import re

import sqlalchemy as sa
from alembic import op

revision = "a3522c874369"
down_revision = "c4e7a2d9b1f3"
branch_labels = None
depends_on = None

_REDACTED = "***REDACTED***"
_EXACT = frozenset(
    {
        "value",
        "secret",
        "headers",
        "auth",
        "dsn",
        "connection_string",
        "confirm_email",
        "plaintext_token",
        "webhook_url",
        "password_hash",
        "api_key_encrypted",
    }
)
_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "authorization",
    "cookie",
    "service_account",
)
_SECRET_ROUTES = (
    re.compile(r"^/workspaces/[^/]+/secrets(/|$)"),
    re.compile(r"^/workspaces/[^/]+/webhooks(/|$)"),
    re.compile(r"^/webhooks(/|$)"),
    re.compile(r"^/workspaces/[^/]+/connections(/|$)"),
    re.compile(r"^/workspaces/[^/]+/llm/settings(/|$)"),
    re.compile(r"^/auth/api-keys(/|$)"),
)
_URL_USERINFO = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)(?P<userinfo>[^/@\s]+)@")


def _secret_key(key: str) -> bool:
    k = key.strip().lower().replace("-", "_")
    return k in _EXACT or any(s in k for s in _SUBSTRINGS)


def _scrub(obj):
    if isinstance(obj, dict):
        return {
            k: (_REDACTED if isinstance(k, str) and _secret_key(k) else _scrub(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    if isinstance(obj, str) and "@" in obj and "://" in obj:
        return _URL_USERINFO.sub(lambda m: f"{m.group('scheme')}***@", obj)
    return obj


def _redact(path: str, payload):
    raw = "/" + (path or "").removeprefix("/api/v1").strip("/")
    if any(p.match(raw) for p in _SECRET_ROUTES):
        if isinstance(payload, dict) and payload.get("_redacted"):
            return payload
        fields = sorted(str(k) for k in payload) if isinstance(payload, dict) else []
        return {"_redacted": "secret-bearing route", "_fields": fields}
    if isinstance(payload, dict) and set(payload) == {"_value"}:
        return {"_value": _REDACTED}
    return _scrub(payload)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("sessions", sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True))

    audit = sa.table(
        "audit_logs",
        sa.column("id", sa.String),
        sa.column("path", sa.String),
        sa.column("payload", sa.JSON),
    )
    bind = op.get_bind()
    last_id = ""
    while True:
        rows = bind.execute(
            sa.select(audit.c.id, audit.c.path, audit.c.payload)
            .where(audit.c.payload.isnot(None), audit.c.id > last_id)
            .order_by(audit.c.id)
            .limit(500)
        ).all()
        if not rows:
            break
        for rid, path, payload in rows:
            cleaned = _redact(path, payload)
            if cleaned != payload:
                bind.execute(audit.update().where(audit.c.id == rid).values(payload=cleaned))
        last_id = rows[-1][0]


def downgrade() -> None:
    with op.batch_alter_table("sessions") as batch:
        batch.drop_column("rotated_at")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("token_version")
