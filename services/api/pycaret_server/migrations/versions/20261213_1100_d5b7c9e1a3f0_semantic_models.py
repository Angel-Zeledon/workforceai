"""Semantic models (tables, relationships, measures) and their versions.

Adds ``semantic_models`` and ``semantic_model_versions``. Reversible: downgrade drops them.

Revision ID: d5b7c9e1a3f0
Revises: c4e8a2d6f0b7
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d5b7c9e1a3f0"
down_revision = "c4e8a2d6f0b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "semantic_models",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=400)),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "slug", name="uq_semantic_model_slug"),
    )
    op.create_index("ix_semantic_models_workspace_id", "semantic_models", ["workspace_id"])
    op.create_table(
        "semantic_model_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "model_id",
            sa.String(length=36),
            sa.ForeignKey("semantic_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=300)),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("model_id", "version", name="uq_semantic_model_version"),
    )
    op.create_index("ix_semantic_model_versions_model_id", "semantic_model_versions", ["model_id"])


def downgrade() -> None:
    op.drop_index("ix_semantic_model_versions_model_id", table_name="semantic_model_versions")
    op.drop_table("semantic_model_versions")
    op.drop_index("ix_semantic_models_workspace_id", table_name="semantic_models")
    op.drop_table("semantic_models")
