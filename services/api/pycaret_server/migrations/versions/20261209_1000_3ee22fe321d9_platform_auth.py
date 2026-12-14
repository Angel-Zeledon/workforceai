"""Enterprise platform: custom roles, group mappings, security policy, SAML, SCIM, 2FA.

Revision ID: 3ee22fe321d9
Revises: f7d2b4a6c8e1
Create Date: 2026-12-09 10:00:00.000000+00:00

Additive only: new tables, ``workspace_members.custom_role_id`` and
``sessions.mfa`` / ``sessions.auth_method``. Downgrade drops them all
(custom role assignments and enrolled second factors are lost).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "3ee22fe321d9"
down_revision = "f7d2b4a6c8e1"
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


def _user(name: str = "user_id", *, nullable: bool = False, ondelete: str = "CASCADE") -> sa.Column:
    return sa.Column(
        name, sa.String(length=36), sa.ForeignKey("users.id", ondelete=ondelete), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "workspace_roles",
        *_base(),
        _ws(),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=True),
        sa.Column("base_role", sa.String(length=32), nullable=False),
        sa.Column("permissions", sa.JSON(), nullable=False),
        _user("created_by", nullable=True, ondelete="SET NULL"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_workspace_role_name"),
    )
    op.create_index("ix_workspace_roles_workspace_id", "workspace_roles", ["workspace_id"])

    op.create_table(
        "workspace_group_mappings",
        *_base(),
        _ws(),
        sa.Column("group_name", sa.String(length=256), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column(
            "custom_role_id",
            sa.String(length=36),
            sa.ForeignKey("workspace_roles.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.UniqueConstraint("workspace_id", "group_name", name="uq_workspace_group_mapping"),
    )
    op.create_index(
        "ix_workspace_group_mappings_workspace_id", "workspace_group_mappings", ["workspace_id"]
    )

    op.create_table(
        "workspace_security_policies",
        *_base(),
        _ws(),
        sa.Column("require_mfa", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sso_satisfies_mfa", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("group_role_sync", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_workspace_security_policies_workspace_id",
        "workspace_security_policies",
        ["workspace_id"],
        unique=True,
    )

    op.create_table(
        "workspace_saml_configs",
        *_base(),
        _ws(),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("idp_entity_id", sa.String(length=512), nullable=False),
        sa.Column("idp_sso_url", sa.String(length=1024), nullable=False),
        sa.Column("idp_certs", sa.JSON(), nullable=False),
        sa.Column("sp_private_key_enc", sa.Text(), nullable=False),
        sa.Column("sp_cert_pem", sa.Text(), nullable=False),
        sa.Column("allowed_domains", sa.JSON(), nullable=False),
        sa.Column("default_role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("enforce_sso", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allow_idp_initiated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("email_attribute", sa.String(length=256), nullable=True),
        sa.Column("name_attribute", sa.String(length=256), nullable=True),
        sa.Column("groups_attribute", sa.String(length=256), nullable=True),
        sa.Column("idp_slo_url", sa.String(length=1024), nullable=True),
        sa.Column("sign_requests", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index(
        "ix_workspace_saml_configs_workspace_id",
        "workspace_saml_configs",
        ["workspace_id"],
        unique=True,
    )

    op.create_table(
        "saml_login_sessions",
        *_base(),
        sa.Column(
            "session_id",
            sa.String(length=36),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _ws(),
        sa.Column("name_id", sa.String(length=512), nullable=False),
        sa.Column("name_id_format", sa.String(length=256), nullable=True),
        sa.Column("session_index", sa.String(length=256), nullable=True),
    )
    op.create_index("ix_saml_login_sessions_session_id", "saml_login_sessions", ["session_id"])
    op.create_index("ix_saml_login_sessions_workspace_id", "saml_login_sessions", ["workspace_id"])

    op.create_table(
        "saml_replay_cache",
        *_base(),
        sa.Column("assertion_key", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_saml_replay_cache_expires_at", "saml_replay_cache", ["expires_at"])

    op.create_table(
        "workspace_scim_tokens",
        *_base(),
        _ws(),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        _user("created_by", nullable=True, ondelete="SET NULL"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_workspace_scim_tokens_workspace_id", "workspace_scim_tokens", ["workspace_id"]
    )
    op.create_index(
        "ix_workspace_scim_tokens_token_hash", "workspace_scim_tokens", ["token_hash"], unique=True
    )

    op.create_table(
        "scim_groups",
        *_base(),
        _ws(),
        sa.Column("display_name", sa.String(length=256), nullable=False),
        sa.Column("external_id", sa.String(length=256), nullable=True),
        sa.UniqueConstraint("workspace_id", "display_name", name="uq_scim_group_name"),
    )
    op.create_index("ix_scim_groups_workspace_id", "scim_groups", ["workspace_id"])

    op.create_table(
        "scim_group_members",
        *_base(),
        sa.Column(
            "group_id",
            sa.String(length=36),
            sa.ForeignKey("scim_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _user(),
        sa.UniqueConstraint("group_id", "user_id", name="uq_scim_group_member"),
    )
    op.create_index("ix_scim_group_members_group_id", "scim_group_members", ["group_id"])
    op.create_index("ix_scim_group_members_user_id", "scim_group_members", ["user_id"])

    op.create_table(
        "user_mfa_factors",
        *_base(),
        _user(),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("secret_enc", sa.Text(), nullable=True),
        sa.Column("last_step", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("credential_id", sa.String(length=512), nullable=True, unique=True),
        sa.Column("public_key", sa.Text(), nullable=True),
        sa.Column("sign_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("passkey", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_user_mfa_factors_user_id", "user_mfa_factors", ["user_id"])

    op.create_table(
        "user_recovery_codes",
        *_base(),
        _user(),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_user_recovery_codes_user_id", "user_recovery_codes", ["user_id"])
    op.create_index("ix_user_recovery_codes_code_hash", "user_recovery_codes", ["code_hash"])

    with op.batch_alter_table("workspace_members") as batch:
        batch.add_column(sa.Column("custom_role_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_workspace_members_custom_role_id",
            "workspace_roles",
            ["custom_role_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_workspace_members_custom_role_id", ["custom_role_id"])
    with op.batch_alter_table("sessions") as batch:
        batch.add_column(
            sa.Column("mfa", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("auth_method", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sessions") as batch:
        batch.drop_column("auth_method")
        batch.drop_column("mfa")
    with op.batch_alter_table("workspace_members") as batch:
        batch.drop_index("ix_workspace_members_custom_role_id")
        batch.drop_constraint("fk_workspace_members_custom_role_id", type_="foreignkey")
        batch.drop_column("custom_role_id")
    op.drop_table("user_recovery_codes")
    op.drop_table("user_mfa_factors")
    op.drop_table("scim_group_members")
    op.drop_table("scim_groups")
    op.drop_table("workspace_scim_tokens")
    op.drop_table("saml_replay_cache")
    op.drop_table("saml_login_sessions")
    op.drop_table("workspace_saml_configs")
    op.drop_table("workspace_security_policies")
    op.drop_table("workspace_group_mappings")
    op.drop_table("workspace_roles")
