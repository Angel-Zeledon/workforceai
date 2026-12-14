"""Add PipelineSpec linkage to pipelines (Finding 4).

Revision ID: a8b9c0d1e2f3
Revises: f6a7b8c9d0e1
Create Date: 2026-07-18 19:20:00.000000+00:00

Additive: two nullable FK columns on ``pipelines`` mirroring the pair
already added to ``runs`` in f6a7b8c9d0e1, so a promoted (fitted-artifact)
Pipeline row carries the same ``pipeline_spec_id``/``pipeline_spec_version``
as its originating Run — a deployed model traces back to its recipe. No
existing column changes.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a8b9c0d1e2f3"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("pipelines") as batch:
        batch.add_column(sa.Column("pipeline_spec_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("pipeline_spec_version", sa.Integer(), nullable=True))
        # SQLite batch-mode table recreation requires FK constraints to be
        # explicitly named — see f6a7b8c9d0e1 for the same pattern on runs.
        batch.create_foreign_key(
            "fk_pipelines_pipeline_spec_id_pipeline_specs",
            "pipeline_specs",
            ["pipeline_spec_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_pipelines_pipeline_spec_id", "pipelines", ["pipeline_spec_id"])


def downgrade() -> None:
    op.drop_index("ix_pipelines_pipeline_spec_id", table_name="pipelines")
    with op.batch_alter_table("pipelines") as batch:
        batch.drop_constraint("fk_pipelines_pipeline_spec_id_pipeline_specs", type_="foreignkey")
        batch.drop_column("pipeline_spec_version")
        batch.drop_column("pipeline_spec_id")
