"""Store the bias / fairness analysis of a trial.

Revision ID: c5f1a8d3e7b2
Revises: c1d2e3f4a5b6
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c5f1a8d3e7b2"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("trials") as batch:
        batch.add_column(sa.Column("fairness", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("trials") as batch:
        batch.drop_column("fairness")
