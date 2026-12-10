"""Managed compute: Kubernetes clusters, agent pools, pool nodes, project quotas.

Revision ID: k3c5e7a9b1d4
Revises: n1b3d5f7a9c2
Create Date: 2026-12-09 15:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "k3c5e7a9b1d4"
down_revision = "n1b3d5f7a9c2"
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
        name,
        sa.String(length=36),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
        index=index,
    )


def upgrade() -> None:
    op.create_table(
        "compute_clusters",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("kubeconfig_enc", sa.Text()),
        sa.Column("context", sa.String(length=128)),
        sa.Column("namespace", sa.String(length=63), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("status_detail", sa.String(length=300)),
        sa.Column("server_version", sa.String(length=64)),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_compute_clusters_ws_name"),
    )
    op.create_table(
        "compute_pools",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("cluster_id", "compute_clusters.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("purposes", sa.JSON()),
        sa.Column("image", sa.String(length=256)),
        sa.Column("cpu", sa.Float(), nullable=False),
        sa.Column("memory_gb", sa.Float(), nullable=False),
        sa.Column("gpu_count", sa.Integer(), nullable=False),
        sa.Column("gpu_type", sa.String(length=64)),
        sa.Column("gpu_resource", sa.String(length=64), nullable=False),
        sa.Column("node_selector", sa.JSON()),
        sa.Column("tolerations", sa.JSON()),
        sa.Column("spot", sa.Boolean(), nullable=False),
        sa.Column("spot_provider", sa.String(length=16)),
        sa.Column("priority_class", sa.String(length=128)),
        sa.Column("min_nodes", sa.Integer(), nullable=False),
        sa.Column("max_nodes", sa.Integer(), nullable=False),
        sa.Column("idle_seconds", sa.Integer(), nullable=False),
        sa.Column("grace_seconds", sa.Integer(), nullable=False),
        sa.Column("max_queue_seconds", sa.Integer(), nullable=False),
        sa.Column("price_per_hour", sa.Float()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_compute_pools_ws_name"),
    )
    op.create_table(
        "compute_pool_nodes",
        *_base(),
        _fk("pool_id", "compute_pools.id", ondelete="CASCADE", nullable=False),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("agent_id", "compute_agents.id", ondelete="SET NULL", nullable=True),
        sa.Column("k8s_name", sa.String(length=63), nullable=False, index=True),
        sa.Column("status", sa.String(length=16), nullable=False, index=True),
        sa.Column("job_id", sa.String(length=36), index=True),
        sa.Column("project_id", sa.String(length=36), index=True),
        sa.Column("reason", sa.String(length=300)),
        sa.Column("spot", sa.Boolean(), nullable=False),
        sa.Column("cpu", sa.Float(), nullable=False),
        sa.Column("memory_gb", sa.Float(), nullable=False),
        sa.Column("gpu_count", sa.Integer(), nullable=False),
        sa.Column("launched_at", sa.DateTime(timezone=True)),
        sa.Column("ready_at", sa.DateTime(timezone=True)),
        sa.Column("last_busy_at", sa.DateTime(timezone=True)),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "project_compute_quotas",
        *_base(),
        sa.Column(
            "project_id", sa.String(length=36), sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False, unique=True, index=True,
        ),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("priority", sa.String(length=8), nullable=False),
        sa.Column("max_cpu", sa.Float()),
        sa.Column("max_memory_gb", sa.Float()),
        sa.Column("max_gpus", sa.Integer()),
        sa.Column("max_concurrent_jobs", sa.Integer()),
        sa.Column("trial_cpu", sa.Integer()),
        sa.Column("trial_memory_gb", sa.Float()),
        sa.Column("max_concurrent_trials", sa.Integer()),
        _fk("updated_by", "users.id", ondelete="SET NULL", nullable=True, index=False),
    )
    with op.batch_alter_table("compute_agents") as batch:
        batch.add_column(sa.Column("pool_id", sa.String(length=36), nullable=True))
        batch.create_index("ix_compute_agents_pool_id", ["pool_id"])
        batch.create_foreign_key(
            "fk_compute_agents_pool_id", "compute_pools", ["pool_id"], ["id"], ondelete="SET NULL"
        )
    with op.batch_alter_table("serving_runtimes") as batch:
        batch.add_column(sa.Column("compute_pool_id", sa.String(length=36), nullable=True))
        batch.create_index("ix_serving_runtimes_compute_pool_id", ["compute_pool_id"])
        batch.create_foreign_key(
            "fk_serving_runtimes_compute_pool_id", "compute_pools", ["compute_pool_id"], ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("serving_runtimes") as batch:
        batch.drop_constraint("fk_serving_runtimes_compute_pool_id", type_="foreignkey")
        batch.drop_index("ix_serving_runtimes_compute_pool_id")
        batch.drop_column("compute_pool_id")
    with op.batch_alter_table("compute_agents") as batch:
        batch.drop_constraint("fk_compute_agents_pool_id", type_="foreignkey")
        batch.drop_index("ix_compute_agents_pool_id")
        batch.drop_column("pool_id")
    for t in ("project_compute_quotas", "compute_pool_nodes", "compute_pools", "compute_clusters"):
        op.drop_table(t)
