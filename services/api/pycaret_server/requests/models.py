"""Tables of data-science requests and materialised datasets (own namespace, additive migration)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class DataRequest(UUIDMixin, TimestampMixin, Base):
    """One request from an analyst (or anyone) to the data-science team.

    ``context_*`` says what the question was asked about; ``context_json`` keeps a small
    snapshot (SQL text, pivot spec, the dashboard's name) so the request still reads well after
    the original is edited. ``deliverables`` is the list of things that answer it:
    ``[{"kind": "run", "id": ..., "name": ...}]``.
    """

    __tablename__ = "data_requests"
    __table_args__ = (
        UniqueConstraint("workspace_id", "number", name="uq_data_request_number"),
        Index("ix_data_requests_ws_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 1-based per workspace, what people say out loud ("request 14").
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    target_metric: Mapped[str | None] = mapped_column(String(200))
    priority: Mapped[str] = mapped_column(String(8), nullable=False, default="normal")
    due_date: Mapped[date | None] = mapped_column(Date)
    # open | accepted | in_progress | delivered | declined | cancelled
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open", index=True)
    requester_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    assignee_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # question | query | pivot | dashboard | dataset | none
    context_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="none")
    context_id: Mapped[str | None] = mapped_column(String(64))
    context_name: Mapped[str | None] = mapped_column(String(200))
    context_json: Mapped[dict | None] = mapped_column(JSON)
    # What accepting created: a draft project, a dataset and the materialisation behind it.
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    data_source_id: Mapped[str | None] = mapped_column(String(36))
    materialization_id: Mapped[str | None] = mapped_column(String(36))
    brief: Mapped[str | None] = mapped_column(Text)
    # human | assistant (a draft written by the language model, edited or not by a person)
    brief_by: Mapped[str | None] = mapped_column(String(10))
    deliverables: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    decline_reason: Mapped[str | None] = mapped_column(String(500))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RequestEvent(UUIDMixin, TimestampMixin, Base):
    """One line of a request's conversation: a comment, a status change, a link, a brief."""

    __tablename__ = "data_request_events"

    request_id: Mapped[str] = mapped_column(
        ForeignKey("data_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # comment | status | assign | link | brief | materialize
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict | None] = mapped_column(JSON)


class Materialization(UUIDMixin, TimestampMixin, Base):
    """A saved query or pivot kept as a versioned dataset, once or on a schedule.

    The dataset is an ordinary data source (``data_source_id``) whose versions are written by
    this recipe. Every run executes as ``owner_id`` (documented: the dataset holds what the
    owner may read, and carries the source's row-security policies with it).
    """

    __tablename__ = "materializations"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_materialization_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # query | pivot
    source_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # Typed values of the query's parameters (a pivot has none).
    params: Mapped[dict | None] = mapped_column(JSON)
    row_limit: Mapped[int | None] = mapped_column(Integer)
    # The dataset the versions land in (created by the first run).
    data_source_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # off | hourly | daily | weekly
    frequency: Mapped[str] = mapped_column(String(8), nullable=False, default="off")
    schedule_job_id: Mapped[str | None] = mapped_column(String(36))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    request_id: Mapped[str | None] = mapped_column(String(36), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # ok | unchanged | error
    last_status: Mapped[str | None] = mapped_column(String(10))
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_error_code: Mapped[str | None] = mapped_column(String(60))
    last_version: Mapped[int | None] = mapped_column(Integer)
    last_rows: Mapped[int | None] = mapped_column(Integer)
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
