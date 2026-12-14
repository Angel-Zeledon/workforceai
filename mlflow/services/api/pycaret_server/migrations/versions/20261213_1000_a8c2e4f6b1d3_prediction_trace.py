"""Audit columns on prediction_logs: trace id, model version, input hash.

Revision ID: a8c2e4f6b1d3
Revises: e7a1c3b5d9f4
Create Date: 2026-12-13 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a8c2e4f6b1d3"
down_revision = "e7a1c3b5d9f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("prediction_logs") as b:
        b.add_column(sa.Column("trace_id", sa.String(length=64), nullable=True))
        b.add_column(sa.Column("model_version_id", sa.String(length=36), nullable=True))
        b.add_column(sa.Column("input_hash", sa.String(length=64), nullable=True))
        b.create_index("ix_prediction_logs_trace_id", ["trace_id"])
        b.create_index("ix_prediction_logs_model_version_id", ["model_version_id"])


def downgrade() -> None:
    with op.batch_alter_table("prediction_logs") as b:
        b.drop_index("ix_prediction_logs_model_version_id")
        b.drop_index("ix_prediction_logs_trace_id")
        b.drop_column("input_hash")
        b.drop_column("model_version_id")
        b.drop_column("trace_id")
