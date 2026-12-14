"""collab-notebooks: live document update log per notebook, cell comments.

Revision ID: 0400a4b39118
Revises: c56ac0cde771
Create Date: 2026-12-14 15:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0400a4b39118"
down_revision = "c56ac0cde771"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "collab_docs",
        sa.Column("notebook_id", sa.String(36), sa.ForeignKey("notebooks.id", ondelete="CASCADE"), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("epoch", sa.Integer(), nullable=False),
        sa.Column("next_seq", sa.BigInteger(), nullable=False),
        sa.Column("snapshot_seq", sa.BigInteger(), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_collab_docs_workspace_id", "collab_docs", ["workspace_id"])
    op.create_table(
        "collab_updates",
        sa.Column("notebook_id", sa.String(36), sa.ForeignKey("notebooks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "collab_comments",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("notebook_id", sa.String(36), sa.ForeignKey("notebooks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cell_id", sa.String(64), nullable=False),
        sa.Column(
            "parent_id", sa.String(36), sa.ForeignKey("collab_comments.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("quote", sa.String(200)),
        sa.Column("mentions", sa.JSON()),
        sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_collab_comments_notebook_id", "collab_comments", ["notebook_id"])
    op.create_index("ix_collab_comments_workspace_id", "collab_comments", ["workspace_id"])
    op.create_index("ix_collab_comments_parent_id", "collab_comments", ["parent_id"])
    op.create_index("ix_collab_comments_nb_cell", "collab_comments", ["notebook_id", "cell_id"])


def downgrade() -> None:
    op.drop_table("collab_comments")
    op.drop_table("collab_updates")
    op.drop_table("collab_docs")
