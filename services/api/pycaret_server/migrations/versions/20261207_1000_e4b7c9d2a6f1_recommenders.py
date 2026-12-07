"""Product recommenders trained from an interactions table.

Revision ID: e4b7c9d2a6f1
Revises: c5f1a8d3e7b9
Create Date: 2026-12-07 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4b7c9d2a6f1"
down_revision = "c5f1a8d3e7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recommenders",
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
            sa.ForeignKey("data_sources.id", ondelete="SET NULL"),
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("user_column", sa.String(length=200), nullable=False),
        sa.Column("item_column", sa.String(length=200), nullable=False),
        sa.Column("value_column", sa.String(length=200)),
        sa.Column("time_column", sa.String(length=200)),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("k", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("n_users", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("n_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("n_interactions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("model_blob", sa.LargeBinary()),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("calls_total", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_recommender_name"),
    )
    op.create_index("ix_recommenders_workspace_id", "recommenders", ["workspace_id"])
    op.create_index("ix_recommenders_data_source_id", "recommenders", ["data_source_id"])


def downgrade() -> None:
    op.drop_index("ix_recommenders_data_source_id", table_name="recommenders")
    op.drop_index("ix_recommenders_workspace_id", table_name="recommenders")
    op.drop_table("recommenders")
