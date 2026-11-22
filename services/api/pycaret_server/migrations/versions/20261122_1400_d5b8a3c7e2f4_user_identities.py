"""Linked sign-in identities (Sign in with Google): user_identities.

Revision ID: d5b8a3c7e2f4
Revises: c8f4d2a6e9b1
Create Date: 2026-11-22 14:00:00.000000+00:00

One row per (provider, subject), pointing at a user. Downgrade drops the
table; users keep working with their password.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d5b8a3c7e2f4"
down_revision = "c8f4d2a6e9b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_identities",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=256), nullable=True),
        sa.UniqueConstraint("provider", "subject", name="uq_user_identities_subject"),
    )
    op.create_index("ix_user_identities_user_id", "user_identities", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_identities_user_id", table_name="user_identities")
    op.drop_table("user_identities")
