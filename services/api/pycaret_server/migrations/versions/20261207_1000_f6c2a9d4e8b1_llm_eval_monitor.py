"""LLM evaluation (test sets, runs, results) and monitoring (settings, samples, alerts).

Revision ID: f6c2a9d4e8b1
Revises: e4b7a2c9d1f6
Create Date: 2026-12-07 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f6c2a9d4e8b1"
down_revision = "e4b7a2c9d1f6"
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
    with op.batch_alter_table("llm_usage") as batch:
        batch.add_column(
            sa.Column("source", sa.String(length=8), nullable=False, server_default="api")
        )
        batch.add_column(sa.Column("empty", sa.Boolean(), nullable=True))
        batch.add_column(sa.Column("refusal", sa.Boolean(), nullable=True))
        batch.add_column(sa.Column("schema_failed", sa.Boolean(), nullable=True))

    op.create_table(
        "llm_eval_sets",
        _id(),
        *_ts(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("row_count", sa.Integer(), nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.UniqueConstraint("workspace_id", "name", name="uq_llm_eval_set_name"),
    )
    op.create_index("ix_llm_eval_sets_workspace_id", "llm_eval_sets", ["workspace_id"])

    op.create_table(
        "llm_eval_rows",
        _id(),
        _fk("set_id", "llm_eval_sets.id", ondelete="CASCADE"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("input", sa.Text(), nullable=False),
        sa.Column("expected", sa.Text()),
    )
    op.create_index("ix_llm_eval_rows_set_pos", "llm_eval_rows", ["set_id", "position"])

    op.create_table(
        "llm_eval_runs",
        _id(),
        *_ts(),
        _fk("set_id", "llm_eval_sets.id", ondelete="SET NULL", nullable=True),
        sa.Column("set_name", sa.String(length=80), nullable=False),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("budget_micro", sa.BigInteger(), nullable=False),
        sa.Column("spent_micro", sa.BigInteger(), nullable=False),
        sa.Column("rows_planned", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=64)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_llm_eval_runs_set_id", "llm_eval_runs", ["set_id"])
    op.create_index("ix_llm_eval_runs_status", "llm_eval_runs", ["status"])
    op.create_index(
        "ix_llm_eval_runs_ws_created", "llm_eval_runs", ["workspace_id", "created_at"]
    )

    op.create_table(
        "llm_eval_candidates",
        _id(),
        *_ts(),
        _fk("run_id", "llm_eval_runs.id", ondelete="CASCADE"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("alias", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("system_prompt", sa.Text()),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("rows_done", sa.Integer(), nullable=False),
        sa.Column("summary", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
    )
    op.create_index("ix_llm_eval_candidates_run_id", "llm_eval_candidates", ["run_id"])

    op.create_table(
        "llm_eval_results",
        _id(),
        _fk("candidate_id", "llm_eval_candidates.id", ondelete="CASCADE"),
        _fk("row_id", "llm_eval_rows.id", ondelete="SET NULL", nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("answer", sa.Text()),
        sa.Column("checks", sa.JSON()),
        sa.Column("passed", sa.Boolean()),
        sa.Column("judge_score", sa.Float()),
        sa.Column("judge_reason", sa.String(length=400)),
        sa.Column("judge_error", sa.String(length=48)),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("candidate_id", "row_id", name="uq_llm_eval_result"),
    )
    op.create_index("ix_llm_eval_results_cand", "llm_eval_results", ["candidate_id"])

    op.create_table(
        "llm_monitor_settings",
        _id(),
        *_ts(),
        sa.Column(
            "endpoint_id",
            sa.String(length=36),
            sa.ForeignKey("llm_endpoints.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        sa.Column("json_schema", sa.JSON()),
        sa.Column("sample_rate", sa.Float(), nullable=False),
        sa.Column("sample_retention_days", sa.Integer(), nullable=False),
        sa.Column("alerts", sa.JSON()),
        _fk("updated_by", "users.id", ondelete="SET NULL", nullable=True),
    )
    op.create_index(
        "ix_llm_monitor_settings_workspace_id", "llm_monitor_settings", ["workspace_id"]
    )

    op.create_table(
        "llm_call_samples",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        _fk("endpoint_id", "llm_endpoints.id", ondelete="CASCADE"),
        sa.Column("request_id", sa.String(length=40), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("flags", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_llm_call_samples_ep_created", "llm_call_samples", ["endpoint_id", "created_at"]
    )
    op.create_index("ix_llm_call_samples_expires", "llm_call_samples", ["expires_at"])

    op.create_table(
        "llm_alerts",
        _id(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE"),
        _fk("endpoint_id", "llm_endpoints.id", ondelete="CASCADE"),
        sa.Column("endpoint_name", sa.String(length=64), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=14), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("endpoint_id", "day", "kind", name="uq_llm_alert_day"),
    )
    op.create_index("ix_llm_alerts_ws_created", "llm_alerts", ["workspace_id", "created_at"])


def downgrade() -> None:
    op.drop_table("llm_alerts")
    op.drop_table("llm_call_samples")
    op.drop_table("llm_monitor_settings")
    op.drop_table("llm_eval_results")
    op.drop_table("llm_eval_candidates")
    op.drop_table("llm_eval_runs")
    op.drop_table("llm_eval_rows")
    op.drop_table("llm_eval_sets")
    with op.batch_alter_table("llm_usage") as batch:
        batch.drop_column("schema_failed")
        batch.drop_column("refusal")
        batch.drop_column("empty")
        batch.drop_column("source")
