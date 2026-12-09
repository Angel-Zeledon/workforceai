"""Human review of zero-shot labeling: ``llm_extract_jobs.reviews``.

Reversible: downgrade drops the column.

Revision ID: a7d3e5f1b2c4
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7d3e5f1b2c4"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("llm_extract_jobs") as batch:
        batch.add_column(sa.Column("reviews", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("llm_extract_jobs") as batch:
        batch.drop_column("reviews")
