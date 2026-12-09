"""Fine-tuning jobs (compute agent and provider-hosted).

Revision ID: fa1e7c3b9d21
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "fa1e7c3b9d21"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finetune_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("base_model", sa.String(length=200), nullable=False),
        sa.Column("catalog_slug", sa.String(length=64)),
        sa.Column("license_info", sa.JSON()),
        sa.Column("data_source_id", sa.String(length=36), sa.ForeignKey("data_sources.id", ondelete="SET NULL")),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("train_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
        sa.Column("history", sa.JSON()),
        sa.Column("base_metrics", sa.JSON()),
        sa.Column("tuned_metrics", sa.JSON()),
        sa.Column("samples", sa.JSON()),
        sa.Column("agent_id", sa.String(length=36), sa.ForeignKey("compute_agents.id", ondelete="SET NULL")),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("provider_id", sa.String(length=36), sa.ForeignKey("llm_providers.id", ondelete="SET NULL")),
        sa.Column("provider_job_id", sa.String(length=120)),
        sa.Column("provider_model", sa.String(length=200)),
        sa.Column("registered_model_id", sa.String(length=36),
                  sa.ForeignKey("registered_models.id", ondelete="SET NULL")),
        sa.Column("registered_version_id", sa.String(length=36),
                  sa.ForeignKey("registered_model_versions.id", ondelete="SET NULL")),
        sa.Column("artifact_uri", sa.String(length=1024)),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error_params", sa.JSON()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("note", sa.Text()),
    )
    op.create_index("ix_finetune_jobs_workspace_id", "finetune_jobs", ["workspace_id"])
    op.create_index("ix_finetune_jobs_status", "finetune_jobs", ["status"])
    op.create_index("ix_finetune_jobs_data_source_id", "finetune_jobs", ["data_source_id"])
    op.create_index("ix_finetune_jobs_agent_id", "finetune_jobs", ["agent_id"])
    op.create_index("ix_finetune_jobs_job_id", "finetune_jobs", ["job_id"])
    op.create_index("ix_finetune_jobs_provider_id", "finetune_jobs", ["provider_id"])
    op.create_index("ix_finetune_jobs_ws_created", "finetune_jobs", ["workspace_id", "created_at"])


def downgrade() -> None:
    for name in (
        "ix_finetune_jobs_ws_created", "ix_finetune_jobs_provider_id", "ix_finetune_jobs_job_id",
        "ix_finetune_jobs_agent_id", "ix_finetune_jobs_data_source_id", "ix_finetune_jobs_status",
        "ix_finetune_jobs_workspace_id",
    ):
        op.drop_index(name, table_name="finetune_jobs")
    op.drop_table("finetune_jobs")
