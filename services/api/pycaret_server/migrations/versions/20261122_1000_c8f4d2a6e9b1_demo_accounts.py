"""Temporary demo accounts: users.is_demo / demo_expires_at / demo_runs_used + demo_grants.

Revision ID: c8f4d2a6e9b1
Revises: b7d2e9c4a1f8
Create Date: 2026-11-22 10:00:00.000000+00:00

Existing users get ``is_demo = false`` and ``demo_runs_used = 0`` through the
server defaults. ``demo_grants`` holds one HMAC of a client IP per demo
handed out (no address, no user link). Downgrade drops the table and the
columns.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c8f4d2a6e9b1"
down_revision = "b7d2e9c4a1f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("demo_expires_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(
            sa.Column("demo_runs_used", sa.Integer(), nullable=False, server_default="0")
        )
        batch.create_index("ix_users_demo_expires_at", ["demo_expires_at"])
    op.create_table(
        "demo_grants",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=False),
    )
    op.create_index("ix_demo_grants_ip_hash", "demo_grants", ["ip_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_demo_grants_ip_hash", table_name="demo_grants")
    op.drop_table("demo_grants")
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_demo_expires_at")
        batch.drop_column("demo_runs_used")
        batch.drop_column("demo_expires_at")
        batch.drop_column("is_demo")
