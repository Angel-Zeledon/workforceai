"""Add external_deployments and prediction_logs.meta.

Revision ID: 3c8f1a9d27b4
Revises: 7d3e91c4b5a2
Create Date: 2026-11-11 15:00:00.000000+00:00

Additive: one new table for models served on the customer's own platform
(with a hashed, scoped ingestion key) and a nullable JSON ``meta`` column on
``prediction_logs`` for per-row detail (probabilities, ground truth).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "3c8f1a9d27b4"
down_revision = "7d3e91c4b5a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("prediction_logs", sa.Column("meta", sa.JSON(), nullable=True))
    op.create_table(
        "external_deployments",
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
            unique=True,
        ),
        sa.Column(
            "trial_id",
            sa.String(length=36),
            sa.ForeignKey("trials.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("url", sa.String(length=1024), nullable=True),
        sa.Column("input_schema", sa.JSON(), nullable=True),
        sa.Column("key_hash", sa.String(length=64), nullable=True),
        sa.Column("key_prefix", sa.String(length=24), nullable=True),
        sa.Column("key_rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("key_revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ingest_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_external_deployments_workspace_id", "external_deployments", ["workspace_id"]
    )
    op.create_index("ix_external_deployments_trial_id", "external_deployments", ["trial_id"])
    op.create_index("ix_external_deployments_key_hash", "external_deployments", ["key_hash"])
    op.create_index("ix_external_deployments_created_by", "external_deployments", ["created_by"])


def downgrade() -> None:
    op.drop_table("external_deployments")
    op.drop_column("prediction_logs", "meta")
