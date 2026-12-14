"""Add ``trials.is_baseline`` (baseline dummy-model trial flag).

Revision ID: 7c3e9a5d2b84
Revises: e70c762be3f4
Create Date: 2026-11-11 19:00:00.000000+00:00

Additive: one non-null boolean column defaulting to false, so existing
trials are unaffected.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "7c3e9a5d2b84"
down_revision = "e70c762be3f4"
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
