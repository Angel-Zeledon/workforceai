"""Tables of the agent runtime (own ``agentrt_`` namespace, migration ``d3a7c1e5b9f2``).

A version's spec is immutable (no update, no delete): a run pins one version, so what a run
did can always be read back against the exact instructions and tools it had. Money is integer
micro-USD like ``llm_endpoints``. Each step row is also a span of the run's trace.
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

RUN_STATES = ("queued", "running", "waiting_approval", "succeeded", "failed", "cancelled")
ACTIVE_RUN_STATES = ("queued", "running", "waiting_approval")


class AgentRtAgent(UUIDMixin, TimestampMixin, Base):
    """An agent of a workspace; what it does lives in its versions."""

    __tablename__ = "agentrt_agents"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_agentrt_agent_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    #: ``active`` | ``archived`` (an archived agent keeps its runs but starts no new one).
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AgentRtVersion(UUIDMixin, Base):
    """One immutable spec of an agent."""

    __tablename__ = "agentrt_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agentrt_version"),)

    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentRtRun(UUIDMixin, TimestampMixin, Base):
    """One execution of one agent version."""

    __tablename__ = "agentrt_runs"
    __table_args__ = (
        Index("ix_agentrt_runs_ws_created", "workspace_id", "created_at"),
        Index("ix_agentrt_runs_status_lease", "status", "lease_until"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_versions.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    input: Mapped[Any] = mapped_column(JSON, nullable=True)
    output: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    initiated_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trigger: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    trace_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    root_span_id: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_run_id: Mapped[str | None] = mapped_column(String(36))
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    steps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    write_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    job_id: Mapped[str | None] = mapped_column(String(36))
    #: Wall-clock limit of the whole run (time spent waiting for a human is not counted).
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Seconds already spent running (before the current slice).
    elapsed_s: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRtStep(UUIDMixin, Base):
    """One step of a run: a model decision (``llm``) or a tool call (``tool``). Also a span."""

    __tablename__ = "agentrt_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_agentrt_step_seq"),
        UniqueConstraint("run_id", "idem_key", name="uq_agentrt_step_idem"),
    )

    run_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    #: llm: ``ok`` | ``error``; tool: ``planned`` | ``awaiting_approval`` | ``approved`` |
    #: ``running`` | ``ok`` | ``error`` | ``denied`` | ``rejected``.
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    tool: Mapped[str | None] = mapped_column(String(120))
    risk: Mapped[str | None] = mapped_column(String(12))
    idem_key: Mapped[str | None] = mapped_column(String(64))
    input: Mapped[Any] = mapped_column(JSON, nullable=True)
    input_hash: Mapped[str | None] = mapped_column(String(64))
    output: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64))
    span_id: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_span_id: Mapped[str | None] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float | None] = mapped_column(Float)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class AgentRtApproval(UUIDMixin, TimestampMixin, Base):
    """A human decision a tool call waits for."""

    __tablename__ = "agentrt_approvals"
    __table_args__ = (Index("ix_agentrt_approvals_ws_state", "workspace_id", "state"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_steps.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    tool: Mapped[str] = mapped_column(String(120), nullable=False)
    risk: Mapped[str] = mapped_column(String(12), nullable=False)
    arguments: Mapped[Any] = mapped_column(JSON, nullable=True)
    summary: Mapped[str | None] = mapped_column(String(500))
    #: ``pending`` | ``approved`` | ``rejected`` | ``cancelled``.
    state: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    requested_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(500))
