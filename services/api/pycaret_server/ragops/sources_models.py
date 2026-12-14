"""Tables of the RAG document sources (own namespace, additive migration).

A source feeds one pipeline from outside: an object-storage prefix, a web site or sitemap, or a
REST endpoint. ``RagSourceItem`` remembers what each synced document looked like (its change
token and content hash) so the next sync only touches what changed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class RagSource(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "ragops_sources"
    __table_args__ = (UniqueConstraint("pipeline_id", "name", name="uq_ragops_source_name"),)

    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    pipeline_id: Mapped[str] = mapped_column(ForeignKey("ragops_pipelines.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    #: ``s3`` | ``gcs`` | ``azure_blob`` | ``web`` | ``sitemap`` | ``rest``
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    #: Validated per kind (see ``ragops.sources``). Never holds a credential.
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    #: Object storage: the workspace connection that names the bucket (its secret carries the keys).
    connection_id: Mapped[str | None] = mapped_column(ForeignKey("connections.id", ondelete="SET NULL"))
    #: Web / REST: a workspace secret sent as a bearer token or header (see config ``auth``).
    secret_id: Mapped[str | None] = mapped_column(ForeignKey("secrets.id", ondelete="SET NULL"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: Minutes between scheduled syncs; ``None`` = manual only.
    schedule_minutes: Mapped[int | None] = mapped_column(Integer)
    #: ``idle`` | ``running`` | ``ok`` | ``partial`` | ``failed``
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="idle")
    last_error: Mapped[str | None] = mapped_column(String(64))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RagSourceItem(UUIDMixin, Base):
    """One document of a source as of the last sync."""

    __tablename__ = "ragops_source_items"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_ragops_source_item"),
        Index("ix_ragops_source_items_doc", "document_id"),
    )

    source_id: Mapped[str] = mapped_column(ForeignKey("ragops_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(1000), nullable=False)
    #: Cheap change token from the source (etag, modified time, size); ``None`` = unknown.
    change_token: Mapped[str | None] = mapped_column(String(200))
    content_sha: Mapped[str | None] = mapped_column(String(64))
    document_id: Mapped[str | None] = mapped_column(ForeignKey("ragops_documents.id", ondelete="SET NULL"))
    #: ``ok`` | ``skipped`` | ``failed`` (with the code the last time it was tried)
    state: Mapped[str] = mapped_column(String(8), nullable=False, default="ok")
    error_code: Mapped[str | None] = mapped_column(String(64))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RagSourceRun(UUIDMixin, Base):
    """History of the syncs of a source (counts only, never text)."""

    __tablename__ = "ragops_source_runs"
    __table_args__ = (Index("ix_ragops_source_runs_src", "source_id", "started_at"),)

    source_id: Mapped[str] = mapped_column(ForeignKey("ragops_sources.id", ondelete="CASCADE"), nullable=False)
    #: ``manual`` | ``schedule``
    trigger: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    #: ``running`` | ``ok`` | ``partial`` | ``failed``
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="running")
    seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unchanged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    removed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: ``[{"id": ..., "code": ...}]`` of the first failures (bounded).
    errors: Mapped[list[Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
