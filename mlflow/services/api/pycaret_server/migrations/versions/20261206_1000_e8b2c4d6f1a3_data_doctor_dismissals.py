"""Data doctor dismissals: findings a user chose to ignore, with the reason.

Revision ID: e8b2c4d6f1a3
Revises: a5e1c7d3b9f2
Create Date: 2026-12-06 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e8b2c4d6f1a3"
down_revision = "a5e1c7d3b9f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_doctor_dismissals",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=160), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.UniqueConstraint("user_id", "data_source_id", "key", name="uq_data_doctor_dismissal"),
    )
    op.create_index(
        "ix_data_doctor_dismissals_user_id", "data_doctor_dismissals", ["user_id"]
    )
    op.create_index(
        "ix_data_doctor_dismissals_data_source_id", "data_doctor_dismissals", ["data_source_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_data_doctor_dismissals_data_source_id", table_name="data_doctor_dismissals")
    op.drop_index("ix_data_doctor_dismissals_user_id", table_name="data_doctor_dismissals")
    op.drop_table("data_doctor_dismissals")
