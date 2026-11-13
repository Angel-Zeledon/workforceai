"""Add project_members and comments.

Revision ID: 9d47bdd659bf
Revises: 7c3e9a5d2b84
Create Date: 2026-11-12 10:00:00.000000+00:00

Additive. Existing projects keep working through the default role
(``PYCARET_PROJECT_DEFAULT_ROLE``, ``editor`` by default); the only backfill
makes each project's creator its owner, as new projects get on creation,
when the creator is still a member of the project's workspace with a
workspace role that can edit (read-only ``viewer`` / ``service_account``
members are capped at viewer anyway and get no grant).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from alembic import op
import sqlalchemy as sa


revision = "9d47bdd659bf"
down_revision = "7c3e9a5d2b84"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_members",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.UniqueConstraint("project_id", "user_id", name="uq_project_member"),
    )
    op.create_index("ix_project_members_project_id", "project_members", ["project_id"])
    op.create_index("ix_project_members_user_id", "project_members", ["user_id"])

    op.create_table(
        "comments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column(
            "author_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("mentions", sa.JSON(), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_comments_project_id", "comments", ["project_id"])
    op.create_index("ix_comments_target_id", "comments", ["target_id"])
    op.create_index("ix_comments_author_id", "comments", ["author_id"])

    # Backfill: creators own their existing projects.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT p.id, p.created_by FROM projects p "
            "JOIN workspace_members m "
            "ON m.workspace_id = p.workspace_id AND m.user_id = p.created_by "
            "WHERE m.role NOT IN ('viewer', 'service_account')"
        )
    ).all()
    if rows:
        members = sa.table(
            "project_members",
            sa.column("id", sa.String),
            sa.column("created_at", sa.DateTime(timezone=True)),
            sa.column("updated_at", sa.DateTime(timezone=True)),
            sa.column("project_id", sa.String),
            sa.column("user_id", sa.String),
            sa.column("role", sa.String),
        )
        now = datetime.now(UTC)
        op.bulk_insert(
            members,
            [
                {
                    "id": str(uuid.uuid4()),
                    "created_at": now,
                    "updated_at": now,
                    "project_id": project_id,
                    "user_id": user_id,
                    "role": "owner",
                }
                for project_id, user_id in rows
            ],
        )


def downgrade() -> None:
    op.drop_index("ix_comments_author_id", table_name="comments")
    op.drop_index("ix_comments_target_id", table_name="comments")
    op.drop_index("ix_comments_project_id", table_name="comments")
    op.drop_table("comments")
    op.drop_index("ix_project_members_user_id", table_name="project_members")
    op.drop_index("ix_project_members_project_id", table_name="project_members")
    op.drop_table("project_members")
