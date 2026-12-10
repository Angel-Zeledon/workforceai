"""Enterprise platform tables: custom roles, group mappings, security policy, SAML, SCIM, 2FA.

Kept out of ``models.py`` so parallel feature branches do not collide on it.
See ``.superpowers/.../design-platform.md`` for the design.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin

# --------------------------------------------------------------------- roles


class WorkspaceRole(UUIDMixin, TimestampMixin, Base):
    """A custom role: a named set of permissions on top of a built-in base role.

    Effective permissions are ``permissions`` intersected with the base role's,
    so a custom role only ever narrows; the base role is what the coarse
    checks inside handlers see (``WorkspaceMember.role``).
    """

    __tablename__ = "workspace_roles"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_workspace_role_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512))
    base_role: Mapped[str] = mapped_column(String(32), nullable=False)
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class WorkspaceGroupMapping(UUIDMixin, TimestampMixin, Base):
    """An identity-provider group (SAML / OIDC claim / SCIM group) mapped to a role."""

    __tablename__ = "workspace_group_mappings"
    __table_args__ = (
        UniqueConstraint("workspace_id", "group_name", name="uq_workspace_group_mapping"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_name: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    custom_role_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspace_roles.id", ondelete="CASCADE")
    )


class WorkspaceSecurityPolicy(UUIDMixin, TimestampMixin, Base):
    """Workspace sign-in policy: two-factor requirement and IdP group role sync."""

    __tablename__ = "workspace_security_policies"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    require_mfa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # A sign-in through the workspace's identity provider counts as two-factor
    # (the IdP enforces its own MFA).
    sso_satisfies_mfa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # Roles follow the identity provider's groups (mappings above) on every
    # SSO sign-in and SCIM group change.
    group_role_sync: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


# ---------------------------------------------------------------------- SAML


class WorkspaceSamlConfig(UUIDMixin, TimestampMixin, Base):
    """Per-workspace SAML 2.0 identity provider (one per workspace).

    ``sp_private_key_enc`` is ``crypto.encrypt`` output (the SP key used to
    decrypt encrypted assertions); never returned by the API.
    """

    __tablename__ = "workspace_saml_configs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    idp_entity_id: Mapped[str] = mapped_column(String(512), nullable=False)
    idp_sso_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    idp_certs: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    sp_private_key_enc: Mapped[str] = mapped_column(Text, nullable=False)
    sp_cert_pem: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_domains: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    default_role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="member", server_default="member"
    )
    enforce_sso: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    allow_idp_initiated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    email_attribute: Mapped[str | None] = mapped_column(String(256))
    name_attribute: Mapped[str | None] = mapped_column(String(256))
    groups_attribute: Mapped[str | None] = mapped_column(String(256))
    #: IdP SingleLogoutService (HTTP-Redirect); no single logout without it.
    idp_slo_url: Mapped[str | None] = mapped_column(String(1024))
    #: Sign AuthnRequests and logout messages with the SP key (RSA-SHA256).
    sign_requests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class SamlLoginSession(UUIDMixin, TimestampMixin, Base):
    """The IdP's NameID + SessionIndex of a SAML sign-in, for single logout.

    One row per refresh-token session started through SAML. An IdP
    LogoutRequest revokes the sessions it names; our own logout sends the
    IdP a LogoutRequest built from this row.
    """

    __tablename__ = "saml_login_sessions"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name_id: Mapped[str] = mapped_column(String(512), nullable=False)
    name_id_format: Mapped[str | None] = mapped_column(String(256))
    session_index: Mapped[str | None] = mapped_column(String(256))


class SamlReplay(UUIDMixin, TimestampMixin, Base):
    """Assertion ids already consumed; the unique key refuses a replay on any replica."""

    __tablename__ = "saml_replay_cache"

    assertion_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


# ---------------------------------------------------------------------- SCIM


class ScimToken(UUIDMixin, TimestampMixin, Base):
    """Bearer token an identity provider uses to provision one workspace."""

    __tablename__ = "workspace_scim_tokens"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScimGroup(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "scim_groups"
    __table_args__ = (UniqueConstraint("workspace_id", "display_name", name="uq_scim_group_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    display_name: Mapped[str] = mapped_column(String(256), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(256))


class ScimGroupMember(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "scim_group_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_scim_group_member"),)

    group_id: Mapped[str] = mapped_column(
        ForeignKey("scim_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


# ----------------------------------------------------------------------- 2FA


class UserMfaFactor(UUIDMixin, TimestampMixin, Base):
    """A second factor: an authenticator app (``totp``) or a security key / passkey (``webauthn``).

    TOTP: ``secret_enc`` (encrypted base32 secret), ``last_step`` (the last
    accepted 30 s step; a code is never accepted twice). A factor only counts
    once ``confirmed_at`` is set. WebAuthn: ``credential_id`` (base64url),
    ``public_key`` (base64url COSE key), ``sign_count``.
    """

    __tablename__ = "user_mfa_factors"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    secret_enc: Mapped[str | None] = mapped_column(Text)
    last_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    credential_id: Mapped[str | None] = mapped_column(String(512), unique=True)
    public_key: Mapped[str | None] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    #: WebAuthn registered as a passkey (discoverable + user verification): it
    #: may sign in without the password.
    passkey: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserRecoveryCode(UUIDMixin, TimestampMixin, Base):
    """Single-use recovery codes (SHA-256 of the code; the plaintext is shown once)."""

    __tablename__ = "user_recovery_codes"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
