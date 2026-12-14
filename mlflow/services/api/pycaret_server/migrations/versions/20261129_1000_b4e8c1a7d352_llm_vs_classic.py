"""LLM vs classic: candidates of a run and classic scores on the same holdout sample.

Revision ID: b4e8c1a7d352
Revises: b4e8a2c6d9f1
Create Date: 2026-11-29 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b4e8c1a7d352"
down_revision = "b4e8a2c6d9f1"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "llm_vs_candidates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id", sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "endpoint_id", sa.String(length=36),
            sa.ForeignKey("llm_endpoints.id", ondelete="SET NULL"),
        ),
        sa.Column("alias", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("k_shots", sa.Integer(), nullable=False),
        sa.Column("max_rows", sa.Integer(), nullable=False),
        sa.Column("text_column", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rows_planned", sa.Integer(), nullable=False),
        sa.Column("rows_done", sa.Integer(), nullable=False),
        sa.Column("estimate_micro", sa.BigInteger(), nullable=False),
        sa.Column("confirmed_micro", sa.BigInteger(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_llm_vs_candidates_run_id", "llm_vs_candidates", ["run_id"])
    op.create_index("ix_llm_vs_candidates_workspace_id", "llm_vs_candidates", ["workspace_id"])
    op.create_index("ix_llm_vs_candidates_status", "llm_vs_candidates", ["status"])

    op.create_table(
        "llm_vs_classic",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "trial_id", sa.String(length=36), sa.ForeignKey("trials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.UniqueConstraint("run_id", "trial_id", name="uq_llm_vs_classic_trial"),
    )
    op.create_index("ix_llm_vs_classic_run_id", "llm_vs_classic", ["run_id"])


def downgrade() -> None:
    op.drop_table("llm_vs_classic")
    op.drop_table("llm_vs_candidates")
