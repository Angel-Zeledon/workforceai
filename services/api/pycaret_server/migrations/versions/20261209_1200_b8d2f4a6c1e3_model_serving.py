"""Model serving: dedicated runtimes, rollouts, async and streaming inference (WAVE12).

Adds ``serving_runtimes``, ``deployment_serving``, ``deployment_rollouts``,
``async_predictions`` and ``stream_consumers``. Purely additive; the downgrade drops
exactly these tables.

Revision ID: b8d2f4a6c1e3
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8d2f4a6c1e3"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.String(length=36), primary_key=True)


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, table: str, *, nullable: bool = False, ondelete: str = "CASCADE") -> sa.Column:
    return sa.Column(
        name,
        sa.String(length=36),
        sa.ForeignKey(f"{table}.id", ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "serving_runtimes",
        _id(),
        _fk("workspace_id", "workspaces"),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("min_replicas", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_replicas", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("scale_to_zero", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("autoscale_metric", sa.String(length=8), nullable=False, server_default="cpu"),
        sa.Column("autoscale_target", sa.Float()),
        sa.Column("gpu", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("gpu_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cpu", sa.Float(), nullable=False, server_default="1"),
        sa.Column("memory_mb", sa.Integer(), nullable=False, server_default="1024"),
        sa.Column("max_models", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column("status_detail", sa.String(length=300)),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_serving_runtimes_ws_name"),
    )
    op.create_index("ix_serving_runtimes_workspace_id", "serving_runtimes", ["workspace_id"])

    op.create_table(
        "deployment_serving",
        _id(),
        _fk("deployment_id", "deployments"),
        _fk("workspace_id", "workspaces"),
        sa.Column("mode", sa.String(length=12), nullable=False, server_default="in_process"),
        _fk("runtime_id", "serving_runtimes", nullable=True, ondelete="SET NULL"),
        sa.Column("fallback_in_process", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("batching_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("batch_max_rows", sa.Integer(), nullable=False, server_default="256"),
        sa.Column("batch_window_ms", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("slo_p95_ms", sa.Float()),
        sa.Column("slo_error_rate", sa.Float()),
        sa.Column("slo_window_seconds", sa.Integer(), nullable=False, server_default="900"),
        sa.Column("slo_state", sa.String(length=8), nullable=False, server_default="off"),
        sa.Column("slo_breached_at", sa.DateTime(timezone=True)),
        sa.Column("slo_checked_at", sa.DateTime(timezone=True)),
        sa.Column("last_load_test", sa.JSON()),
        _fk("updated_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
    )
    op.create_index(
        "ix_deployment_serving_deployment_id", "deployment_serving", ["deployment_id"], unique=True
    )
    op.create_index("ix_deployment_serving_workspace_id", "deployment_serving", ["workspace_id"])
    op.create_index("ix_deployment_serving_runtime_id", "deployment_serving", ["runtime_id"])

    op.create_table(
        "deployment_rollouts",
        _id(),
        _fk("deployment_id", "deployments"),
        _fk("workspace_id", "workspaces"),
        sa.Column("challenger_id", sa.String(length=36)),
        sa.Column("challenger_pipeline_id", sa.String(length=36), nullable=False),
        sa.Column("champion_pipeline_id", sa.String(length=36)),
        sa.Column("strategy", sa.String(length=12), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("step_seconds", sa.Integer(), nullable=False, server_default="600"),
        sa.Column("step_started_at", sa.DateTime(timezone=True)),
        sa.Column("state", sa.String(length=12), nullable=False, server_default="running"),
        sa.Column("paused_from", sa.String(length=12)),
        sa.Column("guard", sa.JSON(), nullable=False),
        sa.Column("last_check", sa.JSON()),
        sa.Column("reason", sa.String(length=40)),
        sa.Column("history", sa.JSON(), nullable=False),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        *_stamps(),
    )
    op.create_index("ix_deployment_rollouts_deployment_id", "deployment_rollouts", ["deployment_id"])
    op.create_index("ix_deployment_rollouts_workspace_id", "deployment_rollouts", ["workspace_id"])
    op.create_index("ix_deployment_rollouts_state", "deployment_rollouts", ["state"])

    op.create_table(
        "async_predictions",
        _id(),
        _fk("deployment_id", "deployments"),
        _fk("workspace_id", "workspaces"),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="queued"),
        sa.Column("rows", sa.JSON()),
        sa.Column("n_rows", sa.Integer(), nullable=False),
        sa.Column("callback_url", sa.String(length=2000)),
        sa.Column("callback_secret", sa.Text()),
        sa.Column("callback_status", sa.String(length=12)),
        sa.Column("result", sa.JSON()),
        sa.Column("error_code", sa.String(length=80)),
        sa.Column("error", sa.Text()),
        sa.Column("job_id", sa.String(length=36)),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_stamps(),
    )
    op.create_index("ix_async_predictions_deployment_id", "async_predictions", ["deployment_id"])
    op.create_index("ix_async_predictions_workspace_id", "async_predictions", ["workspace_id"])
    op.create_index("ix_async_predictions_status", "async_predictions", ["status"])
    op.create_index("ix_async_predictions_job_id", "async_predictions", ["job_id"])
    op.create_index("ix_async_predictions_expires_at", "async_predictions", ["expires_at"])

    op.create_table(
        "stream_consumers",
        _id(),
        _fk("deployment_id", "deployments"),
        _fk("workspace_id", "workspaces"),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("secret", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("state", sa.String(length=8), nullable=False, server_default="stopped"),
        sa.Column("lease_owner", sa.String(length=80)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("processed_messages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(length=500)),
        sa.Column("last_message_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
    )
    op.create_index("ix_stream_consumers_deployment_id", "stream_consumers", ["deployment_id"])
    op.create_index("ix_stream_consumers_workspace_id", "stream_consumers", ["workspace_id"])
    op.create_index("ix_stream_consumers_enabled", "stream_consumers", ["enabled"])


def downgrade() -> None:
    for table, indexes in (
        (
            "stream_consumers",
            [
                "ix_stream_consumers_enabled",
                "ix_stream_consumers_workspace_id",
                "ix_stream_consumers_deployment_id",
            ],
        ),
        (
            "async_predictions",
            [
                "ix_async_predictions_expires_at",
                "ix_async_predictions_job_id",
                "ix_async_predictions_status",
                "ix_async_predictions_workspace_id",
                "ix_async_predictions_deployment_id",
            ],
        ),
        (
            "deployment_rollouts",
            [
                "ix_deployment_rollouts_state",
                "ix_deployment_rollouts_workspace_id",
                "ix_deployment_rollouts_deployment_id",
            ],
        ),
        (
            "deployment_serving",
            [
                "ix_deployment_serving_runtime_id",
                "ix_deployment_serving_workspace_id",
                "ix_deployment_serving_deployment_id",
            ],
        ),
        ("serving_runtimes", ["ix_serving_runtimes_workspace_id"]),
    ):
        for ix in indexes:
            op.drop_index(ix, table_name=table)
        op.drop_table(table)
