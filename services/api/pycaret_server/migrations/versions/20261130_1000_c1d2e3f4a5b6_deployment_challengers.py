"""Challenger models on a deployment (shadow, A/B split) and their logs.

Revision ID: c1d2e3f4a5b6
Revises: c5d9e2a7b4f1
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c1d2e3f4a5b6"
down_revision = "c5d9e2a7b4f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deployment_challengers",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.Column(
            "pipeline_id",
            sa.String(length=36),
            sa.ForeignKey("pipelines.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "registered_model_version_id",
            sa.String(length=36),
            sa.ForeignKey("registered_model_versions.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "trial_id", sa.String(length=36), sa.ForeignKey("trials.id", ondelete="SET NULL")
        ),
        sa.Column("run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL")),
        sa.Column("label", sa.String(length=80)),
        sa.Column("mode", sa.String(length=8), nullable=False, server_default="shadow"),
        sa.Column("split_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("former_champion", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("dropped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
    )
    op.create_index(
        "ix_deployment_challengers_deployment_id", "deployment_challengers", ["deployment_id"]
    )
    op.create_index(
        "ix_deployment_challengers_workspace_id", "deployment_challengers", ["workspace_id"]
    )
    op.create_index(
        "ix_deployment_challengers_pipeline_id", "deployment_challengers", ["pipeline_id"]
    )

    op.create_table(
        "challenger_logs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "challenger_id",
            sa.String(length=36),
            sa.ForeignKey("deployment_challengers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("served", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("n_rows", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Float()),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ok"),
        sa.Column("error", sa.Text()),
        sa.Column("predictions", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_challenger_logs_challenger_id", "challenger_logs", ["challenger_id"])
    op.create_index("ix_challenger_logs_deployment_id", "challenger_logs", ["deployment_id"])
    op.create_index("ix_challenger_logs_request_id", "challenger_logs", ["request_id"])
    op.create_index("ix_challenger_logs_created_at", "challenger_logs", ["created_at"])


def downgrade() -> None:
    op.drop_table("challenger_logs")
    op.drop_table("deployment_challengers")
