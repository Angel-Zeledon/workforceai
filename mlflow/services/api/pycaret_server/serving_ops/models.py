"""Tables of the model-serving feature (own namespace, additive migration ``b8d2f4a6c1e3``).

- ``serving_runtimes``: a dedicated serving runtime (one container / process group) of a
  workspace, with the scaling settings the orchestrator applies.
- ``deployment_serving``: how one deployment is served (in-process or on a runtime),
  dynamic batching and its latency / error SLO.
- ``deployment_rollouts``: a canary or blue/green change of champion with an automatic
  rollback guard (drives the existing challengers).
- ``async_predictions``: queued long predictions with polling and a signed callback.
- ``stream_consumers``: a consumer that scores messages from Redis Streams / Kafka.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class ServingRuntime(UUIDMixin, TimestampMixin, Base):
    """A dedicated serving runtime: one or more replicas of the runtime process."""

    __tablename__ = "serving_runtimes"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_serving_runtimes_ws_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    min_replicas: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_replicas: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    scale_to_zero: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # ``cpu`` (utilisation %), ``rps`` (requests per second per replica) or ``latency`` (p95 ms).
    autoscale_metric: Mapped[str] = mapped_column(String(8), default="cpu", nullable=False)
    autoscale_target: Mapped[float | None] = mapped_column(Float)
    gpu: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    gpu_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cpu: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    memory_mb: Mapped[int] = mapped_column(Integer, default=1024, nullable=False)
    max_models: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    # ``standard`` (the platform's multi-model runtime) | ``vllm`` (an LLM served by vLLM, GPU).
    engine: Mapped[str] = mapped_column(String(8), default="standard", nullable=False)
    # vLLM settings: model, max_model_len, dtype, quantization, tensor_parallel_size, ...
    engine_config: Mapped[dict | None] = mapped_column(JSON)
    # GPU pool (``deploytargets``) the runtime draws its GPUs from.
    gpu_pool_id: Mapped[str | None] = mapped_column(
        ForeignKey("gpu_pools.id", ondelete="SET NULL"), index=True
    )
    # Last probe: unknown | ready | starting | unreachable | stopped.
    status: Mapped[str] = mapped_column(String(16), default="unknown", nullable=False)
    status_detail: Mapped[str | None] = mapped_column(String(300))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Managed compute: the pool the ``kubernetes`` launcher runs this runtime on.
    compute_pool_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_pools.id", ondelete="SET NULL"), index=True
    )


class DeploymentServing(UUIDMixin, TimestampMixin, Base):
    """How one deployment is served. No row = in-process with no SLO (the default)."""

    __tablename__ = "deployment_serving"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # in_process | dedicated
    mode: Mapped[str] = mapped_column(String(12), default="in_process", nullable=False)
    runtime_id: Mapped[str | None] = mapped_column(
        ForeignKey("serving_runtimes.id", ondelete="SET NULL"), index=True
    )
    fallback_in_process: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    batching_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    batch_max_rows: Mapped[int] = mapped_column(Integer, default=256, nullable=False)
    batch_window_ms: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    slo_p95_ms: Mapped[float | None] = mapped_column(Float)
    slo_error_rate: Mapped[float | None] = mapped_column(Float)
    slo_window_seconds: Mapped[int] = mapped_column(Integer, default=900, nullable=False)
    # off | no_data | ok | breach (last evaluation by the serving tick)
    slo_state: Mapped[str] = mapped_column(String(8), default="off", nullable=False)
    slo_breached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    slo_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_load_test: Mapped[dict | None] = mapped_column(JSON)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DeploymentRollout(UUIDMixin, TimestampMixin, Base):
    """A canary or blue/green change of a deployment's champion."""

    __tablename__ = "deployment_rollouts"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Plain ids: the challenger row disappears when it is promoted.
    challenger_id: Mapped[str | None] = mapped_column(String(36))
    challenger_pipeline_id: Mapped[str] = mapped_column(String(36), nullable=False)
    champion_pipeline_id: Mapped[str | None] = mapped_column(String(36))
    strategy: Mapped[str] = mapped_column(String(12), nullable=False)  # canary | blue_green
    steps: Mapped[list] = mapped_column(JSON, nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    step_seconds: Mapped[int] = mapped_column(Integer, default=600, nullable=False)
    step_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # running | paused | verifying | completed | rolled_back | cancelled
    state: Mapped[str] = mapped_column(String(12), default="running", nullable=False, index=True)
    # State to go back to on resume (running | verifying).
    paused_from: Mapped[str | None] = mapped_column(String(12))
    guard: Mapped[dict] = mapped_column(JSON, nullable=False)
    last_check: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(String(40))
    history: Mapped[list] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AsyncPrediction(UUIDMixin, TimestampMixin, Base):
    """A prediction request answered later (poll or signed callback)."""

    __tablename__ = "async_predictions"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # queued | running | succeeded | failed | expired
    status: Mapped[str] = mapped_column(String(12), default="queued", nullable=False, index=True)
    rows: Mapped[list | None] = mapped_column(JSON)
    n_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    callback_url: Mapped[str | None] = mapped_column(String(2000))
    # Fernet-encrypted HMAC key of the callback (returned once, at creation).
    callback_secret: Mapped[str | None] = mapped_column(Text)
    callback_status: Mapped[str | None] = mapped_column(String(12))
    result: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(Text)
    job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class StreamConsumer(UUIDMixin, TimestampMixin, Base):
    """Reads prediction requests from a stream / topic and writes the answers back."""

    __tablename__ = "stream_consumers"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # platform | redis_streams | kafka
    # Non-secret settings: input, output, group, start, max_batch, max_per_second, hosts,
    # security_protocol, username.
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Fernet-encrypted connection secret (Redis URL with password, Kafka password).
    secret: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    # stopped | running | error
    state: Mapped[str] = mapped_column(String(8), default="stopped", nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_messages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


__all__ = [
    "AsyncPrediction",
    "DeploymentRollout",
    "DeploymentServing",
    "ServingRuntime",
    "StreamConsumer",
]
