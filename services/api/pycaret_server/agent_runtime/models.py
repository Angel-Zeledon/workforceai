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
    #: agents-ship: spend cap per UTC calendar month in micro-USD (``None``: no cap).
    monthly_budget_micro: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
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
    # agents-ship: the conversation, the published alias and the evaluation a run belongs to.
    thread_id: Mapped[str | None] = mapped_column(String(36), index=True)
    publication_id: Mapped[str | None] = mapped_column(String(36))
    eval_run_id: Mapped[str | None] = mapped_column(String(36), index=True)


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


# ====================================================================== agents-ship (wave 1)
# Publishing, triggers, memory, evaluations, identity and budgets (migration ``0d0593f1f307``).
# Runs gain ``thread_id`` / ``publication_id`` / ``eval_run_id``; agents gain a monthly budget.



class AgentRtPublication(UUIDMixin, TimestampMixin, Base):
    """A published agent: a stable alias pinned to one immutable version.

    Served as an OpenAI-compatible chat endpoint (``/llm/v1/agents/{alias}``, or
    ``model="agent:{alias}"`` on the gateway), an optional hosted chat page / embeddable widget
    (signed embed token) and an optional MCP tool. Moving the alias to another version passes
    the regression gate when one is set.
    """

    __tablename__ = "agentrt_publications"
    __table_args__ = (UniqueConstraint("workspace_id", "alias", name="uq_agentrt_pub_alias"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: Hosted chat page and embeddable widget (anonymous visitors holding the embed token).
    chat_page: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Listed as a tool by the MCP server.
    mcp: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allowed_origins: Mapped[list[str] | None] = mapped_column(JSON)
    #: sha256 of the current embed token (rotating it revokes every copy).
    embed_hash: Mapped[str | None] = mapped_column(String(64))
    embed_prefix: Mapped[str | None] = mapped_column(String(12))
    #: Anonymous chat page messages per UTC day (``None``: the server default).
    public_daily_cap: Mapped[int | None] = mapped_column(Integer)
    gate_eval_set_id: Mapped[str | None] = mapped_column(String(36))
    gate_min_score: Mapped[float | None] = mapped_column(Float)
    #: Result of the last gate check: ``{version, eval_run_id, score, passed, reason}``.
    last_gate: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AgentRtTrigger(UUIDMixin, TimestampMixin, Base):
    """What starts an agent by itself: a schedule, an inbound webhook, a platform event or a
    pipeline step (``pipeline`` triggers are informative; the step is the pipeline's)."""

    __tablename__ = "agentrt_triggers"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``schedule`` | ``webhook`` | ``event``.
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    #: Run input; a webhook / event payload is added under ``payload``.
    input: Mapped[Any] = mapped_column(JSON, nullable=True)
    #: Pinned version (``None``: the latest).
    version: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    secret_hash: Mapped[str | None] = mapped_column(String(64))
    secret_prefix: Mapped[str | None] = mapped_column(String(12))
    scheduled_job_id: Mapped[str | None] = mapped_column(String(36))
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(String(300))
    last_run_id: Mapped[str | None] = mapped_column(String(36))
    #: The person runs are filed under (tools run as them, or as the agent identity).
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AgentRtThread(UUIDMixin, TimestampMixin, Base):
    """A conversation: the messages of every run that named the same thread."""

    __tablename__ = "agentrt_threads"
    __table_args__ = (UniqueConstraint("agent_id", "key", name="uq_agentrt_thread_key"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The caller's thread id (``user`` of an OpenAI call, a chat page session, ...).
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200))
    messages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AgentRtMessage(UUIDMixin, Base):
    """One message of a thread (``user`` or ``assistant``)."""

    __tablename__ = "agentrt_messages"
    __table_args__ = (UniqueConstraint("thread_id", "seq", name="uq_agentrt_message_seq"),)

    thread_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_threads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(12), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentRtMemory(UUIDMixin, Base):
    """One long-term memory item of an agent (plain text, retrieved lexically)."""

    __tablename__ = "agentrt_memories"
    __table_args__ = (Index("ix_agentrt_memories_agent_created", "agent_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False
    )
    #: ``agent`` (shared by every conversation) or ``thread:<key>``.
    scope: Mapped[str] = mapped_column(String(140), nullable=False, default="agent")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class AgentRtEvalSet(UUIDMixin, TimestampMixin, Base):
    """A dataset of tasks for one agent: input, expected outcome or rubric, trajectory checks."""

    __tablename__ = "agentrt_eval_sets"
    __table_args__ = (UniqueConstraint("agent_id", "name", name="uq_agentrt_evalset_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    cases: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    #: Score (0..1) a version needs on this set to pass the gate.
    pass_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.8)
    #: LLM endpoint alias that grades rubric tasks (the gateway's budget applies).
    judge_endpoint: Mapped[str | None] = mapped_column(String(100))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AgentRtEvalRun(UUIDMixin, TimestampMixin, Base):
    """One evaluation of one agent version on one task set (one agent run per case)."""

    __tablename__ = "agentrt_eval_runs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    eval_set_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_eval_sets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: ``running`` | ``passed`` | ``failed`` | ``error``.
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="running")
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    score: Mapped[float | None] = mapped_column(Float)
    passed_cases: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_cases: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: One entry per case: ``{index, run_id, status, score, checks: [...]}``.
    results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AgentRtIdentity(UUIDMixin, TimestampMixin, Base):
    """An agent's own identity: a service user, its workspace role and an API key with chosen
    scopes. A version whose spec says ``run_as: "agent"`` calls tools with this key, so the
    audit log names the agent and the key's scopes bound what it can do."""

    __tablename__ = "agentrt_identities"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agentrt_agents.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    api_key_id: Mapped[str | None] = mapped_column(String(36))
    key_encrypted: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
