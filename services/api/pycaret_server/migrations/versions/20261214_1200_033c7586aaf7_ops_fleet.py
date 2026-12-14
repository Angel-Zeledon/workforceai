"""ops-fleet: batch fleet actions, runbooks and the runtime autoscaler policy.

Revision ID: 033c7586aaf7
Revises: e56a92c1cb12, 18ee2bef8677
Create Date: 2026-12-14 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "033c7586aaf7"
down_revision = ("e56a92c1cb12", "18ee2bef8677")  # merges the int22 head and pred-to-data
branch_labels = None
depends_on = None

_TS = sa.DateTime(timezone=True)


def _ws() -> sa.Column:
    return sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)


def _user(name: str) -> sa.Column:
    return sa.Column(name, sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.create_table(
        "fleet_actions",
        sa.Column("id", sa.String(36), primary_key=True),
        _ws(),
        sa.Column("action", sa.String(12), nullable=False),
        sa.Column("targets", sa.JSON(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending_approval"),
        sa.Column("needs_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        _user("requested_by"),
        _user("decided_by"),
        sa.Column("decided_at", _TS, nullable=True),
        sa.Column("decision_note", sa.String(500), nullable=True),
        sa.Column("results", sa.JSON(), nullable=True),
        sa.Column("finished_at", _TS, nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    )
    op.create_index("ix_fleet_actions_workspace_id", "fleet_actions", ["workspace_id"])
    op.create_index("ix_fleet_actions_state", "fleet_actions", ["state"])

    op.create_table(
        "fleet_runbooks",
        sa.Column("id", sa.String(36), primary_key=True),
        _ws(),
        sa.Column("deployment_id", sa.String(36), sa.ForeignKey("deployments.id", ondelete="CASCADE"), nullable=True),
        sa.Column("match", sa.String(80), nullable=False, server_default="*"),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("url", sa.String(500), nullable=True),
        sa.Column("owner", sa.String(160), nullable=True),
        _user("created_by"),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    )
    op.create_index("ix_fleet_runbooks_workspace_id", "fleet_runbooks", ["workspace_id"])
    op.create_index("ix_fleet_runbooks_deployment_id", "fleet_runbooks", ["deployment_id"])

    op.create_table(
        "fleet_runtime_autoscale",
        sa.Column("id", sa.String(36), primary_key=True),
        _ws(),
        sa.Column("runtime_id", sa.String(36), sa.ForeignKey("serving_runtimes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("idle_seconds", sa.Integer(), nullable=False, server_default="600"),
        sa.Column("scale_up_cooldown_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("scale_down_cooldown_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("max_step", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("current_replicas", sa.Integer(), nullable=True),
        sa.Column("desired_replicas", sa.Integer(), nullable=True),
        sa.Column("last_decision", sa.JSON(), nullable=True),
        sa.Column("last_scaled_at", _TS, nullable=True),
        sa.Column("last_checked_at", _TS, nullable=True),
        sa.Column("wake_requested_at", _TS, nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("last_rps", sa.Float(), nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.UniqueConstraint("runtime_id", name="uq_fleet_autoscale_runtime"),
    )
    op.create_index("ix_fleet_runtime_autoscale_workspace_id", "fleet_runtime_autoscale", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("fleet_runtime_autoscale")
    op.drop_table("fleet_runbooks")
    op.drop_table("fleet_actions")
