"""Add sales_leads (public "contact sales" form submissions).

Revision ID: c9a4e1f7b305
Revises: b7d2e9c4a1f8
Create Date: 2026-11-22 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c9a4e1f7b305"
down_revision = "b7d2e9c4a1f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_leads",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("company", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=256), nullable=False),
        sa.Column("role", sa.String(length=120), nullable=True),
        sa.Column("team_size", sa.String(length=16), nullable=False),
        sa.Column("country", sa.String(length=80), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_sales_leads_email", "sales_leads", ["email"])


def downgrade() -> None:
    op.drop_index("ix_sales_leads_email", table_name="sales_leads")
    op.drop_table("sales_leads")
