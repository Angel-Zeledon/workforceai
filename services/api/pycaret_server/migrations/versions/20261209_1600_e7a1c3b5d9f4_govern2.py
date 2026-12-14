"""Registry and governance closeout (WAVE14-GOVERN2).

Adds ``model_transfers``, ``transfer_trusted_keys``, ``registry_ci_links``,
``catalog_connections`` and ``audit_sinks``; ``comments`` may now belong to a registered
model or a deployment (``project_id`` becomes nullable, ``workspace_id`` is added and
filled for the existing rows). Reversible.

Revision ID: e7a1c3b5d9f4
Revises: 9c4e1a7b2d65
Create Date: 2026-12-09 16:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7a1c3b5d9f4"
down_revision = "9c4e1a7b2d65"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _ws() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(length=36),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )


def _user(name: str = "created_by") -> sa.Column:
    return sa.Column(name, sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"))


def upgrade() -> None:
    op.create_table(
        "model_transfers",
        *_base(),
        _ws(),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("peer_kind", sa.String(length=16), nullable=False),
        sa.Column("peer_key_id", sa.String(length=16)),
        sa.Column("peer_workspace_id", sa.String(length=36)),
        sa.Column("peer_model_id", sa.String(length=36)),
        sa.Column("peer_version_id", sa.String(length=36)),
        sa.Column("peer_model_name", sa.String(length=128)),
        sa.Column("peer_version", sa.Integer()),
        sa.Column("local_model_id", sa.String(length=36)),
        sa.Column("local_version_id", sa.String(length=36)),
        sa.Column("bundle_sha256", sa.String(length=64)),
        sa.Column("size_bytes", sa.BigInteger()),
        sa.Column("signature_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("validation", sa.String(length=16), nullable=False, server_default="none"),
        sa.Column("note", sa.String(length=500)),
        _user(),
    )
    op.create_index("ix_model_transfers_workspace_id", "model_transfers", ["workspace_id"])
    op.create_index("ix_model_transfers_peer_workspace_id", "model_transfers", ["peer_workspace_id"])
    op.create_index("ix_model_transfers_local_model_id", "model_transfers", ["local_model_id"])
    op.create_index("ix_model_transfers_local_version_id", "model_transfers", ["local_version_id"])

    op.create_table(
        "transfer_trusted_keys",
        *_base(),
        _ws(),
        sa.Column("key_id", sa.String(length=16), nullable=False),
        sa.Column("public_key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        _user(),
        sa.UniqueConstraint("workspace_id", "key_id", name="uq_transfer_trusted_key"),
    )
    op.create_index("ix_transfer_trusted_keys_workspace_id", "transfer_trusted_keys", ["workspace_id"])

    op.create_table(
        "registry_ci_links",
        *_base(),
        _ws(),
        sa.Column(
            "registered_model_id",
            sa.String(length=36),
            sa.ForeignKey("registered_models.id", ondelete="CASCADE"),
        ),
        sa.Column(
            "git_repository_id",
            sa.String(length=36),
            sa.ForeignKey("git_repositories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("context", sa.String(length=120), nullable=False),
        sa.Column("events", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_at", sa.DateTime(timezone=True)),
        sa.Column("last_state", sa.String(length=16)),
        sa.Column("last_sha", sa.String(length=64)),
        sa.Column("last_error", sa.String(length=500)),
        _user(),
    )
    op.create_index("ix_registry_ci_links_workspace_id", "registry_ci_links", ["workspace_id"])
    op.create_index("ix_registry_ci_links_registered_model_id", "registry_ci_links", ["registered_model_id"])
    op.create_index("ix_registry_ci_links_git_repository_id", "registry_ci_links", ["git_repository_id"])

    op.create_table(
        "catalog_connections",
        *_base(),
        _ws(),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("secret_encrypted", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("last_error", sa.String(length=500)),
        sa.Column("last_summary", sa.JSON()),
        _user(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_catalog_connection_name"),
    )
    op.create_index("ix_catalog_connections_workspace_id", "catalog_connections", ["workspace_id"])

    op.create_table(
        "audit_sinks",
        *_base(),
        _ws(),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("secret_encrypted", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cursor_at", sa.DateTime(timezone=True)),
        sa.Column("cursor_id", sa.String(length=36)),
        sa.Column("last_ship_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("last_error", sa.String(length=500)),
        sa.Column("shipped_total", sa.BigInteger(), nullable=False, server_default="0"),
        _user(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_audit_sink_name"),
    )
    op.create_index("ix_audit_sinks_workspace_id", "audit_sinks", ["workspace_id"])

    with op.batch_alter_table("comments") as batch:
        batch.add_column(sa.Column("workspace_id", sa.String(length=36), nullable=True))
        batch.alter_column("project_id", existing_type=sa.String(length=36), nullable=True)
        batch.create_index("ix_comments_workspace_id", ["workspace_id"])
        batch.create_foreign_key(
            "fk_comments_workspace_id", "workspaces", ["workspace_id"], ["id"], ondelete="CASCADE"
        )
    op.execute(
        "UPDATE comments SET workspace_id = (SELECT p.workspace_id FROM projects p "
        "WHERE p.id = comments.project_id)"
    )


def downgrade() -> None:
    # Threads on models and deployments have no project: they cannot stay.
    op.execute("DELETE FROM comments WHERE project_id IS NULL")
    with op.batch_alter_table("comments") as batch:
        batch.drop_constraint("fk_comments_workspace_id", type_="foreignkey")
        batch.drop_index("ix_comments_workspace_id")
        batch.alter_column("project_id", existing_type=sa.String(length=36), nullable=False)
        batch.drop_column("workspace_id")
    op.drop_table("audit_sinks")
    op.drop_table("catalog_connections")
    op.drop_table("registry_ci_links")
    op.drop_table("transfer_trusted_keys")
    op.drop_table("model_transfers")
