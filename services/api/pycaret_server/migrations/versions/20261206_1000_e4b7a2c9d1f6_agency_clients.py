"""Agency mode: clients, the agency profile, client view links, projects.client_id.

Revision ID: e4b7a2c9d1f6
Revises: c5f1a8d3e7b9
Create Date: 2026-12-06 10:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e4b7a2c9d1f6"
down_revision = "c5f1a8d3e7b9"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "clients",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("contact_name", sa.String(length=120)),
        sa.Column("contact_email", sa.String(length=254)),
        sa.Column("brand_color", sa.String(length=7)),
        sa.Column("logo", sa.LargeBinary()),
        sa.Column("logo_type", sa.String(length=16)),
        sa.Column("logo_etag", sa.String(length=32)),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.UniqueConstraint("workspace_id", "name", name="uq_client_name"),
    )
    op.create_index("ix_clients_workspace_id", "clients", ["workspace_id"])

    op.create_table(
        "agency_profiles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=80)),
        sa.Column("logo", sa.LargeBinary()),
        sa.Column("logo_type", sa.String(length=16)),
        sa.Column("logo_etag", sa.String(length=32)),
        sa.Column("show_prepared_by", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_agency_profiles_workspace_id", "agency_profiles", ["workspace_id"], unique=True
    )

    op.create_table(
        "client_links",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "client_id",
            sa.String(length=36),
            sa.ForeignKey("clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("last_viewed_at", sa.DateTime(timezone=True)),
        sa.Column("view_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_client_links_workspace_id", "client_links", ["workspace_id"])
    op.create_index("ix_client_links_client_id", "client_links", ["client_id"])
    op.create_index("ix_client_links_token_hash", "client_links", ["token_hash"], unique=True)

    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("client_id", sa.String(length=36)))
        batch.create_foreign_key(
            "fk_projects_client_id", "clients", ["client_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_projects_client_id", ["client_id"])


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_index("ix_projects_client_id")
        batch.drop_constraint("fk_projects_client_id", type_="foreignkey")
        batch.drop_column("client_id")
    op.drop_index("ix_client_links_token_hash", table_name="client_links")
    op.drop_index("ix_client_links_client_id", table_name="client_links")
    op.drop_index("ix_client_links_workspace_id", table_name="client_links")
    op.drop_table("client_links")
    op.drop_index("ix_agency_profiles_workspace_id", table_name="agency_profiles")
    op.drop_table("agency_profiles")
    op.drop_index("ix_clients_workspace_id", table_name="clients")
    op.drop_table("clients")
