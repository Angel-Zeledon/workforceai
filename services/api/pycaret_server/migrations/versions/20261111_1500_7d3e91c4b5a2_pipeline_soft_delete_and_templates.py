"""Pipeline management: soft delete + pipeline templates (Studio v2, Task 18).

Revision ID: 7d3e91c4b5a2
Revises: a8b9c0d1e2f3
Create Date: 2026-11-11 15:00:00.000000+00:00

Additive: nullable ``pipeline_specs.deleted_at`` (soft delete of a whole
family) and a new ``pipeline_templates`` table (steps + model selection,
no dataset).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "7d3e91c4b5a2"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("pipeline_specs") as batch:
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "pipeline_templates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("task", sa.String(length=32), nullable=False),
        sa.Column("steps_json", sa.JSON(), nullable=False),
        sa.Column("model_selection_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_pipeline_templates_workspace_id", "pipeline_templates", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_pipeline_templates_workspace_id", table_name="pipeline_templates")
    op.drop_table("pipeline_templates")
    with op.batch_alter_table("pipeline_specs") as batch:
        batch.drop_column("deleted_at")
