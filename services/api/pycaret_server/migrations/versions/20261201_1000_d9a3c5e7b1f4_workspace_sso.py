"""Workspace SSO (OIDC) configs; user_identities.provider widened.

Revision ID: d9a3c5e7b1f4
Revises: c5f1a8d3e7b9
Create Date: 2026-12-01 10:00:00.000000+00:00

Downgrade drops the table and narrows the column back (identities with a
longer provider value are removed first, they cannot exist without SSO).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d9a3c5e7b1f4"
down_revision = "c5f1a8d3e7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_sso_configs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("issuer", sa.String(length=512), nullable=False),
        sa.Column("client_id", sa.String(length=256), nullable=False),
        sa.Column("client_secret_enc", sa.Text(), nullable=False),
        sa.Column("allowed_domains", sa.JSON(), nullable=False),
        sa.Column("default_role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("enforce_sso", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_workspace_sso_configs_workspace_id",
        "workspace_sso_configs",
        ["workspace_id"],
        unique=True,
    )
    with op.batch_alter_table("user_identities") as batch:
        batch.alter_column(
            "provider", existing_type=sa.String(length=32), type_=sa.String(length=64)
        )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM user_identities WHERE provider LIKE 'oidc:%'"))
    with op.batch_alter_table("user_identities") as batch:
        batch.alter_column(
            "provider", existing_type=sa.String(length=64), type_=sa.String(length=32)
        )
    op.drop_index("ix_workspace_sso_configs_workspace_id", table_name="workspace_sso_configs")
    op.drop_table("workspace_sso_configs")
