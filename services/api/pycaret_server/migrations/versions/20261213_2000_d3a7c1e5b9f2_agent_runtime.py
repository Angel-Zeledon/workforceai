"""Agent runtime: agents, immutable versions, runs, steps (spans) and approvals.

Revision ID: d3a7c1e5b9f2
Revises: d5f7a9c1e3b5
Create Date: 2026-12-13 20:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d3a7c1e5b9f2"
down_revision = "d5f7a9c1e3b5"
branch_labels = None
depends_on = None

_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "agentrt_agents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("latest_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.UniqueConstraint("workspace_id", "name", name="uq_agentrt_agent_name"),
    )
    op.create_index("ix_agentrt_agents_workspace_id", "agentrt_agents", ["workspace_id"])

    op.create_table(
        "agentrt_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "agent_id",
            sa.String(36),
            sa.ForeignKey("agentrt_agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("spec_hash", sa.String(64), nullable=False),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", _TS, nullable=False),
        sa.UniqueConstraint("agent_id", "version", name="uq_agentrt_version"),
    )
    op.create_index("ix_agentrt_versions_agent_id", "agentrt_versions", ["agent_id"])

    op.create_table(
        "agentrt_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id",
            sa.String(36),
            sa.ForeignKey("agentrt_agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            sa.String(36),
            sa.ForeignKey("agentrt_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("input", sa.JSON(), nullable=True),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_params", sa.JSON(), nullable=True),
        sa.Column(
            "initiated_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("trigger", sa.JSON(), nullable=True),
        sa.Column("trace_id", sa.String(32), nullable=False),
        sa.Column("root_span_id", sa.String(16), nullable=False),
        sa.Column("parent_run_id", sa.String(36), nullable=True),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("steps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tool_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("write_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("lease_owner", sa.String(64), nullable=True),
        sa.Column("lease_until", _TS, nullable=True),
        sa.Column("job_id", sa.String(36), nullable=True),
        sa.Column("deadline_at", _TS, nullable=True),
        sa.Column("elapsed_s", sa.Float(), nullable=False, server_default="0"),
        sa.Column("started_at", _TS, nullable=True),
        sa.Column("finished_at", _TS, nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    )
    op.create_index("ix_agentrt_runs_workspace_id", "agentrt_runs", ["workspace_id"])
    op.create_index("ix_agentrt_runs_agent_id", "agentrt_runs", ["agent_id"])
    op.create_index("ix_agentrt_runs_initiated_by", "agentrt_runs", ["initiated_by"])
    op.create_index("ix_agentrt_runs_trace_id", "agentrt_runs", ["trace_id"])
    op.create_index("ix_agentrt_runs_ws_created", "agentrt_runs", ["workspace_id", "created_at"])
    op.create_index("ix_agentrt_runs_status_lease", "agentrt_runs", ["status", "lease_until"])

    op.create_table(
        "agentrt_steps",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(36),
            sa.ForeignKey("agentrt_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("tool", sa.String(120), nullable=True),
        sa.Column("risk", sa.String(12), nullable=True),
        sa.Column("idem_key", sa.String(64), nullable=True),
        sa.Column("input", sa.JSON(), nullable=True),
        sa.Column("input_hash", sa.String(64), nullable=True),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("span_id", sa.String(16), nullable=False),
        sa.Column("parent_span_id", sa.String(16), nullable=True),
        sa.Column("started_at", _TS, nullable=False),
        sa.Column("ended_at", _TS, nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False, server_default="0"),
        sa.UniqueConstraint("run_id", "seq", name="uq_agentrt_step_seq"),
        sa.UniqueConstraint("run_id", "idem_key", name="uq_agentrt_step_idem"),
    )
    op.create_index("ix_agentrt_steps_run_id", "agentrt_steps", ["run_id"])

    op.create_table(
        "agentrt_approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            sa.String(36),
            sa.ForeignKey("agentrt_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "step_id",
            sa.String(36),
            sa.ForeignKey("agentrt_steps.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("tool", sa.String(120), nullable=False),
        sa.Column("risk", sa.String(12), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=True),
        sa.Column("summary", sa.String(500), nullable=True),
        sa.Column("state", sa.String(12), nullable=False, server_default="pending"),
        sa.Column(
            "requested_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "decided_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", _TS, nullable=True),
        sa.Column("decision_reason", sa.String(500), nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    )
    op.create_index("ix_agentrt_approvals_run_id", "agentrt_approvals", ["run_id"])
    op.create_index("ix_agentrt_approvals_ws_state", "agentrt_approvals", ["workspace_id", "state"])


def downgrade() -> None:
    op.drop_index("ix_agentrt_approvals_ws_state", table_name="agentrt_approvals")
    op.drop_index("ix_agentrt_approvals_run_id", table_name="agentrt_approvals")
    op.drop_table("agentrt_approvals")
    op.drop_index("ix_agentrt_steps_run_id", table_name="agentrt_steps")
    op.drop_table("agentrt_steps")
    for ix in (
        "ix_agentrt_runs_status_lease",
        "ix_agentrt_runs_ws_created",
        "ix_agentrt_runs_trace_id",
        "ix_agentrt_runs_initiated_by",
        "ix_agentrt_runs_agent_id",
        "ix_agentrt_runs_workspace_id",
    ):
        op.drop_index(ix, table_name="agentrt_runs")
    op.drop_table("agentrt_runs")
    op.drop_index("ix_agentrt_versions_agent_id", table_name="agentrt_versions")
    op.drop_table("agentrt_versions")
    op.drop_index("ix_agentrt_agents_workspace_id", table_name="agentrt_agents")
    op.drop_table("agentrt_agents")
