"""Per-user UI state (persona preset, recents, pins, nav groups) for nav-personas.

Revision ID: a916cc235fe8
Revises: b3d5f7a9c1e2
Create Date: 2026-12-13 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a916cc235fe8"
down_revision = "b3d5f7a9c1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_ui_states",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "key", name="uq_user_ui_state"),
    )
    op.create_index("ix_user_ui_states_user_id", "user_ui_states", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_ui_states_user_id", table_name="user_ui_states")
    op.drop_table("user_ui_states")
