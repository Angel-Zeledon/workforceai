"""Zero-shot labeling / extraction jobs.

Revision ID: f1c8a3d5b7e2
Revises: e8b2c4d6f1a3
Create Date: 2026-12-07 12:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f1c8a3d5b7e2"
down_revision = "e8b2c4d6f1a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_extract_jobs",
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
            "data_source_id",
            sa.String(length=36),
            sa.ForeignKey("data_sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("stop_reason", sa.String(length=24)),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("text_column", sa.String(length=256), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("done_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("undetermined_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("budget_tokens", sa.Integer()),
        sa.Column("provider", sa.String(length=32)),
        sa.Column("preview", sa.JSON()),
        sa.Column("results", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column(
            "output_dataset_id",
            sa.String(length=36),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
        ),
        sa.Column("output_columns", sa.JSON()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_llm_extract_jobs_workspace_id", "llm_extract_jobs", ["workspace_id"])
    op.create_index("ix_llm_extract_jobs_data_source_id", "llm_extract_jobs", ["data_source_id"])
    op.create_index("ix_llm_extract_jobs_user_id", "llm_extract_jobs", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_llm_extract_jobs_user_id", table_name="llm_extract_jobs")
    op.drop_index("ix_llm_extract_jobs_data_source_id", table_name="llm_extract_jobs")
    op.drop_index("ix_llm_extract_jobs_workspace_id", table_name="llm_extract_jobs")
    op.drop_table("llm_extract_jobs")
