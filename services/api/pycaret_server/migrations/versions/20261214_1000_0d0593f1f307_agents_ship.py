"""agents-ship: publications, triggers, threads and messages, long-term memory, evaluation sets
and runs, agent identities; runs gain thread / publication / evaluation ids, agents a budget.

Also the merge point of the two heads this branch sees (int22 ``b3d5f7a9c1e2`` and agentcore
``d3a7c1e5b9f2``); the wave-1 integrator folds it into the single merge migration.

Revision ID: 0d0593f1f307
Revises: b3d5f7a9c1e2, d3a7c1e5b9f2
Create Date: 2026-12-14 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0d0593f1f307"
down_revision = ("b3d5f7a9c1e2", "d3a7c1e5b9f2")
branch_labels = None
depends_on = None

_TS = sa.DateTime(timezone=True)


def _id() -> sa.Column:
    return sa.Column("id", sa.String(36), primary_key=True)


def _ws() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(36),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )


def _agent(unique: bool = False) -> sa.Column:
    return sa.Column(
        "agent_id",
        sa.String(36),
        sa.ForeignKey("agentrt_agents.id", ondelete="CASCADE"),
        nullable=False,
        unique=unique,
    )


def _user(name: str = "created_by", ondelete: str = "SET NULL", nullable: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.String(36), sa.ForeignKey("users.id", ondelete=ondelete), nullable=nullable
    )


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    ]


def upgrade() -> None:
    with op.batch_alter_table("agentrt_runs") as b:
        b.add_column(sa.Column("thread_id", sa.String(36), nullable=True))
        b.add_column(sa.Column("publication_id", sa.String(36), nullable=True))
        b.add_column(sa.Column("eval_run_id", sa.String(36), nullable=True))
    op.create_index("ix_agentrt_runs_thread_id", "agentrt_runs", ["thread_id"])
    op.create_index("ix_agentrt_runs_eval_run_id", "agentrt_runs", ["eval_run_id"])
    with op.batch_alter_table("agentrt_agents") as b:
        b.add_column(sa.Column("monthly_budget_micro", sa.BigInteger(), nullable=True))

    op.create_table(
        "agentrt_publications",
        _id(),
        _ws(),
        _agent(),
        sa.Column("alias", sa.String(80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("chat_page", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("mcp", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_origins", sa.JSON(), nullable=True),
        sa.Column("embed_hash", sa.String(64), nullable=True),
        sa.Column("embed_prefix", sa.String(12), nullable=True),
        sa.Column("public_daily_cap", sa.Integer(), nullable=True),
        sa.Column("gate_eval_set_id", sa.String(36), nullable=True),
        sa.Column("gate_min_score", sa.Float(), nullable=True),
        sa.Column("last_gate", sa.JSON(), nullable=True),
        _user(),
        *_stamps(),
        sa.UniqueConstraint("workspace_id", "alias", name="uq_agentrt_pub_alias"),
    )
    op.create_index(
        "ix_agentrt_publications_workspace_id", "agentrt_publications", ["workspace_id"]
    )
    op.create_index("ix_agentrt_publications_agent_id", "agentrt_publications", ["agent_id"])

    op.create_table(
        "agentrt_triggers",
        _id(),
        _ws(),
        _agent(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("input", sa.JSON(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("min_interval_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("secret_hash", sa.String(64), nullable=True),
        sa.Column("secret_prefix", sa.String(12), nullable=True),
        sa.Column("scheduled_job_id", sa.String(36), nullable=True),
        sa.Column("last_fired_at", _TS, nullable=True),
        sa.Column("last_status", sa.String(16), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("last_run_id", sa.String(36), nullable=True),
        _user(),
        *_stamps(),
    )
    op.create_index("ix_agentrt_triggers_workspace_id", "agentrt_triggers", ["workspace_id"])
    op.create_index("ix_agentrt_triggers_agent_id", "agentrt_triggers", ["agent_id"])

    op.create_table(
        "agentrt_threads",
        _id(),
        _ws(),
        _agent(),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("messages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_message_at", _TS, nullable=True),
        _user(),
        *_stamps(),
        sa.UniqueConstraint("agent_id", "key", name="uq_agentrt_thread_key"),
    )
    op.create_index("ix_agentrt_threads_workspace_id", "agentrt_threads", ["workspace_id"])
    op.create_index("ix_agentrt_threads_agent_id", "agentrt_threads", ["agent_id"])

    op.create_table(
        "agentrt_messages",
        _id(),
        sa.Column(
            "thread_id",
            sa.String(36),
            sa.ForeignKey("agentrt_threads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("run_id", sa.String(36), nullable=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.UniqueConstraint("thread_id", "seq", name="uq_agentrt_message_seq"),
    )
    op.create_index("ix_agentrt_messages_thread_id", "agentrt_messages", ["thread_id"])

    op.create_table(
        "agentrt_memories",
        _id(),
        _ws(),
        _agent(),
        sa.Column("scope", sa.String(140), nullable=False, server_default="agent"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("run_id", sa.String(36), nullable=True),
        _user(),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("expires_at", _TS, nullable=True),
    )
    op.create_index("ix_agentrt_memories_workspace_id", "agentrt_memories", ["workspace_id"])
    op.create_index("ix_agentrt_memories_expires_at", "agentrt_memories", ["expires_at"])
    op.create_index(
        "ix_agentrt_memories_agent_created", "agentrt_memories", ["agent_id", "created_at"]
    )

    op.create_table(
        "agentrt_eval_sets",
        _id(),
        _ws(),
        _agent(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cases", sa.JSON(), nullable=False),
        sa.Column("pass_threshold", sa.Float(), nullable=False, server_default="0.8"),
        sa.Column("judge_endpoint", sa.String(100), nullable=True),
        _user(),
        *_stamps(),
        sa.UniqueConstraint("agent_id", "name", name="uq_agentrt_evalset_name"),
    )
    op.create_index("ix_agentrt_eval_sets_workspace_id", "agentrt_eval_sets", ["workspace_id"])
    op.create_index("ix_agentrt_eval_sets_agent_id", "agentrt_eval_sets", ["agent_id"])

    op.create_table(
        "agentrt_eval_runs",
        _id(),
        _ws(),
        _agent(),
        sa.Column(
            "eval_set_id",
            sa.String(36),
            sa.ForeignKey("agentrt_eval_sets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="running"),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("passed_cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("results", sa.JSON(), nullable=True),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("finished_at", _TS, nullable=True),
        _user(),
        *_stamps(),
    )
    op.create_index("ix_agentrt_eval_runs_workspace_id", "agentrt_eval_runs", ["workspace_id"])
    op.create_index("ix_agentrt_eval_runs_agent_id", "agentrt_eval_runs", ["agent_id"])
    op.create_index("ix_agentrt_eval_runs_eval_set_id", "agentrt_eval_runs", ["eval_set_id"])

    op.create_table(
        "agentrt_identities",
        _id(),
        _ws(),
        _agent(unique=True),
        _user("user_id", ondelete="CASCADE", nullable=False),
        sa.Column("api_key_id", sa.String(36), nullable=True),
        sa.Column("key_encrypted", sa.Text(), nullable=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        _user(),
        *_stamps(),
    )
    op.create_index("ix_agentrt_identities_workspace_id", "agentrt_identities", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_agentrt_identities_workspace_id", table_name="agentrt_identities")
    op.drop_table("agentrt_identities")
    for ix in (
        "ix_agentrt_eval_runs_eval_set_id",
        "ix_agentrt_eval_runs_agent_id",
        "ix_agentrt_eval_runs_workspace_id",
    ):
        op.drop_index(ix, table_name="agentrt_eval_runs")
    op.drop_table("agentrt_eval_runs")
    op.drop_index("ix_agentrt_eval_sets_agent_id", table_name="agentrt_eval_sets")
    op.drop_index("ix_agentrt_eval_sets_workspace_id", table_name="agentrt_eval_sets")
    op.drop_table("agentrt_eval_sets")
    for ix in (
        "ix_agentrt_memories_agent_created",
        "ix_agentrt_memories_expires_at",
        "ix_agentrt_memories_workspace_id",
    ):
        op.drop_index(ix, table_name="agentrt_memories")
    op.drop_table("agentrt_memories")
    op.drop_index("ix_agentrt_messages_thread_id", table_name="agentrt_messages")
    op.drop_table("agentrt_messages")
    op.drop_index("ix_agentrt_threads_agent_id", table_name="agentrt_threads")
    op.drop_index("ix_agentrt_threads_workspace_id", table_name="agentrt_threads")
    op.drop_table("agentrt_threads")
    op.drop_index("ix_agentrt_triggers_agent_id", table_name="agentrt_triggers")
    op.drop_index("ix_agentrt_triggers_workspace_id", table_name="agentrt_triggers")
    op.drop_table("agentrt_triggers")
    op.drop_index("ix_agentrt_publications_agent_id", table_name="agentrt_publications")
    op.drop_index("ix_agentrt_publications_workspace_id", table_name="agentrt_publications")
    op.drop_table("agentrt_publications")
    with op.batch_alter_table("agentrt_agents") as b:
        b.drop_column("monthly_budget_micro")
    op.drop_index("ix_agentrt_runs_eval_run_id", table_name="agentrt_runs")
    op.drop_index("ix_agentrt_runs_thread_id", table_name="agentrt_runs")
    with op.batch_alter_table("agentrt_runs") as b:
        b.drop_column("eval_run_id")
        b.drop_column("publication_id")
        b.drop_column("thread_id")
