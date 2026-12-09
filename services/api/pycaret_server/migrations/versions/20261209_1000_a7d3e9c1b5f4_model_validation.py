"""Independent model validation: validations, findings, hash-chained events.

Revision ID: a7d3e9c1b5f4
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7d3e9c1b5f4"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _ws() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(length=36),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )


def _user(name: str) -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def upgrade() -> None:
    op.create_table(
        "model_validations",
        *_base(),
        _ws(),
        sa.Column("pipeline_id", sa.String(length=36)),
        sa.Column("registered_model_version_id", sa.String(length=36)),
        sa.Column("model_label", sa.String(length=160)),
        _user("requested_by"),
        sa.Column("request_note", sa.String(length=500)),
        sa.Column("state", sa.String(length=20), nullable=False, server_default="open"),
        _user("decided_by"),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("rationale", sa.Text()),
        sa.Column("builder_ids", sa.JSON()),
        sa.Column("conditions", sa.JSON()),
    )
    for col in ("workspace_id", "pipeline_id", "registered_model_version_id", "state"):
        op.create_index(f"ix_model_validations_{col}", "model_validations", [col])

    op.create_table(
        "validation_findings",
        *_base(),
        _ws(),
        sa.Column(
            "validation_id",
            sa.String(length=36),
            sa.ForeignKey("model_validations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("severity", sa.String(length=8), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("due_date", sa.String(length=10)),
        _user("owner_user_id"),
        _user("created_by"),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="open"),
        sa.Column("response", sa.Text()),
        _user("closed_by"),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_validation_findings_workspace_id", "validation_findings", ["workspace_id"])
    op.create_index("ix_validation_findings_validation_id", "validation_findings", ["validation_id"])

    op.create_table(
        "validation_events",
        *_base(),
        _ws(),
        sa.Column("validation_id", sa.String(length=36)),
        sa.Column("finding_id", sa.String(length=36)),
        sa.Column("deployment_id", sa.String(length=36)),
        sa.Column("pipeline_id", sa.String(length=36)),
        sa.Column("kind", sa.String(length=24), nullable=False),
        _user("actor_id"),
        sa.Column("payload", sa.JSON()),
        sa.Column("prev_hash", sa.String(length=64)),
        sa.Column("hash", sa.String(length=64), nullable=False),
    )
    for col in ("workspace_id", "validation_id", "finding_id", "deployment_id", "pipeline_id", "kind"):
        op.create_index(f"ix_validation_events_{col}", "validation_events", [col])


def downgrade() -> None:
    op.drop_table("validation_events")
    op.drop_table("validation_findings")
    op.drop_table("model_validations")
