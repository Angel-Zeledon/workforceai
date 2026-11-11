"""Add ``trials.is_baseline`` (baseline dummy-model trial flag).

Revision ID: 7c3e9a5d2b84
Revises: a8b9c0d1e2f3
Create Date: 2026-11-11 15:00:00.000000+00:00

Additive: one non-null boolean column defaulting to false, so existing
trials are unaffected.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "7c3e9a5d2b84"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("trials") as batch:
        batch.add_column(
            sa.Column("is_baseline", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("trials") as batch:
        batch.drop_column("is_baseline")
