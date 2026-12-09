"""Workspace ownership transfers (GTM-5).

Adds ``workspace_ownership_transfers``. Reversible: downgrade drops the table.

Revision ID: a7c3e9b1d5f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-08 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7c3e9b1d5f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_ownership_transfers",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "from_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "to_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("to_email", sa.String(length=256), nullable=False),
        sa.Column("leave_workspace", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.String(length=36)),
        sa.Column("impact", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("workspace_id", "from_user_id", "to_user_id", "to_email", "status"):
        op.create_index(
            f"ix_workspace_ownership_transfers_{col}", "workspace_ownership_transfers", [col]
        )


def downgrade() -> None:
    for col in ("status", "to_email", "to_user_id", "from_user_id", "workspace_id"):
        op.drop_index(
            f"ix_workspace_ownership_transfers_{col}", table_name="workspace_ownership_transfers"
        )
    op.drop_table("workspace_ownership_transfers")
