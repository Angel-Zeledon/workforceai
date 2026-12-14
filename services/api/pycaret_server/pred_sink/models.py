"""Tables of the prediction sink. Kept out of ``db/models.py`` (see ``db/__init__``)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class PredSink(UUIDMixin, TimestampMixin, Base):
    """The prediction sink of one deployment.

    ``sources`` is a subset of ``["batch", "schedule", "online"]``; ``extra_columns`` names input
    columns copied next to each prediction (``attr_<name>``) so row security and slicing work on them.
    ``data_source_id`` / ``health_data_source_id`` are the managed CSV data sources the SQL editor,
    dashboards, pivots, reports and Ask-your-data read.
    """

    __tablename__ = "pred_sinks"
    __table_args__ = (UniqueConstraint("deployment_id", name="uq_pred_sink_deployment"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    id_column: Mapped[str | None] = mapped_column(String(120))
    extra_columns: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    retention_days: Mapped[int | None] = mapped_column(Integer)
    table_name: Mapped[str] = mapped_column(String(160), nullable=False)
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    health_data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    flush_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    online_cursor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rows_total: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_materialized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_error_params: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PredSinkRow(UUIDMixin, Base):
    """One prediction. Append-only: rows are only ever deleted by retention."""

    __tablename__ = "pred_sink_rows"
    __table_args__ = (UniqueConstraint("sink_id", "row_key", name="uq_pred_sink_row_key"),)

    sink_id: Mapped[str] = mapped_column(
        ForeignKey("pred_sinks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    row_key: Mapped[str] = mapped_column(String(64), nullable=False)
    flush_no: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(64))
    business_id: Mapped[str | None] = mapped_column(String(200), index=True)
    prediction: Mapped[str | None] = mapped_column(String(200))
    score: Mapped[float | None] = mapped_column(Float)
    decision: Mapped[str | None] = mapped_column(String(64))
    reason_codes: Mapped[str | None] = mapped_column(String(500))
    model_version: Mapped[str | None] = mapped_column(String(64))
    model_version_id: Mapped[str | None] = mapped_column(String(36))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    attrs: Mapped[dict | None] = mapped_column(JSON)


class PredSinkDestination(UUIDMixin, TimestampMixin, Base):
    """A customer-database table the sink's rows are written to (insert or merge on keys)."""

    __tablename__ = "pred_sink_destinations"

    sink_id: Mapped[str] = mapped_column(
        ForeignKey("pred_sinks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_table: Mapped[str] = mapped_column(String(300), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False, default="append")
    keys: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    create_table: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    pushed_flush: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_error_params: Mapped[dict | None] = mapped_column(JSON)
    last_rows: Mapped[int | None] = mapped_column(Integer)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PredWriteOptIn(UUIDMixin, TimestampMixin, Base):
    """A workspace admin's explicit permission to write prediction tables through one connection."""

    __tablename__ = "pred_write_optins"
    __table_args__ = (UniqueConstraint("connection_id", name="uq_pred_write_optin_connection"),)

    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allowed_schema: Mapped[str | None] = mapped_column(String(128))
    enabled_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
