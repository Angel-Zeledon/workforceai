"""Tables of the catalog (own namespace, additive migration ``7141635a6d88``)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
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


class CatalogAsset(UUIDMixin, TimestampMixin, Base):
    """What people say about one dataset: who owns it, how it is labelled, whether it is trusted."""

    __tablename__ = "catalog_assets"
    __table_args__ = (UniqueConstraint("data_source_id", name="uq_catalog_asset_source"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    steward_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    #: ``none`` | ``certified`` | ``deprecated``
    certification: Mapped[str] = mapped_column(String(12), nullable=False, default="none")
    certified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    certified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    certification_note: Mapped[str | None] = mapped_column(String(500))
    deprecated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deprecation_note: Mapped[str | None] = mapped_column(String(500))
    #: The dataset to use instead of a deprecated one (a ``data_sources.id`` of the workspace).
    replaced_by_id: Mapped[str | None] = mapped_column(String(36))
    #: The ``Dataset`` version whose columns the column rows reflect.
    synced_dataset_id: Mapped[str | None] = mapped_column(String(36))
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CatalogColumn(UUIDMixin, TimestampMixin, Base):
    """One column of a dataset: what it means and how sensitive it is (searchable)."""

    __tablename__ = "catalog_columns"
    __table_args__ = (
        UniqueConstraint("data_source_id", "name", name="uq_catalog_column"),
        Index("ix_catalog_columns_ws_name", "workspace_id", "name"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The dataset's name when the row was last synced (a search hit reads ``orders.email``).
    asset_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    dtype: Mapped[str | None] = mapped_column(String(64))
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    #: One of ``sensitivity.CLASSES`` or ``None`` (not classified yet).
    sensitivity: Mapped[str | None] = mapped_column(String(12))
    #: ``manual`` (a person chose it), ``rule`` or ``llm`` (a suggestion a person accepted).
    sensitivity_source: Mapped[str | None] = mapped_column(String(8))
    #: ``False`` once the column left the latest version (kept so its notes are not lost).
    present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class GlossaryTerm(UUIDMixin, TimestampMixin, Base):
    """A business word with one agreed meaning, linked to columns, datasets and metrics."""

    __tablename__ = "catalog_glossary_terms"
    __table_args__ = (UniqueConstraint("workspace_id", "name_key", name="uq_glossary_term_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    #: Lower-cased, trimmed name: two terms differ by more than letter case.
    name_key: Mapped[str] = mapped_column(String(128), nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    synonyms: Mapped[list[str] | None] = mapped_column(JSON)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    #: ``draft`` | ``approved``
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CatalogView(UUIDMixin, Base):
    """How often a person opened a dataset page in the catalog on one day (usage statistics)."""

    __tablename__ = "catalog_views"
    __table_args__ = (UniqueConstraint("data_source_id", "user_id", "day", name="uq_catalog_view_day"),)

    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

