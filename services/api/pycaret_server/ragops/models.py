"""Tables of the RAG builder, guardrails and agent evaluation (own namespace, additive migration)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class RagPipeline(UUIDMixin, TimestampMixin, Base):
    """A user-defined RAG pipeline: chunking + embedding policy, an index and a generation step."""

    __tablename__ = "ragops_pipelines"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_ragops_pipeline_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    #: ``{"chunking", "embedding", "index", "retrieval", "generation"}`` (validated, see ``policies``).
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    #: ``empty`` | ``ready`` | ``stale`` (policy changed, rebuild needed) | ``failed``
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="empty")
    #: Bumped by every rebuild; the in-process ANN cache is keyed by it.
    index_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    index_backend: Mapped[str | None] = mapped_column(String(10))
    embed_model: Mapped[str | None] = mapped_column(String(80))
    dim: Mapped[int | None] = mapped_column(Integer)
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deployed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Name callers use as ``model`` on the gateway; unique per workspace among deployed pipelines.
    serve_name: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RagPipelineDocument(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "ragops_documents"
    __table_args__ = (UniqueConstraint("pipeline_id", "sha256", name="uq_ragops_document_sha"),)

    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("ragops_pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    #: ``upload`` | ``text`` | ``knowledge`` | ``connector`` (fed by a document source)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="upload")
    kind: Mapped[str] = mapped_column(String(8), nullable=False, default="txt")
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Extracted text per page (kept so a new chunking policy can re-cut it): ``[[page|null, text], ...]``.
    pages: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Filterable facts about the document (``source``, ``url``, ``path``, ``modified``, ``tags`` ...), small and flat.
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RagPipelineChunk(UUIDMixin, Base):
    __tablename__ = "ragops_chunks"

    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("ragops_pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("ragops_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    terms: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    n_terms: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Little-endian float32 unit vector (the portable copy; pgvector keeps its own column).
    vector: Mapped[bytes | None] = mapped_column(LargeBinary)


class RagEvalSet(UUIDMixin, TimestampMixin, Base):
    """Questions with the passages that should be retrieved (and optionally a reference answer)."""

    __tablename__ = "ragops_eval_sets"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_ragops_eval_set_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    #: ``[{"question", "expected": [{"document"?, "contains"?}], "reference_answer"?}]``
    items: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RagOpsRun(UUIDMixin, TimestampMixin, Base):
    """A background run: retrieval evaluation, session judges or a conversation simulation."""

    __tablename__ = "ragops_runs"
    __table_args__ = (Index("ix_ragops_runs_ws_created", "workspace_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("ragops_pipelines.id", ondelete="CASCADE"), index=True
    )
    #: ``retrieval_eval`` | ``session_judge`` | ``simulation``
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: queued | running | succeeded | partial | failed | cancelled
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued", index=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    budget_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    spent_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardrailConfig(UUIDMixin, TimestampMixin, Base):
    """Per-endpoint input / output policy checks of the gateway."""

    __tablename__ = "ragops_guardrails"
    __table_args__ = (UniqueConstraint("endpoint_id", name="uq_ragops_guardrail_endpoint"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GuardrailEvent(UUIDMixin, Base):
    """One rule that fired on one call: metadata only, never the text."""

    __tablename__ = "ragops_guardrail_events"
    __table_args__ = (
        Index("ix_ragops_gr_events_ws_created", "workspace_id", "created_at"),
        Index("ix_ragops_gr_events_ep_created", "endpoint_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="SET NULL")
    )
    endpoint_name: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str] = mapped_column(String(40), nullable=False)
    #: ``input`` | ``output``
    direction: Mapped[str] = mapped_column(String(6), nullable=False)
    #: ``pii`` | ``toxicity`` | ``jailbreak`` | ``json_schema``
    rule: Mapped[str] = mapped_column(String(16), nullable=False)
    #: ``flag`` | ``mask`` | ``block``
    action: Mapped[str] = mapped_column(String(6), nullable=False)
    score: Mapped[float | None] = mapped_column(Float)
    #: ``heuristic`` | ``judge``
    detector: Mapped[str] = mapped_column(String(10), nullable=False, default="heuristic")
    detail: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SessionScore(UUIDMixin, Base):
    """A judge's verdict on a whole conversation (all traces that share a session id)."""

    __tablename__ = "ragops_session_scores"
    __table_args__ = (
        Index("ix_ragops_session_scores_ws_session", "workspace_id", "session_id"),
        Index("ix_ragops_session_scores_run", "run_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(String(120), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("ragops_runs.id", ondelete="SET NULL"))
    rubric: Mapped[str] = mapped_column(String(60), nullable=False)
    score: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(String(400))
    turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
