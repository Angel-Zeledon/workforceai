"""Saved key-driver summaries that refresh on a timetable.

Revision ID: d6a4c8e1f3b5
Revises: f6c2a9d4e8b1
Create Date: 2026-12-07 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d6a4c8e1f3b5"
down_revision = "f6c2a9d4e8b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "driver_digests",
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
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("timetable", sa.JSON(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("language", sa.String(length=8), nullable=False, server_default="en"),
        sa.Column("use_llm", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("delivery", sa.JSON(), nullable=False),
        sa.Column("latest", sa.JSON()),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("last_error_code", sa.String(length=64)),
        sa.Column("last_error_params", sa.JSON()),
        sa.Column("failure_notified_at", sa.DateTime(timezone=True)),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
    )
    op.create_index("ix_driver_digests_workspace_id", "driver_digests", ["workspace_id"])
    op.create_index("ix_driver_digests_data_source_id", "driver_digests", ["data_source_id"])
    op.create_index("ix_driver_digests_created_by", "driver_digests", ["created_by"])


def downgrade() -> None:
    op.drop_index("ix_driver_digests_created_by", table_name="driver_digests")
    op.drop_index("ix_driver_digests_data_source_id", table_name="driver_digests")
    op.drop_index("ix_driver_digests_workspace_id", table_name="driver_digests")
    op.drop_table("driver_digests")
