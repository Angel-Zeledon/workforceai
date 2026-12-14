"""Row-level security policies, member attributes and embed tokens.

Revision ID: c4e8a2d6f0b7
Revises: a8c2e4f6b1d3
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4e8a2d6f0b7"
down_revision = "a8c2e4f6b1d3"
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
        "rls_policies",
        *_base(),
        sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("target_kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("column", sa.String(length=120), nullable=False),
        sa.Column("op", sa.String(length=8), nullable=False),
        sa.Column("value_source", sa.JSON(), nullable=False),
        sa.Column("subjects", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_rls_policies_workspace_id", "rls_policies", ["workspace_id"])
    op.create_index("ix_rls_policies_target_id", "rls_policies", ["target_id"])
    op.create_table(
        "member_attributes",
        *_base(),
        sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.UniqueConstraint("workspace_id", "user_id", "key", name="uq_member_attr"),
    )
    op.create_index("ix_member_attributes_workspace_id", "member_attributes", ["workspace_id"])
    op.create_index("ix_member_attributes_user_id", "member_attributes", ["user_id"])
    op.create_table(
        "embed_tokens",
        *_base(),
        sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("object_id", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("origins", sa.JSON(), nullable=False),
        sa.Column("attrs", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_embed_tokens_workspace_id", "embed_tokens", ["workspace_id"])
    op.create_index("ix_embed_tokens_object_id", "embed_tokens", ["object_id"])


def downgrade() -> None:
    op.drop_table("embed_tokens")
    op.drop_table("member_attributes")
    op.drop_table("rls_policies")
