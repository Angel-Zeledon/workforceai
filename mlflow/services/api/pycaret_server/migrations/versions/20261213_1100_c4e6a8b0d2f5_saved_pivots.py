"""Saved pivots (name, data source, spec, owner).

Revision ID: c4e6a8b0d2f5
Revises: e7b3d9f1a5c8
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4e6a8b0d2f5"
down_revision = "e7b3d9f1a5c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_pivots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_source_id", sa.String(36), sa.ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "data_source_id", "name", name="uq_saved_pivot_name"),
    )
    op.create_index("ix_saved_pivots_workspace_id", "saved_pivots", ["workspace_id"])
    op.create_index("ix_saved_pivots_data_source_id", "saved_pivots", ["data_source_id"])


def downgrade() -> None:
    op.drop_index("ix_saved_pivots_data_source_id", table_name="saved_pivots")
    op.drop_index("ix_saved_pivots_workspace_id", table_name="saved_pivots")
    op.drop_table("saved_pivots")
