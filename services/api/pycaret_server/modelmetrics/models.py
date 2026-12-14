"""Tables of the model-breadth features (own namespace, additive migration)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class ModelMetric(UUIDMixin, TimestampMixin, Base):
    """A custom metric of a workspace: a safe expression, or a Python function that runs only on an agent."""

    __tablename__ = "model_metrics"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_model_metric_name"),)

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))
    kind: Mapped[str] = mapped_column(String(12), nullable=False)  # expression | python
    task: Mapped[str] = mapped_column(String(16), nullable=False, default="any")  # classification|regression|any
    expression: Mapped[str | None] = mapped_column(String(320))
    entrypoint: Mapped[str | None] = mapped_column(String(200))  # "module:function" (python kind)
    environment_id: Mapped[str | None] = mapped_column(String(36))
    greater_is_better: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    target: Mapped[str] = mapped_column(String(8), nullable=False, default="pred")  # pred | proba
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_check: Mapped[dict | None] = mapped_column(JSON)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)


class ByoEstimator(UUIDMixin, TimestampMixin, Base):
    """A scikit-learn compatible class the user brings; imported only on a compute agent."""

    __tablename__ = "byo_estimators"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_byo_estimator_name"),)

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(400))
    task: Mapped[str] = mapped_column(String(16), nullable=False)  # classification | regression
    entrypoint: Mapped[str] = mapped_column(String(200), nullable=False)  # "package.module:ClassName"
    environment_id: Mapped[str | None] = mapped_column(String(36))
    package_id: Mapped[str | None] = mapped_column(String(36))
    default_params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    tune_grid: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    last_check: Mapped[dict | None] = mapped_column(JSON)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)


class VisionFinetune(UUIDMixin, TimestampMixin, Base):
    """A fine-tuning of an image classifier or object detector; the training runs as a dltrain job."""

    __tablename__ = "vision_finetunes"

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    task: Mapped[str] = mapped_column(String(16), nullable=False)  # classification | detection
    base_model: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued", index=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    training_job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    progress: Mapped[list | None] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)


class FairnessMitigation(UUIDMixin, TimestampMixin, Base):
    """A bias mitigation applied to a model: before and after, and the model it produced."""

    __tablename__ = "fairness_mitigations"

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    trial_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    new_trial_id: Mapped[str | None] = mapped_column(String(36), index=True)
    method: Mapped[str] = mapped_column(String(24), nullable=False)  # reweighing | threshold_optimizer
    criterion: Mapped[str | None] = mapped_column(String(24))
    attribute: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
