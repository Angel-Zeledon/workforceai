"""Fairness at the decision: stored result per trial and checks over time per deployment.

Adds ``trials.fairness_decision`` and the ``fairness_checks`` table.
Reversible: downgrade drops exactly these.

Revision ID: d3a5c7e9b1f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d3a5c7e9b1f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("trials") as batch:
        batch.add_column(sa.Column("fairness_decision", sa.JSON(), nullable=True))
    op.create_table(
        "fairness_checks",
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
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trial_id", sa.String(length=36)),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rows_scored", sa.Integer(), nullable=False),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("new_flags", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("notifications", sa.JSON()),
    )
    op.create_index("ix_fairness_checks_workspace_id", "fairness_checks", ["workspace_id"])
    op.create_index("ix_fairness_checks_deployment_id", "fairness_checks", ["deployment_id"])
    op.create_index("ix_fairness_checks_trial_id", "fairness_checks", ["trial_id"])
    op.create_index("ix_fairness_checks_status", "fairness_checks", ["status"])


def downgrade() -> None:
    op.drop_index("ix_fairness_checks_status", table_name="fairness_checks")
    op.drop_index("ix_fairness_checks_trial_id", table_name="fairness_checks")
    op.drop_index("ix_fairness_checks_deployment_id", table_name="fairness_checks")
    op.drop_index("ix_fairness_checks_workspace_id", table_name="fairness_checks")
    op.drop_table("fairness_checks")
    with op.batch_alter_table("trials") as batch:
        batch.drop_column("fairness_decision")
