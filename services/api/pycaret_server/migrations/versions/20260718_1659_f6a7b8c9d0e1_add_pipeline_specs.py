"""Add pipeline_specs table + Run pipeline-spec linkage.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a8b9c0d1
Create Date: 2026-07-18 16:59:59.000000+00:00

Additive: a new table for Pipeline Studio's visual recipes, plus two
nullable FK columns on ``runs`` so a Run can (optionally) trace back to
the PipelineSpec version that produced it. No existing column changes.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f6a7b8c9d0e1"
down_revision = "e5f6a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pipeline_specs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "experiment_id",
            sa.String(length=36),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.String(length=36),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("family_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("steps_json", sa.JSON(), nullable=False),
        sa.Column("model_selection_json", sa.JSON(), nullable=False),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_pipeline_specs_experiment_id", "pipeline_specs", ["experiment_id"]
    )
    op.create_index("ix_pipeline_specs_dataset_id", "pipeline_specs", ["dataset_id"])
    op.create_index("ix_pipeline_specs_family_id", "pipeline_specs", ["family_id"])

    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("pipeline_spec_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("pipeline_spec_version", sa.Integer(), nullable=True))
        # SQLite batch-mode table recreation requires FK constraints to be
        # explicitly named (unlike a plain CREATE TABLE, which tolerates
        # anonymous constraints) — see `pipeline_specs` above for contrast.
        batch.create_foreign_key(
            "fk_runs_pipeline_spec_id_pipeline_specs",
            "pipeline_specs",
            ["pipeline_spec_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_runs_pipeline_spec_id", "runs", ["pipeline_spec_id"])


def downgrade() -> None:
    op.drop_index("ix_runs_pipeline_spec_id", table_name="runs")
    with op.batch_alter_table("runs") as batch:
        batch.drop_constraint("fk_runs_pipeline_spec_id_pipeline_specs", type_="foreignkey")
        batch.drop_column("pipeline_spec_version")
        batch.drop_column("pipeline_spec_id")
    op.drop_index("ix_pipeline_specs_family_id", table_name="pipeline_specs")
    op.drop_index("ix_pipeline_specs_dataset_id", table_name="pipeline_specs")
    op.drop_index("ix_pipeline_specs_experiment_id", table_name="pipeline_specs")
    op.drop_table("pipeline_specs")
