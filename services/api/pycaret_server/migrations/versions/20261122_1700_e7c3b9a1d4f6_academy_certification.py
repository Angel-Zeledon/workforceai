"""Academy certification: email codes, saved exam answers, hashed exam starts.

Revision ID: e7c3b9a1d4f6
Revises: d1e5a7c93b24
Create Date: 2026-11-22 17:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e7c3b9a1d4f6"
down_revision = "d1e5a7c93b24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("academy_login_tokens") as b:
        b.add_column(sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    with op.batch_alter_table("academy_exam_attempts") as b:
        b.add_column(sa.Column("answers", sa.JSON(), nullable=True))
    op.create_table(
        "academy_exam_starts",
        sa.Column("email_hash", sa.String(length=64), primary_key=True),
        sa.Column("course_id", sa.String(length=64), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("academy_exam_starts")
    with op.batch_alter_table("academy_exam_attempts") as b:
        b.drop_column("answers")
    with op.batch_alter_table("academy_login_tokens") as b:
        b.drop_column("attempts")
