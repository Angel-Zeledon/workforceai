"""Add batch_predictions table (file-based batch predictions).

Revision ID: e709b6490536
Revises: b9c0d1e2f3a4
Create Date: 2026-11-11 12:00:00.000000+00:00

Additive: one new table tracking uploaded-file batch predictions against a
Deployment. No existing table changes.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e709b6490536"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "batch_predictions",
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
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            sa.String(length=36),
            sa.ForeignKey("jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("input_format", sa.String(length=16), nullable=False),
        sa.Column("input_filename", sa.String(length=255), nullable=True),
        sa.Column("input_uri", sa.String(length=1024), nullable=False),
        sa.Column("input_bytes", sa.Integer(), nullable=True),
        sa.Column("output_uri", sa.String(length=1024), nullable=True),
        sa.Column("output_filename", sa.String(length=255), nullable=True),
        sa.Column("n_rows", sa.Integer(), nullable=True),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_batch_predictions_workspace_id", "batch_predictions", ["workspace_id"])
    op.create_index("ix_batch_predictions_deployment_id", "batch_predictions", ["deployment_id"])
    op.create_index("ix_batch_predictions_job_id", "batch_predictions", ["job_id"])
    op.create_index("ix_batch_predictions_status", "batch_predictions", ["status"])
    op.create_index("ix_batch_predictions_created_by", "batch_predictions", ["created_by"])


def downgrade() -> None:
    op.drop_index("ix_batch_predictions_created_by", table_name="batch_predictions")
    op.drop_index("ix_batch_predictions_status", table_name="batch_predictions")
    op.drop_index("ix_batch_predictions_job_id", table_name="batch_predictions")
    op.drop_index("ix_batch_predictions_deployment_id", table_name="batch_predictions")
    op.drop_index("ix_batch_predictions_workspace_id", table_name="batch_predictions")
    op.drop_table("batch_predictions")
