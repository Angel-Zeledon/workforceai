"""Tables of stored data contracts (own namespace, additive migration ``9407b9c5d9e8``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin, _now


class DataContract(UUIDMixin, TimestampMixin, Base):
    """The agreement a dataset keeps: schema, volume bounds and a freshness SLA."""

    __tablename__ = "data_contracts"
    __table_args__ = (UniqueConstraint("data_source_id", name="uq_data_contract_source"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``{columns, min_rows, max_age_hours, date_column}`` (the check endpoint's shape) plus
    #: ``max_rows``, ``max_row_change_pct`` and ``freshness_sla_hours``.
    spec: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    check_on_refresh: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: ``{"webhook": bool, "email": bool}``: where a breach is announced.
    alerts: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    #: ``ok`` | ``breached`` | ``error`` | ``None`` (never checked)
    last_status: Mapped[str | None] = mapped_column(String(10))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_violations: Mapped[list[Any] | None] = mapped_column(JSON)
    last_rows: Mapped[int | None] = mapped_column(Integer)
    breach_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    breach_checks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Hours since the data last changed, at the last check (the freshness badge reads it).
    age_hours: Mapped[float | None] = mapped_column(Float)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DataContractCheck(UUIDMixin, Base):
    """One evaluation of a contract (history)."""

    __tablename__ = "data_contract_checks"
    __table_args__ = (Index("ix_data_contract_checks_contract_created", "contract_id", "created_at"),)

    contract_id: Mapped[str] = mapped_column(
        ForeignKey("data_contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    data_source_id: Mapped[str] = mapped_column(String(36), nullable=False)
    dataset_version: Mapped[int | None] = mapped_column(Integer)
    #: ``refresh`` ``schedule`` ``manual`` ``transform``
    trigger: Mapped[str] = mapped_column(String(10), nullable=False, default="manual")
    #: ``ok`` ``breached`` ``error``
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    rows: Mapped[int | None] = mapped_column(Integer)
    age_hours: Mapped[float | None] = mapped_column(Float)
    violations: Mapped[list[Any] | None] = mapped_column(JSON)
    alerted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
