"""Tables of managed compute (migration ``k3c5e7a9b1d4``).

- ``compute_clusters``: a Kubernetes cluster connection of a workspace (in-cluster or an
  encrypted kubeconfig) and the namespace the executor works in.
- ``compute_pools``: a pool of nodes the platform launches on demand: size, GPU, spot,
  placement, scale-to-zero and what work it takes.
- ``compute_pool_nodes``: one launched node (a K8s Job running the compute agent).
- ``project_compute_quotas``: priority and CPU / memory / GPU / concurrency limits of a project,
  for pool work and for AutoML / HPO trials on the local worker.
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

PURPOSES = ("training", "automl", "notebooks", "serving")
NODE_ACTIVE = ("launching", "running", "idle", "draining")


class ComputeCluster(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "compute_clusters"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_compute_clusters_ws_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # in_cluster | kubeconfig
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    kubeconfig_enc: Mapped[str | None] = mapped_column(Text)
    context: Mapped[str | None] = mapped_column(String(128))
    namespace: Mapped[str] = mapped_column(String(63), nullable=False, default="mymlflow-compute")
    # unknown | ok | error
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    status_detail: Mapped[str | None] = mapped_column(String(300))
    server_version: Mapped[str | None] = mapped_column(String(64))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ComputePool(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "compute_pools"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_compute_pools_ws_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cluster_id: Mapped[str] = mapped_column(
        ForeignKey("compute_clusters.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # Subset of PURPOSES.
    purposes: Mapped[list | None] = mapped_column(JSON)
    image: Mapped[str | None] = mapped_column(String(256))
    cpu: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    memory_gb: Mapped[float] = mapped_column(Float, nullable=False, default=8.0)
    gpu_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gpu_type: Mapped[str | None] = mapped_column(String(64))
    gpu_resource: Mapped[str] = mapped_column(String(64), nullable=False, default="nvidia.com/gpu")
    node_selector: Mapped[dict | None] = mapped_column(JSON)
    tolerations: Mapped[list | None] = mapped_column(JSON)
    spot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # gke | eks | aks | generic
    spot_provider: Mapped[str | None] = mapped_column(String(16))
    priority_class: Mapped[str | None] = mapped_column(String(128))
    min_nodes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_nodes: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    idle_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    grace_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    max_queue_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    # The operator's own estimate (cost showback); never a provider price.
    price_per_hour: Mapped[float | None] = mapped_column(Float)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ComputePoolNode(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "compute_pool_nodes"

    pool_id: Mapped[str] = mapped_column(
        ForeignKey("compute_pools.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    k8s_name: Mapped[str] = mapped_column(String(63), nullable=False, index=True)
    # launching | running | idle | draining | stopped | failed | preempted
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="launching", index=True)
    # The unit of work it was launched for / currently runs (a ``jobs`` row).
    job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    reason: Mapped[str | None] = mapped_column(String(300))
    spot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cpu: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    memory_gb: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gpu_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    launched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_busy_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectComputeQuota(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "project_compute_quotas"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # low | normal | high
    priority: Mapped[str] = mapped_column(String(8), nullable=False, default="normal")
    max_cpu: Mapped[float | None] = mapped_column(Float)
    max_memory_gb: Mapped[float | None] = mapped_column(Float)
    max_gpus: Mapped[int | None] = mapped_column(Integer)
    max_concurrent_jobs: Mapped[int | None] = mapped_column(Integer)
    trial_cpu: Mapped[int | None] = mapped_column(Integer)
    trial_memory_gb: Mapped[float | None] = mapped_column(Float)
    max_concurrent_trials: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
