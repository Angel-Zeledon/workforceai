"""Write-back of scored lists to CRMs and stores: one row per real push (CRMSYNC).

Adds ``crm_push_runs`` (counts written / skipped / opted out / control, the
monitoring summary). Reversible: downgrade drops the table.

Revision ID: f7d3b9a5c1e8
Revises: f1a3c5e7b9d2
Create Date: 2026-12-08 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f7d3b9a5c1e8"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crm_push_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connection_id",
            sa.String(length=36),
            sa.ForeignKey("connections.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="SET NULL"),
        ),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("target", sa.String(length=32), nullable=False),
        sa.Column("id_column", sa.String(length=128), nullable=False),
        sa.Column("fields", sa.JSON()),
        sa.Column("control_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="queued"),
        sa.Column("counts", sa.JSON()),
        sa.Column("errors", sa.JSON()),
        sa.Column("monitoring", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_crm_push_runs_workspace_id", "crm_push_runs", ["workspace_id"])
    op.create_index("ix_crm_push_runs_deployment_id", "crm_push_runs", ["deployment_id"])
    op.create_index("ix_crm_push_runs_created_at", "crm_push_runs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_crm_push_runs_created_at", table_name="crm_push_runs")
    op.drop_index("ix_crm_push_runs_deployment_id", table_name="crm_push_runs")
    op.drop_index("ix_crm_push_runs_workspace_id", table_name="crm_push_runs")
    op.drop_table("crm_push_runs")
