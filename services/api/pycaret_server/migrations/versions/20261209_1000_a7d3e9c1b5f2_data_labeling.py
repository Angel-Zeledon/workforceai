"""Data labeling: projects, annotators, items, assignments, annotations.

Revision ID: a7d3e9c1b5f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7d3e9c1b5f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(table: str, col: str = "id", ondelete: str = "CASCADE"):
    return sa.ForeignKey(f"{table}.{col}", ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "labeling_projects",
        *_base(),
        sa.Column("workspace_id", sa.String(length=36), _fk("workspaces"), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("data_source_id", sa.String(length=36), _fk("data_sources"), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), _fk("datasets", ondelete="SET NULL")),
        sa.Column("source_hash", sa.String(length=64)),
        sa.Column("modality", sa.String(length=10), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("schema", sa.JSON(), nullable=False),
        sa.Column("text_column", sa.String(length=256)),
        sa.Column("display_columns", sa.JSON()),
        sa.Column("annotators_per_item", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("consensus", sa.String(length=10), nullable=False, server_default="unanimous"),
        sa.Column("show_suggestions", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="active"),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("settings", sa.JSON()),
        sa.Column("created_by", sa.String(length=36), _fk("users", ondelete="RESTRICT"), nullable=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_labeling_project_name"),
    )
    op.create_index("ix_labeling_projects_workspace_id", "labeling_projects", ["workspace_id"])
    op.create_index("ix_labeling_projects_data_source_id", "labeling_projects", ["data_source_id"])

    op.create_table(
        "labeling_members",
        *_base(),
        sa.Column("project_id", sa.String(length=36), _fk("labeling_projects"), nullable=False),
        sa.Column("user_id", sa.String(length=36), _fk("users"), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.UniqueConstraint("project_id", "user_id", name="uq_labeling_member"),
    )
    op.create_index("ix_labeling_members_project_id", "labeling_members", ["project_id"])
    op.create_index("ix_labeling_members_user_id", "labeling_members", ["user_id"])

    op.create_table(
        "labeling_items",
        *_base(),
        sa.Column("project_id", sa.String(length=36), _fk("labeling_projects"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="open"),
        sa.Column("n_annotations", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("priority", sa.Float(), nullable=False, server_default="0"),
        sa.Column("suggestion", sa.JSON()),
        sa.Column("final_label", sa.JSON()),
        sa.Column("final_source", sa.String(length=16)),
        sa.Column("final_by", sa.String(length=36), _fk("users", ondelete="SET NULL")),
        sa.Column("final_at", sa.DateTime(timezone=True)),
        sa.Column("final_note", sa.String(length=500)),
        sa.UniqueConstraint("project_id", "ordinal", name="uq_labeling_item_ordinal"),
    )
    op.create_index("ix_labeling_items_project_id", "labeling_items", ["project_id"])
    op.create_index("ix_labeling_items_project_status", "labeling_items", ["project_id", "status"])

    op.create_table(
        "labeling_assignments",
        *_base(),
        sa.Column("project_id", sa.String(length=36), _fk("labeling_projects"), nullable=False),
        sa.Column("item_id", sa.String(length=36), _fk("labeling_items"), nullable=False),
        sa.Column("user_id", sa.String(length=36), _fk("users"), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="assigned"),
        sa.UniqueConstraint("item_id", "user_id", name="uq_labeling_assignment"),
    )
    op.create_index("ix_labeling_assignments_project_id", "labeling_assignments", ["project_id"])
    op.create_index("ix_labeling_assignments_item_id", "labeling_assignments", ["item_id"])
    op.create_index("ix_labeling_assignments_user_id", "labeling_assignments", ["user_id"])

    op.create_table(
        "labeling_annotations",
        *_base(),
        sa.Column("project_id", sa.String(length=36), _fk("labeling_projects"), nullable=False),
        sa.Column("item_id", sa.String(length=36), _fk("labeling_items"), nullable=False),
        sa.Column("user_id", sa.String(length=36), _fk("users"), nullable=False),
        sa.Column("label", sa.JSON(), nullable=False),
        sa.Column("used_suggestion", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("seconds", sa.Float()),
        sa.UniqueConstraint("item_id", "user_id", name="uq_labeling_annotation"),
    )
    op.create_index("ix_labeling_annotations_project_id", "labeling_annotations", ["project_id"])
    op.create_index("ix_labeling_annotations_item_id", "labeling_annotations", ["item_id"])
    op.create_index("ix_labeling_annotations_user_id", "labeling_annotations", ["user_id"])


def downgrade() -> None:
    for table in (
        "labeling_annotations",
        "labeling_assignments",
        "labeling_items",
        "labeling_members",
        "labeling_projects",
    ):
        op.drop_table(table)
