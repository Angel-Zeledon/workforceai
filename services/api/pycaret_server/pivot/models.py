"""Table of saved pivots (specs only: results are always recomputed from the data)."""

from __future__ import annotations

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class SavedPivot(UUIDMixin, TimestampMixin, Base):
    """A named pivot spec on one data source of a workspace."""

    __tablename__ = "saved_pivots"
    __table_args__ = (
        UniqueConstraint("workspace_id", "data_source_id", "name", name="uq_saved_pivot_name"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
