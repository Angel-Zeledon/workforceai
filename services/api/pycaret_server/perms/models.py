"""Tables of resource-level permissions. Kept out of ``db/models.py`` (see ``db/__init__``)."""

from __future__ import annotations

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin


class PermGroup(UUIDMixin, TimestampMixin, Base):
    """A named set of members of one workspace that grants can name (``Data team``)."""

    __tablename__ = "perm_groups"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_perm_group_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PermGroupMember(UUIDMixin, TimestampMixin, Base):
    """A member of a group. Only counts while the user is still a member of the workspace."""

    __tablename__ = "perm_group_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_perm_group_member"),)

    group_id: Mapped[str] = mapped_column(
        ForeignKey("perm_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


class ResourceAcl(UUIDMixin, TimestampMixin, Base):
    """Visibility and owner of one resource. No row means "the whole workspace, by role"."""

    __tablename__ = "resource_acls"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(36), nullable=False)
    #: ``workspace`` (every member by role) | ``restricted`` (owner, grantees and admins only).
    visibility: Mapped[str] = mapped_column(String(12), nullable=False, default="workspace")
    #: Overrides the row's own creator column once ownership was transferred.
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (
        UniqueConstraint("kind", "resource_id", name="uq_resource_acl"),
        Index("ix_resource_acl_ws_kind", "workspace_id", "kind", "visibility"),
    )


class ResourceGrant(UUIDMixin, TimestampMixin, Base):
    """One user or group allowed on one resource, with a role (viewer | editor | owner)."""

    __tablename__ = "resource_grants"
    __table_args__ = (
        UniqueConstraint("kind", "resource_id", "principal_type", "principal_id", name="uq_resource_grant"),
        Index("ix_resource_grant_principal", "principal_type", "principal_id"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    #: ``user`` | ``group`` (native) | ``idp_group`` (a SCIM group the identity provider keeps)
    principal_type: Mapped[str] = mapped_column(String(12), nullable=False)
    principal_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(8), nullable=False)
    granted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class PermSettings(UUIDMixin, TimestampMixin, Base):
    """Workspace-level defaults of resource sharing (admin only)."""

    __tablename__ = "perm_settings"
    __table_args__ = (UniqueConstraint("workspace_id", name="uq_perm_settings_workspace"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Visibility new dashboards, queries, pivots... start with: ``workspace`` | ``restricted`` (to their creator).
    default_visibility: Mapped[str] = mapped_column(String(12), nullable=False, default="workspace")
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
