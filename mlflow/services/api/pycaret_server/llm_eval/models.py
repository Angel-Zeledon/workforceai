"""Tables of LLM evaluation and monitoring (own namespace, additive migration).

Money is integer micro-USD, like ``llm_endpoints.models``.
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
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class LlmEvalSet(UUIDMixin, TimestampMixin, Base):
    """A named table of test inputs with optional expected answers."""

    __tablename__ = "llm_eval_sets"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_llm_eval_set_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LlmEvalRow(UUIDMixin, Base):
    __tablename__ = "llm_eval_rows"
    __table_args__ = (Index("ix_llm_eval_rows_set_pos", "set_id", "position"),)

    set_id: Mapped[str] = mapped_column(
        ForeignKey("llm_eval_sets.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    input: Mapped[str] = mapped_column(Text, nullable=False)
    expected: Mapped[str | None] = mapped_column(Text)


class LlmEvalRun(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "llm_eval_runs"
    __table_args__ = (Index("ix_llm_eval_runs_ws_created", "workspace_id", "created_at"),)

    set_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_eval_sets.id", ondelete="SET NULL"), index=True
    )
    set_name: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    #: queued | running | succeeded | partial | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    #: ``{"checks": [...], "judge": {...} | None, "max_tokens": int}``
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    budget_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    spent_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    rows_planned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LlmEvalCandidate(UUIDMixin, TimestampMixin, Base):
    """One thing under test: an endpoint alias plus a system prompt (a prompt version)."""

    __tablename__ = "llm_eval_candidates"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("llm_eval_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    alias: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    system_prompt: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    rows_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))


class LlmEvalResult(UUIDMixin, Base):
    __tablename__ = "llm_eval_results"
    __table_args__ = (
        UniqueConstraint("candidate_id", "row_id", name="uq_llm_eval_result"),
        Index("ix_llm_eval_results_cand", "candidate_id"),
    )

    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("llm_eval_candidates.id", ondelete="CASCADE"), nullable=False
    )
    row_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_eval_rows.id", ondelete="SET NULL")
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: ``ok`` | ``error`` | ``not_run``
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    #: ``[{"type", "passed", "score", "detail"}]`` of the deterministic checks.
    checks: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    judge_score: Mapped[float | None] = mapped_column(Float)
    judge_reason: Mapped[str | None] = mapped_column(String(400))
    judge_error: Mapped[str | None] = mapped_column(String(48))
    error_code: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class LlmMonitorSetting(UUIDMixin, TimestampMixin, Base):
    """Monitoring options of one endpoint. Sampling of prompts is OFF unless set here."""

    __tablename__ = "llm_monitor_settings"

    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    json_schema: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    #: Share of non-stream calls whose (redacted) prompt and answer are kept; 0 = off.
    sample_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sample_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    #: Alert thresholds: ``{"error_pct", "p95_ms", "refusal_pct", "empty_pct",
    #: "schema_fail_pct", "min_calls"}``; a missing key = that alert is off.
    alerts: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LlmCallSample(UUIDMixin, Base):
    __tablename__ = "llm_call_samples"
    __table_args__ = (
        Index("ix_llm_call_samples_ep_created", "endpoint_id", "created_at"),
        Index("ix_llm_call_samples_expires", "expires_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False
    )
    request_id: Mapped[str] = mapped_column(String(40), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    flags: Mapped[list[str] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LlmAlert(UUIDMixin, Base):
    __tablename__ = "llm_alerts"
    __table_args__ = (
        UniqueConstraint("endpoint_id", "day", "kind", name="uq_llm_alert_day"),
        Index("ix_llm_alerts_ws_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_name: Mapped[str] = mapped_column(String(64), nullable=False)
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    #: error_rate | latency_p95 | refusal_rate | empty_rate | schema_fail_rate
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: open | acknowledged
    status: Mapped[str] = mapped_column(String(14), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
