"""Tables of the deploy-targets feature (own namespace, additive migration ``b715b3d3e5b2``).

- ``deploy_targets``: a connection (kind + non-secret settings + sealed credentials).
- ``target_deployments``: one model (or LLM) deployed to one target; what is wanted
  (resources, autoscaling) and what was last seen there (state, URL, per-revision replicas).
- ``target_revisions``: every apply of a target deployment, with the exact spec that was applied
  and the share of traffic it receives. Rolling back re-applies a stored spec; nothing is mutated.
- ``gpu_pools``: a named group of GPU nodes with a GPU capacity the serving runtimes and target
  deployments draw from.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin

TARGET_KINDS = ("kubernetes", "sagemaker", "azureml", "vertex", "cloudrun")


class DeployTarget(UUIDMixin, TimestampMixin, Base):
    """A connection to a platform that runs containers for the customer."""

    __tablename__ = "deploy_targets"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_deploy_targets_ws_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    # kubernetes | sagemaker | azureml | vertex | cloudrun
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # Non-secret settings (region, namespace, project, resource group, ...).
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Fernet-encrypted JSON of the credentials; ``None`` = ambient credentials of the server.
    secret: Mapped[str | None] = mapped_column(Text)
    # unknown | ok | error (last connection test)
    status: Mapped[str] = mapped_column(String(8), default="unknown", nullable=False)
    status_detail: Mapped[str | None] = mapped_column(String(300))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TargetDeployment(UUIDMixin, TimestampMixin, Base):
    """One model deployed to one target."""

    __tablename__ = "target_deployments"
    __table_args__ = (UniqueConstraint("target_id", "name", name="uq_target_deployments_target_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_id: Mapped[str] = mapped_column(
        ForeignKey("deploy_targets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Resource name on the target (DNS-1123 label).
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    # kit (the deployment kit's scikit-learn app) | vllm (an LLM) | image (any container)
    engine: Mapped[str] = mapped_column(String(8), default="kit", nullable=False)
    # pending | deploying | ready | degraded | failed | deleting
    state: Mapped[str] = mapped_column(String(10), default="pending", nullable=False, index=True)
    state_detail: Mapped[str | None] = mapped_column(String(500))
    endpoint_url: Mapped[str | None] = mapped_column(String(1024))
    # Identifiers on the target (endpoint name, ARN, resource group ...).
    remote: Mapped[dict | None] = mapped_column(JSON)
    # {min_replicas, max_replicas, metric (cpu|rps|concurrency|gpu|none), target, scale_to_zero}
    autoscale: Mapped[dict] = mapped_column(JSON, nullable=False)
    # {cpu, memory_mb, gpu_count, gpu_type, instance_type}
    resources: Mapped[dict] = mapped_column(JSON, nullable=False)
    gpu_pool_id: Mapped[str | None] = mapped_column(
        ForeignKey("gpu_pools.id", ondelete="SET NULL"), index=True
    )
    # The model currently wanted at 100 % (or the newest revision of a canary).
    current_revision_id: Mapped[str | None] = mapped_column(String(36))
    # Monitoring registration for the predictions of this deployment (external deployment id).
    external_deployment_id: Mapped[str | None] = mapped_column(String(36))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TargetRevision(UUIDMixin, TimestampMixin, Base):
    """Every apply of a target deployment: the spec, and its share of traffic."""

    __tablename__ = "target_revisions"
    __table_args__ = (UniqueConstraint("target_deployment_id", "seq", name="uq_target_revisions_seq"),)

    target_deployment_id: Mapped[str] = mapped_column(
        ForeignKey("target_deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    # Plain ids (not foreign keys): the history stays when a model is deleted.
    pipeline_id: Mapped[str | None] = mapped_column(String(36))
    registered_model_version_id: Mapped[str | None] = mapped_column(String(36))
    trial_id: Mapped[str | None] = mapped_column(String(36))
    label: Mapped[str | None] = mapped_column(String(160))
    # The exact RevisionSpec that was applied (image, env, args, resources).
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    percent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # live | retired | failed
    state: Mapped[str] = mapped_column(String(8), default="live", nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GpuPool(UUIDMixin, TimestampMixin, Base):
    """A named group of GPU nodes; runtimes and target deployments draw GPUs from it."""

    __tablename__ = "gpu_pools"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_gpu_pools_ws_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    # Free text shown to people (``nvidia-a100``, ``nvidia-l4``).
    accelerator: Mapped[str] = mapped_column(String(40), nullable=False)
    gpu_capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Kubernetes node selector the pods of this pool carry.
    node_selector: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


__all__ = ["TARGET_KINDS", "DeployTarget", "GpuPool", "TargetDeployment", "TargetRevision"]
