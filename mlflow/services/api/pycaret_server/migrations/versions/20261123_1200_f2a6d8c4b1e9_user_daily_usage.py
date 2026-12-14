"""Daily usage ledger per user (hosted-plan abuse limits: runs, logged bytes).

Revision ID: f2a6d8c4b1e9
Revises: f3b8d1a6c2e4
Create Date: 2026-11-23 12:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f2a6d8c4b1e9"
down_revision = "f3b8d1a6c2e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_daily_usage",
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.String(length=10), primary_key=True),
        sa.Column("bucket", sa.String(length=32), primary_key=True),
        sa.Column("used", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_daily_usage")
