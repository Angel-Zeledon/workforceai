"""DAG pipelines: pipelines, versions, runs, step runs, triggers, cache, scheduler lease.

Revision ID: f7d2a4c6e8b1
Revises: b8d4f2a6c1e9
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f7d2a4c6e8b1"
down_revision = "b8d4f2a6c1e9"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(table: str, ondelete: str = "CASCADE") -> sa.ForeignKey:
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "pipedag_pipelines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(1000)),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("latest_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_status", sa.String(16)),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_pipedag_pipeline_name"),
    )
    op.create_index("ix_pipedag_pipelines_workspace_id", "pipedag_pipelines", ["workspace_id"])

    op.create_table(
        "pipedag_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("pipeline_id", sa.String(36), _fk("pipedag_pipelines"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("spec_hash", sa.String(64), nullable=False),
        sa.Column("source", sa.String(12), nullable=False, server_default="ui"),
        sa.Column("note", sa.String(300)),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
        *_ts(),
        sa.UniqueConstraint("pipeline_id", "version", name="uq_pipedag_version"),
    )
    op.create_index("ix_pipedag_versions_pipeline_id", "pipedag_versions", ["pipeline_id"])

    op.create_table(
        "pipedag_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces"), nullable=False),
        sa.Column("pipeline_id", sa.String(36), _fk("pipedag_pipelines"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="queued"),
        sa.Column("trigger_kind", sa.String(16), nullable=False, server_default="manual"),
        sa.Column("trigger_ref", sa.String(160)),
        sa.Column("trigger_id", sa.String(36)),
        sa.Column("rerun_of", sa.String(36)),
        sa.Column("error", sa.Text()),
        sa.Column("error_code", sa.String(64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("owner", sa.String(96)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
        *_ts(),
    )
    op.create_index("ix_pipedag_runs_workspace_id", "pipedag_runs", ["workspace_id"])
    op.create_index("ix_pipedag_runs_status", "pipedag_runs", ["status"])
    op.create_index("ix_pipedag_runs_rerun_of", "pipedag_runs", ["rerun_of"])
    op.create_index("ix_pipedag_runs_ws_created", "pipedag_runs", ["workspace_id", "created_at"])
    op.create_index(
        "ix_pipedag_runs_pipeline_created", "pipedag_runs", ["pipeline_id", "created_at"]
    )

    op.create_table(
        "pipedag_step_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), _fk("pipedag_runs"), nullable=False),
        sa.Column("step_id", sa.String(40), nullable=False),
        sa.Column("key", sa.String(48), nullable=False),
        sa.Column("foreach_index", sa.Integer()),
        sa.Column("type", sa.String(24), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_params", sa.JSON()),
        sa.Column("output", sa.JSON()),
        sa.Column("error", sa.Text()),
        sa.Column("error_code", sa.String(64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("logs", sa.Text()),
        sa.Column("artifacts", sa.JSON()),
        sa.Column("cache_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cache_key", sa.String(64)),
        sa.Column("external_ref", sa.String(128)),
        sa.Column("state", sa.JSON()),
        sa.Column("reused_from", sa.String(36)),
        *_ts(),
        sa.UniqueConstraint("run_id", "key", name="uq_pipedag_step_key"),
    )
    op.create_index("ix_pipedag_step_runs_run_id", "pipedag_step_runs", ["run_id"])

    op.create_table(
        "pipedag_triggers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces"), nullable=False),
        sa.Column("pipeline_id", sa.String(36), _fk("pipedag_pipelines"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("min_interval_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("secret_hash", sa.String(64)),
        sa.Column("secret_encrypted", sa.Text()),
        sa.Column("secret_prefix", sa.String(8)),
        sa.Column("scheduled_job_id", sa.String(36)),
        sa.Column("last_fired_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(16)),
        sa.Column("last_run_id", sa.String(36)),
        sa.Column("last_error", sa.String(300)),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
        *_ts(),
    )
    op.create_index("ix_pipedag_triggers_workspace_id", "pipedag_triggers", ["workspace_id"])
    op.create_index("ix_pipedag_triggers_pipeline_id", "pipedag_triggers", ["pipeline_id"])
    op.create_index("ix_pipedag_triggers_kind", "pipedag_triggers", ["kind"])

    op.create_table(
        "pipedag_cache",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces"), nullable=False),
        sa.Column("pipeline_id", sa.String(36)),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("step_type", sa.String(24), nullable=False),
        sa.Column("output", sa.JSON()),
        sa.Column("artifacts", sa.JSON()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_hit_at", sa.DateTime(timezone=True)),
        sa.Column("source_step_run_id", sa.String(36)),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "key", name="uq_pipedag_cache_key"),
    )
    op.create_index("ix_pipedag_cache_workspace_id", "pipedag_cache", ["workspace_id"])
    op.create_index("ix_pipedag_cache_pipeline_id", "pipedag_cache", ["pipeline_id"])

    op.create_table(
        "scheduler_leases",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("holder", sa.String(96), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "scheduler_ticks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("slot", sa.String(40), nullable=False),
        sa.Column("holder", sa.String(96), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("job_id", "slot", name="uq_scheduler_tick"),
    )
    op.create_index("ix_scheduler_ticks_job_id", "scheduler_ticks", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_scheduler_ticks_job_id", table_name="scheduler_ticks")
    op.drop_table("scheduler_ticks")
    op.drop_table("scheduler_leases")
    op.drop_table("pipedag_cache")
    op.drop_table("pipedag_triggers")
    op.drop_table("pipedag_step_runs")
    op.drop_table("pipedag_runs")
    op.drop_table("pipedag_versions")
    op.drop_table("pipedag_pipelines")
