"""Add user_project_states.

Revision ID: f3b8d1a6c2e4
Revises: e7c3b9a1d4f6
Create Date: 2026-11-23 10:00:00.000000+00:00

Additive. Where each person was in each step of a project and their unsaved
pipeline drafts lived only in the browser; this table keeps them per user and
project so they follow the person to another device. No backfill.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f3b8d1a6c2e4"
down_revision = "e7c3b9a1d4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_project_states",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.UniqueConstraint("user_id", "project_id", "key", name="uq_user_project_state"),
    )
    op.create_index("ix_user_project_states_user_id", "user_project_states", ["user_id"])
    op.create_index("ix_user_project_states_project_id", "user_project_states", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_user_project_states_project_id", table_name="user_project_states")
    op.drop_index("ix_user_project_states_user_id", table_name="user_project_states")
    op.drop_table("user_project_states")
