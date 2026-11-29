"""Notebooks: remember who saved the stored bytes last.

Revision ID: a7d3c9e1b5f2
Revises: a7c3e5b9d214
Create Date: 2026-11-24 09:00:00.000000+00:00

The browser editor asks for a confirmation before "Add data" when the notebook
was written by somebody else, so it needs the last writer next to
``created_by``. Nullable: rows saved before this migration have no writer.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7d3c9e1b5f2"
down_revision = "a7c3e5b9d214"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("notebooks") as batch:
        batch.add_column(sa.Column("last_modified_by", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_notebooks_last_modified_by_users",
            "users",
            ["last_modified_by"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("notebooks") as batch:
        batch.drop_constraint("fk_notebooks_last_modified_by_users", type_="foreignkey")
        batch.drop_column("last_modified_by")
