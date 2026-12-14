"""Tables of the GenAI compatibility layer (migration ``6e7e7e2b9ea5``).

A protocol trace is a normal ``genai_traces`` row (spans, previews, cost, feedback all stay
there); the row here only carries what the protocol adds: the experiment it belongs to, the
client's own trace id, free metadata and tags, and its assessments.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class GenaiCompatTrace(UUIDMixin, Base):
    __tablename__ = "genai_compat_traces"
    __table_args__ = (
        UniqueConstraint("trace_pk", name="uq_genai_compat_trace_pk"),
        Index("ix_genai_compat_traces_exp", "experiment_id", "request_ms"),
        Index("ix_genai_compat_traces_client", "workspace_id", "client_trace_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    trace_pk: Mapped[str] = mapped_column(
        ForeignKey("genai_traces.id", ondelete="CASCADE"), nullable=False
    )
    #: Tracking experiment of the trace (``experiments.id``); no FK so deleting an experiment keeps history.
    experiment_id: Mapped[str] = mapped_column(String(36), nullable=False)
    #: The id the client uses (``tr-...``); our own ``trace_id`` is its 32 hex characters.
    client_trace_id: Mapped[str] = mapped_column(String(120), nullable=False)
    request_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    execution_ms: Mapped[int | None] = mapped_column(BigInteger)
    #: ``OK`` | ``ERROR`` | ``IN_PROGRESS``
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="IN_PROGRESS")
    trace_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    tags: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    request_preview: Mapped[str | None] = mapped_column(Text)
    response_preview: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiCompatAssessment(UUIDMixin, TimestampMixin, Base):
    """Feedback or expectation attached to a trace (or one of its spans) through the protocol."""

    __tablename__ = "genai_compat_assessments"
    __table_args__ = (Index("ix_genai_compat_assess_trace", "trace_pk"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    trace_pk: Mapped[str] = mapped_column(
        ForeignKey("genai_traces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    #: ``feedback`` | ``expectation``
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    span_id: Mapped[str | None] = mapped_column(String(16))
    source_type: Mapped[str] = mapped_column(String(24), nullable=False, default="HUMAN")
    source_id: Mapped[str | None] = mapped_column(String(200))
    value: Mapped[Any | None] = mapped_column(JSON)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    rationale: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    overrides: Mapped[str | None] = mapped_column(String(36))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiCompatTag(UUIDMixin, Base):
    """Tags of a prompt or a prompt version set through the registry routes."""

    __tablename__ = "genai_compat_tags"
    __table_args__ = (UniqueConstraint("scope", "ref_id", "key", name="uq_genai_compat_tag"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``prompt`` | ``prompt_version``
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    ref_id: Mapped[str] = mapped_column(String(36), nullable=False)
    key: Mapped[str] = mapped_column(String(250), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
