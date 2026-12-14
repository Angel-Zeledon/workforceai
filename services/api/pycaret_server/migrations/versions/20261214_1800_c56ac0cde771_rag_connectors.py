"""RAG connectors and gateway optimizer: document sources, answer cache, cheap-first routing.

Revision ID: c56ac0cde771
Revises: e56a92c1cb12
Create Date: 2026-12-14 18:00:00.000000+00:00
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "c56ac0cde771"
down_revision = "e56a92c1cb12"
branch_labels = None
depends_on = None

_TS = sa.DateTime(timezone=True)

#: Default policies of the ``knowledge`` pipeline (same as ``ragops.policies.DEFAULT_CONFIG`` today).
_DEFAULT_CONFIG = {
    "chunking": {"strategy": "paragraph", "size": 900, "overlap": 150},
    "embedding": {"kind": "hashing", "endpoint": None, "dim": 384},
    "index": {"backend": "auto"},
    "retrieval": {"mode": "hybrid", "top_k": 5, "min_score": None, "rerank": {"kind": "none", "endpoint": None, "model": None, "top_n": 20}},
    "generation": {"endpoint": None, "prompt": None, "system": None, "max_context_chars": 6000, "max_tokens": 600},
}


def _fk(col: str, target: str, ondelete: str | None = None, nullable: bool = False) -> sa.Column:
    return sa.Column(col, sa.String(36), sa.ForeignKey(target, ondelete=ondelete) if ondelete else sa.ForeignKey(target), nullable=nullable)


def upgrade() -> None:
    op.add_column("ragops_documents", sa.Column("meta", sa.JSON(), nullable=True))
    for name, col in (
        ("cache_hit", sa.Boolean()),
        ("routed", sa.Boolean()),
    ):
        op.add_column("llm_usage", sa.Column(name, col, nullable=False, server_default=sa.false()))
    op.add_column("llm_usage", sa.Column("saved_micro", sa.BigInteger(), nullable=False, server_default="0"))

    op.create_table(
        "ragops_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE"),
        _fk("pipeline_id", "ragops_pipelines.id", "CASCADE"),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        _fk("connection_id", "connections.id", "SET NULL", True),
        _fk("secret_id", "secrets.id", "SET NULL", True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("schedule_minutes", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(8), nullable=False, server_default="idle"),
        sa.Column("last_error", sa.String(64), nullable=True),
        sa.Column("last_sync_at", _TS, nullable=True),
        sa.Column("next_sync_at", _TS, nullable=True),
        _fk("created_by", "users.id", "SET NULL", True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.UniqueConstraint("pipeline_id", "name", name="uq_ragops_source_name"),
    )
    op.create_index("ix_ragops_sources_workspace_id", "ragops_sources", ["workspace_id"])
    op.create_index("ix_ragops_sources_pipeline_id", "ragops_sources", ["pipeline_id"])
    op.create_index("ix_ragops_sources_next_sync_at", "ragops_sources", ["next_sync_at"])

    op.create_table(
        "ragops_source_items",
        sa.Column("id", sa.String(36), primary_key=True),
        _fk("source_id", "ragops_sources.id", "CASCADE"),
        sa.Column("external_id", sa.String(1000), nullable=False),
        sa.Column("change_token", sa.String(200), nullable=True),
        sa.Column("content_sha", sa.String(64), nullable=True),
        _fk("document_id", "ragops_documents.id", "SET NULL", True),
        sa.Column("state", sa.String(8), nullable=False, server_default="ok"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("last_seen_at", _TS, nullable=False),
        sa.UniqueConstraint("source_id", "external_id", name="uq_ragops_source_item"),
    )
    op.create_index("ix_ragops_source_items_source_id", "ragops_source_items", ["source_id"])
    op.create_index("ix_ragops_source_items_doc", "ragops_source_items", ["document_id"])

    op.create_table(
        "ragops_source_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        _fk("source_id", "ragops_sources.id"),
        sa.Column("trigger", sa.String(8), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(8), nullable=False, server_default="running"),
        *(sa.Column(n, sa.Integer(), nullable=False, server_default="0") for n in ("seen", "added", "updated", "unchanged", "removed", "failed")),
        sa.Column("errors", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("started_at", _TS, nullable=False),
        sa.Column("finished_at", _TS, nullable=True),
    )
    op.create_index("ix_ragops_source_runs_src", "ragops_source_runs", ["source_id", "started_at"])

    op.create_table(
        "llm_cache_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE"),
        _fk("endpoint_id", "llm_endpoints.id", "CASCADE"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("mode", sa.String(8), nullable=False, server_default="exact"),
        sa.Column("ttl_seconds", sa.Integer(), nullable=False, server_default="3600"),
        sa.Column("threshold", sa.Float(), nullable=False, server_default="0.95"),
        sa.Column("max_entries", sa.Integer(), nullable=False, server_default="1000"),
        sa.Column("scope", sa.String(8), nullable=False, server_default="endpoint"),
        sa.Column("max_temperature", sa.Float(), nullable=False, server_default="0.3"),
        _fk("updated_by", "users.id", "SET NULL", True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.UniqueConstraint("endpoint_id", name="uq_llm_cache_setting_endpoint"),
    )
    op.create_index("ix_llm_cache_settings_workspace_id", "llm_cache_settings", ["workspace_id"])

    op.create_table(
        "llm_cache_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE"),
        _fk("endpoint_id", "llm_endpoints.id", "CASCADE"),
        sa.Column("scope_key", sa.String(40), nullable=False, server_default="-"),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("shape_hash", sa.String(64), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=True),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("last_hit_at", _TS, nullable=True),
        sa.Column("expires_at", _TS, nullable=False),
    )
    op.create_index("ix_llm_cache_entries_workspace_id", "llm_cache_entries", ["workspace_id"])
    op.create_index("ix_llm_cache_entries_endpoint_id", "llm_cache_entries", ["endpoint_id"])
    op.create_index("ix_llm_cache_entries_ep_key", "llm_cache_entries", ["endpoint_id", "scope_key", "key_hash"])
    op.create_index("ix_llm_cache_entries_expires", "llm_cache_entries", ["expires_at"])

    op.create_table(
        "llm_route_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE"),
        _fk("endpoint_id", "llm_endpoints.id", "CASCADE"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        _fk("cheap_provider_id", "llm_providers.id"),
        sa.Column("cheap_model", sa.String(160), nullable=False),
        sa.Column("max_input_tokens", sa.Integer(), nullable=False, server_default="1500"),
        sa.Column("simple_only", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("percent", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("escalate_on", sa.JSON(), nullable=False),
        _fk("updated_by", "users.id", "SET NULL", True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
        sa.UniqueConstraint("endpoint_id", name="uq_llm_route_setting_endpoint"),
    )
    op.create_index("ix_llm_route_settings_workspace_id", "llm_route_settings", ["workspace_id"])

    # Knowledge becomes the default RAG pipeline: a (still empty) `knowledge` pipeline for every workspace that has
    # knowledge documents. Its passages are mirrored on the next upload or from the Knowledge page, never in a migration.
    bind = op.get_bind()
    now = datetime.now(UTC)
    pipelines = sa.table(
        "ragops_pipelines",
        sa.column("id", sa.String), sa.column("workspace_id", sa.String), sa.column("name", sa.String), sa.column("description", sa.String),
        sa.column("config", sa.JSON), sa.column("status", sa.String), sa.column("index_version", sa.Integer), sa.column("deployed", sa.Boolean),
        sa.column("created_at", _TS), sa.column("updated_at", _TS),
    )  # fmt: skip
    ws_ids = [r[0] for r in bind.execute(sa.text("SELECT DISTINCT workspace_id FROM rag_documents")).fetchall()]
    taken = {(r[0], r[1]) for r in bind.execute(sa.text("SELECT workspace_id, name FROM ragops_pipelines")).fetchall()}
    rows = [
        {
            "id": str(uuid.uuid4()), "workspace_id": w, "name": "knowledge",
            "description": "The workspace knowledge base (Settings > Knowledge) as a RAG pipeline.",
            "config": json.loads(json.dumps(_DEFAULT_CONFIG)), "status": "empty", "index_version": 0, "deployed": False,
            "created_at": now, "updated_at": now,
        }
        for w in ws_ids
        if (w, "knowledge") not in taken
    ]  # fmt: skip
    if rows:
        op.bulk_insert(pipelines, rows)


def downgrade() -> None:
    for t in ("llm_route_settings", "llm_cache_entries", "llm_cache_settings", "ragops_source_runs", "ragops_source_items", "ragops_sources"):
        op.drop_table(t)
    with op.batch_alter_table("llm_usage") as b:
        b.drop_column("saved_micro")
        b.drop_column("routed")
        b.drop_column("cache_hit")
    with op.batch_alter_table("ragops_documents") as b:
        b.drop_column("meta")
