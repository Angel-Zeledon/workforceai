"""bi-depth: dashboard templates and the anchor of a comment (a dashboard panel).

Revision ID: 08e28c20ab25
Revises: 7141635a6d88
Create Date: 2026-12-14 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "08e28c20ab25"
down_revision = "7141635a6d88"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_dashboard_template_name"),
    )
    op.create_index("ix_dashboard_templates_workspace_id", "dashboard_templates", ["workspace_id"])
    with op.batch_alter_table("comments") as batch:
        batch.add_column(sa.Column("anchor", sa.String(96), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("comments") as batch:
        batch.drop_column("anchor")
    op.drop_index("ix_dashboard_templates_workspace_id", table_name="dashboard_templates")
    op.drop_table("dashboard_templates")
