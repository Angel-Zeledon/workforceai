"""Predictions and model health as data: sinks, rows, write-back destinations, write opt-ins.

Revision ID: 18ee2bef8677
Revises: b3d5f7a9c1e2, c4e6a8b0d2f1, c4e8a2d6f0b7, d5f7a9c1e3b5, e7b3d9f1a5c8
Create Date: 2026-12-14 09:00:00.000000+00:00

This revision also merges the five heads of the analyst / BI branches over the int22 head.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "18ee2bef8677"
down_revision = (
    "b3d5f7a9c1e2",
    "c4e6a8b0d2f1",
    "c4e8a2d6f0b7",
    "d5f7a9c1e3b5",
    "e7b3d9f1a5c8",
)
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(table: str, ondelete: str, **kw) -> sa.ForeignKey:
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete, **kw)


def upgrade() -> None:
    op.create_table(
        "pred_sinks",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces", "CASCADE"), nullable=False),
        sa.Column("deployment_id", sa.String(36), _fk("deployments", "CASCADE"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("id_column", sa.String(120)),
        sa.Column("extra_columns", sa.JSON(), nullable=False),
        sa.Column("retention_days", sa.Integer()),
        sa.Column("table_name", sa.String(160), nullable=False),
        sa.Column("data_source_id", sa.String(36), _fk("data_sources", "SET NULL")),
        sa.Column("health_data_source_id", sa.String(36), _fk("data_sources", "SET NULL")),
        sa.Column("flush_no", sa.Integer(), nullable=False),
        sa.Column("online_cursor_at", sa.DateTime(timezone=True)),
        sa.Column("rows_total", sa.BigInteger(), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_materialized_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(64)),
        sa.Column("last_error_params", sa.JSON()),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
        sa.UniqueConstraint("deployment_id", name="uq_pred_sink_deployment"),
    )
    for col in ("workspace_id", "deployment_id", "data_source_id", "health_data_source_id"):
        op.create_index(f"ix_pred_sinks_{col}", "pred_sinks", [col])

    op.create_table(
        "pred_sink_rows",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("sink_id", sa.String(36), _fk("pred_sinks", "CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("row_key", sa.String(64), nullable=False),
        sa.Column("flush_no", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("source_id", sa.String(64)),
        sa.Column("business_id", sa.String(200)),
        sa.Column("prediction", sa.String(200)),
        sa.Column("score", sa.Float()),
        sa.Column("decision", sa.String(64)),
        sa.Column("reason_codes", sa.String(500)),
        sa.Column("model_version", sa.String(64)),
        sa.Column("model_version_id", sa.String(36)),
        sa.Column("trace_id", sa.String(64)),
        sa.Column("attrs", sa.JSON()),
        sa.UniqueConstraint("sink_id", "row_key", name="uq_pred_sink_row_key"),
    )
    for col in ("sink_id", "workspace_id", "flush_no", "day", "business_id"):
        op.create_index(f"ix_pred_sink_rows_{col}", "pred_sink_rows", [col])

    op.create_table(
        "pred_sink_destinations",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("sink_id", sa.String(36), _fk("pred_sinks", "CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("connection_id", sa.String(36), _fk("connections", "CASCADE"), nullable=False),
        sa.Column("target_table", sa.String(300), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("keys", sa.JSON(), nullable=False),
        sa.Column("create_table", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("pushed_flush", sa.Integer(), nullable=False),
        sa.Column("last_status", sa.String(16)),
        sa.Column("last_error_code", sa.String(64)),
        sa.Column("last_error_params", sa.JSON()),
        sa.Column("last_rows", sa.Integer()),
        sa.Column("last_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
    )
    for col in ("sink_id", "workspace_id", "connection_id"):
        op.create_index(f"ix_pred_sink_destinations_{col}", "pred_sink_destinations", [col])

    op.create_table(
        "pred_write_optins",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("connection_id", sa.String(36), _fk("connections", "CASCADE"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("allowed_schema", sa.String(128)),
        sa.Column("enabled_by", sa.String(36), _fk("users", "SET NULL")),
        sa.UniqueConstraint("connection_id", name="uq_pred_write_optin_connection"),
    )
    op.create_index("ix_pred_write_optins_workspace_id", "pred_write_optins", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("pred_write_optins")
    op.drop_table("pred_sink_destinations")
    op.drop_table("pred_sink_rows")
    op.drop_table("pred_sinks")
