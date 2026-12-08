"""Action rule and monitoring of how predictions are used (BIZFIX H4 + H6).

Adds ``prediction_logs.source`` (batch / schedule run logs), ``scored_rows``
(business ids scored by a batch file or a scheduled run), ``prediction_outcomes``
(real outcomes sent later by business id) and ``retrain_decisions.action_notes``.
Reversible: downgrade drops exactly these.

Revision ID: f1a3c5e7b9d2
Revises: e8b2d4f6a1c3
Create Date: 2026-12-07 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1a3c5e7b9d2"
down_revision = "e8b2d4f6a1c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("prediction_logs") as batch:
        batch.add_column(sa.Column("source", sa.String(length=16), nullable=True))
        batch.create_index("ix_prediction_logs_source", ["source"])
    with op.batch_alter_table("retrain_decisions") as batch:
        batch.add_column(sa.Column("action_notes", sa.JSON(), nullable=True))

    op.create_table(
        "scored_rows",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("id_key", sa.String(length=200), nullable=False),
        sa.Column("business_id", sa.String(length=200), nullable=False),
        sa.Column("predicted", sa.String(length=200)),
        sa.Column("score", sa.Float()),
        sa.Column("decision", sa.String(length=8)),
        sa.Column("control", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("trial_id", sa.String(length=36)),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_scored_rows_deployment_id", "scored_rows", ["deployment_id"])
    op.create_index("ix_scored_rows_workspace_id", "scored_rows", ["workspace_id"])
    op.create_index("ix_scored_rows_source_id", "scored_rows", ["source_id"])
    op.create_index("ix_scored_rows_scored_at", "scored_rows", ["scored_at"])
    op.create_index(
        "ix_scored_rows_deployment_business", "scored_rows", ["deployment_id", "business_id"]
    )

    op.create_table(
        "prediction_outcomes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("business_id", sa.String(length=200), nullable=False),
        sa.Column("value", sa.String(length=200), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_prediction_outcomes_deployment_id", "prediction_outcomes", ["deployment_id"]
    )
    op.create_index("ix_prediction_outcomes_workspace_id", "prediction_outcomes", ["workspace_id"])
    op.create_index(
        "ix_prediction_outcomes_deployment_business",
        "prediction_outcomes",
        ["deployment_id", "business_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_prediction_outcomes_deployment_business", table_name="prediction_outcomes")
    op.drop_index("ix_prediction_outcomes_workspace_id", table_name="prediction_outcomes")
    op.drop_index("ix_prediction_outcomes_deployment_id", table_name="prediction_outcomes")
    op.drop_table("prediction_outcomes")
    op.drop_index("ix_scored_rows_deployment_business", table_name="scored_rows")
    op.drop_index("ix_scored_rows_scored_at", table_name="scored_rows")
    op.drop_index("ix_scored_rows_source_id", table_name="scored_rows")
    op.drop_index("ix_scored_rows_workspace_id", table_name="scored_rows")
    op.drop_index("ix_scored_rows_deployment_id", table_name="scored_rows")
    op.drop_table("scored_rows")
    with op.batch_alter_table("retrain_decisions") as batch:
        batch.drop_column("action_notes")
    with op.batch_alter_table("prediction_logs") as batch:
        batch.drop_index("ix_prediction_logs_source")
        batch.drop_column("source")
