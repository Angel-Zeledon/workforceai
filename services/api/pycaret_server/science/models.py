"""Tables of the science tools: stored runs, parameter sweeps (with their points) and reports."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class ScienceRun(UUIDMixin, TimestampMixin, Base):
    """One successful tool run: parameters, result envelope and the tracking run it was saved to."""

    __tablename__ = "science_runs"
    __table_args__ = (Index("ix_science_runs_ws_created", "workspace_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    tool: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    area: Mapped[str] = mapped_column(String(24), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    params: Mapped[dict] = mapped_column(JSON, nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    tracking_run_id: Mapped[str | None] = mapped_column(String(36))


class ScienceSweep(UUIDMixin, TimestampMixin, Base):
    """A grid / sampled sweep of one tool over its numeric parameters."""

    __tablename__ = "science_sweeps"

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    tool: Mapped[str] = mapped_column(String(64), nullable=False)
    backend: Mapped[str] = mapped_column(String(16), nullable=False, default="local")
    method: Mapped[str] = mapped_column(String(16), nullable=False, default="grid")
    axes: Mapped[list] = mapped_column(JSON, nullable=False)
    base_params: Mapped[dict] = mapped_column(JSON, nullable=False)
    output_metric: Mapped[str | None] = mapped_column(String(120))
    seed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tracking_run_id: Mapped[str | None] = mapped_column(String(36))


class ScienceSweepPoint(UUIDMixin, TimestampMixin, Base):
    """One point of a sweep. ``params`` holds only the varied values; metrics only (no blocks)."""

    __tablename__ = "science_sweep_points"
    __table_args__ = (
        UniqueConstraint("sweep_id", "idx", name="uq_science_sweep_point"),
        Index("ix_science_points_claim", "sweep_id", "status"),
    )

    sweep_id: Mapped[str] = mapped_column(ForeignKey("science_sweeps.id", ondelete="CASCADE"), nullable=False)
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[dict | None] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    runner: Mapped[str | None] = mapped_column(String(80))
    agent_id: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScienceReport(UUIDMixin, TimestampMixin, Base):
    """A report: ordered blocks (heading, text, equation, embedded run)."""

    __tablename__ = "science_reports"

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    blocks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
