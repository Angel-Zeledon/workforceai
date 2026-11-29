"""Pipeline versions: label, restore marker and fork origin.

Revision ID: b4e8a2c6d9f1
Revises: a7d3c9e1b5f2
Create Date: 2026-11-29 10:00:00.000000+00:00

Git-like history for pipelines: an optional short message per saved version
(``label``), the version a "Restore this version" copied
(``restored_from_version``) and the version a pipeline was duplicated from
(``forked_from_spec_id`` + ``forked_from_version``). All nullable: older rows
have none of them.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b4e8a2c6d9f1"
down_revision = "a7d3c9e1b5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("pipeline_specs") as batch:
        batch.add_column(sa.Column("label", sa.String(length=140), nullable=True))
        batch.add_column(sa.Column("restored_from_version", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("forked_from_spec_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("forked_from_version", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_pipeline_specs_forked_from_spec_id",
            "pipeline_specs",
            ["forked_from_spec_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("pipeline_specs") as batch:
        batch.drop_constraint("fk_pipeline_specs_forked_from_spec_id", type_="foreignkey")
        batch.drop_column("forked_from_version")
        batch.drop_column("forked_from_spec_id")
        batch.drop_column("restored_from_version")
        batch.drop_column("label")
