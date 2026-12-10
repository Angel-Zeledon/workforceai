"""Tables of the registry / governance closeout (own namespace, additive migration)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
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


class ModelTransfer(UUIDMixin, TimestampMixin, Base):
    """One model version that left or entered a workspace (a copy, an export, an import).

    Rows are the cross-workspace lineage: ``direction`` is ``export`` (a bundle was made),
    ``copy`` (copied into another workspace of this installation, recorded on the source
    side) or ``import`` (the version exists here because of a bundle or a copy).
    """

    __tablename__ = "model_transfers"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    # ``workspace`` (same installation) | ``installation`` (another one, by signing key).
    peer_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    peer_key_id: Mapped[str | None] = mapped_column(String(16))
    peer_workspace_id: Mapped[str | None] = mapped_column(String(36), index=True)
    peer_model_id: Mapped[str | None] = mapped_column(String(36))
    peer_version_id: Mapped[str | None] = mapped_column(String(36))
    peer_model_name: Mapped[str | None] = mapped_column(String(128))
    peer_version: Mapped[int | None] = mapped_column(Integer)
    local_model_id: Mapped[str | None] = mapped_column(String(36), index=True)
    local_version_id: Mapped[str | None] = mapped_column(String(36), index=True)
    bundle_sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    signature_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # ``none`` | ``requested`` (a validation request is open) | ``approved`` (already validated here).
    validation: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TransferTrustedKey(UUIDMixin, TimestampMixin, Base):
    """A public key of another installation whose signed bundles this workspace accepts."""

    __tablename__ = "transfer_trusted_keys"
    __table_args__ = (UniqueConstraint("workspace_id", "key_id", name="uq_transfer_trusted_key"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    public_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RegistryCiLink(UUIDMixin, TimestampMixin, Base):
    """Report registry events as a commit status of a Git repository (GitHub)."""

    __tablename__ = "registry_ci_links"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # ``None``: every registered model of the workspace.
    registered_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_models.id", ondelete="CASCADE"), index=True
    )
    git_repository_id: Mapped[str] = mapped_column(
        ForeignKey("git_repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    context: Mapped[str] = mapped_column(String(120), nullable=False)
    events: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_state: Mapped[str | None] = mapped_column(String(16))
    last_sha: Mapped[str | None] = mapped_column(String(64))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CatalogConnection(UUIDMixin, TimestampMixin, Base):
    """An external data catalog (Unity Catalog, Microsoft Purview) the workspace publishes to."""

    __tablename__ = "catalog_connections"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_catalog_connection_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_summary: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AuditSink(UUIDMixin, TimestampMixin, Base):
    """A destination the audit log of a workspace is streamed to (syslog, HTTP JSON, S3 Object Lock)."""

    __tablename__ = "audit_sinks"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_audit_sink_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Everything up to (cursor_at, cursor_id) was delivered: the stream resumes after it.
    cursor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cursor_id: Mapped[str | None] = mapped_column(String(36))
    last_ship_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(String(500))
    shipped_total: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
