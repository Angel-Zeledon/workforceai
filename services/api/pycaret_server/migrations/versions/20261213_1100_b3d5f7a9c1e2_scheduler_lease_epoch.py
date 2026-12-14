"""Fencing epoch on scheduler_leases (leader lock for several API replicas).

Revision ID: b3d5f7a9c1e2
Revises: a8c2e4f6b1d3
Create Date: 2026-12-13 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b3d5f7a9c1e2"
down_revision = "a8c2e4f6b1d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("scheduler_leases") as b:
        b.add_column(sa.Column("epoch", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("scheduler_leases") as b:
        b.drop_column("epoch")
