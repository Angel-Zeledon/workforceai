"""Governed metric definitions and the metric used by an ask-your-data answer.

Adds ``metric_definitions`` and ``metric_versions`` and ``data_chat_turns.metric_info``.
Reversible: downgrade drops exactly these.

Revision ID: a7c3e1d5b9f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-08 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7c3e1d5b9f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "metric_definitions",
        sa.Column("id", sa.String(length=36), primary_key=True),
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
        sa.Column("slug", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("owner_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("seeded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "data_source_id", "slug", name="uq_metric_slug"),
    )
    op.create_index("ix_metric_definitions_workspace_id", "metric_definitions", ["workspace_id"])
    op.create_index("ix_metric_definitions_data_source_id", "metric_definitions", ["data_source_id"])
    op.create_table(
        "metric_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "metric_id",
            sa.String(length=36),
            sa.ForeignKey("metric_definitions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=300)),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("approved_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("metric_id", "version", name="uq_metric_version"),
    )
    op.create_index("ix_metric_versions_metric_id", "metric_versions", ["metric_id"])
    with op.batch_alter_table("data_chat_turns") as batch:
        batch.add_column(sa.Column("metric_info", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("data_chat_turns") as batch:
        batch.drop_column("metric_info")
    op.drop_index("ix_metric_versions_metric_id", table_name="metric_versions")
    op.drop_table("metric_versions")
    op.drop_index("ix_metric_definitions_data_source_id", table_name="metric_definitions")
    op.drop_index("ix_metric_definitions_workspace_id", table_name="metric_definitions")
    op.drop_table("metric_definitions")
