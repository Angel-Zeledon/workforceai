"""Data validation suites, dataset version parents and lineage support (WAVE11-DATAVAL).

Adds ``data_suites``, ``data_suite_runs`` and ``datasets.parent_id`` /
``datasets.source_kind`` (parents back-filled). Reversible.

Revision ID: f3d7b1a9c5e2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f3d7b1a9c5e2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("datasets") as batch:
        batch.add_column(sa.Column("parent_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("source_kind", sa.String(length=32), nullable=True))
        batch.create_index("ix_datasets_parent_id", ["parent_id"])
    op.execute(
        "UPDATE datasets SET parent_id = (SELECT p.id FROM datasets p "
        "WHERE p.data_source_id = datasets.data_source_id AND p.version = datasets.version - 1)"
    )
    op.execute(
        "UPDATE datasets SET source_kind = (SELECT k.kind FROM data_sources k "
        "WHERE k.id = datasets.data_source_id)"
    )

    op.create_table(
        "data_suites",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("policy", sa.JSON(), nullable=False),
        sa.Column("reference_dataset_id", sa.String(length=36)),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.UniqueConstraint("data_source_id", "name", name="uq_data_suite_name"),
    )
    op.create_index("ix_data_suites_workspace_id", "data_suites", ["workspace_id"])
    op.create_index("ix_data_suites_data_source_id", "data_suites", ["data_source_id"])
    op.create_index("ix_data_suites_created_by", "data_suites", ["created_by"])

    op.create_table(
        "data_suite_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "suite_id",
            sa.String(length=36),
            sa.ForeignKey("data_suites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("data_source_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36)),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("passed", sa.Integer(), nullable=False),
        sa.Column("warned", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("rows_checked", sa.Integer()),
        sa.Column("sampled", sa.Boolean(), nullable=False),
        sa.Column("blocked", sa.Boolean(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64)),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("created_by", sa.String(length=36)),
    )
    for col in ("workspace_id", "suite_id", "data_source_id", "dataset_id"):
        op.create_index(f"ix_data_suite_runs_{col}", "data_suite_runs", [col])


def downgrade() -> None:
    op.drop_table("data_suite_runs")
    op.drop_table("data_suites")
    with op.batch_alter_table("datasets") as batch:
        batch.drop_index("ix_datasets_parent_id")
        batch.drop_column("source_kind")
        batch.drop_column("parent_id")
