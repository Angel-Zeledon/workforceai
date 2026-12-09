"""GenAI ops: prompt registry (prompts, versions, aliases, lineage), LLM traces and spans,
feedback and judge runs on traces.

Revision ID: a4d9e2c7f1b8
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a4d9e2c7f1b8"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.String(length=36), primary_key=True)


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, *, ondelete: str | None, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.String(length=36),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "genai_prompts",
        _id(),
        *_ts(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("tags", sa.JSON()),
        sa.Column("latest_version", sa.Integer(), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.UniqueConstraint("workspace_id", "name", name="uq_genai_prompt_name"),
    )
    op.create_index("ix_genai_prompts_workspace_id", "genai_prompts", ["workspace_id"])

    op.create_table(
        "genai_prompt_versions",
        _id(),
        _fk("prompt_id", "genai_prompts.id", ondelete="CASCADE"),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("template", sa.Text()),
        sa.Column("messages", sa.JSON()),
        sa.Column("variables", sa.JSON(), nullable=False),
        sa.Column("model_settings", sa.JSON()),
        sa.Column("commit_message", sa.String(length=500)),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("prompt_id", "version", name="uq_genai_prompt_version"),
    )
    op.create_index("ix_genai_prompt_versions_prompt_id", "genai_prompt_versions", ["prompt_id"])

    op.create_table(
        "genai_prompt_aliases",
        _id(),
        *_ts(),
        _fk("prompt_id", "genai_prompts.id", ondelete="CASCADE"),
        sa.Column("alias", sa.String(length=40), nullable=False),
        _fk("version_id", "genai_prompt_versions.id", ondelete="CASCADE"),
        _fk("updated_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.UniqueConstraint("prompt_id", "alias", name="uq_genai_prompt_alias"),
    )
    op.create_index("ix_genai_prompt_aliases_prompt_id", "genai_prompt_aliases", ["prompt_id"])

    op.create_table(
        "genai_prompt_links",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        _fk("prompt_id", "genai_prompts.id", ondelete="CASCADE"),
        _fk("version_id", "genai_prompt_versions.id", ondelete="CASCADE"),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("ref", sa.String(length=160), nullable=False),
        sa.Column("label", sa.String(length=160)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("version_id", "kind", "ref", name="uq_genai_prompt_link"),
    )
    op.create_index("ix_genai_prompt_links_prompt", "genai_prompt_links", ["prompt_id"])

    op.create_table(
        "genai_traces",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("trace_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=12), nullable=False),
        sa.Column("service", sa.String(length=120)),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("span_count", sa.Integer(), nullable=False),
        sa.Column("error_count", sa.Integer(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False),
        sa.Column("input_preview", sa.String(length=500)),
        sa.Column("output_preview", sa.String(length=500)),
        sa.Column("session_id", sa.String(length=120)),
        sa.Column("user_label", sa.String(length=120)),
        sa.Column("tags", sa.JSON()),
        sa.Column("thumbs_up", sa.Integer(), nullable=False),
        sa.Column("thumbs_down", sa.Integer(), nullable=False),
        sa.Column("judge_score", sa.Float()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "trace_id", name="uq_genai_trace"),
    )
    op.create_index("ix_genai_traces_ws_started", "genai_traces", ["workspace_id", "started_at"])
    op.create_index("ix_genai_traces_ws_created", "genai_traces", ["workspace_id", "created_at"])
    op.create_index("ix_genai_traces_expires", "genai_traces", ["expires_at"])

    op.create_table(
        "genai_spans",
        _id(),
        _fk("trace_pk", "genai_traces.id", ondelete="CASCADE"),
        sa.Column("span_id", sa.String(length=16), nullable=False),
        sa.Column("parent_span_id", sa.String(length=16)),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("status_message", sa.String(length=500)),
        sa.Column("start_ns", sa.BigInteger(), nullable=False),
        sa.Column("end_ns", sa.BigInteger(), nullable=False),
        sa.Column("model", sa.String(length=160)),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False),
        sa.Column("input", sa.Text()),
        sa.Column("output", sa.Text()),
        sa.Column("attributes", sa.JSON()),
        sa.Column("events", sa.JSON()),
        _fk("prompt_version_id", "genai_prompt_versions.id", ondelete="SET NULL", nullable=True),
        sa.UniqueConstraint("trace_pk", "span_id", name="uq_genai_span"),
    )
    op.create_index("ix_genai_spans_prompt_version", "genai_spans", ["prompt_version_id"])

    op.create_table(
        "genai_judge_jobs",
        _id(),
        *_ts(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("trace_ids", sa.JSON(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("budget_micro", sa.BigInteger(), nullable=False),
        sa.Column("spent_micro", sa.BigInteger(), nullable=False),
        sa.Column("error_code", sa.String(length=64)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_genai_judge_jobs_status", "genai_judge_jobs", ["status"])
    op.create_index(
        "ix_genai_judge_jobs_ws_created", "genai_judge_jobs", ["workspace_id", "created_at"]
    )

    op.create_table(
        "genai_feedback",
        _id(),
        _fk("trace_pk", "genai_traces.id", ondelete="CASCADE"),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("span_id", sa.String(length=16)),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("thumb", sa.SmallInteger()),
        sa.Column("label", sa.String(length=60)),
        sa.Column("comment", sa.Text()),
        sa.Column("expected", sa.Text()),
        sa.Column("score", sa.Float()),
        sa.Column("reason", sa.String(length=400)),
        sa.Column("judge_name", sa.String(length=60)),
        _fk("judge_job_id", "genai_judge_jobs.id", ondelete="SET NULL", nullable=True),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_genai_feedback_trace", "genai_feedback", ["trace_pk"])
    op.create_index(
        "ix_genai_feedback_ws_created", "genai_feedback", ["workspace_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_genai_feedback_ws_created", table_name="genai_feedback")
    op.drop_index("ix_genai_feedback_trace", table_name="genai_feedback")
    op.drop_table("genai_feedback")
    op.drop_index("ix_genai_judge_jobs_ws_created", table_name="genai_judge_jobs")
    op.drop_index("ix_genai_judge_jobs_status", table_name="genai_judge_jobs")
    op.drop_table("genai_judge_jobs")
    op.drop_index("ix_genai_spans_prompt_version", table_name="genai_spans")
    op.drop_table("genai_spans")
    op.drop_index("ix_genai_traces_expires", table_name="genai_traces")
    op.drop_index("ix_genai_traces_ws_created", table_name="genai_traces")
    op.drop_index("ix_genai_traces_ws_started", table_name="genai_traces")
    op.drop_table("genai_traces")
    op.drop_index("ix_genai_prompt_links_prompt", table_name="genai_prompt_links")
    op.drop_table("genai_prompt_links")
    op.drop_index("ix_genai_prompt_aliases_prompt_id", table_name="genai_prompt_aliases")
    op.drop_table("genai_prompt_aliases")
    op.drop_index("ix_genai_prompt_versions_prompt_id", table_name="genai_prompt_versions")
    op.drop_table("genai_prompt_versions")
    op.drop_index("ix_genai_prompts_workspace_id", table_name="genai_prompts")
    op.drop_table("genai_prompts")
