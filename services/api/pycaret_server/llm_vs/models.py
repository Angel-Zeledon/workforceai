"""Tables of the LLM-vs-classic comparison (additive migration)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class LlmVsCandidate(UUIDMixin, TimestampMixin, Base):
    """One LLM candidate of a run: an endpoint alias plus a prompting mode.

    Holds numbers only: no prompt, no text, no prediction is stored.
    """

    __tablename__ = "llm_vs_candidates"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    endpoint_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_endpoints.id", ondelete="SET NULL")
    )
    #: The endpoint alias (name) as it was when the candidate was created.
    alias: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Primary model of the endpoint, for display.
    model: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    #: ``zero_shot`` | ``few_shot``
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    k_shots: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    text_column: Mapped[str] = mapped_column(String(200), nullable=False)
    #: queued | running | succeeded | partial (stopped early) | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    rows_planned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimate_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    confirmed_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: Metrics, counts, latency, cost (see ``llm_vs.runner.summarize``).
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LlmVsClassic(UUIDMixin, TimestampMixin, Base):
    """A classic trial scored on the same holdout sample as the LLM candidates."""

    __tablename__ = "llm_vs_classic"
    __table_args__ = (UniqueConstraint("run_id", "trial_id", name="uq_llm_vs_classic_trial"),)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trial_id: Mapped[str] = mapped_column(
        ForeignKey("trials.id", ondelete="CASCADE"), nullable=False
    )
    #: ``ok`` | ``failed``
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
