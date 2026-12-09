"""Model validation reports and ongoing-monitoring reports (WAVE 10 valreport).

Adds ``validation_reports``: one row per report version (draft or final) of a
validation report of a trial or a monitoring report of a deployment, tied to
the model file by ``artifact_sha256``. Reversible: downgrade drops the table.

Revision ID: b7d2e4f6a813
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b7d2e4f6a813"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "validation_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200)),
        sa.Column("run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL")),
        sa.Column(
            "trial_id", sa.String(length=36), sa.ForeignKey("trials.id", ondelete="SET NULL")
        ),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "pipeline_id", sa.String(length=36), sa.ForeignKey("pipelines.id", ondelete="SET NULL")
        ),
        sa.Column("artifact_sha256", sa.String(length=64)),
        sa.Column("texts", sa.JSON()),
        sa.Column("config", sa.JSON()),
        sa.Column("results", sa.JSON()),
        sa.Column("overall", sa.String(length=8)),
        sa.Column("computed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.Column(
            "finalized_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("content_sha256", sa.String(length=64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_validation_reports_workspace_id", "validation_reports", ["workspace_id"])
    op.create_index("ix_validation_reports_kind", "validation_reports", ["kind"])
    op.create_index("ix_validation_reports_run_id", "validation_reports", ["run_id"])
    op.create_index("ix_validation_reports_trial_id", "validation_reports", ["trial_id"])
    op.create_index("ix_validation_reports_deployment_id", "validation_reports", ["deployment_id"])


def downgrade() -> None:
    op.drop_index("ix_validation_reports_deployment_id", table_name="validation_reports")
    op.drop_index("ix_validation_reports_trial_id", table_name="validation_reports")
    op.drop_index("ix_validation_reports_run_id", table_name="validation_reports")
    op.drop_index("ix_validation_reports_kind", table_name="validation_reports")
    op.drop_index("ix_validation_reports_workspace_id", table_name="validation_reports")
    op.drop_table("validation_reports")
