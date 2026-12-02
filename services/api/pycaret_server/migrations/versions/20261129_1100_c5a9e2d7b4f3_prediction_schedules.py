"""Scheduled predictions: schedules and their runs.

Revision ID: c5a9e2d7b4f3
Revises: b3e7c1a9d5f2
Create Date: 2026-11-29 11:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c5a9e2d7b4f3"
down_revision = "b3e7c1a9d5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prediction_schedules",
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
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="SET NULL"),
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("timetable", sa.JSON(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("output", sa.JSON(), nullable=False),
        sa.Column("delivery", sa.JSON(), nullable=False),
        sa.Column("link_token_hash", sa.String(length=64)),
        sa.Column("link_created_at", sa.DateTime(timezone=True)),
        sa.Column("link_rotated_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("failure_notified_at", sa.DateTime(timezone=True)),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    op.create_index("ix_prediction_schedules_workspace_id", "prediction_schedules", ["workspace_id"])
    op.create_index("ix_prediction_schedules_deployment_id", "prediction_schedules", ["deployment_id"])
    op.create_index("ix_prediction_schedules_data_source_id", "prediction_schedules", ["data_source_id"])
    op.create_index("ix_prediction_schedules_created_by", "prediction_schedules", ["created_by"])
    op.create_index(
        "ix_prediction_schedules_link_token_hash",
        "prediction_schedules",
        ["link_token_hash"],
        unique=True,
    )

    op.create_table(
        "prediction_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "schedule_id",
            sa.String(length=36),
            sa.ForeignKey("prediction_schedules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("rows_in", sa.Integer()),
        sa.Column("rows_matched", sa.Integer()),
        sa.Column("rows_out", sa.Integer()),
        sa.Column("output_uri", sa.String(length=1024)),
        sa.Column("output_bytes", sa.Integer()),
        sa.Column("output_expires_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("details", sa.JSON()),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    for col in ("schedule_id", "workspace_id", "job_id", "status", "created_by"):
        op.create_index(f"ix_prediction_runs_{col}", "prediction_runs", [col])


def downgrade() -> None:
    for col in ("created_by", "status", "job_id", "workspace_id", "schedule_id"):
        op.drop_index(f"ix_prediction_runs_{col}", table_name="prediction_runs")
    op.drop_table("prediction_runs")
    op.drop_index("ix_prediction_schedules_link_token_hash", table_name="prediction_schedules")
    op.drop_index("ix_prediction_schedules_created_by", table_name="prediction_schedules")
    op.drop_index("ix_prediction_schedules_data_source_id", table_name="prediction_schedules")
    op.drop_index("ix_prediction_schedules_deployment_id", table_name="prediction_schedules")
    op.drop_index("ix_prediction_schedules_workspace_id", table_name="prediction_schedules")
    op.drop_table("prediction_schedules")
