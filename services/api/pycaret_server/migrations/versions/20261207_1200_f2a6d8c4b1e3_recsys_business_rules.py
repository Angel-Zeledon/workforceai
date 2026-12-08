"""Recommender business rules: product catalogue, buy-again setting, automatic refresh.

Revision ID: f2a6d8c4b1e3
Revises: e4b7c9d2a6f1
Create Date: 2026-12-07 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f2a6d8c4b1e3"
down_revision = "e4b7c9d2a6f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("recommenders") as batch:
        batch.add_column(sa.Column("allow_repeat", sa.Boolean()))
        batch.add_column(
            sa.Column("auto_refresh", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("refresh_info", sa.JSON()))
        batch.add_column(sa.Column("catalog_updated_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("catalog_summary", sa.JSON()))
    op.create_table(
        "recommender_catalog_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "recommender_id",
            sa.String(length=36),
            sa.ForeignKey("recommenders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_id", sa.String(length=120), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("discontinued", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("category", sa.String(length=120)),
        sa.Column("margin", sa.Float()),
        sa.UniqueConstraint("recommender_id", "item_id", name="uq_recsys_catalog_item"),
    )
    op.create_index(
        "ix_recommender_catalog_items_recommender_id",
        "recommender_catalog_items",
        ["recommender_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_recommender_catalog_items_recommender_id", table_name="recommender_catalog_items"
    )
    op.drop_table("recommender_catalog_items")
    with op.batch_alter_table("recommenders") as batch:
        batch.drop_column("catalog_summary")
        batch.drop_column("catalog_updated_at")
        batch.drop_column("refresh_info")
        batch.drop_column("auto_refresh")
        batch.drop_column("allow_repeat")
