"""Trusted-data catalog: assets, columns, glossary terms, views.

Revision ID: 7141635a6d88
Revises: e56a92c1cb12
Create Date: 2026-12-14 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7141635a6d88"
down_revision = "e56a92c1cb12"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, *, ondelete: str, nullable: bool, index: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable, index=index
    )


def upgrade() -> None:
    op.create_table(
        "catalog_assets",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("data_source_id", "data_sources.id", ondelete="CASCADE", nullable=False),
        _fk("owner_id", "users.id", ondelete="SET NULL", nullable=True),
        _fk("steward_id", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("tags", sa.JSON()),
        sa.Column("certification", sa.String(length=12), nullable=False),
        _fk("certified_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.Column("certified_at", sa.DateTime(timezone=True)),
        sa.Column("certification_note", sa.String(length=500)),
        sa.Column("deprecated_at", sa.DateTime(timezone=True)),
        sa.Column("deprecation_note", sa.String(length=500)),
        sa.Column("replaced_by_id", sa.String(length=36)),
        sa.Column("synced_dataset_id", sa.String(length=36)),
        _fk("updated_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("data_source_id", name="uq_catalog_asset_source"),
    )
    op.create_table(
        "catalog_columns",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("data_source_id", "data_sources.id", ondelete="CASCADE", nullable=False),
        sa.Column("asset_name", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("dtype", sa.String(length=64)),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("tags", sa.JSON()),
        sa.Column("sensitivity", sa.String(length=12)),
        sa.Column("sensitivity_source", sa.String(length=8)),
        sa.Column("present", sa.Boolean(), nullable=False),
        _fk("updated_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("data_source_id", "name", name="uq_catalog_column"),
    )
    op.create_index("ix_catalog_columns_ws_name", "catalog_columns", ["workspace_id", "name"])
    op.create_table(
        "catalog_glossary_terms",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("name_key", sa.String(length=128), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("synonyms", sa.JSON()),
        _fk("owner_id", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("workspace_id", "name_key", name="uq_glossary_term_name"),
    )
    op.create_table(
        "catalog_views",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workspace_id", sa.String(length=36), nullable=False, index=True),
        _fk("data_source_id", "data_sources.id", ondelete="CASCADE", nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("views", sa.Integer(), nullable=False),
        sa.UniqueConstraint("data_source_id", "user_id", "day", name="uq_catalog_view_day"),
    )


def downgrade() -> None:
    op.drop_table("catalog_views")
    op.drop_table("catalog_glossary_terms")
    op.drop_index("ix_catalog_columns_ws_name", table_name="catalog_columns")
    op.drop_table("catalog_columns")
    op.drop_table("catalog_assets")
