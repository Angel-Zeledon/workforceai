"""Add recommendation_dismissals.

Revision ID: 492abec9d229
Revises: 5b8e2f4a9c13
Create Date: 2026-11-13 10:00:00.000000+00:00

Additive. Pipeline Studio recommendation dismissals were client-only state;
this table keeps them per user, per spec family and per data source. No
backfill: nothing was persisted before.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "492abec9d229"
down_revision = "5b8e2f4a9c13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recommendation_dismissals",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "experiment_id",
            sa.String(length=36),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("spec_family_id", sa.String(length=36), nullable=False),
        sa.Column(
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule", sa.String(length=64), nullable=False),
        sa.UniqueConstraint(
            "user_id",
            "spec_family_id",
            "data_source_id",
            "rule",
            name="uq_recommendation_dismissal",
        ),
    )
    op.create_index(
        "ix_recommendation_dismissals_user_id", "recommendation_dismissals", ["user_id"]
    )
    op.create_index(
        "ix_recommendation_dismissals_experiment_id",
        "recommendation_dismissals",
        ["experiment_id"],
    )
    op.create_index(
        "ix_recommendation_dismissals_spec_family_id",
        "recommendation_dismissals",
        ["spec_family_id"],
    )
    op.create_index(
        "ix_recommendation_dismissals_data_source_id",
        "recommendation_dismissals",
        ["data_source_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_recommendation_dismissals_data_source_id", table_name="recommendation_dismissals"
    )
    op.drop_index(
        "ix_recommendation_dismissals_spec_family_id", table_name="recommendation_dismissals"
    )
    op.drop_index(
        "ix_recommendation_dismissals_experiment_id", table_name="recommendation_dismissals"
    )
    op.drop_index("ix_recommendation_dismissals_user_id", table_name="recommendation_dismissals")
    op.drop_table("recommendation_dismissals")
