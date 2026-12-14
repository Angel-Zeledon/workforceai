"""Model monitoring v2 and production explanations (WAVE12-MONITOR2).

Adds ``model_monitors`` (settings, baseline and alert state per deployment),
``monitor_windows`` (every signal per hour / day / week of traffic),
``monitor_ground_truth`` (real answers joined by prediction id),
``monitor_alerts`` (incidents with hysteresis) and ``prediction_explanations``
(sampled production explanations). Reversible: downgrade drops exactly these.

Revision ID: b8d4f2a6c1e9
Revises: b8d2f4a6c1e3
Create Date: 2026-12-09 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8d4f2a6c1e9"
down_revision = "b8d2f4a6c1e3"
branch_labels = None
depends_on = None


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


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "model_monitors",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _ws(),
        _dep(),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("baseline", sa.JSON()),
        sa.Column("state", sa.JSON()),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("last_error", sa.Text()),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        *_stamps(),
        sa.UniqueConstraint("deployment_id", name="uq_model_monitors_deployment_id"),
    )
    op.create_index("ix_model_monitors_workspace_id", "model_monitors", ["workspace_id"])

    op.create_table(
        "monitor_windows",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _ws(),
        _dep(),
        sa.Column("granularity", sa.String(length=8), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False, server_default="closed"),
        sa.Column("perf_status", sa.String(length=16), nullable=False, server_default="none"),
        sa.Column("n_logs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("n_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("n_labelled", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("details", sa.JSON()),
        *_stamps(),
        sa.UniqueConstraint(
            "deployment_id", "granularity", "window_start", name="uq_monitor_windows_slot"
        ),
    )
    op.create_index("ix_monitor_windows_workspace_id", "monitor_windows", ["workspace_id"])
    op.create_index("ix_monitor_windows_deployment_id", "monitor_windows", ["deployment_id"])
    op.create_index("ix_monitor_windows_window_start", "monitor_windows", ["window_start"])

    op.create_table(
        "monitor_ground_truth",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _ws(),
        _dep(),
        sa.Column("prediction_id", sa.String(length=200), nullable=False),
        sa.Column("value", sa.String(length=200), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("deployment_id", "prediction_id", name="uq_monitor_ground_truth_pred"),
    )
    op.create_index(
        "ix_monitor_ground_truth_workspace_id", "monitor_ground_truth", ["workspace_id"]
    )
    op.create_index(
        "ix_monitor_ground_truth_deployment_id", "monitor_ground_truth", ["deployment_id"]
    )

    op.create_table(
        "monitor_alerts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _ws(),
        _dep(),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("rule_name", sa.String(length=128), nullable=False),
        sa.Column("metric", sa.String(length=80), nullable=False),
        sa.Column("comparator", sa.String(length=8), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("last_value", sa.Float()),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("first_window_start", sa.DateTime(timezone=True)),
        sa.Column("last_window_start", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column(
            "acknowledged_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("notifications", sa.JSON()),
        sa.Column("retrain", sa.JSON()),
        *_stamps(),
    )
    op.create_index("ix_monitor_alerts_workspace_id", "monitor_alerts", ["workspace_id"])
    op.create_index("ix_monitor_alerts_deployment_id", "monitor_alerts", ["deployment_id"])
    op.create_index("ix_monitor_alerts_rule_id", "monitor_alerts", ["rule_id"])
    op.create_index("ix_monitor_alerts_status", "monitor_alerts", ["status"])

    op.create_table(
        "prediction_explanations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _ws(),
        _dep(),
        sa.Column("prediction_id", sa.String(length=200), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("explained_class", sa.String(length=200)),
        sa.Column("base_value", sa.Float()),
        sa.Column("value", sa.Float()),
        sa.Column("contributions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_prediction_explanations_workspace_id", "prediction_explanations", ["workspace_id"]
    )
    op.create_index(
        "ix_prediction_explanations_dep_created",
        "prediction_explanations",
        ["deployment_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_prediction_explanations_dep_created", table_name="prediction_explanations")
    op.drop_index("ix_prediction_explanations_workspace_id", table_name="prediction_explanations")
    op.drop_table("prediction_explanations")
    for name in ("status", "rule_id", "deployment_id", "workspace_id"):
        op.drop_index(f"ix_monitor_alerts_{name}", table_name="monitor_alerts")
    op.drop_table("monitor_alerts")
    op.drop_index("ix_monitor_ground_truth_deployment_id", table_name="monitor_ground_truth")
    op.drop_index("ix_monitor_ground_truth_workspace_id", table_name="monitor_ground_truth")
    op.drop_table("monitor_ground_truth")
    for name in ("window_start", "deployment_id", "workspace_id"):
        op.drop_index(f"ix_monitor_windows_{name}", table_name="monitor_windows")
    op.drop_table("monitor_windows")
    op.drop_index("ix_model_monitors_workspace_id", table_name="model_monitors")
    op.drop_table("model_monitors")
