"""Ask your data: one row per question and answer, per user and data source.

Revision ID: c5a1d7e3b902
Revises: b3e7c1a9d5f2
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c5a1d7e3b902"
down_revision = "b3e7c1a9d5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_chat_turns",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("source", sa.String(length=12), nullable=False),
        sa.Column("question", sa.Text()),
        sa.Column("plan", sa.JSON()),
        sa.Column("result", sa.JSON()),
        sa.Column("summary", sa.Text()),
        sa.Column("model", sa.String(length=128)),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
    )
    op.create_index("ix_data_chat_turns_workspace_id", "data_chat_turns", ["workspace_id"])
    op.create_index("ix_data_chat_turns_data_source_id", "data_chat_turns", ["data_source_id"])
    op.create_index("ix_data_chat_turns_user_id", "data_chat_turns", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_data_chat_turns_user_id", table_name="data_chat_turns")
    op.drop_index("ix_data_chat_turns_data_source_id", table_name="data_chat_turns")
    op.drop_index("ix_data_chat_turns_workspace_id", table_name="data_chat_turns")
    op.drop_table("data_chat_turns")
