"""Data at scale: partitioned Parquet datasets and distributed batch tasks.

Adds ``scale_datasets`` (a data source streamed to partitioned Parquet, an
out-of-core recipe output or a partitioned batch output) and ``scale_tasks``
(one partition of a distributed batch prediction, with its lease). Reversible:
downgrade drops exactly these two tables.

Revision ID: 9c358a07e5db
Revises: n1b3d5f7a9c2
Create Date: 2026-12-09 13:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "9c358a07e5db"
down_revision = "n1b3d5f7a9c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scale_datasets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="SET NULL"),
        ),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("n_rows", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("n_columns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("n_partitions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("schema_json", sa.JSON()),
        sa.Column("partitions_json", sa.JSON()),
        sa.Column("stats_json", sa.JSON()),
        sa.Column("spec_json", sa.JSON()),
        sa.Column("truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("progress", sa.JSON()),
        sa.Column("error", sa.JSON()),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_scale_datasets_workspace_id", "scale_datasets", ["workspace_id"])
    op.create_index("ix_scale_datasets_data_source_id", "scale_datasets", ["data_source_id"])
    op.create_index("ix_scale_datasets_status", "scale_datasets", ["status"])
    op.create_index("ix_scale_datasets_created_by", "scale_datasets", ["created_by"])

    op.create_table(
        "scale_tasks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "batch_prediction_id",
            sa.String(length=36),
            sa.ForeignKey("batch_predictions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("input_uri", sa.String(length=1024), nullable=False),
        sa.Column("output_uri", sa.String(length=1024)),
        sa.Column("output_rows", sa.BigInteger()),
        sa.Column("runner", sa.String(length=128)),
        sa.Column(
            "agent_id",
            sa.String(length=36),
            sa.ForeignKey("compute_agents.id", ondelete="SET NULL"),
        ),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("error", sa.JSON()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("batch_prediction_id", "index", name="uq_scale_task_part"),
    )
    op.create_index("ix_scale_tasks_workspace_id", "scale_tasks", ["workspace_id"])
    op.create_index("ix_scale_tasks_batch_prediction_id", "scale_tasks", ["batch_prediction_id"])
    op.create_index("ix_scale_tasks_status", "scale_tasks", ["status"])
    op.create_index("ix_scale_tasks_agent_id", "scale_tasks", ["agent_id"])


def downgrade() -> None:
    op.drop_index("ix_scale_tasks_agent_id", table_name="scale_tasks")
    op.drop_index("ix_scale_tasks_status", table_name="scale_tasks")
    op.drop_index("ix_scale_tasks_batch_prediction_id", table_name="scale_tasks")
    op.drop_index("ix_scale_tasks_workspace_id", table_name="scale_tasks")
    op.drop_table("scale_tasks")
    op.drop_index("ix_scale_datasets_created_by", table_name="scale_datasets")
    op.drop_index("ix_scale_datasets_status", table_name="scale_datasets")
    op.drop_index("ix_scale_datasets_data_source_id", table_name="scale_datasets")
    op.drop_index("ix_scale_datasets_workspace_id", table_name="scale_datasets")
    op.drop_table("scale_datasets")
