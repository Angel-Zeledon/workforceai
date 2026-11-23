"""Daily run ledger per user and plan (hosted free-plan abuse limits).

Revision ID: f2a6d8c4b1e9
Revises: e7c3b9a1d4f6
Create Date: 2026-11-23 12:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f2a6d8c4b1e9"
down_revision = "e7c3b9a1d4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_run_usage",
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.String(length=10), primary_key=True),
        sa.Column("plan", sa.String(length=16), primary_key=True),
        sa.Column("runs", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_run_usage")
