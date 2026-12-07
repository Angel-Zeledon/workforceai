"""EU compliance pack: per-deployment model card text, risk self-assessment, record keeping.

Revision ID: e8b2d4f6a1c3
Revises: e4b7a2c9d1f6
Create Date: 2026-12-06 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e8b2d4f6a1c3"
down_revision = "e4b7a2c9d1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deployment_compliance",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("intended_use", sa.Text()),
        sa.Column("out_of_scope", sa.Text()),
        sa.Column("limitations", sa.Text()),
        sa.Column("human_oversight", sa.Text()),
        sa.Column("contact", sa.String(length=300)),
        sa.Column("risk_answers", sa.JSON()),
        sa.Column("risk_category", sa.String(length=16)),
        sa.Column("risk_version", sa.String(length=16)),
        sa.Column("risk_assessed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "risk_assessed_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("rk_inputs", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("rk_outputs", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("rk_retention_days", sa.Integer()),
        sa.Column("rk_masked_columns", sa.JSON()),
        sa.UniqueConstraint("deployment_id", name="uq_deployment_compliance_deployment"),
    )
    op.create_index(
        "ix_deployment_compliance_workspace_id", "deployment_compliance", ["workspace_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_deployment_compliance_workspace_id", table_name="deployment_compliance")
    op.drop_table("deployment_compliance")
