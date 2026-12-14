"""Dashboards: versioned documents of panels over governed metrics, and public share links.

Adds ``dashboards``, ``dashboard_versions`` and ``dashboard_shares``. Reversible.

Revision ID: c4e6a8b0d2f1
Revises: a8c2e4f6b1d3
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4e6a8b0d2f1"
down_revision = "a8c2e4f6b1d3"
branch_labels = None
depends_on = None


def _fk(target: str, ondelete: str) -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "dashboards",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workspace_id", sa.String(length=36), _fk("workspaces.id", "CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_by", sa.String(length=36), _fk("users.id", "SET NULL")),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dashboards_workspace_id", "dashboards", ["workspace_id"])
    op.create_table(
        "dashboard_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("dashboard_id", sa.String(length=36), _fk("dashboards.id", "CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=300)),
        sa.Column("created_by", sa.String(length=36), _fk("users.id", "SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("dashboard_id", "version", name="uq_dashboard_version"),
    )
    op.create_index("ix_dashboard_versions_dashboard_id", "dashboard_versions", ["dashboard_id"])
    op.create_table(
        "dashboard_shares",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("dashboard_id", sa.String(length=36), _fk("dashboards.id", "CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), _fk("workspaces.id", "CASCADE"), nullable=False),
        sa.Column("created_by", sa.String(length=36), _fk("users.id", "SET NULL")),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("filters", sa.JSON()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by", sa.String(length=36), _fk("users.id", "SET NULL")),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dashboard_shares_dashboard_id", "dashboard_shares", ["dashboard_id"])
    op.create_index("ix_dashboard_shares_workspace_id", "dashboard_shares", ["workspace_id"])
    op.create_index("ix_dashboard_shares_token_hash", "dashboard_shares", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_dashboard_shares_token_hash", table_name="dashboard_shares")
    op.drop_index("ix_dashboard_shares_workspace_id", table_name="dashboard_shares")
    op.drop_index("ix_dashboard_shares_dashboard_id", table_name="dashboard_shares")
    op.drop_table("dashboard_shares")
    op.drop_index("ix_dashboard_versions_dashboard_id", table_name="dashboard_versions")
    op.drop_table("dashboard_versions")
    op.drop_index("ix_dashboards_workspace_id", table_name="dashboards")
    op.drop_table("dashboards")
