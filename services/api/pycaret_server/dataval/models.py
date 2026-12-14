"""Tables of data validation (own namespace, additive migration)."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class DataSuite(UUIDMixin, TimestampMixin, Base):
    """A named list of rules a data source's data must satisfy."""

    __tablename__ = "data_suites"
    __table_args__ = (UniqueConstraint("data_source_id", "name", name="uq_data_suite_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    rules: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # ``{"ingest": "warn", "refresh": "block", ...}`` (off | warn | block per stage).
    policy: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Version distribution rules compare against (NULL: the previous version).
    reference_dataset_id: Mapped[str | None] = mapped_column(String(36))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Rows that break a ``fail`` row-level rule are set aside (``QuarantinedRow``).
    quarantine_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class DataSuiteRun(UUIDMixin, TimestampMixin, Base):
    """One evaluation of a suite on one version of the data."""

    __tablename__ = "data_suite_runs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    suite_id: Mapped[str] = mapped_column(
        ForeignKey("data_suites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    dataset_id: Mapped[str | None] = mapped_column(String(36), index=True)
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)  # pass|warn|fail|error
    passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_checked: Mapped[int | None] = mapped_column(Integer)
    sampled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    results: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    # Rows set aside by this run (all bad rows, even when only some were stored).
    quarantined: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_by: Mapped[str | None] = mapped_column(String(36))


class QuarantinedRow(UUIDMixin, TimestampMixin, Base):
    """A row that failed a suite, kept (with the reasons) instead of silently dropped."""

    __tablename__ = "data_quarantined_rows"
    __table_args__ = (Index("ix_quarantine_suite_hash", "suite_id", "row_hash"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    suite_id: Mapped[str] = mapped_column(
        ForeignKey("data_suites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    data_source_id: Mapped[str | None] = mapped_column(String(36), index=True)
    dataset_id: Mapped[str | None] = mapped_column(String(36))
    # suite (a run on a stored version) | stream (a row of a feature stream).
    origin: Mapped[str] = mapped_column(String(8), nullable=False, default="suite")
    stream_ingest_id: Mapped[str | None] = mapped_column(String(36), index=True)
    row_position: Mapped[int | None] = mapped_column(Integer)
    row_hash: Mapped[str] = mapped_column(String(40), nullable=False)
    row: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # ``[{"rule_id", "type", "code"}]``
    reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # open | released | discarded
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="open", server_default="open", index=True
    )
    resolved_by: Mapped[str | None] = mapped_column(String(36))
