"""Tables of ops-fleet (own ``fleet_`` namespace, migration ``033c7586aaf7``)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin

ACTIONS = ("rollback", "scale", "pause", "resume")
#: pending_approval | running | done | partial | failed | rejected | cancelled
ACTION_STATES = (
    "pending_approval",
    "running",
    "done",
    "partial",
    "failed",
    "rejected",
    "cancelled",
)


class FleetAction(UUIDMixin, TimestampMixin, Base):
    """A batch of one action over several deployments / runtimes, with its decision and results."""

    __tablename__ = "fleet_actions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(12), nullable=False)
    # [{"kind": "deployment" | "runtime", "id": "...", "label": "..."}]
    targets: Mapped[list] = mapped_column(JSON, nullable=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reason: Mapped[str | None] = mapped_column(String(500))
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending_approval", index=True
    )
    needs_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requested_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    # One entry per target: {"kind", "id", "ok", "code", "detail"}.
    results: Mapped[list | None] = mapped_column(JSON)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FleetRunbook(UUIDMixin, TimestampMixin, Base):
    """What the person on call does when an alert of ``match`` fires (workspace or one deployment)."""

    __tablename__ = "fleet_runbooks"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), index=True
    )
    # ``slo_breach`` | ``monitor:<metric>`` | ``monitor:*`` | ``*``
    match: Mapped[str] = mapped_column(String(80), nullable=False, default="*")
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    steps: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # list[str], checklist
    url: Mapped[str | None] = mapped_column(String(500))
    owner: Mapped[str | None] = mapped_column(String(160))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RuntimeAutoscale(UUIDMixin, TimestampMixin, Base):
    """The platform autoscaler's policy and last decision for one pool-hosted serving runtime."""

    __tablename__ = "fleet_runtime_autoscale"
    __table_args__ = (UniqueConstraint("runtime_id", name="uq_fleet_autoscale_runtime"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    runtime_id: Mapped[str] = mapped_column(
        ForeignKey("serving_runtimes.id", ondelete="CASCADE"), nullable=False
    )
    # Operator opt-in lives in settings; this is the workspace's switch for this runtime.
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Seconds without a request before a scale-to-zero runtime goes to 0 replicas.
    idle_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    scale_up_cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    scale_down_cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    max_step: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    current_replicas: Mapped[int | None] = mapped_column(Integer)
    desired_replicas: Mapped[int | None] = mapped_column(Integer)
    last_decision: Mapped[dict | None] = mapped_column(JSON)
    last_scaled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wake_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    # ``Float`` kept for the observed request rate shown in the fleet table.
    last_rps: Mapped[float | None] = mapped_column(Float)


__all__ = ["ACTIONS", "ACTION_STATES", "FleetAction", "FleetRunbook", "RuntimeAutoscale"]
