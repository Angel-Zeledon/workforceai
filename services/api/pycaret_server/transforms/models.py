"""Tables of the transform layer: SQL models, their versions, runs and backfills.

Own namespace (additive migration ``9407b9c5d9e8``). A model is a named SELECT that other models
refer to; its output is a dataset (a ``derived`` data source) with one version per change.
"""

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
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class TransformModel(UUIDMixin, TimestampMixin, Base):
    """A SQL model: one SELECT, how its result is kept and what is tested on it."""

    __tablename__ = "transform_models"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_transform_model_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    #: The current SELECT (the newest ``TransformModelVersion`` holds the same text).
    sql: Mapped[str] = mapped_column(Text, nullable=False)
    #: ``view`` (never stored, inlined by its readers) | ``table`` (rebuilt each run) |
    #: ``incremental`` (new rows merged into the stored table).
    materialize: Mapped[str] = mapped_column(String(12), nullable=False, default="table")
    unique_key: Mapped[list[Any] | None] = mapped_column(JSON)
    #: Incremental models keep only rows whose value here is above the stored maximum.
    incremental_column: Mapped[str | None] = mapped_column(String(64))
    #: ``auto`` | ``duckdb`` (local engine) | ``source`` (pushed down to one connection).
    engine: Mapped[str] = mapped_column(String(8), nullable=False, default="auto")
    #: Connection a pushed-down model runs on (``engine = source``).
    connection_id: Mapped[str | None] = mapped_column(String(36))
    #: Optional copy of the result into a table of a connection: ``{connection_id, table, mode, keys}``.
    write_to: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    #: ``{column: description}``.
    column_docs: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    #: Tests: dataval rules plus ``relationships`` / ``row_count_between``.
    tests: Mapped[list[Any] | None] = mapped_column(JSON)
    tags: Mapped[list[Any] | None] = mapped_column(JSON)
    #: Hours after which the stored output counts as stale (the freshness badge).
    freshness_sla_hours: Mapped[float | None] = mapped_column(Float)
    #: What the SQL reads: ``{"models": [...], "data": [...], "tables": [...], "vars": [...]}``.
    deps: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: The data source holding the output (table and incremental models, after the first run).
    data_source_id: Mapped[str | None] = mapped_column(String(36), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(12))
    last_rows: Mapped[int | None] = mapped_column(Integer)
    last_dataset_version: Mapped[int | None] = mapped_column(Integer)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TransformModelVersion(UUIDMixin, TimestampMixin, Base):
    """One saved definition of a model (the SQL file is versioned, never edited in place)."""

    __tablename__ = "transform_model_versions"
    __table_args__ = (UniqueConstraint("model_id", "version", name="uq_transform_model_version"),)

    model_id: Mapped[str] = mapped_column(
        ForeignKey("transform_models.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    sql: Mapped[str] = mapped_column(Text, nullable=False)
    sql_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    #: materialize, unique_key, incremental_column, engine, connection_id, write_to, tests, tags.
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TransformRun(UUIDMixin, TimestampMixin, Base):
    """One execution over a selection of models (run history)."""

    __tablename__ = "transform_runs"
    __table_args__ = (Index("ix_transform_runs_ws_created", "workspace_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``queued`` ``running`` ``succeeded`` ``failed`` ``partial`` ``cancelled``
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued", index=True)
    #: ``manual`` ``schedule`` ``pipeline`` ``backfill`` ``api``
    trigger: Mapped[str] = mapped_column(String(12), nullable=False, default="manual")
    trigger_ref: Mapped[str | None] = mapped_column(String(64))
    #: ``{"models": [names], "upstream": bool, "downstream": bool, "full_refresh": bool, "tests": bool}``.
    selection: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    #: Values of ``[[var:...]]`` for this run (a backfill partition sets ``start`` and ``end``).
    vars: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    backfill_id: Mapped[str | None] = mapped_column(String(36), index=True)
    partition_key: Mapped[str | None] = mapped_column(String(40))
    pipeline_run_id: Mapped[str | None] = mapped_column(String(36))
    plan: Mapped[list[Any] | None] = mapped_column(JSON)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TransformModelRun(UUIDMixin, TimestampMixin, Base):
    """What one model did inside a run."""

    __tablename__ = "transform_model_runs"
    __table_args__ = (UniqueConstraint("run_id", "model_name", name="uq_transform_model_run"),)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("transform_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_id: Mapped[str | None] = mapped_column(String(36), index=True)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[int | None] = mapped_column(Integer)
    #: ``pending`` ``running`` ``succeeded`` ``unchanged`` ``failed`` ``skipped`` ``cancelled``
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    materialize: Mapped[str | None] = mapped_column(String(12))
    engine: Mapped[str | None] = mapped_column(String(8))
    rows_in: Mapped[int | None] = mapped_column(Integer)
    rows_out: Mapped[int | None] = mapped_column(Integer)
    rows_added: Mapped[int | None] = mapped_column(Integer)
    dataset_id: Mapped[str | None] = mapped_column(String(36))
    dataset_version: Mapped[int | None] = mapped_column(Integer)
    compiled_sql: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    #: ``pass`` | ``warn`` | ``fail`` | ``none``
    tests_status: Mapped[str | None] = mapped_column(String(6))
    tests: Mapped[list[Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    error_params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TransformBackfill(UUIDMixin, TimestampMixin, Base):
    """Run a set of models, or a DAG pipeline, once per date partition with a concurrency cap."""

    __tablename__ = "transform_backfills"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``transforms`` (the models of ``selection``) | ``pipeline``
    target_kind: Mapped[str] = mapped_column(String(10), nullable=False, default="transforms")
    pipeline_id: Mapped[str | None] = mapped_column(String(36), index=True)
    selection: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    range_start: Mapped[str] = mapped_column(String(32), nullable=False)
    range_end: Mapped[str] = mapped_column(String(32), nullable=False)
    #: ``hour`` ``day`` ``week`` ``month``
    granularity: Mapped[str] = mapped_column(String(6), nullable=False, default="day")
    #: Names of the run parameters / variables that receive a partition: ``{start, end, key}``.
    param_names: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    extra_params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: ``running`` ``succeeded`` ``failed`` ``partial`` ``cancelled``
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="running", index=True)
    #: ``[{key, start, end, status, attempts, run_id, error_code}]``; status is
    #: ``pending`` ``running`` ``succeeded`` ``failed``.
    partitions: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
