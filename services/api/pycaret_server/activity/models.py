"""Tables of the inbox and activity feed (own namespace, additive migration)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class ActivityEvent(UUIDMixin, TimestampMixin, Base):
    """One thing that happened: who did what to which entity, in which workspace and project.

    Rows are append-only. ``verb`` is ``<area>.<what>`` (``run.failed``, ``approval.requested``),
    ``severity`` is ``info`` | ``warning`` | ``error``. Entities are named by ``(entity_kind,
    entity_id)`` with no foreign key: the thing may be deleted and its history stays readable.
    """

    __tablename__ = "activity_events"
    __table_args__ = (
        Index("ix_activity_ws_created", "workspace_id", "created_at"),
        Index("ix_activity_entity", "entity_kind", "entity_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Who acted when it was not a person ("scheduler", "agent:<name>").
    actor_label: Mapped[str | None] = mapped_column(String(160))
    verb: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="watch")
    severity: Mapped[str] = mapped_column(String(8), nullable=False, default="info")
    entity_kind: Mapped[str | None] = mapped_column(String(48))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    entity_name: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(String(300))
    link: Mapped[str | None] = mapped_column(String(300))
    payload: Mapped[dict | None] = mapped_column(JSON)


class InboxItem(UUIDMixin, TimestampMixin, Base):
    """An event addressed to one person: what the bell and the inbox page list."""

    __tablename__ = "inbox_items"
    __table_args__ = (
        UniqueConstraint("user_id", "event_id", name="uq_inbox_user_event"),
        Index("ix_inbox_user_read", "user_id", "read_at", "created_at"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_id: Mapped[str] = mapped_column(
        ForeignKey("activity_events.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    # Why it reached this person: ``mention`` | ``assigned`` | ``owner`` | ``watch``.
    reason: Mapped[str] = mapped_column(String(16), nullable=False, default="watch")
    # Shown in the bell and the inbox page (the person's in-app switch for the category).
    in_app: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Waiting for the next daily digest email.
    email_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActivityWatch(UUIDMixin, TimestampMixin, Base):
    """A person following an entity. ``level`` ``all`` | ``failures`` | ``mute`` (silences the owner default)."""

    __tablename__ = "activity_watches"
    __table_args__ = (
        UniqueConstraint("user_id", "entity_kind", "entity_id", name="uq_activity_watch"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_name: Mapped[str | None] = mapped_column(String(200))
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="all")


class InboxPreference(UUIDMixin, TimestampMixin, Base):
    """Per-person inbox settings: one row per user.

    ``channels`` maps a category to ``{"in_app": bool, "email": bool}`` (missing keys use the
    defaults of :mod:`pycaret_server.activity.prefs`); ``digest`` is ``off`` | ``instant`` | ``daily``.
    """

    __tablename__ = "inbox_preferences"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    channels: Mapped[dict | None] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(8), nullable=False, default="off")
    last_digest_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InboxRoute(UUIDMixin, TimestampMixin, Base):
    """Send the events of a workspace to a chat or paging destination (Slack, Teams, PagerDuty ...).

    ``destination_id`` is an action destination of the same workspace, so the credentials are
    stored once and encrypted there. ``categories`` limits which kinds of event go; ``min_severity``
    is ``info`` | ``warning`` | ``error``.
    """

    __tablename__ = "inbox_routes"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    destination_id: Mapped[str] = mapped_column(
        ForeignKey("action_destinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    categories: Mapped[list | None] = mapped_column(JSON)
    min_severity: Mapped[str] = mapped_column(String(8), nullable=False, default="warning")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(String(300))
