"""The ``finetune_jobs`` table."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class FinetuneJob(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "finetune_jobs"
    __table_args__ = (Index("ix_finetune_jobs_ws_created", "workspace_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: classification | ner | llm_lora | llm_qlora | hosted
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    #: queued | running | succeeded | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    base_model: Mapped[str] = mapped_column(String(200), nullable=False)
    catalog_slug: Mapped[str | None] = mapped_column(String(64))
    #: license facts of the base model at the time of the job
    license_info: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    train_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    #: ``[{"step", "epoch", "loss", "eval_loss", ...}]``, capped
    history: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    base_metrics: Mapped[dict[str, float] | None] = mapped_column(JSON)
    tuned_metrics: Mapped[dict[str, float] | None] = mapped_column(JSON)
    #: ``[{"input", "expected", "base", "tuned"}]`` (at most 20 eval rows)
    samples: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), index=True)
    provider_id: Mapped[str | None] = mapped_column(
        ForeignKey("llm_providers.id", ondelete="SET NULL"), index=True
    )
    provider_job_id: Mapped[str | None] = mapped_column(String(120))
    provider_model: Mapped[str | None] = mapped_column(String(200))
    registered_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_models.id", ondelete="SET NULL")
    )
    registered_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_model_versions.id", ondelete="SET NULL")
    )
    artifact_uri: Mapped[str | None] = mapped_column(String(1024))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: soft delete: the row still counts against the month's cap
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
