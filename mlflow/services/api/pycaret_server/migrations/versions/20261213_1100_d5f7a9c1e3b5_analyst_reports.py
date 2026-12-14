"""Scheduled reports and threshold alerts: report_schedules, report_runs.

Revision ID: d5f7a9c1e3b5
Revises: c4e6a8b0d2f5
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d5f7a9c1e3b5"
down_revision = "c4e6a8b0d2f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_schedules",
        sa.Column("id", sa.String(length=36), primary_key=True),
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
        sa.Column("language", sa.String(length=2), nullable=False, server_default="en"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("mode", sa.String(length=8), nullable=False, server_default="report"),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("timetable", sa.JSON(), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("delivery", sa.JSON(), nullable=False),
        sa.Column("alert", sa.JSON()),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("failure_notified_at", sa.DateTime(timezone=True)),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_report_schedules_workspace_id", "report_schedules", ["workspace_id"])
    op.create_index("ix_report_schedules_data_source_id", "report_schedules", ["data_source_id"])
    op.create_index("ix_report_schedules_created_by", "report_schedules", ["created_by"])

    op.create_table(
        "report_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "schedule_id",
            sa.String(length=36),
            sa.ForeignKey("report_schedules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("trigger", sa.String(length=10), nullable=False, server_default="schedule"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("rows", sa.Integer()),
        sa.Column("value", sa.Float()),
        sa.Column("previous_value", sa.Float()),
        sa.Column("alert_fired", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("delivered_to", sa.JSON()),
        sa.Column("details", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_report_runs_schedule_id", "report_runs", ["schedule_id"])
    op.create_index("ix_report_runs_workspace_id", "report_runs", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_report_runs_workspace_id", table_name="report_runs")
    op.drop_index("ix_report_runs_schedule_id", table_name="report_runs")
    op.drop_table("report_runs")
    op.drop_index("ix_report_schedules_created_by", table_name="report_schedules")
    op.drop_index("ix_report_schedules_data_source_id", table_name="report_schedules")
    op.drop_index("ix_report_schedules_workspace_id", table_name="report_schedules")
    op.drop_table("report_schedules")
