"""Feature store: feature views (versioned), online rows, materializations,
training sets and deployment feature lookups (WAVE11-FEATSTORE).

Reversible: downgrade drops exactly these five tables.

Revision ID: a9f4c2e6b8d1
Revises: f3d7b1a9c5e2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a9f4c2e6b8d1"
down_revision = "f3d7b1a9c5e2"
branch_labels = None
depends_on = None


def _id() -> list[sa.Column]:
    return [sa.Column("id", sa.String(length=36), primary_key=True)]


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, ondelete: str, *, nullable: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "feature_views",
        *_id(),
        *_stamps(),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("project_id", "projects.id", "SET NULL"),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_latest", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("description", sa.Text()),
        _fk("owner_id", "users.id", "SET NULL"),
        sa.Column("tags", sa.JSON()),
        _fk("data_source_id", "data_sources.id", "SET NULL"),
        sa.Column("entity_keys", sa.JSON(), nullable=False),
        sa.Column("timestamp_column", sa.String(length=200)),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("ttl_seconds", sa.Integer()),
        sa.Column("online_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="active"),
        sa.Column("schedule_job_id", sa.String(length=36)),
        sa.Column("last_materialized_at", sa.DateTime(timezone=True)),
        sa.Column("last_materialization_status", sa.String(length=16)),
        sa.Column("last_error_code", sa.String(length=64)),
        sa.Column("last_error_params", sa.JSON()),
        sa.Column("online_row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("newest_event_at", sa.DateTime(timezone=True)),
        sa.Column("stats", sa.JSON()),
        sa.Column("baseline", sa.JSON()),
        _fk("created_by", "users.id", "RESTRICT", nullable=False),
        sa.UniqueConstraint("workspace_id", "name", "version", name="uq_feature_view_version"),
    )
    for col in ("workspace_id", "project_id", "name", "is_latest", "data_source_id"):
        op.create_index(f"ix_feature_views_{col}", "feature_views", [col])

    op.create_table(
        "feature_online_rows",
        *_id(),
        _fk("feature_view_id", "feature_views.id", "CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("entity_key", sa.String(length=512), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True)),
        sa.Column("materialized_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("feature_view_id", "entity_key", name="uq_feature_online_key"),
    )
    for col in ("feature_view_id", "workspace_id"):
        op.create_index(f"ix_feature_online_rows_{col}", "feature_online_rows", [col])

    op.create_table(
        "feature_materializations",
        *_id(),
        *_stamps(),
        _fk("feature_view_id", "feature_views.id", "CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rows_read", sa.Integer()),
        sa.Column("rows_written", sa.Integer()),
        sa.Column("rows_deleted", sa.Integer()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("stats", sa.JSON()),
        sa.Column("drift", sa.JSON()),
        _fk("created_by", "users.id", "SET NULL"),
    )
    for col in ("feature_view_id", "workspace_id"):
        op.create_index(f"ix_feature_materializations_{col}", "feature_materializations", [col])

    op.create_table(
        "feature_training_sets",
        *_id(),
        *_stamps(),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("project_id", "projects.id", "SET NULL"),
        sa.Column("name", sa.String(length=128), nullable=False),
        _fk("label_data_source_id", "data_sources.id", "SET NULL"),
        _fk("output_data_source_id", "data_sources.id", "SET NULL"),
        sa.Column("key_map", sa.JSON(), nullable=False),
        sa.Column("timestamp_column", sa.String(length=200)),
        sa.Column("feature_refs", sa.JSON(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("summary", sa.JSON()),
        _fk("created_by", "users.id", "RESTRICT", nullable=False),
    )
    for col in ("workspace_id", "project_id", "label_data_source_id", "output_data_source_id"):
        op.create_index(f"ix_feature_training_sets_{col}", "feature_training_sets", [col])

    op.create_table(
        "deployment_feature_lookups",
        *_id(),
        *_stamps(),
        _fk("deployment_id", "deployments.id", "CASCADE", nullable=False),
        _fk("feature_view_id", "feature_views.id", "CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("key_map", sa.JSON(), nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        sa.UniqueConstraint("deployment_id", "feature_view_id", name="uq_deployment_feature_view"),
    )
    for col in ("deployment_id", "feature_view_id", "workspace_id"):
        op.create_index(f"ix_deployment_feature_lookups_{col}", "deployment_feature_lookups", [col])


def downgrade() -> None:
    for col in ("deployment_id", "feature_view_id", "workspace_id"):
        op.drop_index(f"ix_deployment_feature_lookups_{col}", table_name="deployment_feature_lookups")
    op.drop_table("deployment_feature_lookups")
    for col in ("workspace_id", "project_id", "label_data_source_id", "output_data_source_id"):
        op.drop_index(f"ix_feature_training_sets_{col}", table_name="feature_training_sets")
    op.drop_table("feature_training_sets")
    for col in ("feature_view_id", "workspace_id"):
        op.drop_index(f"ix_feature_materializations_{col}", table_name="feature_materializations")
    op.drop_table("feature_materializations")
    for col in ("feature_view_id", "workspace_id"):
        op.drop_index(f"ix_feature_online_rows_{col}", table_name="feature_online_rows")
    op.drop_table("feature_online_rows")
    for col in ("workspace_id", "project_id", "name", "is_latest", "data_source_id"):
        op.drop_index(f"ix_feature_views_{col}", table_name="feature_views")
    op.drop_table("feature_views")
