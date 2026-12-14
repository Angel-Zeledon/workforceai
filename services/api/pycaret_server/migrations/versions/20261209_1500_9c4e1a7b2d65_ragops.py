"""RAG pipeline builder, gateway guardrails, session scores and background runs.

Adds ``ragops_pipelines``, ``ragops_documents``, ``ragops_chunks``, ``ragops_eval_sets``,
``ragops_runs``, ``ragops_guardrails``, ``ragops_guardrail_events`` and
``ragops_session_scores``. Reversible: downgrade drops exactly these tables. The optional
pgvector column of ``ragops_chunks`` is NOT created here: it is added at index build time,
only when the PostgreSQL server has the extension (see ``ragops/vindex.py``).

Revision ID: 9c4e1a7b2d65
Revises: c9e4a7b2d6f1
Create Date: 2026-12-09 15:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "9c4e1a7b2d65"
down_revision = "c9e4a7b2d6f1"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "ragops_pipelines",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("index_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("index_backend", sa.String(length=10)),
        sa.Column("embed_model", sa.String(length=80)),
        sa.Column("dim", sa.Integer()),
        sa.Column("built_at", sa.DateTime(timezone=True)),
        sa.Column("deployed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("serve_name", sa.String(length=64)),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_ragops_pipeline_name"),
    )
    op.create_index("ix_ragops_pipelines_workspace_id", "ragops_pipelines", ["workspace_id"])

    op.create_table(
        "ragops_documents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("pipeline_id", "ragops_pipelines.id", "CASCADE", nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("pages", sa.JSON(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
        sa.UniqueConstraint("pipeline_id", "sha256", name="uq_ragops_document_sha"),
    )
    op.create_index("ix_ragops_documents_pipeline_id", "ragops_documents", ["pipeline_id"])

    op.create_table(
        "ragops_chunks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("pipeline_id", "ragops_pipelines.id", "CASCADE", nullable=False),
        _fk("document_id", "ragops_documents.id", "CASCADE", nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer()),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("terms", sa.JSON(), nullable=False),
        sa.Column("n_terms", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary()),
    )
    op.create_index("ix_ragops_chunks_pipeline_id", "ragops_chunks", ["pipeline_id"])
    op.create_index("ix_ragops_chunks_document_id", "ragops_chunks", ["document_id"])

    op.create_table(
        "ragops_eval_sets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=500)),
        sa.Column("items", sa.JSON(), nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_ragops_eval_set_name"),
    )
    op.create_index("ix_ragops_eval_sets_workspace_id", "ragops_eval_sets", ["workspace_id"])

    op.create_table(
        "ragops_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("pipeline_id", "ragops_pipelines.id", "CASCADE"),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("budget_micro", sa.BigInteger(), nullable=False),
        sa.Column("spent_micro", sa.BigInteger(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        _fk("created_by", "users.id", "SET NULL"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        *_ts(),
    )
    op.create_index("ix_ragops_runs_ws_created", "ragops_runs", ["workspace_id", "created_at"])
    op.create_index("ix_ragops_runs_pipeline_id", "ragops_runs", ["pipeline_id"])
    op.create_index("ix_ragops_runs_status", "ragops_runs", ["status"])

    op.create_table(
        "ragops_guardrails",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("endpoint_id", "llm_endpoints.id", "CASCADE", nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        _fk("updated_by", "users.id", "SET NULL"),
        *_ts(),
        sa.UniqueConstraint("endpoint_id", name="uq_ragops_guardrail_endpoint"),
    )
    op.create_index("ix_ragops_guardrails_workspace_id", "ragops_guardrails", ["workspace_id"])

    op.create_table(
        "ragops_guardrail_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("endpoint_id", "llm_endpoints.id", "SET NULL"),
        sa.Column("endpoint_name", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.String(length=40), nullable=False),
        sa.Column("direction", sa.String(length=6), nullable=False),
        sa.Column("rule", sa.String(length=16), nullable=False),
        sa.Column("action", sa.String(length=6), nullable=False),
        sa.Column("score", sa.Float()),
        sa.Column("detector", sa.String(length=10), nullable=False),
        sa.Column("detail", sa.String(length=200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ragops_gr_events_ws_created", "ragops_guardrail_events", ["workspace_id", "created_at"])
    op.create_index("ix_ragops_gr_events_ep_created", "ragops_guardrail_events", ["endpoint_id", "created_at"])

    op.create_table(
        "ragops_session_scores",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("session_id", sa.String(length=120), nullable=False),
        _fk("run_id", "ragops_runs.id", "SET NULL"),
        sa.Column("rubric", sa.String(length=60), nullable=False),
        sa.Column("score", sa.Float()),
        sa.Column("reason", sa.String(length=400)),
        sa.Column("turns", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=48)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ragops_session_scores_ws_session", "ragops_session_scores", ["workspace_id", "session_id"])
    op.create_index("ix_ragops_session_scores_run", "ragops_session_scores", ["run_id"])


def downgrade() -> None:
    for t in (
        "ragops_session_scores",
        "ragops_guardrail_events",
        "ragops_guardrails",
        "ragops_runs",
        "ragops_eval_sets",
        "ragops_chunks",
        "ragops_documents",
        "ragops_pipelines",
    ):
        op.drop_table(t)
