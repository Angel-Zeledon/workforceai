"""Analyst SQL: saved queries and their versions.

Revision ID: e7b3d9f1a5c8
Revises: c4e6a8b0d2f1
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7b3d9f1a5c8"
down_revision = "c4e6a8b0d2f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_queries",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("owner_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "connection_id", sa.String(length=36), sa.ForeignKey("connections.id", ondelete="SET NULL")
        ),
        sa.Column(
            "data_source_id", sa.String(length=36), sa.ForeignKey("data_sources.id", ondelete="SET NULL")
        ),
        sa.Column("mode", sa.String(length=8), nullable=False),
        sa.Column("sql_text", sa.Text()),
        sa.Column("spec", sa.JSON()),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_saved_query_name"),
    )
    op.create_index("ix_saved_queries_workspace_id", "saved_queries", ["workspace_id"])
    op.create_index("ix_saved_queries_owner_id", "saved_queries", ["owner_id"])
    op.create_index("ix_saved_queries_connection_id", "saved_queries", ["connection_id"])
    op.create_index("ix_saved_queries_data_source_id", "saved_queries", ["data_source_id"])
    op.create_table(
        "saved_query_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "saved_query_id",
            sa.String(length=36),
            sa.ForeignKey("saved_queries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=8), nullable=False),
        sa.Column("sql_text", sa.Text()),
        sa.Column("spec", sa.JSON()),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("connection_id", sa.String(length=36)),
        sa.Column("data_source_id", sa.String(length=36)),
        sa.Column("note", sa.String(length=300)),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("saved_query_id", "version", name="uq_saved_query_version"),
    )
    op.create_index("ix_saved_query_versions_saved_query_id", "saved_query_versions", ["saved_query_id"])
    op.create_index("ix_saved_query_versions_workspace_id", "saved_query_versions", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_saved_query_versions_workspace_id", table_name="saved_query_versions")
    op.drop_index("ix_saved_query_versions_saved_query_id", table_name="saved_query_versions")
    op.drop_table("saved_query_versions")
    op.drop_index("ix_saved_queries_data_source_id", table_name="saved_queries")
    op.drop_index("ix_saved_queries_connection_id", table_name="saved_queries")
    op.drop_index("ix_saved_queries_owner_id", table_name="saved_queries")
    op.drop_index("ix_saved_queries_workspace_id", table_name="saved_queries")
    op.drop_table("saved_queries")
