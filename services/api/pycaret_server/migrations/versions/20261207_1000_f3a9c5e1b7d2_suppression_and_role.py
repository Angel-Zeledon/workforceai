"""Opt-out (suppression) list per workspace, exclusion audit and the customer's AI Act role.

Revision ID: f3a9c5e1b7d2
Revises: e8b2d4f6a1c3
Create Date: 2026-12-07 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f3a9c5e1b7d2"
down_revision = "e8b2d4f6a1c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("deployment_compliance", sa.Column("ai_role", sa.String(length=16)))
    op.add_column(
        "deployment_compliance", sa.Column("ai_role_set_at", sa.DateTime(timezone=True))
    )
    op.create_table(
        "suppression_entries",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.UniqueConstraint("workspace_id", "key_hash", name="uq_suppression_workspace_key"),
    )
    op.create_index("ix_suppression_entries_workspace_id", "suppression_entries", ["workspace_id"])
    op.create_table(
        "suppression_exclusions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("rows_excluded", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_suppression_exclusions_workspace_id", "suppression_exclusions", ["workspace_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_suppression_exclusions_workspace_id", table_name="suppression_exclusions")
    op.drop_table("suppression_exclusions")
    op.drop_index("ix_suppression_entries_workspace_id", table_name="suppression_entries")
    op.drop_table("suppression_entries")
    with op.batch_alter_table("deployment_compliance") as batch:
        batch.drop_column("ai_role_set_at")
        batch.drop_column("ai_role")
