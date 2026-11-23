"""Backfill explicit scopes on API keys that stored none.

Revision ID: d1e5a7c93b24
Revises: d4e8a2c6f1b3
Create Date: 2026-11-22 14:00:00.000000+00:00

A key with NULL / empty ``scopes`` used to mean full read + write + predict.
The server now treats such a key as read-only (least privilege), so existing
keys are rewritten to the explicit ``["predict", "read", "write"]`` they
effectively held: no integration loses access on upgrade, and the implicit
"no scopes = everything" default is gone. Revoke and re-mint keys that
should be narrower. Downgrade leaves the explicit scopes in place (a
superset-compatible state).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d1e5a7c93b24"
down_revision = "d4e8a2c6f1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    api_keys = sa.table("api_keys", sa.column("scopes", sa.JSON()))
    bind = op.get_bind()
    # NULL (SQL) and JSON null / [] all mean "no scopes". Cast to text so the
    # comparison is dialect independent.
    bind.execute(
        sa.update(api_keys)
        .where(
            sa.or_(
                api_keys.c.scopes.is_(None),
                sa.cast(api_keys.c.scopes, sa.Text).in_(["null", "[]"]),
            )
        )
        .values(scopes=["predict", "read", "write"])
    )


def downgrade() -> None:
    pass
