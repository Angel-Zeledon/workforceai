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
    Boolean,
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
    #: Set when the trace's app is mapped to a project: only that project's readers see it.
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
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
        Index("ix_genai_feedback_rule_created", "online_rule_id", "created_at"),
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
    online_rule_id: Mapped[str | None] = mapped_column(
        ForeignKey("genai_online_rules.id", ondelete="SET NULL")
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


class GenaiWorkspaceSettings(UUIDMixin, TimestampMixin, Base):
    """Per-workspace trace settings (within the server and license limits)."""

    __tablename__ = "genai_workspace_settings"
    __table_args__ = (UniqueConstraint("workspace_id", name="uq_genai_workspace_settings_ws"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    #: Days a trace is kept; ``None`` = the server default (always capped by the license).
    retention_days: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiAppProject(UUIDMixin, Base):
    """An app (OTLP ``service.name``) whose traces only one project's readers may see."""

    __tablename__ = "genai_app_projects"
    __table_args__ = (UniqueConstraint("workspace_id", "service", name="uq_genai_app_project"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    service: Mapped[str] = mapped_column(String(120), nullable=False)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GenaiMaskRule(UUIDMixin, TimestampMixin, Base):
    """Masking applied to span payloads when they are stored (detector or own regex)."""

    __tablename__ = "genai_mask_rules"
    __table_args__ = (Index("ix_genai_mask_rules_ws", "workspace_id"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: email | phone | card | iban | id_number | ip_address | regex
    detector: Mapped[str] = mapped_column(String(12), nullable=False)
    pattern: Mapped[str | None] = mapped_column(String(300))
    replacement: Mapped[str] = mapped_column(String(40), nullable=False)
    #: ``None`` = every app; else only traces of this ``service.name``.
    service: Mapped[str | None] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiOnlineRule(UUIDMixin, TimestampMixin, Base):
    """Online evaluation: a judge scoring a sampled share of incoming traces."""

    __tablename__ = "genai_online_rules"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_genai_online_rule_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    service: Mapped[str | None] = mapped_column(String(120))
    source: Mapped[str | None] = mapped_column(String(12))
    sample_rate: Mapped[float] = mapped_column(Float, nullable=False)
    #: ``llm`` (an LLM endpoint grades the answer) | ``heuristic`` (a rule-based check, no model call).
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="llm", server_default="llm")
    #: Which check, for ``kind="heuristic"`` (see ``genai.online.HEURISTICS``).
    heuristic: Mapped[str | None] = mapped_column(String(24))
    heuristic_param: Mapped[str | None] = mapped_column(String(300))
    #: Empty for heuristic rules.
    endpoint: Mapped[str] = mapped_column(String(64), nullable=False)
    rubric: Mapped[str] = mapped_column(Text, nullable=False)
    pass_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    daily_budget_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    #: UTC day (``YYYY-MM-DD``) ``spent_micro`` belongs to.
    spent_day: Mapped[str | None] = mapped_column(String(10))
    spent_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: Traces created up to this instant were already considered.
    cursor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    alert_below: Mapped[float | None] = mapped_column(Float)
    alert_min_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Stored, not raised: genai_online_budget_reached | genai_online_judge_failed | an endpoint code.
    last_error: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GenaiOnlineAlert(UUIDMixin, Base):
    __tablename__ = "genai_online_alerts"
    __table_args__ = (
        Index("ix_genai_online_alerts_ws_opened", "workspace_id", "opened_at"),
        Index("ix_genai_online_alerts_rule", "rule_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    rule_id: Mapped[str] = mapped_column(
        ForeignKey("genai_online_rules.id", ondelete="CASCADE"), nullable=False
    )
    rule_name: Mapped[str] = mapped_column(String(60), nullable=False)
    #: open | resolved
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    mean_score: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    samples: Mapped[int] = mapped_column(Integer, nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
