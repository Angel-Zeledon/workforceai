"""Reproducibility records, run reproductions and cost management.

Revision ID: f7d2b4a6c8e1
Revises: 9c358a07e5db
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f7d2b4a6c8e1"
down_revision = "9c358a07e5db"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.String(length=36), primary_key=True)


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, *, ondelete: str, nullable: bool, index: bool = True) -> sa.Column:
    return sa.Column(
        name,
        sa.String(length=36),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
        index=index,
    )


def upgrade() -> None:
    op.create_table(
        "repro_environments",
        _id(),
        sa.Column("env_hash", sa.String(length=64), nullable=False),
        sa.Column("python_version", sa.String(length=32), nullable=False),
        sa.Column("platform_name", sa.String(length=160)),
        sa.Column("packages", sa.JSON()),
        sa.Column("engine_versions", sa.JSON()),
        *_stamps(),
    )
    op.create_index("ix_repro_environments_env_hash", "repro_environments", ["env_hash"], unique=True)

    op.create_table(
        "repro_records",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("run_id", "runs.id", ondelete="CASCADE", nullable=False),
        _fk("trial_id", "trials.id", ondelete="CASCADE", nullable=True),
        sa.Column("scope", sa.String(length=8), nullable=False),
        sa.Column("scope_key", sa.String(length=40), nullable=False),
        sa.Column("origin", sa.String(length=8), nullable=False),
        sa.Column("data_hash", sa.String(length=64), index=True),
        sa.Column("data_hash_source", sa.String(length=20)),
        sa.Column("data_version", sa.Integer()),
        sa.Column("dataset_id", sa.String(length=36)),
        sa.Column("data_source_id", sa.String(length=36)),
        sa.Column("data_ref", sa.JSON()),
        sa.Column("pipeline_spec_id", sa.String(length=36)),
        sa.Column("pipeline_spec_version", sa.Integer()),
        sa.Column("spec_hash", sa.String(length=64)),
        sa.Column("git_commit", sa.String(length=64)),
        sa.Column("git_dirty", sa.Boolean()),
        sa.Column("git_repo", sa.String(length=300)),
        _fk("environment_id", "repro_environments.id", ondelete="RESTRICT", nullable=True),
        sa.Column("image_digest", sa.String(length=100)),
        sa.Column("seeds", sa.JSON()),
        sa.Column("hardware", sa.JSON()),
        sa.Column("warnings", sa.JSON()),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        *_stamps(),
        sa.UniqueConstraint("run_id", "scope_key", name="uq_repro_record_scope"),
    )

    op.create_table(
        "run_reproductions",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("source_run_id", "runs.id", ondelete="CASCADE", nullable=False),
        _fk("new_run_id", "runs.id", ondelete="SET NULL", nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, index=True),
        sa.Column("rtol", sa.Float(), nullable=False),
        sa.Column("atol", sa.Float(), nullable=False),
        sa.Column("request_info", sa.JSON()),
        sa.Column("report", sa.JSON()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        *_stamps(),
    )

    op.create_table(
        "cost_prices",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("target", sa.String(length=60), nullable=False),
        sa.Column("cpu_hour_micro", sa.BigInteger(), nullable=False),
        sa.Column("gpu_hour_micro", sa.BigInteger(), nullable=False),
        sa.Column("mem_gb_hour_micro", sa.BigInteger(), nullable=False),
        sa.Column("default_cpu_cores", sa.Float(), nullable=False),
        sa.Column("default_mem_gb", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        _fk("updated_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        *_stamps(),
        sa.UniqueConstraint("workspace_id", "target", name="uq_cost_price_target"),
    )

    op.create_table(
        "cost_usage",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False, index=False),
        sa.Column("project_id", sa.String(length=36), index=True),
        sa.Column("experiment_id", sa.String(length=36), index=True),
        sa.Column("run_id", sa.String(length=36), index=True),
        sa.Column("user_id", sa.String(length=36), index=True),
        sa.Column("subject_kind", sa.String(length=16), nullable=False),
        sa.Column("subject_id", sa.String(length=36), nullable=False, index=True),
        sa.Column("bucket", sa.String(length=16), nullable=False),
        sa.Column("target", sa.String(length=60), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("cpu_cores", sa.Float(), nullable=False),
        sa.Column("gpu_count", sa.Float(), nullable=False),
        sa.Column("mem_gb", sa.Float(), nullable=False),
        sa.Column("cpu_hours", sa.Float(), nullable=False),
        sa.Column("gpu_hours", sa.Float(), nullable=False),
        sa.Column("mem_gb_hours", sa.Float(), nullable=False),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("subject_kind", "subject_id", "bucket", name="uq_cost_usage_slice"),
    )
    op.create_index("ix_cost_usage_ws_ended", "cost_usage", ["workspace_id", "ended_at"])

    op.create_table(
        "cost_budgets",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("scope_kind", sa.String(length=12), nullable=False),
        sa.Column("scope_id", sa.String(length=36)),
        sa.Column("amount_micro", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("warn_pct", sa.Integer(), nullable=False),
        sa.Column("block_new_jobs", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("include_llm", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        *_stamps(),
    )

    op.create_table(
        "cost_budget_alerts",
        _id(),
        _fk("budget_id", "cost_budgets.id", ondelete="CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("period_key", sa.String(length=7), nullable=False),
        sa.Column("level", sa.String(length=10), nullable=False),
        sa.Column("spent_micro", sa.BigInteger(), nullable=False),
        sa.Column("amount_micro", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("budget_id", "period_key", "level", name="uq_cost_budget_alert"),
    )


    # Budget alert emails: a per-user switch, on by default.
    with op.batch_alter_table("notification_preferences") as batch:
        batch.add_column(
            sa.Column("cost_alert", sa.Boolean(), nullable=False, server_default=sa.true())
        )


def downgrade() -> None:
    with op.batch_alter_table("notification_preferences") as batch:
        batch.drop_column("cost_alert")
    for table in (
        "cost_budget_alerts",
        "cost_budgets",
        "cost_usage",
        "cost_prices",
        "run_reproductions",
        "repro_records",
        "repro_environments",
    ):
        op.drop_table(table)
