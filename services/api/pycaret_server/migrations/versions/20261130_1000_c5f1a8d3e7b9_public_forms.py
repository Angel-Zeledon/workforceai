"""Public prediction forms and their monthly usage counter.

Revision ID: c5f1a8d3e7b9
Revises: d7a1c3e5b9f2
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c5f1a8d3e7b9"
down_revision = "d7a1c3e5b9f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_forms",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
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
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("logo", sa.LargeBinary()),
        sa.Column("logo_type", sa.String(length=16)),
        sa.Column("logo_etag", sa.String(length=32)),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("decision", sa.JSON()),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("predictions_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("token_rotated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_public_forms_workspace_id", "public_forms", ["workspace_id"])
    op.create_index("ix_public_forms_deployment_id", "public_forms", ["deployment_id"], unique=True)
    op.create_index("ix_public_forms_token_hash", "public_forms", ["token_hash"], unique=True)

    op.create_table(
        "public_form_usage",
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("month", sa.String(length=7), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("public_form_usage")
    op.drop_index("ix_public_forms_token_hash", table_name="public_forms")
    op.drop_index("ix_public_forms_deployment_id", table_name="public_forms")
    op.drop_index("ix_public_forms_workspace_id", table_name="public_forms")
    op.drop_table("public_forms")
