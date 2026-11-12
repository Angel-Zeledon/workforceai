"""Add drift_alerts and retrain_decisions.

Revision ID: e70c762be3f4
Revises: a4e7c2b9d150
Create Date: 2026-11-11 18:00:00.000000+00:00

Additive: fired drift-threshold alerts (one row per incident), the audit
log of guarded scheduled retrains (promoted / kept / failed / skipped) and
``deployments.live_since`` (when the served pipeline went live; drift checks
pin their reference window to the logs right after it).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e70c762be3f4"
down_revision = "a4e7c2b9d150"
branch_labels = None
depends_on = None


def _fk(name: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(
        name,
        sa.String(length=36),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.add_column("deployments", sa.Column("live_since", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "drift_alerts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("deployment_id", "deployments.id", "CASCADE", nullable=False),
        _fk("drift_report_id", "drift_reports.id", "SET NULL"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("psi_threshold", sa.Float(), nullable=False),
        sa.Column("breached_features", sa.JSON(), nullable=False),
        sa.Column("max_psi", sa.Float(), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.Column("clean_streak", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        _fk("acknowledged_by", "users.id", "SET NULL"),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notifications", sa.JSON(), nullable=True),
    )
    for col in ("workspace_id", "deployment_id", "drift_report_id", "status", "acknowledged_by"):
        op.create_index(f"ix_drift_alerts_{col}", "drift_alerts", [col])

    op.create_table(
        "retrain_decisions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("deployment_id", "deployments.id", "CASCADE", nullable=False),
        _fk("schedule_id", "scheduled_jobs.id", "SET NULL"),
        _fk("run_id", "runs.id", "SET NULL"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("primary_metric", sa.String(length=64), nullable=True),
        sa.Column("higher_is_better", sa.Boolean(), nullable=True),
        sa.Column("margin", sa.Float(), nullable=False),
        sa.Column("margin_type", sa.String(length=16), nullable=False),
        sa.Column("current_value", sa.Float(), nullable=True),
        sa.Column("candidate_value", sa.Float(), nullable=True),
        _fk("candidate_trial_id", "trials.id", "SET NULL"),
        _fk("previous_pipeline_id", "pipelines.id", "SET NULL"),
        _fk("new_pipeline_id", "pipelines.id", "SET NULL"),
        _fk("pipeline_spec_id", "pipeline_specs.id", "SET NULL"),
        sa.Column("pipeline_spec_version", sa.Integer(), nullable=True),
        _fk("dataset_id", "datasets.id", "SET NULL"),
        sa.Column("dataset_version", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        _fk("created_by", "users.id", "SET NULL"),
    )
    for col in (
        "workspace_id",
        "deployment_id",
        "schedule_id",
        "run_id",
        "status",
        "candidate_trial_id",
        "previous_pipeline_id",
        "new_pipeline_id",
        "pipeline_spec_id",
        "dataset_id",
        "created_by",
    ):
        op.create_index(f"ix_retrain_decisions_{col}", "retrain_decisions", [col])


def downgrade() -> None:
    op.drop_table("retrain_decisions")
    op.drop_table("drift_alerts")
    op.drop_column("deployments", "live_since")
