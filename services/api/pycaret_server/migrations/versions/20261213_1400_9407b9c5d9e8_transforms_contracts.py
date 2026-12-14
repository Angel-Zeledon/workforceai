"""Transform layer (SQL models, runs, backfills) and stored data contracts.

Revision ID: 9407b9c5d9e8
Revises: b3d5f7a9c1e2
Create Date: 2026-12-13 14:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "9407b9c5d9e8"
down_revision = "b3d5f7a9c1e2"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, *, ondelete: str, nullable: bool, index: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable, index=index
    )


def upgrade() -> None:
    op.create_table(
        "transform_models",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=1000)),
        sa.Column("sql", sa.Text(), nullable=False),
        sa.Column("materialize", sa.String(length=12), nullable=False),
        sa.Column("unique_key", sa.JSON()),
        sa.Column("incremental_column", sa.String(length=64)),
        sa.Column("engine", sa.String(length=8), nullable=False),
        sa.Column("connection_id", sa.String(length=36)),
        sa.Column("write_to", sa.JSON()),
        sa.Column("column_docs", sa.JSON()),
        sa.Column("tests", sa.JSON()),
        sa.Column("tags", sa.JSON()),
        sa.Column("freshness_sla_hours", sa.Float()),
        sa.Column("deps", sa.JSON()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("latest_version", sa.Integer(), nullable=False),
        sa.Column("data_source_id", sa.String(length=36), index=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=12)),
        sa.Column("last_rows", sa.Integer()),
        sa.Column("last_dataset_version", sa.Integer()),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_transform_model_name"),
    )
    op.create_table(
        "transform_model_versions",
        *_base(),
        _fk("model_id", "transform_models.id", ondelete="CASCADE", nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=False),
        sa.Column("sql_hash", sa.String(length=64), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=300)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("model_id", "version", name="uq_transform_model_version"),
    )
    op.create_table(
        "transform_runs",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, index=True),
        sa.Column("trigger", sa.String(length=12), nullable=False),
        sa.Column("trigger_ref", sa.String(length=64)),
        sa.Column("selection", sa.JSON(), nullable=False),
        sa.Column("vars", sa.JSON()),
        sa.Column("backfill_id", sa.String(length=36), index=True),
        sa.Column("partition_key", sa.String(length=40)),
        sa.Column("pipeline_run_id", sa.String(length=36)),
        sa.Column("plan", sa.JSON()),
        sa.Column("summary", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
    )
    op.create_index("ix_transform_runs_ws_created", "transform_runs", ["workspace_id", "created_at"])
    op.create_table(
        "transform_model_runs",
        *_base(),
        _fk("run_id", "transform_runs.id", ondelete="CASCADE", nullable=False),
        sa.Column("model_id", sa.String(length=36), index=True),
        sa.Column("model_name", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.Integer()),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("materialize", sa.String(length=12)),
        sa.Column("engine", sa.String(length=8)),
        sa.Column("rows_in", sa.Integer()),
        sa.Column("rows_out", sa.Integer()),
        sa.Column("rows_added", sa.Integer()),
        sa.Column("dataset_id", sa.String(length=36)),
        sa.Column("dataset_version", sa.Integer()),
        sa.Column("compiled_sql", sa.Text()),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("tests_status", sa.String(length=6)),
        sa.Column("tests", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error", sa.Text()),
        sa.Column("error_params", sa.JSON()),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("run_id", "model_name", name="uq_transform_model_run"),
    )
    op.create_table(
        "transform_backfills",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("target_kind", sa.String(length=10), nullable=False),
        sa.Column("pipeline_id", sa.String(length=36), index=True),
        sa.Column("selection", sa.JSON()),
        sa.Column("range_start", sa.String(length=32), nullable=False),
        sa.Column("range_end", sa.String(length=32), nullable=False),
        sa.Column("granularity", sa.String(length=6), nullable=False),
        sa.Column("param_names", sa.JSON()),
        sa.Column("extra_params", sa.JSON()),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, index=True),
        sa.Column("partitions", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
    )
    op.create_table(
        "data_contracts",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("data_source_id", "data_sources.id", ondelete="CASCADE", nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("check_on_refresh", sa.Boolean(), nullable=False),
        sa.Column("alerts", sa.JSON()),
        sa.Column("last_status", sa.String(length=10)),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("last_violations", sa.JSON()),
        sa.Column("last_rows", sa.Integer()),
        sa.Column("breach_since", sa.DateTime(timezone=True)),
        sa.Column("breach_checks", sa.Integer(), nullable=False),
        sa.Column("last_alerted_at", sa.DateTime(timezone=True)),
        sa.Column("age_hours", sa.Float()),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("data_source_id", name="uq_data_contract_source"),
    )
    op.create_table(
        "data_contract_checks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("contract_id", "data_contracts.id", ondelete="CASCADE", nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False, index=True),
        sa.Column("data_source_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_version", sa.Integer()),
        sa.Column("trigger", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("rows", sa.Integer()),
        sa.Column("age_hours", sa.Float()),
        sa.Column("violations", sa.JSON()),
        sa.Column("alerted", sa.Boolean(), nullable=False),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_data_contract_checks_contract_created", "data_contract_checks", ["contract_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_data_contract_checks_contract_created", table_name="data_contract_checks")
    op.drop_table("data_contract_checks")
    op.drop_table("data_contracts")
    op.drop_table("transform_backfills")
    op.drop_table("transform_model_runs")
    op.drop_index("ix_transform_runs_ws_created", table_name="transform_runs")
    op.drop_table("transform_runs")
    op.drop_table("transform_model_versions")
    op.drop_table("transform_models")
