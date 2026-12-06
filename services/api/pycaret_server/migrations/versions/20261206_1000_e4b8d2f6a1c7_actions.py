"""Actions after prediction: destinations, rules and the delivery log.

Revision ID: e4b8d2f6a1c7
Revises: c5a9e2d7b1f3
Create Date: 2026-12-06 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4b8d2f6a1c7"
down_revision = "c5a9e2d7b1f3"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "action_destinations",
        *_base(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("url_encrypted", sa.Text()),
        sa.Column("secret_encrypted", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
    )
    op.create_index("ix_action_destinations_workspace_id", "action_destinations", ["workspace_id"])
    op.create_index("ix_action_destinations_created_by", "action_destinations", ["created_by"])

    op.create_table(
        "action_rules",
        *_base(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "destination_id",
            sa.String(length=36),
            sa.ForeignKey("action_destinations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("condition", sa.JSON(), nullable=False),
        sa.Column("template", sa.Text()),
        sa.Column("sample_rows", sa.Integer(), nullable=False),
        sa.Column("cooldown_minutes", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("last_fired_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
    )
    for col in ("workspace_id", "deployment_id", "destination_id", "trigger", "created_by"):
        op.create_index(f"ix_action_rules_{col}", "action_rules", [col])

    op.create_table(
        "action_deliveries",
        *_base(),
        sa.Column(
            "rule_id",
            sa.String(length=36),
            sa.ForeignKey("action_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("deployment_id", sa.String(length=36), nullable=False),
        sa.Column("destination_kind", sa.String(length=16), nullable=False),
        sa.Column("event", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("http_status", sa.Integer()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("payload", sa.JSON()),
        sa.Column("is_test", sa.Boolean(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    for col in ("rule_id", "workspace_id", "deployment_id", "status"):
        op.create_index(f"ix_action_deliveries_{col}", "action_deliveries", [col])


def downgrade() -> None:
    op.drop_table("action_deliveries")
    op.drop_table("action_rules")
    op.drop_table("action_destinations")
