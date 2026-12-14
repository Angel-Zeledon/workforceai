"""Resource-level permissions: access groups, per-resource visibility / owner, grants.

Revision ID: 2cdeb324ffd5
Revises: 0400a4b39118
Create Date: 2026-12-14 14:00:00.000000+00:00

Existing resources get no row: with no ACL a resource behaves as before (the whole workspace, by role).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "2cdeb324ffd5"
down_revision = "0400a4b39118"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(table: str, ondelete: str) -> sa.ForeignKey:
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "perm_groups",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces", "CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("created_by", sa.String(36), _fk("users", "SET NULL")),
        sa.UniqueConstraint("workspace_id", "name", name="uq_perm_group_name"),
    )
    op.create_index("ix_perm_groups_workspace_id", "perm_groups", ["workspace_id"])
    op.create_table(
        "perm_group_members",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("group_id", sa.String(36), _fk("perm_groups", "CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), _fk("users", "CASCADE"), nullable=False),
        sa.UniqueConstraint("group_id", "user_id", name="uq_perm_group_member"),
    )
    op.create_index("ix_perm_group_members_group_id", "perm_group_members", ["group_id"])
    op.create_index("ix_perm_group_members_user_id", "perm_group_members", ["user_id"])
    op.create_table(
        "resource_acls",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces", "CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("resource_id", sa.String(36), nullable=False),
        sa.Column("visibility", sa.String(12), nullable=False),
        sa.Column("owner_id", sa.String(36), _fk("users", "SET NULL")),
        sa.UniqueConstraint("kind", "resource_id", name="uq_resource_acl"),
    )
    op.create_index("ix_resource_acls_workspace_id", "resource_acls", ["workspace_id"])
    op.create_index("ix_resource_acl_ws_kind", "resource_acls", ["workspace_id", "kind", "visibility"])
    op.create_table(
        "resource_grants",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces", "CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("resource_id", sa.String(36), nullable=False),
        sa.Column("principal_type", sa.String(12), nullable=False),
        sa.Column("principal_id", sa.String(36), nullable=False),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("granted_by", sa.String(36), _fk("users", "SET NULL")),
        sa.UniqueConstraint("kind", "resource_id", "principal_type", "principal_id", name="uq_resource_grant"),
    )
    op.create_index("ix_resource_grants_workspace_id", "resource_grants", ["workspace_id"])
    op.create_index("ix_resource_grants_resource_id", "resource_grants", ["resource_id"])
    op.create_index("ix_resource_grant_principal", "resource_grants", ["principal_type", "principal_id"])
    op.create_table(
        "perm_settings",
        sa.Column("id", sa.String(36), primary_key=True),
        *_ts(),
        sa.Column("workspace_id", sa.String(36), _fk("workspaces", "CASCADE"), nullable=False),
        sa.Column("default_visibility", sa.String(12), nullable=False),
        sa.Column("updated_by", sa.String(36), _fk("users", "SET NULL")),
        sa.UniqueConstraint("workspace_id", name="uq_perm_settings_workspace"),
    )
    op.create_index("ix_perm_settings_workspace_id", "perm_settings", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("perm_settings")
    op.drop_table("resource_grants")
    op.drop_table("resource_acls")
    op.drop_table("perm_group_members")
    op.drop_table("perm_groups")
