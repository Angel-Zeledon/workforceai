"""Tables of bi-depth: dashboard templates (a dashboard spec kept to start new dashboards from)."""

from __future__ import annotations

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class DashboardTemplate(UUIDMixin, TimestampMixin, Base):
    """A workspace's saved template. ``spec`` has ``"$data"`` where the data source goes."""

    __tablename__ = "dashboard_templates"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_dashboard_template_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
