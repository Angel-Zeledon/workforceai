"""Tables of the DAG pipelines (own namespace, additive migration)."""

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
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class PipedagPipeline(UUIDMixin, TimestampMixin, Base):
    """A named DAG pipeline of a workspace; its definitions are the versions."""

    __tablename__ = "pipedag_pipelines"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_pipedag_pipeline_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_status: Mapped[str | None] = mapped_column(String(16))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PipedagVersion(UUIDMixin, TimestampMixin, Base):
    """One immutable definition of a pipeline."""

    __tablename__ = "pipedag_versions"
    __table_args__ = (UniqueConstraint("pipeline_id", "version", name="uq_pipedag_version"),)

    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipedag_pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    #: ``ui`` | ``yaml`` | ``sdk`` | ``git``
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="ui")
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PipedagRun(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "pipedag_runs"
    __table_args__ = (
        Index("ix_pipedag_runs_ws_created", "workspace_id", "created_at"),
        Index("ix_pipedag_runs_pipeline_created", "pipeline_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipedag_pipelines.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The definition this run started from (later edits never change it).
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    #: ``queued`` ``running`` ``waiting`` ``succeeded`` ``failed`` ``cancelled``
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued", index=True)
    #: ``manual`` ``api`` ``schedule`` ``data_arrival`` ``drift_alert`` ``webhook`` ``git_push`` ``rerun``
    trigger_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    trigger_ref: Mapped[str | None] = mapped_column(String(160))
    trigger_id: Mapped[str | None] = mapped_column(String(36))
    rerun_of: Mapped[str | None] = mapped_column(String(36), index=True)
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: The process that executes the run and its last sign of life.
    owner: Mapped[str | None] = mapped_column(String(96))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PipedagStepRun(UUIDMixin, TimestampMixin, Base):
    """A step of a run (a ``foreach`` step has one row per item plus its parent)."""

    __tablename__ = "pipedag_step_runs"
    __table_args__ = (UniqueConstraint("run_id", "key", name="uq_pipedag_step_key"),)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("pipedag_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_id: Mapped[str] = mapped_column(String(40), nullable=False)
    #: ``train`` or ``train[2]`` for the third instance of a foreach.
    key: Mapped[str] = mapped_column(String(48), nullable=False)
    foreach_index: Mapped[int | None] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(24), nullable=False)
    #: ``pending`` ``running`` ``waiting`` ``succeeded`` ``failed`` ``skipped`` ``cached`` ``cancelled`` ``reused``
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_params: Mapped[dict | None] = mapped_column(JSON)
    output: Mapped[dict | list | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict | None] = mapped_column(JSON)
    logs: Mapped[str | None] = mapped_column(Text)
    artifacts: Mapped[list | None] = mapped_column(JSON)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cache_key: Mapped[str | None] = mapped_column(String(64))
    #: What the step is waiting on / started (training run id, approval id, agent job id).
    external_ref: Mapped[str | None] = mapped_column(String(128))
    state: Mapped[dict | None] = mapped_column(JSON)
    reused_from: Mapped[str | None] = mapped_column(String(36))


class PipedagTrigger(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "pipedag_triggers"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipedag_pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``schedule`` ``data_arrival`` ``drift_alert`` ``webhook`` ``git_push`` ``monitor_alert`` ``slo_breach``
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    secret_hash: Mapped[str | None] = mapped_column(String(64))
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    secret_prefix: Mapped[str | None] = mapped_column(String(8))
    scheduled_job_id: Mapped[str | None] = mapped_column(String(36))
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_run_id: Mapped[str | None] = mapped_column(String(36))
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PipedagCache(UUIDMixin, TimestampMixin, Base):
    """Output of a cacheable step, keyed by a hash of everything it depends on."""

    __tablename__ = "pipedag_cache"
    __table_args__ = (UniqueConstraint("workspace_id", "key", name="uq_pipedag_cache_key"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(String(36), index=True)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_type: Mapped[str] = mapped_column(String(24), nullable=False)
    output: Mapped[dict | list | None] = mapped_column(JSON)
    artifacts: Mapped[list | None] = mapped_column(JSON)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_hit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_step_run_id: Mapped[str | None] = mapped_column(String(36))


class SchedulerLease(Base):
    """Who runs the scheduled jobs (one row per lease name; see ``scheduler_lock``)."""

    __tablename__ = "scheduler_leases"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    holder: Mapped[str] = mapped_column(String(96), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: Fencing counter: +1 every time the lease changes hands.
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class SchedulerTick(UUIDMixin, Base):
    """One claimed tick of a scheduled job: a second claim of the same slot is refused."""

    __tablename__ = "scheduler_ticks"
    __table_args__ = (UniqueConstraint("job_id", "slot", name="uq_scheduler_tick"),)

    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    slot: Mapped[str] = mapped_column(String(40), nullable=False)
    holder: Mapped[str] = mapped_column(String(96), nullable=False)
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
