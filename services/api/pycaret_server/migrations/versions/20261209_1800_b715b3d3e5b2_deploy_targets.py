"""Deploy targets: connections, target deployments and revisions, GPU pools (WAVE14).

Adds ``deploy_targets``, ``gpu_pools``, ``target_deployments`` and ``target_revisions``;
``serving_runtimes.engine`` / ``engine_config`` / ``gpu_pool_id`` (vLLM runtime on a GPU pool);
``external_deployments.model_ref`` (a model registered by reference). Additive; the downgrade
drops exactly these.

Revision ID: b715b3d3e5b2
Revises: e56a92c1cb12
Create Date: 2026-12-09 18:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b715b3d3e5b2"
down_revision = "e56a92c1cb12"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.String(length=36), primary_key=True)


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, table: str, *, nullable: bool = False, ondelete: str = "CASCADE") -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey(f"{table}.id", ondelete=ondelete), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "deploy_targets",
        _id(),
        _fk("workspace_id", "workspaces"),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("secret", sa.Text()),
        sa.Column("status", sa.String(length=8), nullable=False, server_default="unknown"),
        sa.Column("status_detail", sa.String(length=300)),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_deploy_targets_ws_name"),
    )
    op.create_index("ix_deploy_targets_workspace_id", "deploy_targets", ["workspace_id"])

    op.create_table(
        "gpu_pools",
        _id(),
        _fk("workspace_id", "workspaces"),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("accelerator", sa.String(length=40), nullable=False),
        sa.Column("gpu_capacity", sa.Integer(), nullable=False),
        sa.Column("node_selector", sa.JSON()),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_gpu_pools_ws_name"),
    )
    op.create_index("ix_gpu_pools_workspace_id", "gpu_pools", ["workspace_id"])

    op.create_table(
        "target_deployments",
        _id(),
        _fk("workspace_id", "workspaces"),
        _fk("target_id", "deploy_targets"),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("engine", sa.String(length=8), nullable=False, server_default="kit"),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="pending"),
        sa.Column("state_detail", sa.String(length=500)),
        sa.Column("endpoint_url", sa.String(length=1024)),
        sa.Column("remote", sa.JSON()),
        sa.Column("autoscale", sa.JSON(), nullable=False),
        sa.Column("resources", sa.JSON(), nullable=False),
        _fk("gpu_pool_id", "gpu_pools", nullable=True, ondelete="SET NULL"),
        sa.Column("current_revision_id", sa.String(length=36)),
        sa.Column("external_deployment_id", sa.String(length=36)),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
        sa.UniqueConstraint("target_id", "name", name="uq_target_deployments_target_name"),
    )
    op.create_index("ix_target_deployments_workspace_id", "target_deployments", ["workspace_id"])
    op.create_index("ix_target_deployments_target_id", "target_deployments", ["target_id"])
    op.create_index("ix_target_deployments_state", "target_deployments", ["state"])
    op.create_index("ix_target_deployments_gpu_pool_id", "target_deployments", ["gpu_pool_id"])

    op.create_table(
        "target_revisions",
        _id(),
        _fk("target_deployment_id", "target_deployments"),
        _fk("workspace_id", "workspaces"),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("pipeline_id", sa.String(length=36)),
        sa.Column("registered_model_version_id", sa.String(length=36)),
        sa.Column("trial_id", sa.String(length=36)),
        sa.Column("label", sa.String(length=160)),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(length=8), nullable=False, server_default="live"),
        sa.Column("note", sa.String(length=300)),
        _fk("created_by", "users", nullable=True, ondelete="SET NULL"),
        *_stamps(),
        sa.UniqueConstraint("target_deployment_id", "seq", name="uq_target_revisions_seq"),
    )
    op.create_index("ix_target_revisions_target_deployment_id", "target_revisions", ["target_deployment_id"])
    op.create_index("ix_target_revisions_workspace_id", "target_revisions", ["workspace_id"])

    with op.batch_alter_table("serving_runtimes") as batch:
        batch.add_column(sa.Column("engine", sa.String(length=8), nullable=False, server_default="standard"))
        batch.add_column(sa.Column("engine_config", sa.JSON()))
        batch.add_column(
            sa.Column(
                "gpu_pool_id",
                sa.String(length=36),
                sa.ForeignKey("gpu_pools.id", ondelete="SET NULL", name="fk_serving_runtimes_gpu_pool"),
            )
        )
        batch.create_index("ix_serving_runtimes_gpu_pool_id", ["gpu_pool_id"])
    with op.batch_alter_table("external_deployments") as batch:
        batch.add_column(sa.Column("model_ref", sa.JSON()))


def downgrade() -> None:
    with op.batch_alter_table("external_deployments") as batch:
        batch.drop_column("model_ref")
    with op.batch_alter_table("serving_runtimes") as batch:
        batch.drop_index("ix_serving_runtimes_gpu_pool_id")
        batch.drop_constraint("fk_serving_runtimes_gpu_pool", type_="foreignkey")
        batch.drop_column("gpu_pool_id")
        batch.drop_column("engine_config")
        batch.drop_column("engine")
    for table, indexes in (
        ("target_revisions", ["ix_target_revisions_workspace_id", "ix_target_revisions_target_deployment_id"]),
        (
            "target_deployments",
            [
                "ix_target_deployments_gpu_pool_id",
                "ix_target_deployments_state",
                "ix_target_deployments_target_id",
                "ix_target_deployments_workspace_id",
            ],
        ),
        ("gpu_pools", ["ix_gpu_pools_workspace_id"]),
        ("deploy_targets", ["ix_deploy_targets_workspace_id"]),
    ):
        for ix in indexes:
            op.drop_index(ix, table_name=table)
        op.drop_table(table)
