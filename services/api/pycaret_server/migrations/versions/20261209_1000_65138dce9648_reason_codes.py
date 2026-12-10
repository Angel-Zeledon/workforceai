"""Adverse-action reason code table per deployment.

Revision ID: 65138dce9648
Revises: a7d3e9c1b5f4
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "65138dce9648"
down_revision = "a7d3e9c1b5f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deployment_reason_codes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("adverse_decision", sa.String(length=3), nullable=False, server_default="yes"),
        sa.Column("top_n", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("method", sa.String(length=24), nullable=False, server_default="shapley"),
        sa.Column("baseline", sa.String(length=12), nullable=False, server_default="approved"),
        sa.Column("language", sa.String(length=2), nullable=False, server_default="en"),
        sa.Column("settings", sa.JSON()),
        sa.Column("entries", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reference", sa.JSON()),
        sa.Column("last_check", sa.JSON()),
        sa.Column("last_check_at", sa.DateTime(timezone=True)),
        sa.Column("updated_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_deployment_reason_codes_deployment_id",
        "deployment_reason_codes",
        ["deployment_id"],
        unique=True,
    )
    op.create_index(
        "ix_deployment_reason_codes_workspace_id", "deployment_reason_codes", ["workspace_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_deployment_reason_codes_workspace_id", table_name="deployment_reason_codes")
    op.drop_index("ix_deployment_reason_codes_deployment_id", table_name="deployment_reason_codes")
    op.drop_table("deployment_reason_codes")
