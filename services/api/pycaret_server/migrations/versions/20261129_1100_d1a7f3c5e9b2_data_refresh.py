"""Data refresh: snapshot history columns on datasets, refresh state on data_sources.

Revision ID: d1a7f3c5e9b2
Revises: b3e7c1a9d5f2
Create Date: 2026-11-29 11:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d1a7f3c5e9b2"
down_revision = "b3e7c1a9d5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("datasets") as batch:
        batch.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("schema_changes", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("trigger", sa.String(length=16), nullable=True))
        batch.add_column(
            sa.Column("status", sa.String(length=12), nullable=False, server_default="active")
        )
    with op.batch_alter_table("data_sources") as batch:
        batch.add_column(sa.Column("last_refresh_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("last_refresh_status", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("last_refresh_error", sa.String(length=64), nullable=True))
        batch.add_column(
            sa.Column("refresh_failures", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("data_sources") as batch:
        batch.drop_column("refresh_failures")
        batch.drop_column("last_refresh_error")
        batch.drop_column("last_refresh_status")
        batch.drop_column("last_checked_at")
        batch.drop_column("last_refresh_at")
    with op.batch_alter_table("datasets") as batch:
        batch.drop_column("status")
        batch.drop_column("trigger")
        batch.drop_column("schema_changes")
        batch.drop_column("content_hash")
