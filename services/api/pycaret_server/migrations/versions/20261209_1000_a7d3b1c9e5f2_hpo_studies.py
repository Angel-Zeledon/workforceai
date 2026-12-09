"""Hyperparameter optimization studies and their trials.

Revision ID: a7d3b1c9e5f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7d3b1c9e5f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hpo_studies",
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
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False, server_default="model"),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="created"),
        sa.Column("stop_reason", sa.String(length=24)),
        sa.Column("source_run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL")),
        sa.Column("source_trial_id", sa.String(length=36), sa.ForeignKey("trials.id", ondelete="SET NULL")),
        sa.Column("model_id", sa.String(length=64)),
        sa.Column("task", sa.String(length=24)),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_detail", sa.String(length=300)),
        sa.Column("final_trial_id", sa.String(length=36)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_hpo_studies_workspace_id", "hpo_studies", ["workspace_id"])
    op.create_index("ix_hpo_studies_project_id", "hpo_studies", ["project_id"])
    op.create_index("ix_hpo_studies_status", "hpo_studies", ["status"])

    op.create_table(
        "hpo_trials",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "study_id",
            sa.String(length=36),
            sa.ForeignKey("hpo_studies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="running"),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("values", sa.JSON()),
        sa.Column("metrics", sa.JSON()),
        sa.Column("intermediate", sa.JSON()),
        sa.Column("feasible", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("worker", sa.String(length=64)),
        sa.Column("error", sa.String(length=300)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("study_id", "number", name="uq_hpo_trial_number"),
    )
    op.create_index("ix_hpo_trials_study_id", "hpo_trials", ["study_id"])


def downgrade() -> None:
    op.drop_index("ix_hpo_trials_study_id", table_name="hpo_trials")
    op.drop_table("hpo_trials")
    op.drop_index("ix_hpo_studies_status", table_name="hpo_studies")
    op.drop_index("ix_hpo_studies_project_id", table_name="hpo_studies")
    op.drop_index("ix_hpo_studies_workspace_id", table_name="hpo_studies")
    op.drop_table("hpo_studies")
