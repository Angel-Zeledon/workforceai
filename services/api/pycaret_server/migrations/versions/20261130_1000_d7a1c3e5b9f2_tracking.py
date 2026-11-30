"""Tracking: runs logged from the user's own code.

Revision ID: d7a1c3e5b9f2
Revises: b3e7c1a9d5f2
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d7a1c3e5b9f2"
down_revision = "b3e7c1a9d5f2"
branch_labels = None
depends_on = None

_BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("source", sa.String(length=16), nullable=True))
        batch.create_index("ix_runs_source", ["source"])

    op.create_table(
        "tracking_runs",
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=256)),
        sa.Column("param_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tag_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metric_keys", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metric_points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_metric_key", sa.String(length=250)),
        sa.Column("last_metric_value", sa.Float()),
    )
    op.create_index("ix_tracking_runs_workspace_id", "tracking_runs", ["workspace_id"])

    op.create_table(
        "tracking_kv",
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(length=8), primary_key=True),
        sa.Column("key", sa.String(length=250), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
    )

    op.create_table(
        "tracking_metrics",
        sa.Column("id", _BigId, primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=250), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("step", sa.BigInteger(), nullable=False),
        sa.Column("ts_ms", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_tracking_metrics_run_id", "tracking_metrics", ["run_id"])
    op.create_index(
        "ix_tracking_metrics_run_key_step", "tracking_metrics", ["run_id", "key", "step"]
    )

    op.create_table(
        "tracking_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("uri", sa.String(length=1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64)),
        sa.Column("content_type", sa.String(length=128)),
        sa.UniqueConstraint("run_id", "name", name="uq_tracking_file_name"),
    )
    op.create_index("ix_tracking_files_run_id", "tracking_files", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_tracking_files_run_id", table_name="tracking_files")
    op.drop_table("tracking_files")
    op.drop_index("ix_tracking_metrics_run_key_step", table_name="tracking_metrics")
    op.drop_index("ix_tracking_metrics_run_id", table_name="tracking_metrics")
    op.drop_table("tracking_metrics")
    op.drop_table("tracking_kv")
    op.drop_index("ix_tracking_runs_workspace_id", table_name="tracking_runs")
    op.drop_table("tracking_runs")
    with op.batch_alter_table("runs") as batch:
        batch.drop_index("ix_runs_source")
        batch.drop_column("source")
