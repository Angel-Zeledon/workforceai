"""Feature platform: Redis online store, stream ingestion, on-demand transforms, row quarantine.

Revision ID: c9e4a7b2d6f1
Revises: d4a7c2e9b1f6
Create Date: 2026-12-09 16:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9e4a7b2d6f1"
down_revision = "d4a7c2e9b1f6"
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
    with op.batch_alter_table("feature_views") as b:
        b.add_column(sa.Column("online_store", sa.String(length=8), nullable=False, server_default="db"))
        b.add_column(sa.Column("redis_generation", sa.Integer(), nullable=False, server_default="0"))
    with op.batch_alter_table("data_suites") as b:
        b.add_column(sa.Column("quarantine_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("data_suite_runs") as b:
        b.add_column(sa.Column("quarantined", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "feature_stream_ingests",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("feature_view_id", "feature_views.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("secret", sa.Text()),
        sa.Column("suite_id", sa.String(length=36)),
        sa.Column("enabled", sa.Boolean(), nullable=False, index=True),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("lease_owner", sa.String(length=80)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("processed_messages", sa.Integer(), nullable=False),
        sa.Column("processed_rows", sa.Integer(), nullable=False),
        sa.Column("rejected_rows", sa.Integer(), nullable=False),
        sa.Column("error_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=500)),
        sa.Column("last_message_at", sa.DateTime(timezone=True)),
        sa.Column("recent_rejects", sa.JSON()),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
    )
    op.create_table(
        "feature_transforms",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("project_id", "projects.id", ondelete="SET NULL", nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("outputs", sa.JSON(), nullable=False),
        _fk("owner_id", "users.id", ondelete="SET NULL", nullable=True, index=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_feature_transform_name"),
    )
    op.create_table(
        "deployment_feature_transforms",
        *_base(),
        _fk("deployment_id", "deployments.id", ondelete="CASCADE", nullable=False),
        _fk("transform_id", "feature_transforms.id", ondelete="CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("deployment_id", "transform_id", name="uq_deployment_feature_transform"),
    )
    op.create_table(
        "data_quarantined_rows",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("suite_id", "data_suites.id", ondelete="CASCADE", nullable=False),
        sa.Column("run_id", sa.String(length=36), index=True),
        sa.Column("data_source_id", sa.String(length=36), index=True),
        sa.Column("dataset_id", sa.String(length=36)),
        sa.Column("origin", sa.String(length=8), nullable=False),
        sa.Column("stream_ingest_id", sa.String(length=36), index=True),
        sa.Column("row_position", sa.Integer()),
        sa.Column("row_hash", sa.String(length=40), nullable=False),
        sa.Column("row", sa.JSON(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="open", index=True),
        sa.Column("resolved_by", sa.String(length=36)),
    )
    op.create_index("ix_quarantine_suite_hash", "data_quarantined_rows", ["suite_id", "row_hash"])


def downgrade() -> None:
    op.drop_index("ix_quarantine_suite_hash", table_name="data_quarantined_rows")
    op.drop_table("data_quarantined_rows")
    op.drop_table("deployment_feature_transforms")
    op.drop_table("feature_transforms")
    op.drop_table("feature_stream_ingests")
    with op.batch_alter_table("data_suite_runs") as b:
        b.drop_column("quarantined")
    with op.batch_alter_table("data_suites") as b:
        b.drop_column("quarantine_enabled")
    with op.batch_alter_table("feature_views") as b:
        b.drop_column("redis_generation")
        b.drop_column("online_store")
