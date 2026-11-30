"""Decision optimizer: per-model decision settings and a per-deployment opt-in rule.

Revision ID: c5d9e2a7b4f1
Revises: b3e7c1a9d5f2
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c5d9e2a7b4f1"
down_revision = "b3e7c1a9d5f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trial_decisions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "trial_id", sa.String(length=36), sa.ForeignKey("trials.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("positive_class", sa.String(length=200), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    op.create_index("ix_trial_decisions_trial_id", "trial_decisions", ["trial_id"], unique=True)
    op.create_index("ix_trial_decisions_run_id", "trial_decisions", ["run_id"])
    op.create_index("ix_trial_decisions_workspace_id", "trial_decisions", ["workspace_id"])
    with op.batch_alter_table("deployments") as batch:
        batch.add_column(sa.Column("decision_rule", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("deployments") as batch:
        batch.drop_column("decision_rule")
    op.drop_index("ix_trial_decisions_workspace_id", table_name="trial_decisions")
    op.drop_index("ix_trial_decisions_run_id", table_name="trial_decisions")
    op.drop_index("ix_trial_decisions_trial_id", table_name="trial_decisions")
    op.drop_table("trial_decisions")
