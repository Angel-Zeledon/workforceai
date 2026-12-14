"""Tables added by the feature platform (own namespace, additive migration).

- ``FeatureStreamIngest``: a stream consumer that pushes feature rows into one feature view's
  online store (same broker kinds and leases as the serving stream consumers);
- ``FeatureTransform``: a named set of request-time (on-demand) formulas;
- ``DeploymentFeatureTransform``: which transform sets a deployment applies, in order.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class FeatureStreamIngest(UUIDMixin, TimestampMixin, Base):
    """Reads feature rows from a stream / topic and upserts them into a feature view's online store."""

    __tablename__ = "feature_stream_ingests"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    feature_view_id: Mapped[str] = mapped_column(
        ForeignKey("feature_views.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # platform | redis_streams | kafka
    # Non-secret settings: input, group, start, max_batch, max_per_second, hosts, security_protocol, username.
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    secret: Mapped[str | None] = mapped_column(Text)
    # A validation suite whose row-level rules judge every incoming row (rows that fail are quarantined).
    suite_id: Mapped[str | None] = mapped_column(String(36))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(8), default="stopped", nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_messages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Newest rejections ``[{"at", "code", "message"}]`` (at most 20).
    recent_rejects: Mapped[list | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class FeatureTransform(UUIDMixin, TimestampMixin, Base):
    """A named set of formulas evaluated at request time over the request row (and looked-up features)."""

    __tablename__ = "feature_transforms"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_feature_transform_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # ``[{"name", "dtype"}]``: the fields the formulas may read (request fields or looked-up features).
    inputs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # ``[{"name", "expr", "dtype", "description"}]``, evaluated in order (a formula may read earlier outputs).
    outputs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DeploymentFeatureTransform(UUIDMixin, TimestampMixin, Base):
    """A transform set a deployment applies at prediction time (after its feature lookups)."""

    __tablename__ = "deployment_feature_transforms"
    __table_args__ = (
        UniqueConstraint("deployment_id", "transform_id", name="uq_deployment_feature_transform"),
    )

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    transform_id: Mapped[str] = mapped_column(
        ForeignKey("feature_transforms.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
