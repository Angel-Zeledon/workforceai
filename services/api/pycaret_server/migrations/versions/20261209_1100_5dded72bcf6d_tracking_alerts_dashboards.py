"""Run-metric alert rules and events, saved dashboards of tracking panels.

Revision ID: 5dded72bcf6d
Revises: n1b3d5f7a9c2
Create Date: 2026-12-09 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "5dded72bcf6d"
down_revision = "n1b3d5f7a9c2"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, *, ondelete: str, nullable: bool) -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True
    )


def upgrade() -> None:
    # NaN metric values are stored as NULL (SQLite cannot hold NaN).
    for t in ("tracking_metrics", "tracking_metric_latest"):
        with op.batch_alter_table(t) as b:
            b.alter_column("value", existing_type=sa.Float(), nullable=True)
    op.create_table(
        "tracking_alert_rules",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("project_id", "projects.id", ondelete="CASCADE", nullable=True),
        _fk("experiment_id", "experiments.id", ondelete="CASCADE", nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("metric_key", sa.String(length=250), nullable=False),
        sa.Column("op", sa.String(length=4), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("consecutive", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("channels", sa.JSON()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_fired_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    op.create_table(
        "tracking_alert_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("rule_id", "tracking_alert_rules.id", ondelete="CASCADE", nullable=False),
        _fk("run_id", "runs.id", ondelete="CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("metric_key", sa.String(length=250), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("step", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="open"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("delivery", sa.JSON()),
        sa.Column("breach_streak", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_tracking_alert_events_rule_run", "tracking_alert_events", ["rule_id", "run_id"])
    op.create_table(
        "tracking_dashboards",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("project_id", "projects.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("panels", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("project_id", "name", name="uq_tracking_dashboard_name"),
    )


def downgrade() -> None:
    for t in ("tracking_metrics", "tracking_metric_latest"):
        op.execute(f"UPDATE {t} SET value = 0 WHERE value IS NULL")
        with op.batch_alter_table(t) as b:
            b.alter_column("value", existing_type=sa.Float(), nullable=False)
    op.drop_table("tracking_dashboards")
    op.drop_index("ix_tracking_alert_events_rule_run", table_name="tracking_alert_events")
    op.drop_table("tracking_alert_events")
    op.drop_table("tracking_alert_rules")
