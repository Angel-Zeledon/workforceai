"""Model approvals, saved batch jobs, holdout evaluations, status samples.

Revision ID: a5e1c7d3b9f2
Revises: c5f1a8d3e7b9
Create Date: 2026-12-07 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a5e1c7d3b9f2"
down_revision = "c5f1a8d3e7b9"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _ws() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(length=36),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )


def _dep() -> sa.Column:
    return sa.Column(
        "deployment_id",
        sa.String(length=36),
        sa.ForeignKey("deployments.id", ondelete="CASCADE"),
        nullable=False,
    )


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def upgrade() -> None:
    op.create_table(
        "model_approvals",
        *_base(),
        _ws(),
        _dep(),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("challenger_id", sa.String(length=36)),
        sa.Column("pipeline_id", sa.String(length=36)),
        sa.Column("model_label", sa.String(length=160)),
        _user("requested_by"),
        sa.Column("request_note", sa.String(length=500)),
        _user("decided_by"),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_reason", sa.String(length=500)),
    )
    op.create_index("ix_model_approvals_workspace_id", "model_approvals", ["workspace_id"])
    op.create_index("ix_model_approvals_deployment_id", "model_approvals", ["deployment_id"])
    op.create_index("ix_model_approvals_state", "model_approvals", ["state"])

    op.create_table(
        "batch_job_definitions",
        *_base(),
        _ws(),
        _dep(),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("options", sa.JSON()),
        _user("created_by"),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("run_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_batch_job_definitions_workspace_id", "batch_job_definitions", ["workspace_id"])
    op.create_index(
        "ix_batch_job_definitions_deployment_id", "batch_job_definitions", ["deployment_id"]
    )

    op.create_table(
        "holdout_evaluations",
        *_base(),
        _ws(),
        _dep(),
        sa.Column("pipeline_id", sa.String(length=36)),
        sa.Column("filename", sa.String(length=255)),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("n_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metrics", sa.JSON()),
        sa.Column("details", sa.JSON()),
        _user("created_by"),
    )
    op.create_index("ix_holdout_evaluations_workspace_id", "holdout_evaluations", ["workspace_id"])
    op.create_index("ix_holdout_evaluations_deployment_id", "holdout_evaluations", ["deployment_id"])

    op.create_table(
        "status_samples",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("component", sa.String(length=24), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("checks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("component", "day", name="uq_status_samples_component_day"),
    )
    op.create_index("ix_status_samples_component", "status_samples", ["component"])
    op.create_index("ix_status_samples_day", "status_samples", ["day"])


def downgrade() -> None:
    op.drop_table("status_samples")
    op.drop_table("holdout_evaluations")
    op.drop_table("batch_job_definitions")
    op.drop_table("model_approvals")
