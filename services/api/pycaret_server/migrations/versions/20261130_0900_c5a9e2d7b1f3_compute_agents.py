"""Compute agents: bring-your-own compute, agent jobs and quarantined artifacts.

Revision ID: c5a9e2d7b1f3
Revises: c5f1a8d3e7b2
Create Date: 2026-11-30 09:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c5a9e2d7b1f3"
down_revision = "c5f1a8d3e7b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "compute_agents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_prefix", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("token_rotated_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("info", sa.JSON()),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_compute_agents_workspace_id", "compute_agents", ["workspace_id"])
    op.create_index("ix_compute_agents_created_by", "compute_agents", ["created_by"])
    op.create_index("ix_compute_agents_token_hash", "compute_agents", ["token_hash"], unique=True)

    op.create_table(
        "agent_artifacts",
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
            "agent_id", sa.String(length=36), sa.ForeignKey("compute_agents.id", ondelete="SET NULL")
        ),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("jobs.id", ondelete="SET NULL")),
        sa.Column("trial_id", sa.String(length=36)),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("stored_path", sa.String(length=1024), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("detail", sa.String(length=300)),
    )
    op.create_index("ix_agent_artifacts_workspace_id", "agent_artifacts", ["workspace_id"])
    op.create_index("ix_agent_artifacts_agent_id", "agent_artifacts", ["agent_id"])
    op.create_index("ix_agent_artifacts_job_id", "agent_artifacts", ["job_id"])
    op.create_index("ix_agent_artifacts_trial_id", "agent_artifacts", ["trial_id"])

    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("agent_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
        for col in ("event_count", "event_bytes", "data_downloads"):
            batch.add_column(
                sa.Column(col, sa.Integer(), nullable=False, server_default="0")
            )
        batch.create_foreign_key(
            "fk_jobs_agent_id", "compute_agents", ["agent_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_jobs_agent_id", ["agent_id"])
    with op.batch_alter_table("trials") as batch:
        batch.add_column(
            sa.Column("origin", sa.String(length=16), nullable=False, server_default="server")
        )
        batch.add_column(sa.Column("agent_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_trials_agent_id", "compute_agents", ["agent_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_trials_agent_id", ["agent_id"])


def downgrade() -> None:
    with op.batch_alter_table("trials") as batch:
        batch.drop_index("ix_trials_agent_id")
        batch.drop_constraint("fk_trials_agent_id", type_="foreignkey")
        batch.drop_column("agent_id")
        batch.drop_column("origin")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_index("ix_jobs_agent_id")
        batch.drop_constraint("fk_jobs_agent_id", type_="foreignkey")
        batch.drop_column("data_downloads")
        batch.drop_column("event_bytes")
        batch.drop_column("event_count")
        batch.drop_column("heartbeat_at")
        batch.drop_column("agent_id")
    op.drop_index("ix_agent_artifacts_trial_id", table_name="agent_artifacts")
    op.drop_index("ix_agent_artifacts_job_id", table_name="agent_artifacts")
    op.drop_index("ix_agent_artifacts_agent_id", table_name="agent_artifacts")
    op.drop_index("ix_agent_artifacts_workspace_id", table_name="agent_artifacts")
    op.drop_table("agent_artifacts")
    op.drop_index("ix_compute_agents_token_hash", table_name="compute_agents")
    op.drop_index("ix_compute_agents_created_by", table_name="compute_agents")
    op.drop_index("ix_compute_agents_workspace_id", table_name="compute_agents")
    op.drop_table("compute_agents")
