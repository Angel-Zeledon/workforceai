"""Tables of the LLM endpoints feature (own namespace, additive migration).

Money is stored as integer micro-USD (1 USD = 1_000_000) so budgets can be
reserved and settled with exact integer arithmetic in one SQL statement.
Because prices are USD per million tokens, ``tokens * price`` is already
micro-USD.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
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


class LlmProvider(UUIDMixin, TimestampMixin, Base):
    """An upstream LLM server a workspace connects (key sealed with Fernet)."""

    __tablename__ = "llm_providers"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_llm_provider_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Preset: openai, anthropic, gemini, deepseek, ollama, lmstudio, vllm, llamacpp, litellm, runpod, custom.
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    #: ``openai`` (chat completions compatible) or ``anthropic`` (messages).
    protocol: Mapped[str] = mapped_column(String(16), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LlmEndpoint(UUIDMixin, TimestampMixin, Base):
    """An alias callers use as ``model``: primary + optional fallback + limits."""

    __tablename__ = "llm_endpoints"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_llm_endpoint_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # No ``ondelete`` (NO ACTION, checked at the end of the statement): RESTRICT is
    # immediate on Postgres and would fail a workspace delete that removes the
    # providers before the endpoints. The API refuses to delete a provider in use.
    primary_provider_id: Mapped[str] = mapped_column(ForeignKey("llm_providers.id"), nullable=False)
    primary_model: Mapped[str] = mapped_column(String(160), nullable=False)
    fallback_provider_id: Mapped[str | None] = mapped_column(ForeignKey("llm_providers.id"))
    fallback_model: Mapped[str | None] = mapped_column(String(160))
    #: Monthly budget in micro-USD; ``None`` = no budget.
    monthly_budget_micro: Mapped[int | None] = mapped_column(BigInteger)
    max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=1024)
    #: Calls per minute; ``None`` = only the workspace / key caps apply.
    rate_limit_per_min: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: ``YYYY-MM`` (UTC) the two counters below belong to.
    period_key: Mapped[str] = mapped_column(String(7), nullable=False, default="")
    spent_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reserved_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LlmPrice(UUIDMixin, TimestampMixin, Base):
    """A workspace's own USD price per 1M tokens for one model name."""

    __tablename__ = "llm_prices"
    __table_args__ = (UniqueConstraint("workspace_id", "model", name="uq_llm_price_model"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(String(160), nullable=False)
    input_per_mtok: Mapped[float] = mapped_column(Float, nullable=False)
    output_per_mtok: Mapped[float] = mapped_column(Float, nullable=False)


class LlmUsage(UUIDMixin, Base):
    """One call: metadata only (no prompt, no response)."""

    __tablename__ = "llm_usage"
    __table_args__ = (
        Index("ix_llm_usage_ws_created", "workspace_id", "created_at"),
        Index("ix_llm_usage_ep_created", "endpoint_id", "created_at"),
        # Retention purge scans by age; the SET NULL FKs scan by id on user / key delete.
        Index("ix_llm_usage_created", "created_at"),
        Index("ix_llm_usage_user", "user_id"),
        Index("ix_llm_usage_key", "api_key_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="SET NULL")
    )
    endpoint_name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Pseudonymous ids: cleared (not kept) when the key or the account is deleted.
    api_key_id: Mapped[str | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL"), index=False
    )
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=False
    )
    request_id: Mapped[str] = mapped_column(String(40), nullable=False)
    #: Model that answered (or was last tried).
    model: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="chat")
    stream: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: ``ok`` | ``error`` | ``cancelled`` | ``budget`` | ``timeout``
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    error_code: Mapped[str | None] = mapped_column(String(48))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: True when the provider reported no usage and the counts are estimates.
    estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: ``api`` (a caller of the gateway) | ``internal`` (evaluation / LLM-vs runs): monitoring
    #: only looks at ``api`` so tests never skew live traffic.
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="api", server_default="api")
    #: Answer checks of a non-stream chat call; ``None`` = not inspected (stream, embeddings).
    empty: Mapped[bool | None] = mapped_column(Boolean)
    refusal: Mapped[bool | None] = mapped_column(Boolean)
    #: Only set when the endpoint has a JSON schema in its monitoring settings.
    schema_failed: Mapped[bool | None] = mapped_column(Boolean)
    #: gateway optimizer: answered from the cache / sent to the cheap model first, and what that saved.
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    routed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    saved_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
