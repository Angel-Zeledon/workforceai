"""Public read-only share links for run results.

Revision ID: b3e7c1a9d5f2
Revises: a7d3c9e1b5f2
Create Date: 2026-11-29 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b3e7c1a9d5f2"
down_revision = "a7d3c9e1b5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_shares",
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
            "run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("show_column_names", sa.Boolean(), nullable=False),
        sa.Column("show_dataset_name", sa.Boolean(), nullable=False),
        sa.Column("include_all_models", sa.Boolean(), nullable=False),
        sa.Column("show_class_labels", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="rendering"),
        sa.Column("image_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("image_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "revoked_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_run_shares_workspace_id", "run_shares", ["workspace_id"])
    op.create_index("ix_run_shares_run_id", "run_shares", ["run_id"])
    op.create_index("ix_run_shares_token_hash", "run_shares", ["token_hash"], unique=True)

    op.create_table(
        "run_share_images",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "share_id",
            sa.String(length=36),
            sa.ForeignKey("run_shares.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("png", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_run_share_images_share_id", "run_share_images", ["share_id"])


def downgrade() -> None:
    op.drop_index("ix_run_share_images_share_id", table_name="run_share_images")
    op.drop_table("run_share_images")
    op.drop_index("ix_run_shares_token_hash", table_name="run_shares")
    op.drop_index("ix_run_shares_run_id", table_name="run_shares")
    op.drop_index("ix_run_shares_workspace_id", table_name="run_shares")
    op.drop_table("run_shares")
