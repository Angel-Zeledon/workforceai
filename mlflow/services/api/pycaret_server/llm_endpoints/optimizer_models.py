"""Tables of the gateway's cost optimizer: semantic cache and cheap-first routing (own namespace).

Per endpoint, opt-in. The cache never stores a prompt: only a hash, a small hashed-word vector for
similarity and the answer that was returned. Money is integer micro-USD like the rest of the gateway.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class LlmCacheSetting(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "llm_cache_settings"
    __table_args__ = (UniqueConstraint("endpoint_id", name="uq_llm_cache_setting_endpoint"),)

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint_id: Mapped[str] = mapped_column(ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: ``exact`` (same prompt) or ``semantic`` (same prompt, or one close enough).
    mode: Mapped[str] = mapped_column(String(8), nullable=False, default="exact")
    ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    #: Cosine similarity from which a semantic hit counts (0.80 to 0.999).
    threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.95)
    max_entries: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    #: ``endpoint`` (every caller shares answers) or ``user`` (each caller only sees their own).
    scope: Mapped[str] = mapped_column(String(8), nullable=False, default="endpoint")
    #: Calls with a temperature above this are never cached (non-deterministic by intent).
    max_temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.3)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LlmCacheEntry(UUIDMixin, Base):
    __tablename__ = "llm_cache_entries"
    __table_args__ = (
        Index("ix_llm_cache_entries_ep_key", "endpoint_id", "scope_key", "key_hash"),
        Index("ix_llm_cache_entries_expires", "expires_at"),
    )

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint_id: Mapped[str] = mapped_column(ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False, index=True)
    #: ``"-"`` for an endpoint-wide cache, the caller id for a per-user one.
    scope_key: Mapped[str] = mapped_column(String(40), nullable=False, default="-")
    #: sha256 of the normalized, PII-free prompt plus the call's options.
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Hash of the options only (model, max tokens, temperature bucket, tools): a hit needs the same.
    shape_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    vector: Mapped[bytes | None] = mapped_column(LargeBinary)
    response: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: What the original call cost: each hit saves this much.
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LlmRouteSetting(UUIDMixin, TimestampMixin, Base):
    """Send easy calls to a cheaper model first, escalate to the endpoint's own model when it fails."""

    __tablename__ = "llm_route_settings"
    __table_args__ = (UniqueConstraint("endpoint_id", name="uq_llm_route_setting_endpoint"),)

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint_id: Mapped[str] = mapped_column(ForeignKey("llm_endpoints.id", ondelete="CASCADE"), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cheap_provider_id: Mapped[str] = mapped_column(ForeignKey("llm_providers.id"), nullable=False)
    cheap_model: Mapped[str] = mapped_column(String(160), nullable=False)
    #: A call goes to the cheap model only when its estimated input is at most this many tokens.
    max_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=1500)
    #: Calls with tools, images or a JSON-schema response format stay on the endpoint's own model.
    simple_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: Percent of eligible calls sent cheap (a gradual roll-out); 100 = all.
    percent: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    #: Escalate when the cheap answer is: ``["empty", "refusal"]`` (an error always escalates).
    escalate_on: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
