"""Tables of GenAI ops (own namespace, additive migration ``a4d9e2c7f1b8``).

Prompt versions are immutable: there is no update or delete of a version, only new
versions and aliases that point at one. Money is integer micro-USD like
``llm_endpoints.models``. Span times are absolute UNIX nanoseconds (OTLP's unit) so a
timeline keeps sub-millisecond order.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class GenaiPrompt(UUIDMixin, TimestampMixin, Base):
    """A named prompt of a workspace; its content lives in versions."""

    __tablename__ = "genai_prompts"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_genai_prompt_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    tags: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiPromptVersion(UUIDMixin, Base):
    __tablename__ = "genai_prompt_versions"
    __table_args__ = (UniqueConstraint("prompt_id", "version", name="uq_genai_prompt_version"),)

    prompt_id: Mapped[str] = mapped_column(
        ForeignKey("genai_prompts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: ``text`` (one template) | ``chat`` (a list of role + content messages).
    kind: Mapped[str] = mapped_column(String(8), nullable=False, default="text")
    template: Mapped[str | None] = mapped_column(Text)
    messages: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    variables: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    #: Suggested call settings (endpoint, temperature, max_tokens...); free-form, small.
    model_settings: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    commit_message: Mapped[str | None] = mapped_column(String(500))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GenaiPromptAlias(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "genai_prompt_aliases"
    __table_args__ = (UniqueConstraint("prompt_id", "alias", name="uq_genai_prompt_alias"),)

    prompt_id: Mapped[str] = mapped_column(
        ForeignKey("genai_prompts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias: Mapped[str] = mapped_column(String(40), nullable=False)
    version_id: Mapped[str] = mapped_column(
        ForeignKey("genai_prompt_versions.id", ondelete="CASCADE"), nullable=False
    )
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiPromptLink(UUIDMixin, Base):
    """Lineage: where a prompt version is used (evaluation run, app, LLM endpoint)."""

    __tablename__ = "genai_prompt_links"
    __table_args__ = (
        UniqueConstraint("version_id", "kind", "ref", name="uq_genai_prompt_link"),
        Index("ix_genai_prompt_links_prompt", "prompt_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    prompt_id: Mapped[str] = mapped_column(
        ForeignKey("genai_prompts.id", ondelete="CASCADE"), nullable=False
    )
    version_id: Mapped[str] = mapped_column(
        ForeignKey("genai_prompt_versions.id", ondelete="CASCADE"), nullable=False
    )
    #: ``eval_run`` | ``app`` | ``endpoint``
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    ref: Mapped[str] = mapped_column(String(160), nullable=False)
    label: Mapped[str | None] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GenaiTrace(UUIDMixin, Base):
    __tablename__ = "genai_traces"
    __table_args__ = (
        UniqueConstraint("workspace_id", "trace_id", name="uq_genai_trace"),
        Index("ix_genai_traces_ws_started", "workspace_id", "started_at"),
        Index("ix_genai_traces_ws_created", "workspace_id", "created_at"),
        Index("ix_genai_traces_expires", "expires_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    #: 32 lowercase hex characters (W3C / OTLP trace id).
    trace_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    #: ``otlp`` | ``sdk`` | ``platform`` | ``gateway``
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="otlp")
    service: Mapped[str | None] = mapped_column(String(120))
    #: ``ok`` | ``error`` | ``unset``
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="unset")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    span_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    input_preview: Mapped[str | None] = mapped_column(String(500))
    output_preview: Mapped[str | None] = mapped_column(String(500))
    session_id: Mapped[str | None] = mapped_column(String(120))
    user_label: Mapped[str | None] = mapped_column(String(120))
    tags: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    thumbs_up: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    thumbs_down: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Mean score of the latest judge verdicts (0..1); ``None`` = never judged.
    judge_score: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GenaiSpan(UUIDMixin, Base):
    __tablename__ = "genai_spans"
    __table_args__ = (
        UniqueConstraint("trace_pk", "span_id", name="uq_genai_span"),
        Index("ix_genai_spans_prompt_version", "prompt_version_id"),
    )

    trace_pk: Mapped[str] = mapped_column(
        ForeignKey("genai_traces.id", ondelete="CASCADE"), nullable=False
    )
    #: 16 lowercase hex characters.
    span_id: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_span_id: Mapped[str | None] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    #: ``llm`` | ``retrieval`` | ``tool`` | ``chain`` | ``agent`` | ``embedding`` | ``other``
    kind: Mapped[str] = mapped_column(String(12), nullable=False, default="other")
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="unset")
    status_message: Mapped[str | None] = mapped_column(String(500))
    start_ns: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_ns: Mapped[int] = mapped_column(BigInteger, nullable=False)
    model: Mapped[str | None] = mapped_column(String(160))
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    input: Mapped[str | None] = mapped_column(Text)
    output: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    events: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    prompt_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("genai_prompt_versions.id", ondelete="SET NULL")
    )


class GenaiFeedback(UUIDMixin, Base):
    """A person's thumbs / label / comment / corrected answer, or a judge's verdict."""

    __tablename__ = "genai_feedback"
    __table_args__ = (
        Index("ix_genai_feedback_trace", "trace_pk"),
        Index("ix_genai_feedback_ws_created", "workspace_id", "created_at"),
    )

    trace_pk: Mapped[str] = mapped_column(
        ForeignKey("genai_traces.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    span_id: Mapped[str | None] = mapped_column(String(16))
    #: ``human`` | ``judge``
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="human")
    thumb: Mapped[int | None] = mapped_column(SmallInteger)
    label: Mapped[str | None] = mapped_column(String(60))
    comment: Mapped[str | None] = mapped_column(Text)
    expected: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(String(400))
    judge_name: Mapped[str | None] = mapped_column(String(60))
    judge_job_id: Mapped[str | None] = mapped_column(
        ForeignKey("genai_judge_jobs.id", ondelete="SET NULL")
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GenaiJudgeJob(UUIDMixin, TimestampMixin, Base):
    """An LLM judge applied to the stored answers of selected traces (worker thread)."""

    __tablename__ = "genai_judge_jobs"
    __table_args__ = (Index("ix_genai_judge_jobs_ws_created", "workspace_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    #: queued | running | succeeded | partial | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    #: ``{"endpoint", "rubric", "name", "pass_score"}``
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    trace_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    budget_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    spent_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
