"""The 14-table data model for the PyCaret platform.

See docs/revamp/PLATFORM_PLAN.md § 3 for the design. Every table has a UUID
v4 string `id`, `created_at`, and `updated_at`. Most rows also carry
`created_by` (FK to users.id) — added explicitly (not via mixin) so the FK
target is resolvable at mapper-configuration time.

Tables (v1):

- users                     local user store
- workspaces                top-level containers
- workspace_members         user × workspace × role
- billing_events            processed Stripe / ONVO webhook event ids (idempotency)
- billing_payments          payments a provider confirmed (receipts list)
- data_sources              CSV upload / S3 / Postgres connection
- projects                  inside a workspace
- project_members           explicit per-project role (viewer / editor / owner)
- comments                  markdown comments on experiments, pipeline specs, runs
- user_project_states       per-user place in each pipeline of a project + unsaved drafts
- recommendation_dismissals per-user dismissed Studio recommendations (spec family × dataset)
- experiments               configured Experiment
- runs                      one invocation of an experiment
- events                    append-only engine event stream per run
- artifacts                 run outputs (pickle / notebook / leaderboard)
- fold_metrics              per-fold × per-model × per-metric
- pipelines                 workspace-scoped fitted sklearn Pipeline registry
- pipeline_project_links    many-to-many: pipelines ↔ projects
- pipeline_specs            Pipeline Studio visual recipe (steps + model selection)
- deployments               in-house serving record
- api_keys                  programmatic-access tokens
- sessions                  refresh-token storage for auth
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    LargeBinary,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from pycaret_server.db.base import Base, TimestampMixin, UUIDMixin

# -----------------------------------------------------------------------------
# users / auth
# -----------------------------------------------------------------------------


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(128))
    password_hash: Mapped[str | None] = mapped_column(String(256))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_version: Mapped[str | None] = mapped_column(String(32))
    # Access tokens carry this as their ``tv`` claim and must match it
    # (security audit AU-3): bumped on password change / reset and on
    # refresh-token reuse, which cuts off every outstanding access token.
    token_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # When the address was proven reachable (verification link or password
    # reset). NULL = unverified; gated only while verification is enforced.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Temporary demo account (``POST /auth/demo``, pycaret_server/demo.py):
    # refused on every auth path after ``demo_expires_at`` and deleted with
    # its workspace after a grace period. ``demo_runs_used`` is the training
    # budget already spent (claimed with a conditional UPDATE).
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    demo_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    demo_runs_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    memberships: Mapped[list[WorkspaceMember]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list[Session]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Session(UUIDMixin, TimestampMixin, Base):
    """Refresh-token session. `refresh_token_hash` stored; plaintext held by client."""

    __tablename__ = "sessions"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    refresh_token_hash: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set only when this refresh token was exchanged for a new one (AU-8):
    # presenting a rotated token again is reuse; presenting one revoked by
    # logout or a password change is just a stale client.
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(256))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    # The sign-in that started this session passed a second factor (or an
    # identity provider the workspace trusts for MFA); refresh keeps it.
    mfa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # How the session started: ``pwd``, ``sso`` (OIDC / SAML), ``google``, ``demo``.
    auth_method: Mapped[str | None] = mapped_column(String(16))

    user: Mapped[User] = relationship(back_populates="sessions")


class PasswordResetToken(UUIDMixin, TimestampMixin, Base):
    """Single-use password-reset token. Only the SHA-256 hash is stored."""

    __tablename__ = "password_reset_tokens"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailVerificationToken(UUIDMixin, TimestampMixin, Base):
    """Single-use email verification token. Only the SHA-256 hash is stored.

    ``email`` is the address the link was sent to: the token verifies that
    address only, so it stops working if the account's email changes.
    """

    __tablename__ = "email_verification_tokens"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(256), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserDailyUsage(Base):
    """What a user consumed on one UTC day, per bucket (hosted daily caps).

    Buckets are ``runs:<plan>`` (trainings started) and ``logs:<plan>``
    (bytes of prediction logs stored). A ledger, not a count of rows:
    deleting a run or a workspace must not give the day's budget back.
    """

    __tablename__ = "user_daily_usage"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    #: ISO date (``YYYY-MM-DD``), UTC.
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(32), primary_key=True)
    used: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class DemoGrant(UUIDMixin, TimestampMixin, Base):
    """One demo handed out to a client network.

    Only an HMAC of the client IP is stored (keyed with the server secret),
    never the address, and no link to the demo user: the row outlives the
    purged account so the same network cannot start another demo within
    ``demo_ip_window_days``.
    """

    __tablename__ = "demo_grants"

    ip_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)


class UserIdentity(UUIDMixin, TimestampMixin, Base):
    """An external sign-in identity (Google) linked to a user.

    ``(provider, subject)`` is the stable key: a linked person still signs in
    after changing the email address at the provider.
    """

    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_user_identities_subject"),)

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(256))


class WorkspaceSsoConfig(UUIDMixin, TimestampMixin, Base):
    """Per-workspace OpenID Connect sign-in, one IdP per workspace.

    ``client_secret_enc`` is ``crypto.encrypt`` output and is never returned by
    the API. ``allowed_domains`` are lower-case email domains; an enabled
    config claims its domains installation-wide (see ``pycaret_server.sso``).
    """

    __tablename__ = "workspace_sso_configs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    client_id: Mapped[str] = mapped_column(String(256), nullable=False)
    client_secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_domains: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    default_role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="member", server_default="member"
    )
    enforce_sso: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class SalesLead(UUIDMixin, TimestampMixin, Base):
    """A "contact sales" submission from the public landing page.

    Stored before any email is attempted so a lead survives an SMTP outage.
    ``notified_at`` is set once the sales email was handed to the SMTP server.
    """

    __tablename__ = "sales_leads"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    company: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    role: Mapped[str | None] = mapped_column(String(120))
    team_size: Mapped[str] = mapped_column(String(16), nullable=False)
    country: Mapped[str | None] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationPreference(UUIDMixin, TimestampMixin, Base):
    """Per-user email notification switches (one row per user)."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    run_finished: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    run_failed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    drift_alert: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Budget alerts (costs): on by default, sent to workspace admins.
    cost_alert: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)


class ApiKey(UUIDMixin, TimestampMixin, Base):
    """Programmatic-access tokens: for CI / scripts / deployments."""

    __tablename__ = "api_keys"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # hashed token; plaintext returned once on creation, never stored
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    prefix: Mapped[str] = mapped_column(
        String(16), nullable=False, index=True
    )  # first N chars for display
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[list[str] | None] = mapped_column(JSON)


# -----------------------------------------------------------------------------
# workspace / project / experiment
# -----------------------------------------------------------------------------


class Workspace(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    config: Mapped[dict | None] = mapped_column(JSON)  # theme, default compute, etc.
    # Hosted billing (Studio v2, Task 28). Only consulted while billing is on
    # (both Stripe secrets set); otherwise every workspace is ``self_hosted``.
    # ``plan`` is written by the signed Stripe webhook, never by a client.
    plan: Mapped[str] = mapped_column(
        String(16), nullable=False, default="free", server_default="free"
    )
    plan_status: Mapped[str | None] = mapped_column(String(32))
    plan_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(64), index=True)
    # ``created`` (epoch seconds) of the last Stripe event applied to this
    # workspace; older deliveries are skipped (Stripe does not order them).
    billing_event_created: Mapped[int | None] = mapped_column(BigInteger)
    # ONVO Pay (second provider). The customer is created by this server;
    # the subscription is the one this workspace opened most recently (an
    # unpaid ``incomplete`` one while the payment frame is open). State is
    # only ever copied from the subscription read back from ONVO's API.
    onvo_customer_id: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    onvo_subscription_id: Mapped[str | None] = mapped_column(String(64), index=True)
    onvo_subscription_status: Mapped[str | None] = mapped_column(String(32))
    # ONVO's ``updatedAt`` of the last state applied: older reads are skipped.
    onvo_subscription_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    onvo_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    onvo_cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # When the pending subscription was opened (a second click reuses it).
    onvo_checkout_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    members: Mapped[list[WorkspaceMember]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    projects: Mapped[list[Project]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    pipelines: Mapped[list[Pipeline]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    deployments: Mapped[list[Deployment]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    data_sources: Mapped[list[DataSource]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )


class BillingEvent(UUIDMixin, TimestampMixin, Base):
    """A processed Stripe webhook event, kept so redeliveries are no-ops.

    Stripe retries deliveries and may send one event more than once; the
    unique ``event_id`` makes the webhook idempotent.
    """

    __tablename__ = "billing_events"

    event_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL"), index=True
    )


class BillingPayment(UUIDMixin, TimestampMixin, Base):
    """A payment a provider confirmed for a workspace (the receipts list).

    ``provider_ref`` is unique, so the same payment seen by the payer's
    return, a webhook and the periodic sync is recorded (and emailed) once.
    For ONVO it is the subscription id plus the paid period's end.
    ``amount_minor`` / ``currency`` are what the provider reports; ``None``
    when it did not say.
    """

    __tablename__ = "billing_payments"

    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL"), index=True
    )
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_ref: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    subscription_id: Mapped[str | None] = mapped_column(String(64))
    plan: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(8))
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkspaceMember(UUIDMixin, TimestampMixin, Base):
    """User × Workspace × role. Role is 'admin' or 'member' in v1."""

    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", name="uq_member"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="member")
    # Optional custom role (``WorkspaceRole``): narrows ``role``'s permissions
    # (see ``pycaret_server.authz``). ``role`` stays the custom role's base role.
    custom_role_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspace_roles.id", ondelete="SET NULL"), index=True
    )

    workspace: Mapped[Workspace] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")


class WorkspaceOwnershipTransfer(UUIDMixin, TimestampMixin, Base):
    """A proposal to hand a workspace to a new owner (GTM-5).

    The recipient is a user id, an email, or both (an email that matches an
    account is resolved when the transfer is made). ``status`` is one of
    ``pending | accepted | declined | cancelled | expired``; expiry is
    evaluated on read. ``impact`` is the snapshot written on accept (keys
    revoked, connections and secrets the previous owner created).
    """

    __tablename__ = "workspace_ownership_transfers"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    to_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    to_email: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    leave_workspace: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending", index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(String(36))
    impact: Mapped[dict | None] = mapped_column(JSON)


class DataSource(UUIDMixin, TimestampMixin, Base):
    """Registered CSV / S3 / Postgres source a Project can point at.

    Type-specific config goes in `config` (JSON). E.g. for S3:
    ``{"bucket": "…", "key": "…", "region": "us-east-1"}``.
    """

    __tablename__ = "data_sources"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_datasource_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # csv_upload | s3 | postgres
    config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Refresh bookkeeping (see ``pycaret_server.data_refresh``): when the source was
    # last copied (``last_refresh_at``) or only checked and found unchanged
    # (``last_checked_at``), how the last attempt ended, and how many in a row failed.
    last_refresh_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_refresh_status: Mapped[str | None] = mapped_column(String(16))  # ok | error
    last_refresh_error: Mapped[str | None] = mapped_column(String(64))  # stable error code
    refresh_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False, server_default="0")

    workspace: Mapped[Workspace] = relationship(back_populates="data_sources")


class Project(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_project_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Agency mode: the client this project is done for (``clients``); NULL = none.
    client_id: Mapped[str | None] = mapped_column(
        ForeignKey("clients.id", ondelete="SET NULL"), index=True
    )

    workspace: Mapped[Workspace] = relationship(back_populates="projects")
    experiments: Mapped[list[Experiment]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    pipeline_links: Mapped[list[PipelineProjectLink]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    # ORM cascades so deleting a project (or its workspace) removes its role
    # grants and comments even on SQLite, where FK cascades are not enforced.
    member_roles: Mapped[list[ProjectMember]] = relationship(cascade="all, delete-orphan")
    comments: Mapped[list[Comment]] = relationship(cascade="all, delete-orphan")
    user_states: Mapped[list[UserProjectState]] = relationship(cascade="all, delete-orphan")


class UserProjectState(UUIDMixin, TimestampMixin, Base):
    """One person's own view state in one project, by key.

    ``pipelines`` holds where they left each pipeline; ``draft:<family>:<spec>``
    their unsaved edits of a pipeline version. Opaque JSON, never shown to
    anyone else (see ``api/project_state.py``).
    """

    __tablename__ = "user_project_states"
    __table_args__ = (
        UniqueConstraint("user_id", "project_id", "key", name="uq_user_project_state"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    value: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProjectMember(UUIDMixin, TimestampMixin, Base):
    """Explicit project role (``viewer`` | ``editor`` | ``owner``) for a user.

    Layered on workspace membership: a row only grants anything while the
    user is still a member of the project's workspace. Workspace members
    without a row get the default role (``Settings.project_default_role``);
    workspace admins are always owners.
    """

    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_project_member"),)

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class Comment(UUIDMixin, TimestampMixin, Base):
    """Markdown comment on an experiment, a pipeline spec family, a run, a registered model or a deployment.

    ``target_id`` is the experiment / run id, or the spec ``family_id`` so a
    thread survives new spec versions. ``body`` is stored raw; the web renders
    it without HTML. ``mentions`` holds the ids of mentioned users who had
    access to the project when the comment was written.
    """

    __tablename__ = "comments"

    # ``None`` for the thread of a registered model or deployment that belongs to no project.
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Set for ``registered_model`` / ``deployment`` threads (access follows the workspace).
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True
    )
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    author_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    mentions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # bi-depth: where on the target the comment points (a dashboard panel: ``panel:<id>[@<x label>]``).
    anchor: Mapped[str | None] = mapped_column(String(96), nullable=True)


class RecommendationDismissal(UUIDMixin, TimestampMixin, Base):
    """A Pipeline Studio recommendation one user dismissed.

    Recommendations come from the deterministic engine for a dataset, and a
    recommendation is identified by its ``rule`` (the engine mints a fresh
    step id on every call). A dismissal is personal and scoped to one spec
    family (so it survives new spec versions) and the data source that family
    was built on (so switching datasets brings the recommendations back).
    ``experiment_id`` is the family's backing experiment; its ORM cascade
    removes dismissals with the experiment or project, even on SQLite.
    """

    __tablename__ = "recommendation_dismissals"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "spec_family_id",
            "data_source_id",
            "rule",
            name="uq_recommendation_dismissal",
        ),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    spec_family_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule: Mapped[str] = mapped_column(String(64), nullable=False)


class DataDoctorDismissal(UUIDMixin, TimestampMixin, Base):
    """A data doctor finding one user chose to ignore, with the reason given.

    ``key`` is the finding's stable identity (``code:columns``). The dismissal
    only hides the finding for that user; it never changes training.
    """

    __tablename__ = "data_doctor_dismissals"
    __table_args__ = (
        UniqueConstraint("user_id", "data_source_id", "key", name="uq_data_doctor_dismissal"),
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(160), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)


class Experiment(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "experiments"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_experiment_name"),)

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    task: Mapped[str] = mapped_column(String(32), nullable=False)  # TaskType.value
    target: Mapped[str | None] = mapped_column(String(128))
    setup_params: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    project: Mapped[Project] = relationship(back_populates="experiments")
    trials: Mapped[list[Trial]] = relationship(
        back_populates="experiment", cascade="all, delete-orphan"
    )
    runs: Mapped[list[Run]] = relationship(
        back_populates="experiment", cascade="all, delete-orphan"
    )
    # ORM cascade (SQLite does not enforce FK cascades): a deleted experiment
    # or project takes its Studio recommendation dismissals with it.
    recommendation_dismissals: Mapped[list[RecommendationDismissal]] = relationship(
        cascade="all, delete-orphan"
    )


class PipelineSpec(UUIDMixin, TimestampMixin, Base):
    """Pipeline Studio visual recipe: ordered, column-scoped transform
    steps + model selection. Additive alongside ``Experiment`` — every
    ``PipelineSpec`` is attached to a backing ``Experiment`` (created via
    the existing experiment-creation service) whose ``setup_params``
    stays ``{}``, since preprocessing comes from ``steps_json`` instead.

    Versioned like the ``Pipeline`` artifact table: edits create a new
    row (same ``family_id``, ``version + 1``) rather than mutating.
    Named ``PipelineSpec`` (not ``Pipeline``) to avoid colliding with
    the existing fitted-artifact table.
    """

    __tablename__ = "pipeline_specs"

    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    family_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    steps_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    model_selection_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Soft delete: set on every row of a family when the pipeline is
    # deleted. Runs keep their own snapshots, so history is unaffected.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Version history, git style. ``label`` is the optional short "what I
    # changed" message of a saved version; ``restored_from_version`` marks a
    # version made by "Restore this version" (the copied version number of the
    # same family); ``forked_from_*`` point at the version a pipeline was
    # duplicated from (carried over to every later version of the new family).
    label: Mapped[str | None] = mapped_column(String(140), nullable=True)
    restored_from_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    forked_from_spec_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipeline_specs.id", ondelete="SET NULL"), nullable=True
    )
    forked_from_version: Mapped[int | None] = mapped_column(Integer, nullable=True)

    experiment: Mapped[Experiment] = relationship()


class PipelineTemplate(UUIDMixin, TimestampMixin, Base):
    """Reusable Pipeline Studio recipe: steps + model selection, no dataset.

    Distinct from ``ExperimentTemplate`` (which stores experiment setup
    params). Workspace-scoped so every project can use it.
    """

    __tablename__ = "pipeline_templates"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    task: Mapped[str] = mapped_column(String(32), nullable=False)
    steps_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    model_selection_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


# -----------------------------------------------------------------------------
# Phase 0 model:
#   Experiment ──► Trial (logical pipeline candidate)
#                    └── Run (execution instance — 1..N per Trial)
#
# Compare produces N Trials (one per algorithm), each with Run 1, all sharing
# the same ``created_by_action_id``. Tune / Ensemble / Blend / Stack spawn a
# single new Trial + Run 1, linked to source(s) via ``parent_trial_ids``.
# Retraining the same Trial appends a new Run with the next ``sequence``.
# -----------------------------------------------------------------------------


class Run(UUIDMixin, TimestampMixin, Base):
    """A user-visible execution event inside an Experiment.

    Phase 0-v2: a Run is "I clicked Compare" (or "I clicked Tune", or
    a schedule fired) — a single event. It **contains** N Trials (one
    per algorithm candidate). Each Trial is its own scheduled unit of
    work with its own status / metrics / artifact; the Run's status is
    derived from the aggregate of its Trials' statuses.

    Why this shape (vs. v1's "Trial owns Runs"):

    * Matches how people think — Compare produces *one* event that
      yields *many* models.
    * Makes parallelization natural — the orchestrator decomposes a
      ``compare`` Run into N ``create_model`` Jobs (one per Trial)
      dispatched independently to workers.
    * Each Trial has its own lifecycle, so the UI can render rows
      lighting up as workers complete instead of waiting for the
      whole compare to finish.
    """

    __tablename__ = "runs"

    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Aggregate status derived from the Trials this Run contains.
    # ``queued`` while every trial is queued, ``running`` once any is
    # running, ``succeeded`` when all are terminal-OK, ``failed`` /
    # ``cancelled`` when any are in those states.
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    # Pre-aggregation cache of the leaderboard for legacy UI surfaces
    # (the live leaderboard is computed from the Trial rows directly).
    leaderboard: Mapped[dict | None] = mapped_column(JSON)
    metrics_summary: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Inputs captured at dispatch time (immutable snapshot of the
    # experiment config that the per-Trial workers all share).
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    # Pipeline Studio linkage (additive, both nullable — a Run created
    # from the classic Experiment/setup_params flow leaves these unset).
    pipeline_spec_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipeline_specs.id", ondelete="SET NULL"), index=True
    )
    pipeline_spec_version: Mapped[int | None] = mapped_column(Integer)
    # "code" for a run logged from the user's own code (tracking API); NULL for AutoML runs.
    source: Mapped[str | None] = mapped_column(String(16), index=True)

    experiment: Mapped[Experiment] = relationship(back_populates="runs")
    trials: Mapped[list[Trial]] = relationship(back_populates="run", cascade="all, delete-orphan")
    events: Mapped[list[Event]] = relationship(back_populates="run", cascade="all, delete-orphan")
    artifacts: Mapped[list[Artifact]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    fold_metrics: Mapped[list[FoldMetric]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    produced_pipelines: Mapped[list[Pipeline]] = relationship(back_populates="origin_run")


class Event(UUIDMixin, TimestampMixin, Base):
    """Append-only engine Event captured per Run.

    Mirrors ``pycaret.logging.events.Event`` — kind + message + payload + duration.
    """

    __tablename__ = "events"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    message: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSON)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    # Event timestamp from the engine (may precede the row's created_at by fractions)
    emitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    run: Mapped[Run] = relationship(back_populates="events")


class Artifact(UUIDMixin, TimestampMixin, Base):
    """Run output file (pickle / notebook / html preview / json leaderboard)."""

    __tablename__ = "artifacts"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # pipeline_pickle | notebook_ipynb | notebook_html | leaderboard_json | events_jsonl | plot_png
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(128))

    run: Mapped[Run] = relationship(back_populates="artifacts")


class FoldMetric(Base):
    """Per-fold × per-model × per-metric value. Composite primary key."""

    __tablename__ = "fold_metrics"

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    model_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    fold_idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    metric_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)

    run: Mapped[Run] = relationship(back_populates="fold_metrics")


# -----------------------------------------------------------------------------
# pipelines + cross-project links + deployments
# -----------------------------------------------------------------------------


class Pipeline(UUIDMixin, TimestampMixin, Base):
    """Workspace-scoped fitted sklearn Pipeline registry entry.

    Shareable across projects via `pipeline_project_links`.
    """

    __tablename__ = "pipelines"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    model_id: Mapped[str | None] = mapped_column(String(64))  # pycaret id: "lr", "rf", ...
    origin_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    stored_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    params: Mapped[dict | None] = mapped_column(JSON)  # estimator.get_params(deep=False)
    # Versioning lineage (Spec § 4.7): pipelines that share a ``family_id``
    # are revisions of the same logical model. ``version`` increments within
    # a family. The first promotion creates a new family; subsequent
    # promotions of the same name within a workspace bump the version and
    # reuse the family_id so deployment rollback is just "select an earlier
    # row in the same family".
    family_id: Mapped[str | None] = mapped_column(String(36), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Pipeline Studio linkage (additive, both nullable — a Pipeline
    # promoted from a classic Experiment/setup_params-driven Run leaves
    # these unset). Copied from the origin Run's own pair at promotion
    # time so a deployed model traces back to its recipe (Finding 4).
    pipeline_spec_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipeline_specs.id", ondelete="SET NULL"), index=True
    )
    pipeline_spec_version: Mapped[int | None] = mapped_column(Integer)

    workspace: Mapped[Workspace] = relationship(back_populates="pipelines")
    origin_run: Mapped[Run | None] = relationship(back_populates="produced_pipelines")
    project_links: Mapped[list[PipelineProjectLink]] = relationship(
        back_populates="pipeline", cascade="all, delete-orphan"
    )
    deployments: Mapped[list[Deployment]] = relationship(back_populates="pipeline")


class PipelineProjectLink(Base):
    """Many-to-many: a Pipeline can be used by multiple Projects."""

    __tablename__ = "pipeline_project_links"

    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), primary_key=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )

    pipeline: Mapped[Pipeline] = relationship(back_populates="project_links")
    project: Mapped[Project] = relationship(back_populates="pipeline_links")


class Deployment(UUIDMixin, TimestampMixin, Base):
    """In-house serving record for a fitted Pipeline.

    See PLATFORM_PLAN § decision 4. Each active deployment is loaded into
    `DeploymentRegistry` at server boot; `POST /api/v1/deployments/{slug}/predict`
    dispatches by slug.
    """

    __tablename__ = "deployments"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    # Phase 7: a Deployment now references a RegisteredModel + version
    # (the named, governed thing). The legacy ``pipeline_id`` FK stays
    # for migrated rows; new Deployments leave it NULL and rely on the
    # registry pair below. Future cuts will drop ``pipeline_id``
    # entirely once every install has migrated.
    registered_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_models.id", ondelete="RESTRICT"), index=True
    )
    registered_model_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_model_versions.id", ondelete="RESTRICT"), index=True
    )
    # Phase 0: every Deployment also points at the exact ``(trial_id, run_id)``
    # pair that produced it. Kept alongside the registry pair for
    # fine-grained reproducibility.
    trial_id: Mapped[str | None] = mapped_column(
        ForeignKey("trials.id", ondelete="SET NULL"), index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    endpoint_slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(16), default="active", nullable=False, index=True
    )  # active | paused | archived
    auth_mode: Mapped[str] = mapped_column(
        String(16), default="workspace", nullable=False
    )  # workspace | api-key | public
    inference_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_inference_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    p50_latency_ms: Mapped[float | None] = mapped_column(Float)
    p95_latency_ms: Mapped[float | None] = mapped_column(Float)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # When the currently served Pipeline went live (create, rollback or a
    # retrain promotion). Drift checks pin their reference window to the
    # first prediction logs after this instant; NULL means ``created_at``.
    live_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Opt-in yes/no rule for predictions: ``{"trial_id", "positive_class", "threshold"}``
    # copied from the model's saved decision. NULL = the response has no ``decision``.
    decision_rule: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    workspace: Mapped[Workspace] = relationship(back_populates="deployments")
    pipeline: Mapped[Pipeline] = relationship(back_populates="deployments")


class DeploymentChallenger(UUIDMixin, TimestampMixin, Base):
    """A model that rides along with a deployment's champion.

    ``mode`` is ``shadow`` (a copy of every request is scored off the request
    path, never returned), ``split`` (``split_percent`` of the traffic is
    answered by it) or ``paused``. A champion replaced by a promotion stays as a
    ``paused`` row with ``former_champion`` set, which is what keeps rollback
    possible across model families.
    """

    __tablename__ = "deployment_challengers"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    registered_model_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_model_versions.id", ondelete="SET NULL")
    )
    trial_id: Mapped[str | None] = mapped_column(ForeignKey("trials.id", ondelete="SET NULL"))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    label: Mapped[str | None] = mapped_column(String(80))
    mode: Mapped[str] = mapped_column(String(8), default="shadow", nullable=False)
    split_percent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    former_champion: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Shadow copies that were not scored because the queue was full.
    dropped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ModelApproval(UUIDMixin, TimestampMixin, Base):
    """A request to change what serves traffic, waiting for an approver.

    ``kind`` is ``go_live`` (a new deployment) or ``promote_challenger``.
    ``state`` is ``pending`` -> ``approved`` | ``rejected`` | ``cancelled``.
    """

    __tablename__ = "model_approvals"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    state: Mapped[str] = mapped_column(String(12), default="pending", nullable=False, index=True)
    challenger_id: Mapped[str | None] = mapped_column(String(36))
    pipeline_id: Mapped[str | None] = mapped_column(String(36))
    model_label: Mapped[str | None] = mapped_column(String(160))
    requested_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    request_note: Mapped[str | None] = mapped_column(String(500))
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(500))


class ModelValidation(UUIDMixin, TimestampMixin, Base):
    """An independent validation of one model (SR 11-7 "effective challenge").

    ``state`` is ``open`` until a validator decides; then ``approved``,
    ``approved_conditions`` or ``rejected``. A decided row is frozen.
    """

    __tablename__ = "model_validations"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(String(36), index=True)
    registered_model_version_id: Mapped[str | None] = mapped_column(String(36), index=True)
    model_label: Mapped[str | None] = mapped_column(String(160))
    requested_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    request_note: Mapped[str | None] = mapped_column(String(500))
    state: Mapped[str] = mapped_column(String(20), default="open", nullable=False, index=True)
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rationale: Mapped[str | None] = mapped_column(Text)
    builder_ids: Mapped[list | None] = mapped_column(JSON)
    conditions: Mapped[list | None] = mapped_column(JSON)


class ValidationFinding(UUIDMixin, TimestampMixin, Base):
    """One finding of a validator. Content never changes; ``status`` mirrors the event log."""

    __tablename__ = "validation_findings"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    validation_id: Mapped[str] = mapped_column(
        ForeignKey("model_validations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    due_date: Mapped[str | None] = mapped_column(String(10))
    owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(12), default="open", nullable=False)
    response: Mapped[str | None] = mapped_column(Text)
    closed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ValidationEvent(UUIDMixin, TimestampMixin, Base):
    """Append-only, hash-chained log of everything that happens in validations."""

    __tablename__ = "validation_events"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    validation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    finding_id: Mapped[str | None] = mapped_column(String(36), index=True)
    deployment_id: Mapped[str | None] = mapped_column(String(36), index=True)
    pipeline_id: Mapped[str | None] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    payload: Mapped[dict | None] = mapped_column(JSON)
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), nullable=False)


class BatchJobDefinition(UUIDMixin, TimestampMixin, Base):
    """A named, saved way of scoring a file with a deployment."""

    __tablename__ = "batch_job_definitions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    options: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class HoldoutEvaluation(UUIDMixin, TimestampMixin, Base):
    """A deployed model scored against a file of real outcomes."""

    __tablename__ = "holdout_evaluations"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(String(36))
    filename: Mapped[str | None] = mapped_column(String(255))
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    task: Mapped[str] = mapped_column(String(16), nullable=False)
    n_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metrics: Mapped[dict | None] = mapped_column(JSON)
    details: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class StatusSample(UUIDMixin, Base):
    """Probe results of one component on one UTC day (public status page)."""

    __tablename__ = "status_samples"
    __table_args__ = (UniqueConstraint("component", "day", name="uq_status_samples_component_day"),)

    component: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    checks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Checks that answered "down" (the ones that count against uptime).
    failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Checks that answered but slowly / with a backlog ("degraded").
    degraded: Mapped[int] = mapped_column(Integer, default=0, nullable=False, server_default="0")
    latency_ms_sum: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, server_default="0"
    )
    latency_ms_max: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, server_default="0"
    )
    # The newest check of the day: what the page shows as "now".
    last_state: Mapped[str | None] = mapped_column(String(12))
    last_latency_ms: Mapped[int | None] = mapped_column(Integer)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StatusIncident(UUIDMixin, TimestampMixin, Base):
    """A public incident on the status page, written by a platform admin (en + es)."""

    __tablename__ = "status_incidents"

    title_en: Mapped[str] = mapped_column(String(160), nullable=False)
    title_es: Mapped[str] = mapped_column(String(160), nullable=False)
    impact: Mapped[str] = mapped_column(String(12), nullable=False, default="minor")
    # investigating | identified | monitoring | resolved
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="investigating", index=True)
    components: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[str | None] = mapped_column(String(36))

    updates: Mapped[list[StatusIncidentUpdate]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="StatusIncidentUpdate.created_at",
    )


class StatusIncidentUpdate(UUIDMixin, TimestampMixin, Base):
    """One timeline message of a status incident."""

    __tablename__ = "status_incident_updates"

    incident_id: Mapped[str] = mapped_column(
        ForeignKey("status_incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    message_en: Mapped[str] = mapped_column(String(1000), nullable=False)
    message_es: Mapped[str] = mapped_column(String(1000), nullable=False)

    incident: Mapped[StatusIncident] = relationship(back_populates="updates")


class ChallengerLog(UUIDMixin, Base):
    """One request scored by a challenger (shadow copy or served answer).

    ``request_id`` is the champion request's id, so actuals attached to the
    deployment's prediction log also apply here.
    """

    __tablename__ = "challenger_logs"

    challenger_id: Mapped[str] = mapped_column(
        ForeignKey("deployment_challengers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    served: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    n_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="ok", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    # Predictions of the first rows (values only), in row order.
    predictions: Mapped[list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=lambda: datetime.now(UTC),
    )


# -----------------------------------------------------------------------------
# LLM provider settings + advisory consultations
# -----------------------------------------------------------------------------


class LLMProviderSetting(UUIDMixin, TimestampMixin, Base):
    """Per-workspace LLM provider configuration.

    Unique on (workspace_id, provider) so a workspace can have one active
    Anthropic entry + one OpenAI entry side-by-side; the `enabled` flag picks
    which one actually runs. ``api_key_encrypted`` is stored raw for v1 — the
    spec (§ 17.3) requires KMS/Vault wrapping before V2 SSO ships, tracked as
    a roadmap item.
    """

    __tablename__ = "llm_provider_settings"
    __table_args__ = (UniqueConstraint("workspace_id", "provider", name="uq_llm_provider"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # anthropic | openai | google | azure_openai | ollama | custom_openai_compatible
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text)  # TODO: KMS wrap (V2)
    base_url: Mapped[str | None] = mapped_column(String(512))
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    config: Mapped[dict | None] = mapped_column(JSON)  # max_tokens, temperature, …
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class LLMConsultation(UUIDMixin, TimestampMixin, Base):
    """Append-only audit record of every LLM advisory request.

    Every consultation produces the same envelope shape: ``suggested_config_json``,
    ``suggested_action``, ``reasoning_summary``, ``risk_flags``. This lets the
    UI + server treat Claude / OpenAI output uniformly — the `response_json`
    column stores that envelope as-is.
    """

    __tablename__ = "llm_consultations"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    experiment_id: Mapped[str | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    # dataset_analysis | experiment_design | metric_selection | …
    type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    response_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Extracted from response_json for convenience / indexing.
    generated_config_json: Mapped[dict | None] = mapped_column(JSON)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


# -----------------------------------------------------------------------------
# drift reports + audit logs (session 21)
# -----------------------------------------------------------------------------


class DriftReport(UUIDMixin, TimestampMixin, Base):
    """Snapshot of distribution drift for a Deployment over a time window.

    Spec § 4.12. In v1 there's no scheduled job yet (needs the Job queue that
    lands post-4.0.0); drift reports are created by explicit POST — either
    from the UI or from CI/cron hitting the API with a ``X-PyCaret-Key``.
    The row stores:

    - ``drift_score`` — overall 0..1 PSI-weighted score (higher = more drift).
    - ``drift_status`` — bucketed label ``none | mild | moderate | severe``.
    - ``feature_drift_json`` — per-feature drift values + kind
      (``{feature: {score, kind}}``, kind ∈ ``psi | ks | chi2 | missing_rate``).
    - ``prediction_drift_json`` — prediction distribution shift
      (``{kind, score, ...details}`` — e.g. JS-divergence on prediction histogram).

    The LLM ``drift_analysis`` consultation reads these rows + suggests
    ``RETRAIN NOW`` / ``INVESTIGATE`` / ``MONITOR`` / ``NO ACTION``.
    """

    __tablename__ = "drift_reports"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    baseline_artifact_id: Mapped[str | None] = mapped_column(
        ForeignKey("artifacts.id", ondelete="SET NULL"), index=True
    )
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    drift_score: Mapped[float] = mapped_column(Float, nullable=False)
    # none | mild | moderate | severe
    drift_status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    feature_drift_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    prediction_drift_json: Mapped[dict | None] = mapped_column(JSON)
    sample_size: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class AuditLog(UUIDMixin, Base):
    """Append-only audit trail. Spec § 17.4.

    One row per mutating API call (POST/PATCH/PUT/DELETE) + selected read-only
    events like login. Intentionally *no* ``updated_at`` — rows are immutable.
    Written by a FastAPI middleware; read via ``/admin/audit-logs`` or
    ``/workspaces/{id}/audit-logs``.

    ``action`` is a dotted namespace: ``workspace.create``, ``run.cancel``,
    ``deployment.delete``, ``llm.analyze-drift``. Derived from route path +
    method. ``target_type`` / ``target_id`` let us filter "everything that
    touched deployment X".

    ``payload`` is the scrubbed request body (passwords / tokens redacted).
    Response status stored so we can audit 4xx/5xx attempts too.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_chain", "chain_scope", "chain_seq", unique=True),
    )

    # Both nullable: workspace-less events (login) + unauth events (failed
    # login attempts — useful for intrusion forensics).
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL"), index=True
    )
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(32), index=True)
    target_id: Mapped[str | None] = mapped_column(String(36), index=True)
    status_code: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=lambda: datetime.now(UTC),
    )
    # Tamper-evident chain (``pycaret_server.audit_chain``). Rows written before the
    # migration keep NULL here; the chain starts at the first row written after it.
    chain_scope: Mapped[str | None] = mapped_column(String(36))
    # Plain copy of ``user_id`` (no FK): survives the user's deletion and is part of the hash.
    chain_actor: Mapped[str | None] = mapped_column(String(36))
    chain_seq: Mapped[int | None] = mapped_column(Integer)
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    entry_hash: Mapped[str | None] = mapped_column(String(64))


class EvidencePack(UUIDMixin, TimestampMixin, Base):
    """An evidence pack (ZIP + signed manifest) of one deployment and period.

    Built by a background job (package ``evidence``); the file lives under
    ``artifact_dir/evidence``. ``status``: queued -> running -> succeeded | failed.
    """

    __tablename__ = "evidence_packs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(String(36))
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lang: Mapped[str] = mapped_column(String(2), nullable=False, default="en")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued", index=True)
    job_id: Mapped[str | None] = mapped_column(String(36))
    stored_path: Mapped[str | None] = mapped_column(String(1024))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    manifest_sha256: Mapped[str | None] = mapped_column(String(64))
    key_id: Mapped[str | None] = mapped_column(String(16))
    file_count: Mapped[int | None] = mapped_column(Integer)
    chain_head: Mapped[dict | None] = mapped_column(JSON)
    providers: Mapped[list | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PredictionLog(UUIDMixin, Base):
    """Append-only log of every prediction served by a deployment.

    Spec § 4.11 / § 11.2 (drift). Written by the ``/deployments/{slug}/predict``
    handler after each successful (or failed) inference. Drift detection,
    rate-limit forensics, and post-hoc auditing all read from this table.

    Sampling: ``request_sample`` and ``response_sample`` capture *up to*
    ``MAX_LOG_ROWS`` records to bound storage; the full ``n_rows`` count is
    always exact. Set ``request_sample = None`` to disable input retention
    on a per-deployment basis (future privacy switch).

    No ``updated_at`` — rows are immutable.
    """

    __tablename__ = "prediction_logs"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # End-to-end audit: which trace (W3C ``traceparent`` trace-id, else the request id)
    # produced this row, with which registered model version, from which input.
    trace_id: Mapped[str | None] = mapped_column(String(64), index=True)
    model_version_id: Mapped[str | None] = mapped_column(String(36), index=True)
    input_hash: Mapped[str | None] = mapped_column(String(64))
    n_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="ok", nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text)
    request_sample: Mapped[list | None] = mapped_column(JSON)
    response_sample: Mapped[list | None] = mapped_column(JSON)
    # Extra per-row detail that has no column of its own. Externally ingested
    # rows (see ``ExternalDeployment``) store ``{"source": "external",
    # "probabilities": ..., "actual": ...}``; in-house rows leave this NULL.
    meta: Mapped[dict | None] = mapped_column(JSON)
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # Where the rows came from: NULL = an online call (REST, Sheets, form);
    # ``batch`` = a batch file, ``schedule`` = a scheduled prediction run. A run
    # log keeps a sample of its rows and ``request_id`` is the batch / run id.
    source: Mapped[str | None] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        default=lambda: datetime.now(UTC),
    )


class ScoredRow(UUIDMixin, Base):
    """One business id scored by a batch file or a scheduled run of a deployment.

    Kept so real outcomes sent later by the same id (``PredictionOutcome``) can
    be matched to what the model said and what was done: ``decision`` is the
    action rule's yes/no (or, without a rule, whether the row made the
    delivered list), ``control`` marks a row held out on purpose (not acted on).
    """

    __tablename__ = "scored_rows"
    __table_args__ = (Index("ix_scored_rows_deployment_business", "deployment_id", "business_id"),)

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # batch | schedule
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    id_key: Mapped[str] = mapped_column(String(200), nullable=False)
    business_id: Mapped[str] = mapped_column(String(200), nullable=False)
    predicted: Mapped[str | None] = mapped_column(String(200))
    score: Mapped[float | None] = mapped_column(Float)
    decision: Mapped[str | None] = mapped_column(String(8))
    control: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    trial_id: Mapped[str | None] = mapped_column(String(36))
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, default=lambda: datetime.now(UTC)
    )


class CrmPushRun(UUIDMixin, Base):
    """One write-back of a deployment's scored list to a CRM or store (HubSpot, Shopify, WooCommerce).

    Only real writes get a row (a preview changes nothing). ``counts`` has
    ``rows_read``, ``opted_out``, ``control``, ``skipped``, ``written``, ``failed`` and ``cleared`` (people who opted
    out after being written, emptied at the destination), plus ``progress`` while it runs;
    ``monitoring`` is the run log / scored-ids summary of ``action_monitor.record_run``
    (the scored ids carry ``source = "crm"`` and this row's id as ``source_id``).
    """

    __tablename__ = "crm_push_runs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL")
    )
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL")
    )
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # hubspot | shopify | woocommerce
    target: Mapped[str] = mapped_column(String(32), nullable=False)
    id_column: Mapped[str] = mapped_column(String(128), nullable=False)
    #: ``{"score", "decision", "id_property", "confirmed"}``: the settings the job runs with.
    fields: Mapped[dict | None] = mapped_column(JSON)
    control_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: queued | running | succeeded | partial | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    counts: Mapped[dict | None] = mapped_column(JSON)
    errors: Mapped[list | None] = mapped_column(JSON)
    monitoring: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, default=lambda: datetime.now(UTC)
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PredictionOutcome(UUIDMixin, Base):
    """What really happened to a business id (bought again, churned, paid), sent later."""

    __tablename__ = "prediction_outcomes"
    __table_args__ = (
        Index("ix_prediction_outcomes_deployment_business", "deployment_id", "business_id"),
    )

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    business_id: Mapped[str] = mapped_column(String(200), nullable=False)
    value: Mapped[str] = mapped_column(String(200), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class ModelLibrary(UUIDMixin, TimestampMixin, Base):
    """Workspace-scoped, editable view of the engine's model registry.

    The engine ships a hardcoded set of models per task in
    ``pycaret.api.list_models(task)``. ``ModelLibrary`` mirrors that set into
    DB rows the workspace admin can enable/disable and override params on.

    Rows are populated lazily on first read of a (workspace, task) pair via
    ``sync_from_engine``. Subsequent reads serve the DB. Compare and search
    runs leave out models whose row is disabled
    (``runs.dispatch.disabled_models``).

    Unique on (workspace_id, task_type, model_id).
    """

    __tablename__ = "model_library"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "task_type", "model_id", name="uq_model_library_ws_task_model"
        ),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    custom_params: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ScheduledJob(UUIDMixin, TimestampMixin, Base):
    """Cron / interval-scheduled background job (drift monitor, retrain, …).

    Spec § 4.13 / § 11.2. Hydrated into the in-process scheduler at startup
    (see ``pycaret_server.scheduler``). v1: each row's ``kind`` picks one of
    a small set of built-in handlers. Workspace-scoped so each tenant
    schedules its own jobs.

    ``schedule`` is one of:
      * ``{"interval_seconds": int}`` — fixed interval
      * ``{"cron": "0 */6 * * *"}``    — cron expression (UTC)

    ``target_id`` is the FK kind-specific:
      * ``kind="drift_monitor"``  → deployment_id
      * ``kind="retrain"``        → experiment_id
    """

    __tablename__ = "scheduled_jobs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_id: Mapped[str | None] = mapped_column(String(36), index=True)
    schedule: Mapped[dict] = mapped_column(JSON, nullable=False)
    spec: Mapped[dict | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_run_run_id: Mapped[str | None] = mapped_column(String(36))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class WebhookSubscription(UUIDMixin, TimestampMixin, Base):
    """Outgoing webhook target — fired on platform events.

    Spec § 12.4. Each row matches a workspace + a list of event types
    (e.g. ``run.succeeded``, ``run.failed``, ``deployment.created``,
    ``drift.alert``). Payloads are JSON-POSTed to ``url``; an HMAC of
    the body using ``secret`` is sent in ``X-PyCaret-Signature``.

    ``filters`` is a free-form match dict (e.g. ``{"experiment_id": "..."}``);
    rows whose filters subset-match the event's payload are fired.
    """

    __tablename__ = "webhook_subscriptions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    event_types: Mapped[list] = mapped_column(JSON, nullable=False)
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    filters: Mapped[dict | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status_code: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class Notebook(UUIDMixin, TimestampMixin, Base):
    """Phase 8: a Jupyter notebook tracked by the platform.

    The actual ``.ipynb`` file lives on object storage (Phase 2) at
    ``object_uri``; we never inline its bytes. ``kernel`` is the kernel
    spec to launch (e.g. ``python3``, ``ir``, ``julia-1.9``); ``path`` is
    the path-in-repo for users who've enabled Git sync (Phase 5).
    """

    __tablename__ = "notebooks"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    # Path inside the project's repo (drives Git sync layout). Defaults
    # to ``notebooks/<name>.ipynb`` when not provided.
    path: Mapped[str | None] = mapped_column(String(512))
    kernel: Mapped[str] = mapped_column(String(64), default="python3", nullable=False)
    # ``file://`` or ``s3://`` URI pointing at the saved .ipynb bytes.
    object_uri: Mapped[str | None] = mapped_column(String(1024))
    description: Mapped[str | None] = mapped_column(Text)
    last_executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Who saved the stored bytes last (None until the first save). The browser
    # editor warns before "Add data" when this is somebody else.
    last_modified_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class NotebookSession(UUIDMixin, TimestampMixin, Base):
    """Phase 8: a live JupyterLab container hosting one notebook.

    One Session per (user, notebook) typically. The Notebook Manager
    spawns a container, allocates a port, and stamps ``container_id`` +
    ``port`` so the proxy can forward to it. Idle sessions are
    reaped by the manager's housekeeping loop after
    ``idle_timeout_seconds``.

    ``token`` is the per-session JupyterLab token — embedded into the
    iframe URL so the user authenticates without seeing a prompt.
    Stored unhashed for v1 (only the user who owns the session sees
    it); a future cut wraps it through the Secret store.
    """

    __tablename__ = "notebook_sessions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    notebook_id: Mapped[str] = mapped_column(
        ForeignKey("notebooks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # ``starting`` | ``running`` | ``stopping`` | ``stopped`` | ``failed``.
    status: Mapped[str] = mapped_column(String(16), default="starting", nullable=False, index=True)
    # Container handle from the Docker / Kubernetes manager — opaque
    # string the manager understands. Empty for the in-memory test
    # backend used in CI.
    container_id: Mapped[str | None] = mapped_column(String(128))
    # Host port the platform proxy forwards to. NULL until ``running``.
    port: Mapped[int | None] = mapped_column(Integer)
    token: Mapped[str | None] = mapped_column(String(128))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idle_timeout_seconds: Mapped[int] = mapped_column(Integer, default=1800, nullable=False)
    # Resource caps the manager applies to the container.
    cpu_limit: Mapped[float | None] = mapped_column(Float)
    memory_mb_limit: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)


class NotebookServer(UUIDMixin, TimestampMixin, Base):
    """A user's real Jupyter server (per user and workspace) on a compute agent or container.

    Never runs on the API host in production. ``status``: ``pending`` (queued for the agent),
    ``starting``, ``running``, ``stopping``, ``stopped``, ``failed``. ``jupyter_token_enc`` is
    the token only the API / agent know (encrypted at rest); the browser never sees it.
    """

    __tablename__ = "notebook_servers"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="My notebook server")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    runtime: Mapped[str] = mapped_column(String(16), nullable=False, default="agent")
    # ``jupyterlab`` | ``code-server``
    flavor: Mapped[str] = mapped_column(String(16), nullable=False, default="jupyterlab")
    size: Mapped[str] = mapped_column(String(24), nullable=False, default="small")
    cpu: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    memory_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=2048)
    gpu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    access: Mapped[str] = mapped_column(String(12), nullable=False, default="full")
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    image: Mapped[str | None] = mapped_column(String(256))
    handle: Mapped[str | None] = mapped_column(String(128))
    # ``host:port`` the proxy dials for direct runtimes (``docker``); empty for the agent tunnel.
    upstream: Mapped[str | None] = mapped_column(String(128))
    home_volume: Mapped[str] = mapped_column(String(96), nullable=False)
    jupyter_token_enc: Mapped[str | None] = mapped_column(Text)
    api_key_id: Mapped[str | None] = mapped_column(String(36), index=True)
    api_key_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idle_timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_reason: Mapped[str | None] = mapped_column(String(24))
    tunnel_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SSH was asked for at start: the agent publishes sshd and relays it through the tunnel.
    ssh_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    error: Mapped[str | None] = mapped_column(Text)


class NotebookCommand(UUIDMixin, TimestampMixin, Base):
    """Work for a compute agent: start / stop a server, refresh its key, run a notebook.

    ``payload_enc`` holds the encrypted JSON payload (it may carry the kernel API key); it is
    blanked once the command is finished.
    """

    __tablename__ = "notebook_commands"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    server_id: Mapped[str | None] = mapped_column(String(36), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # start_server | stop_server | refresh_credentials | run_notebook
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    # queued | claimed | done | failed
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued", index=True)
    payload_enc: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotebookUsage(UUIDMixin, TimestampMixin, Base):
    """Seconds of notebook-server time a workspace used in a UTC month (``period`` = ``YYYY-MM``)."""

    __tablename__ = "notebook_usage"
    __table_args__ = (UniqueConstraint("workspace_id", "period", name="uq_notebook_usage_ws_period"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class NotebookVersion(UUIDMixin, Base):
    """An immutable saved state of a notebook."""

    __tablename__ = "notebook_versions"
    __table_args__ = (UniqueConstraint("notebook_id", "version", name="uq_notebook_version"),)

    notebook_id: Mapped[str] = mapped_column(
        ForeignKey("notebooks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    object_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # save | git | restore | upload
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="save")
    message: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class NotebookRun(UUIDMixin, TimestampMixin, Base):
    """One parameterised execution of a notebook on a compute agent (papermill-style)."""

    __tablename__ = "notebook_runs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    notebook_id: Mapped[str] = mapped_column(
        ForeignKey("notebooks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int | None] = mapped_column(Integer)
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    # queued | running | succeeded | failed | cancelled
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued", index=True)
    trigger: Mapped[str] = mapped_column(String(12), nullable=False, default="manual")
    parameters: Mapped[dict | None] = mapped_column(JSON)
    schedule_id: Mapped[str | None] = mapped_column(String(36), index=True)
    output_uri: Mapped[str | None] = mapped_column(String(1024))
    output_sha256: Mapped[str | None] = mapped_column(String(64))
    output_bytes: Mapped[int | None] = mapped_column(Integer)
    error_cells: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class DeviceAuthorization(UUIDMixin, TimestampMixin, Base):
    """CLI sign-in (device flow): the CLI polls with ``device_hash`` until a user approves ``user_code``."""

    __tablename__ = "device_authorizations"

    device_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_code: Mapped[str] = mapped_column(String(12), unique=True, nullable=False, index=True)
    client_name: Mapped[str] = mapped_column(String(64), nullable=False, default="mymlflow-cli")
    # pending | approved | denied | consumed
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", index=True)
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Analysis(UUIDMixin, TimestampMixin, Base):
    """Phase 11: a Statistical-computing peer to Experiment.

    Each Analysis is one *typed* statistical procedure (t-test, ANOVA,
    Chi-square, OLS diagnostics, Kaplan–Meier, ARIMA, …) over a
    DataSource. The ``kind`` discriminator drives both the validator
    and the result-renderer.

    Like Experiment, an Analysis can have many Runs (Phase 0 Run
    semantics — every execution captures inputs in ``snapshot`` and
    stamps results into the Run row). For analyses, the metrics dict
    on the Run carries (test_statistic, p_value, effect_size, ci_low,
    ci_high, interpretation) and the params dict carries the inputs
    (grouping_column, measure_column, …).
    """

    __tablename__ = "analyses"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # ``ttest`` | ``welch_ttest`` | ``paired_ttest`` | ``mannwhitney`` |
    # ``anova_oneway`` | ``anova_twoway`` | ``kruskal`` | ``chi2`` |
    # ``fisher`` | ``cramers_v`` | ``ols`` | ``kaplan_meier`` |
    # ``logrank`` | ``cox_ph`` | ``arima`` | ``prophet`` ; free-form so
    # adding a new procedure is one new key + one new module.
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # Persistent inputs the user picked (column names, group keys,
    # alpha, etc.). Each Run captures a snapshot at dispatch.
    params: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"),
        index=True,
    )
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class AlertRule(UUIDMixin, TimestampMixin, Base):
    """Phase 10: declarative threshold over a deployment metric.

    Rules evaluate on a rolling window. When the predicate trips, the
    worker emits to a Destination (Slack webhook, email recipient list,
    webhook URL). De-duplication is by (rule_id, deployment_id, window)
    so a long-running breach only pages once per window.
    """

    __tablename__ = "alert_rules"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Metric key the rule reads (e.g. ``p95_latency_ms``, ``error_rate``,
    # ``drift_score``, ``requests_per_minute``).
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    # ``gt`` | ``gte`` | ``lt`` | ``lte`` | ``eq`` — the rule fires when
    # ``metric <comparator> threshold`` over ``window_seconds``.
    comparator: Mapped[str] = mapped_column(String(8), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    # ``slack`` | ``email`` | ``webhook`` (free-form for future
    # destinations: PagerDuty, MS Teams, …).
    destination_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # JSON config — Slack ``{"webhook_url": "..."}``, email
    # ``{"to": ["..."]}``, webhook ``{"url": "..."}``.
    destination_config: Mapped[dict] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(32))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class MetricPoint(UUIDMixin, TimestampMixin, Base):
    """Phase 10: simple roll-up time-series row.

    Deliberately not TimescaleDB-shaped — Phase 10 ships a portable
    "good enough" table that works on SQLite + Postgres. When volume
    demands it, a future cut swaps in the Timescale extension on
    Postgres; the read API stays the same.

    One row per (deployment_id, metric, ts_bucket). The bucket size is
    settable per metric (default 60s for latency, 300s for drift, etc.).
    """

    __tablename__ = "metric_points"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), index=True
    )
    metric: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ts_bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    extra: Mapped[dict | None] = mapped_column(JSON)


class ApprovalWorkflow(UUIDMixin, TimestampMixin, Base):
    """Phase 12: required-approval gate on a sensitive action.

    Configurable per (workspace, target_kind, action) — e.g. require N
    approvals on ``promote_to_production`` for any
    ``registered_model_version``. The actual approval rows are stored
    inline on the workflow; once N approvers have signed off, the
    backend executes the gated action.
    """

    __tablename__ = "approval_workflows"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # ``registered_model_version`` | ``deployment`` | ``project_delete`` | …
    target_kind: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # ``promote_to_production`` | ``create`` | ``delete`` | ``rollback``.
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="pending", nullable=False, index=True
    )  # pending | approved | rejected | executed | cancelled
    required_approvals: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # ``[{"user_id": "...", "approved_at": "...", "comment": "..."}, ...]``
    approvals: Mapped[list | None] = mapped_column(JSON)
    request_payload: Mapped[dict | None] = mapped_column(JSON)
    requested_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class RegisteredModel(UUIDMixin, TimestampMixin, Base):
    """Phase 7: the named, governed thing a Deployment references.

    A RegisteredModel is workspace-scoped and stable across retrains.
    The actual bytes + lineage live on the linked
    :class:`RegisteredModelVersion` rows; the Deployment FK points at
    a specific version so rollback is a one-column update with no
    re-training.

    Separating this from the prior ``pipelines`` table fixes the
    ambiguity where "promoting a trial" both *created* a Pipeline AND
    mutated the trial. In v2 the trial stays clean; promotion creates a
    new Version row attached to a (new or existing) RegisteredModel.
    """

    __tablename__ = "registered_models"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_registered_model_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # The "live" version a Deployment defaults to when created without
    # an explicit version override. ``use_alter=True`` lives on the FK
    # so SQLAlchemy emits an ALTER TABLE rather than a circular CREATE
    # (registered_models references versions which references models).
    current_version_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "registered_model_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_registered_models_current_version_id",
        ),
        index=True,
    )
    tags: Mapped[list[str] | None] = mapped_column(JSON)
    # Key/value tags (``tags`` above stays the list of labels the UI shows).
    kv_tags: Mapped[dict | None] = mapped_column(JSON)
    owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class RegisteredModelVersion(UUIDMixin, TimestampMixin, Base):
    """Phase 7: one promoted Run, scoped to a RegisteredModel.

    Each row is immutable once written: same Run produced the same
    bytes; same bytes get the same sha. Re-promoting the same Trial
    bumps ``version`` and writes a new row, preserving the prior one
    for rollback.

    The promotion lifecycle (``staging`` → ``production`` → ``archived``)
    is the user-facing thing; rollbacks just flip a Deployment to point
    at an older version.
    """

    __tablename__ = "registered_model_versions"

    registered_model_id: Mapped[str] = mapped_column(
        ForeignKey("registered_models.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # Lineage back to the exact execution that produced these bytes.
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    trial_id: Mapped[str | None] = mapped_column(
        ForeignKey("trials.id", ondelete="SET NULL"), index=True
    )
    stored_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    params: Mapped[dict | None] = mapped_column(JSON)
    metrics: Mapped[dict | None] = mapped_column(JSON)
    # ``staging`` | ``production`` | ``archived``.
    status: Mapped[str] = mapped_column(String(16), default="staging", nullable=False, index=True)
    promoted_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    # False for a version made from files logged from code: the server never loads
    # those bytes (no deployment, challenger or batch scoring from it).
    deployable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # Where the version came from when registered from code (``runs:/<id>/model``, ``models:/<id>``).
    source: Mapped[str | None] = mapped_column(String(1024))
    logged_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("tracking_logged_models.id", ondelete="SET NULL"), index=True
    )
    kv_tags: Mapped[dict | None] = mapped_column(JSON)


class ModelUpload(UUIDMixin, TimestampMixin, Base):
    """A model file trained elsewhere and uploaded to be served here (``model_upload``).

    The original bytes live under the ``byo-quarantine`` object prefix and are never loaded by
    the server process: pickle-based and native booster files are opened only by the sandbox
    child, ONNX files only by the ONNX checks. ``report`` is what the sandbox found (framework,
    task, columns, classes, versions, warnings, sample outputs, ONNX conversion). Registering
    makes a server-written Pipeline + RegisteredModelVersion (``source = "upload"``).
    """

    __tablename__ = "model_uploads"
    __table_args__ = (Index("ix_model_uploads_ws_created", "workspace_id", "created_at"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    #: ``onnx`` | ``pickle`` | ``xgboost_json`` | ``xgboost_ubj`` | ``lightgbm_txt`` | ``catboost_cbm``
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    #: The ONNX file converted from the original when it answers the same (served instead).
    onnx_uri: Mapped[str | None] = mapped_column(String(1024))
    #: ``validated`` | ``failed`` | ``registered``
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="validated")
    error_code: Mapped[str | None] = mapped_column(String(64))
    report: Mapped[dict | None] = mapped_column(JSON)
    #: Up to a few hundred rows of the sample data (test-panel example and drift reference).
    sample: Mapped[dict | None] = mapped_column(JSON)
    pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="SET NULL"), index=True
    )
    registered_model_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_model_versions.id", ondelete="SET NULL"), index=True
    )


class GitRepository(UUIDMixin, TimestampMixin, Base):
    """Phase 5: a Git repo a project syncs Experiments / Trials / Runs to.

    One Project ↔ at most one Git repo (v1). Auth is via a workspace
    Secret (PAT for now; GitHub-app + GitLab-app installations land in
    a future cut). Sync is one-way: backend export → repo on every Run
    completion. Repo as source-of-truth is explicitly out of scope.
    """

    __tablename__ = "git_repositories"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # ``github`` | ``gitlab`` | ``gitea`` | ``bitbucket``.
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # The clone URL the worker uses (``https://github.com/owner/repo``).
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(128), default="main", nullable=False)
    # Subdir under which exported YAML lands (default repo root).
    path_prefix: Mapped[str | None] = mapped_column(String(256))
    # PAT or app-install credential (encrypted at rest via Secret).
    secret_id: Mapped[str | None] = mapped_column(
        ForeignKey("secrets.id", ondelete="SET NULL"), index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # When set, the orchestrator enqueues a ``git_publish`` Job each
    # time a Run in this repo's linked project flips to ``succeeded``.
    # No-op for repos without ``project_id``.
    auto_publish: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    last_push_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_push_status: Mapped[str | None] = mapped_column(String(32))
    last_push_sha: Mapped[str | None] = mapped_column(String(64))
    last_push_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class Connection(UUIDMixin, TimestampMixin, Base):
    """Phase 4: a credentialed link to an external data source.

    Splits **how to connect** (Connection — db host/port/secret) from
    **what to register** (DataSource — a specific table/file/path inside
    that Connection). A workspace typically has one Postgres Connection
    and many DataSource rows pointing at different tables.

    The actual credentials live in ``secrets`` (encrypted at rest) and
    are referenced by ``secret_id`` — never inlined in ``config``.
    """

    __tablename__ = "connections"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # ``postgres`` | ``snowflake`` | ``bigquery`` | ``s3`` | ``http`` | …
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # Driver-specific connection params (host, port, database name, region…).
    # Anything secret lives in the linked Secret instead.
    config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    secret_id: Mapped[str | None] = mapped_column(
        ForeignKey("secrets.id", ondelete="SET NULL"), index=True
    )
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_status: Mapped[str | None] = mapped_column(String(32))
    last_test_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class Secret(UUIDMixin, TimestampMixin, Base):
    """Phase 4: workspace-scoped encrypted secret store.

    Generic enough to back any credential — Postgres password, S3 keys,
    Snowflake token, OpenAI key — without a per-kind table per phase.
    ``value_encrypted`` carries the ciphertext (Fernet, same key as
    ``LLMProviderSetting.api_key_encrypted``); plaintext is never logged.
    """

    __tablename__ = "secrets"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # Discriminator so we can list "all DB passwords" or "all API keys"
    # in the secret picker. ``opaque`` covers everything else.
    kind: Mapped[str] = mapped_column(String(32), default="opaque", nullable=False, index=True)
    value_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # Stable hint for the UI ("**********xyz") without ever decrypting.
    last4: Mapped[str | None] = mapped_column(String(8))
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class Dataset(UUIDMixin, TimestampMixin, Base):
    """Phase 4: a *versioned* snapshot of a DataSource.

    A DataSource is the abstract pointer ("the orders table on prod
    Postgres"). A Dataset is one materialised cut of that pointer at a
    point in time — schema, row count, byte count, optional snapshot
    URI. Re-running the same DataSource produces a new Dataset version,
    which is what Experiment/Run rows actually reference for lineage.

    Snapshot URIs land in object storage (Phase 2) and are optional —
    small DataSources can be re-pulled on demand without materialising.
    """

    __tablename__ = "datasets"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 1-based per-DataSource version number; the orchestrator bumps it
    # on every successful refresh.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str | None] = mapped_column(String(128))
    # Column list + dtypes captured at introspection time.
    schema_json: Mapped[dict | None] = mapped_column(JSON)
    row_count: Mapped[int | None] = mapped_column(Integer)
    byte_count: Mapped[int | None] = mapped_column(Integer)
    # Pointer to a frozen copy in object storage. NULL when the snapshot
    # wasn't materialised (e.g. cheap small CSVs we re-read each run).
    snapshot_uri: Mapped[str | None] = mapped_column(String(1024))
    sample_uri: Mapped[str | None] = mapped_column(String(1024))
    # SHA-256 of the snapshot content (order-insensitive row hash for databases).
    content_hash: Mapped[str | None] = mapped_column(String(64))
    # Column changes against the previous active version:
    # ``[{"kind": added|removed|renamed|type_changed, "column", ...}]``.
    schema_changes: Mapped[list | None] = mapped_column(JSON)
    # What made this version: manual | schedule | first_use | create.
    trigger: Mapped[str | None] = mapped_column(String(16))
    # ``active`` versions are what runs read; a ``held`` one (a scheduled refresh whose
    # columns changed in a breaking way) waits for a person to accept it.
    status: Mapped[str] = mapped_column(
        String(12), default="active", nullable=False, server_default="active"
    )
    # Previous version of the same data source (set on insert, see ``dataval.versions``).
    parent_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Kind of the data source when this version was made (csv_upload, postgres, ...).
    source_kind: Mapped[str | None] = mapped_column(String(32))
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class Lineage(UUIDMixin, TimestampMixin, Base):
    """Phase 4: append-only edge log for the DAG viewer.

    One row per directed edge: Dataset → Experiment, Run →
    RegisteredModelVersion, Deployment → Run, etc. Lets the UI render
    a graph by walking outbound from any node.

    ``source_kind`` / ``target_kind`` are open strings (no FK polymorphism)
    so future entities slot in without a schema change. ``relation`` is a
    short verb (``trained_on``, ``produced``, ``deployed_from``) that
    drives edge labels in the viewer.
    """

    __tablename__ = "lineage"

    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    target_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    # Free-form extras: metric values, version numbers, hashes the UI
    # surfaces on hover.
    metadata_json: Mapped[dict | None] = mapped_column(JSON)


class Job(UUIDMixin, TimestampMixin, Base):
    """Phase 1: queueable unit of work.

    Every async operation (training a Run, refreshing a Dataset sample,
    running a batch-predict) becomes a Job row. The current in-process
    executor and the future Redis/RQ worker pool both read from this
    table — so we can flip the executor backend by env var without
    touching call sites.

    Lifecycle: ``queued`` → ``running`` → ``succeeded`` | ``failed`` |
    ``cancelled``. Retries bump ``attempts``; ``locked_by`` carries the
    worker id while a Job is in-flight so a crashed worker's Jobs can
    be re-queued cleanly.
    """

    __tablename__ = "jobs"

    # What kind of unit-of-work this row represents. Used to route to
    # the right worker handler. ``run`` is the only kind in Phase 1;
    # ``dataset_refresh``, ``drift_check``, ``batch_predict`` land in
    # later phases without schema changes.
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    # Optional FK back to the Run this Job executes. Nullable because
    # future Job kinds (drift, batch-predict) don't necessarily map 1:1
    # to a Run row.
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    # Free-form payload — the worker reads this to drive execution.
    # For ``kind=run``, this is the orchestrator's RunSpec serialised
    # as JSON; future kinds dictate their own shape.
    payload: Mapped[dict | None] = mapped_column(JSON)
    # Retry bookkeeping. ``attempts`` increments on every dispatch
    # attempt; ``max_attempts`` clamps it; ``next_retry_at`` lets the
    # worker pull due-now retries with a single query.
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Worker that currently owns this Job. NULL when queued or terminal.
    locked_by: Mapped[str | None] = mapped_column(String(128), index=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    # Which queue this Job belongs to. Phase 14 uses this to route to
    # worker classes (cpu-heavy / gpu / inference); Phase 1 default is
    # always ``default``.
    queue: Mapped[str] = mapped_column(String(32), default="default", nullable=False, index=True)
    # Optional grouping key — multiple Jobs belonging to one user click
    # share a ``correlation_id`` so logs/audits can join them.
    correlation_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Free-form resource hints the dispatcher writes and a GPU-aware
    # worker pool reads. Today the worker still serves every queue,
    # but a "gpu" worker can filter for ``requested_resources.gpu == 1``
    # before claiming the row. Phase 14.
    requested_resources: Mapped[dict | None] = mapped_column(JSON)
    # Compute agent this Job is assigned to (bring-your-own compute). Such Jobs
    # are never put on Redis nor run in-process: only that agent can claim them.
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    # Last sign of life from the agent running this Job (claim / heartbeat).
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the agent has sent for this Job so far: event rows and their bytes (hard
    # per-job caps), and how many times it downloaded the dataset.
    event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    event_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    data_downloads: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


class ComputeAgent(UUIDMixin, TimestampMixin, Base):
    """A machine of a workspace that trains for it (laptop, on-prem, cloud GPU VM).

    The agent authenticates with a per-agent token; only its sha256 is stored.
    ``info`` is what the agent reported about itself (cpu, ram, gpus, ...).
    """

    __tablename__ = "compute_agents"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    token_rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    info: Mapped[dict | None] = mapped_column(JSON)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when the platform launched this agent as a node of a compute pool (managed compute).
    pool_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_pools.id", ondelete="SET NULL"), index=True
    )


class AgentArtifact(UUIDMixin, TimestampMixin, Base):
    """Something a compute agent uploaded, kept apart from server-made artifacts.

    ``kind`` is ``model`` (a pickle: NEVER loaded by the server) or ``onnx``.
    ``status``: ``quarantined`` (pickle, always), ``verified`` / ``rejected`` /
    ``unverified`` (ONNX, see ``agents/onnx_check.py``).
    """

    __tablename__ = "agent_artifacts"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    trial_id: Mapped[str | None] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="quarantined")
    stored_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    detail: Mapped[str | None] = mapped_column(String(300))


class ExperimentTemplate(UUIDMixin, TimestampMixin, Base):
    """Saved experiment configuration that can be reused as a starting point.

    Spec § 4.14. A workspace admin captures a known-good ``setup_params``
    dict + plan defaults (``plan_params``) and surfaces it on the New
    Experiment screen so users can pick a template instead of filling out
    the dynamic form from scratch.
    """

    __tablename__ = "experiment_templates"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    task: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    setup_params: Mapped[dict] = mapped_column(JSON, nullable=False)
    plan_params: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class Trial(UUIDMixin, TimestampMixin, Base):
    """One fitted-pipeline candidate inside a Run.

    Phase 0-v2 model (matches PyCaret 3.x convention):

        Run ──▶ contains 1..N Trials (one per algorithm candidate)

    A Trial is its own scheduled unit of work. When the orchestrator
    receives a ``compare`` Run, it decomposes it into N Trial rows
    (status=queued) + N Job rows (kind="trial") — one per algorithm.
    Workers pick the Trial-Jobs up independently, run
    ``create_model(model_id)``, and stamp the matching Trial row with
    its metrics + artifact + status. The Run's status is derived from
    the aggregate of its Trials' statuses.

    Each Trial owns its artifact pointer (``stored_path``) and metrics
    JSON; lineage between Trials across Runs (tune of X, blend of [Y,
    Z]) lives in ``parent_trial_ids``.
    """

    __tablename__ = "trials"

    # Parent Run — required for compare/standard trials; nullable
    # only because retired-from-Phase-0 rows survived the migration.
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Denorm so listing all trials in an Experiment doesn't need a join.
    experiment_id: Mapped[str | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Stable display name. Defaults to ``model_id`` when the
    # orchestrator creates the row; user-editable post-hoc.
    name: Mapped[str | None] = mapped_column(String(128))
    # Engine model id (``"lr"``, ``"rf"``, …). For ensembles / blends
    # / stacks, holds the synthetic id of the meta-pipeline
    # (e.g. ``stacked``) so the UI can still group / colour by it.
    model_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # ``compare | tuned | ensembled | blended | stacked | manual``.
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="compare", index=True
    )
    # Per-Trial lifecycle. Each Trial is its own scheduled unit of
    # work — workers flip this independently. The Run's status is the
    # aggregate of every Trial under it.
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="succeeded", server_default="succeeded", index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    # Leaderboard position within the parent Run (1 = best). Cached by
    # the orchestrator after all trials in the Run finish.
    rank: Mapped[int | None] = mapped_column(Integer, index=True)
    is_best: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Dummy-model reference trial added to every supervised compare run.
    # Never ranked / best / promotable; still listed in leaderboards.
    is_baseline: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    # Per-Trial metrics + fitted-artifact pointer. Workers stamp these
    # when they finish ``create_model``.
    metrics: Mapped[dict | None] = mapped_column(JSON)
    stored_path: Mapped[str | None] = mapped_column(String(1024))
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    params: Mapped[dict | None] = mapped_column(JSON)
    # Explainability + overfit signal computed at finalisation
    # (``runs/explain.py``); None when not computed or it failed.
    explain: Mapped[dict | None] = mapped_column(JSON)
    # Last bias / fairness analysis of the holdout (``fairness/analysis.py``);
    # None until a person runs it. Read by the PDF report.
    fairness: Mapped[dict | None] = mapped_column(JSON)
    # Fairness at the decision (cut-off, approval and error rates per group; `fairness/lending.py`).
    fairness_decision: Mapped[dict | None] = mapped_column(JSON)
    # Lineage — non-empty for tune/ensemble (1 source) and blend/stack (N).
    parent_trial_ids: Mapped[list[str] | None] = mapped_column(JSON)
    # Groups Trials spawned by one user action (e.g. a compare_models
    # click that emits 22 Trials, OR a tune action that produces 1).
    created_by_action_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Once a Trial is promoted to the registry, this points at the
    # resulting Pipeline row. Migrated to RegisteredModel in Phase 7.
    fitted_pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="SET NULL"), index=True
    )
    # Free-form annotation editable from the trial detail page.
    notes: Mapped[str | None] = mapped_column(Text)
    # Where the model was trained: ``server`` or ``agent`` (a compute agent of
    # the workspace). An agent trial never has a ``stored_path``: its pickle is
    # quarantined and the server never loads it (see ``agents/trust.py``).
    origin: Mapped[str] = mapped_column(
        String(16), nullable=False, default="server", server_default="server"
    )
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )

    run: Mapped[Run | None] = relationship(back_populates="trials")
    experiment: Mapped[Experiment | None] = relationship(back_populates="trials")


class BatchPrediction(UUIDMixin, TimestampMixin, Base):
    """File-based batch prediction against a Deployment.

    The caller uploads a CSV / Excel / Parquet file; a background job
    validates its columns against the deployed model's input schema,
    appends predictions (plus class probabilities for classifiers) and
    stores the result file in the object store. ``job_id`` links the
    queue row (``kind="batch_predict_file"``) that executes it.
    """

    __tablename__ = "batch_predictions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    # queued | running | succeeded | failed
    status: Mapped[str] = mapped_column(String(16), default="queued", nullable=False, index=True)
    # csv | excel | parquet
    input_format: Mapped[str] = mapped_column(String(16), nullable=False)
    input_filename: Mapped[str | None] = mapped_column(String(255))
    input_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    input_bytes: Mapped[int | None] = mapped_column(Integer)
    output_uri: Mapped[str | None] = mapped_column(String(1024))
    output_filename: Mapped[str | None] = mapped_column(String(255))
    n_rows: Mapped[int | None] = mapped_column(Integer)
    options: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    # Structured validation detail, e.g. {"missing_columns": [...], "extra_columns": [...]}.
    error_details: Mapped[dict | None] = mapped_column(JSON)
    # Non-fatal notices, e.g. column validation skipped (list of strings).
    warnings: Mapped[list | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ScaleDataset(UUIDMixin, TimestampMixin, Base):
    """A dataset stored as partitioned Parquet in the object store (``scale/``).

    Written by a streamed extraction of a data source (``origin="extract"``),
    an out-of-core recipe (``"recipe"``) or a partitioned batch prediction
    (``"batch_output"``). ``partitions_json`` lists ``{uri, rows, bytes}`` per
    part (every uri is checked to be this dataset's own key before it is read);
    ``schema_json`` is ``{columns: [{name, type}], row_bytes}``; ``stats_json``
    caches the out-of-core profile.
    """

    __tablename__ = "scale_datasets"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    # extract | recipe | batch_output
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="extract")
    # queued | running | ready | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    n_rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    n_columns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_partitions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    schema_json: Mapped[dict | None] = mapped_column(JSON)
    partitions_json: Mapped[list | None] = mapped_column(JSON)
    stats_json: Mapped[dict | None] = mapped_column(JSON)
    # The push-down request (filters / columns / aggregations) and on-cap choice.
    spec_json: Mapped[dict | None] = mapped_column(JSON)
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    progress: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[dict | None] = mapped_column(JSON)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ScaleTask(UUIDMixin, TimestampMixin, Base):
    """One partition of a distributed batch prediction (``scale/batch.py``).

    Claimed by a queue worker, a local thread or a compute agent; ``lease_until``
    is pushed forward while it runs, and a task whose lease expired is queued
    again (resume). ``output_uri`` is the scored partition (Parquet).
    """

    __tablename__ = "scale_tasks"
    __table_args__ = (UniqueConstraint("batch_prediction_id", "index", name="uq_scale_task_part"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    batch_prediction_id: Mapped[str] = mapped_column(
        ForeignKey("batch_predictions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    # queued | running | succeeded | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    input_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    output_uri: Mapped[str | None] = mapped_column(String(1024))
    output_rows: Mapped[int | None] = mapped_column(BigInteger)
    # Who ran it: "local", "worker:<id>" or "agent:<id>".
    runner: Mapped[str | None] = mapped_column(String(128))
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PredictionSchedule(UUIDMixin, TimestampMixin, Base):
    """A deployment's scheduled prediction: score a data source on a timetable.

    Every run re-reads the data source, predicts, filters / sorts the result
    and delivers it (mail to workspace members, a private CSV link, a signed
    webhook). ``created_by`` is the identity the runs act as: a run stops
    (and the schedule pauses) when that person leaves the workspace.

    ``timetable`` is ``{"frequency": "daily"|"weekly"|"monthly"|"cron", "hour": 0-23,
    "minute": 0-59, "weekday": 0-6 (Monday = 0), "day": 1-28, "cron": "..."}``
    in ``timezone``. ``output`` is ``{"filters": [{"column", "op", "value"}],
    "sort": {"column", "descending"}, "top_n", "columns": [...]}`` and
    ``delivery`` is ``{"email": {"enabled", "user_ids"}, "link": {"enabled"},
    "webhook": {"enabled"}}``. The private link's token is shown once; only
    its SHA-256 is stored (``link_token_hash``).
    """

    __tablename__ = "prediction_schedules"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timetable: Mapped[dict] = mapped_column(JSON, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    output: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    delivery: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    link_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    link_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    link_rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    #: Set when the failure mail went out; cleared by the next success, so a
    #: run that keeps failing mails its owner once, not on every run.
    failure_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class DriverDigest(UUIDMixin, TimestampMixin, Base):
    """A saved "why did it change" analysis that refreshes on a timetable.

    Every run re-reads the data source, runs the key-driver analysis in
    ``config`` (see ``pycaret_server.drivers``), writes the summary (with the
    workspace's LLM when ``use_llm`` and one is configured, else a template),
    keeps the newest result in ``latest`` and mails the chosen members.
    ``created_by`` is the identity runs act as: the digest pauses when that
    person can no longer edit the workspace.
    """

    __tablename__ = "driver_digests"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    timetable: Mapped[dict] = mapped_column(JSON, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    use_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    delivery: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    latest: Mapped[dict | None] = mapped_column(JSON)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_error_params: Mapped[dict | None] = mapped_column(JSON)
    failure_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class PredictionRun(UUIDMixin, TimestampMixin, Base):
    """One execution of a :class:`PredictionSchedule`, with its result file."""

    __tablename__ = "prediction_runs"

    schedule_id: Mapped[str] = mapped_column(
        ForeignKey("prediction_schedules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    # queued | running | succeeded | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    # schedule | manual
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="schedule")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    rows_in: Mapped[int | None] = mapped_column(Integer)
    rows_matched: Mapped[int | None] = mapped_column(Integer)
    rows_out: Mapped[int | None] = mapped_column(Integer)
    output_uri: Mapped[str | None] = mapped_column(String(1024))
    output_bytes: Mapped[int | None] = mapped_column(Integer)
    #: The file is deleted after ``pred_result_retention_days`` (history stays).
    output_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict | None] = mapped_column(JSON)
    #: ``{"summary": {...}, "email": {"sent", "skipped", "reason"}, "webhook": ...}``.
    details: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ActionDestination(UUIDMixin, TimestampMixin, Base):
    """Where an action rule sends its message (webhook, Slack, Telegram, email, ...).

    ``url_encrypted`` / ``secret_encrypted`` hold the parts that are secrets
    (a Slack or Zapier hook URL carries a token, a Telegram bot token is the
    password of the bot); the API only ever returns a hint. ``config`` keeps
    the harmless part (Telegram chat id, mail recipients, the host shown to people).
    """

    __tablename__ = "action_destinations"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # webhook | zapier | make | n8n | slack | telegram | email
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    url_encrypted: Mapped[str | None] = mapped_column(Text)
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ActionRule(UUIDMixin, TimestampMixin, Base):
    """A rule: when this happens on the deployment and the result looks like this, tell that destination."""

    __tablename__ = "action_rules"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    destination_id: Mapped[str] = mapped_column(
        ForeignKey("action_destinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # prediction.completed | drift.alert | retrain.finished | deployment.error
    trigger: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    condition: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    template: Mapped[str | None] = mapped_column(Text)
    sample_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ActionDelivery(UUIDMixin, TimestampMixin, Base):
    """One firing of a rule (or a test): what was sent, how it ended, kept for retry."""

    __tablename__ = "action_deliveries"

    rule_id: Mapped[str] = mapped_column(
        ForeignKey("action_rules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    destination_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    # sent | failed | skipped
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict | None] = mapped_column(JSON)
    #: Compact event data (no secrets, a few sample rows at most): the retry re-sends it.
    payload: Mapped[dict | None] = mapped_column(JSON)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExternalDeployment(UUIDMixin, TimestampMixin, Base):
    """A model served on the customer's own platform, monitored from Studio.

    Each row owns a hidden ``Deployment`` (``status="external"``, never
    served in-house) so records ingested through the scoped key land in the
    same ``prediction_logs`` / ``metric_points`` storage the in-house
    monitoring and drift screens already read. The ingestion key is shown
    once; only its SHA-256 hash is kept, and it authenticates exactly this
    row.
    """

    __tablename__ = "external_deployments"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    trial_id: Mapped[str | None] = mapped_column(
        ForeignKey("trials.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # docker | aws-ecs | aws-sagemaker | azure-containerapps | gcp-cloudrun | kubernetes | other
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    url: Mapped[str | None] = mapped_column(String(1024))
    # Snapshot of the trial's input columns: {"columns": [{name, dtype}], "target": ...}.
    input_schema: Mapped[dict | None] = mapped_column(JSON)
    # A model registered by reference (no platform trial): {name, version, uri, framework, task,
    # target, columns}. ``None`` when ``trial_id`` identifies the model.
    model_ref: Mapped[dict | None] = mapped_column(JSON)
    key_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    key_prefix: Mapped[str | None] = mapped_column(String(24))
    key_rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    key_revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ingest_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


# -----------------------------------------------------------------------------
# drift alerts + guarded retraining (Studio v2, Task 24)
# -----------------------------------------------------------------------------


class DriftAlert(UUIDMixin, TimestampMixin, Base):
    """A breach of a deployment's per-feature PSI threshold.

    Thresholds live on the deployment's ``drift_monitor`` ``ScheduledJob``
    spec (``psi_threshold`` + optional ``feature_thresholds``); the existing
    ``AlertRule`` table models metric-window rules and keeps no history, so
    fired drift alerts get their own record here. One row stays ``open`` (or
    ``acknowledged``) while the breach persists: later breaching checks bump
    ``occurrences`` instead of creating new rows, so notifications fire once
    per incident. A clean check resolves it.
    """

    __tablename__ = "drift_alerts"
    # At most one live (open or acknowledged) alert per deployment: the alert
    # aggregates every breached feature, so the deployment is the scope. Two
    # concurrent checks that both try to open one cannot both succeed.
    __table_args__ = (
        Index(
            "uq_drift_alerts_one_live_per_deployment",
            "deployment_id",
            unique=True,
            sqlite_where=text("status IN ('open', 'acknowledged')"),
            postgresql_where=text("status IN ('open', 'acknowledged')"),
        ),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drift_report_id: Mapped[str | None] = mapped_column(
        ForeignKey("drift_reports.id", ondelete="SET NULL"), index=True
    )
    # open | acknowledged | resolved
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    psi_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    # [{"feature": str, "psi": float, "threshold": float}], worst first.
    breached_features: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    max_psi: Mapped[float] = mapped_column(Float, nullable=False)
    occurrences: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Consecutive clean checks (every evaluated feature below the resolve
    # ratio x threshold). The alert resolves once it reaches ``resolve_after``.
    clean_streak: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Delivery outcome per channel, e.g. {"webhook": "queued", "email": "not_configured"}.
    notifications: Mapped[dict | None] = mapped_column(JSON)


class RetrainDecision(UUIDMixin, TimestampMixin, Base):
    """Audit row for one guarded retrain of a deployment.

    Created ``pending`` when the retrain Run is dispatched, then settled to
    ``promoted`` (a new Pipeline version now backs the deployment), ``kept``
    (the candidate did not beat the current model by the margin, or a metric
    was missing) or ``failed`` (the run failed / produced no candidate).
    ``skipped`` records ticks that did not dispatch (a retrain still in
    flight, external deployment). ``reason`` always says why.
    """

    __tablename__ = "retrain_decisions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schedule_id: Mapped[str | None] = mapped_column(
        ForeignKey("scheduled_jobs.id", ondelete="SET NULL"), index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    # pending | promoted | kept | failed | skipped
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    primary_metric: Mapped[str | None] = mapped_column(String(64))
    higher_is_better: Mapped[bool | None] = mapped_column(Boolean)
    margin: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # absolute | relative
    margin_type: Mapped[str] = mapped_column(String(16), default="absolute", nullable=False)
    current_value: Mapped[float | None] = mapped_column(Float)
    candidate_value: Mapped[float | None] = mapped_column(Float)
    candidate_trial_id: Mapped[str | None] = mapped_column(
        ForeignKey("trials.id", ondelete="SET NULL"), index=True
    )
    previous_pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="SET NULL"), index=True
    )
    new_pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="SET NULL"), index=True
    )
    pipeline_spec_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipeline_specs.id", ondelete="SET NULL"), index=True
    )
    pipeline_spec_version: Mapped[int | None] = mapped_column(Integer)
    dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), index=True
    )
    dataset_version: Mapped[int | None] = mapped_column(Integer)
    # What else the retrain did: ``{"excluded_acted_rows": n, "decision_rule": {...}}``.
    action_notes: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


# -----------------------------------------------------------------------------
# academy (learning.mymlflow.com): learner accounts, progress, exams, certificates
# -----------------------------------------------------------------------------
# Learners are NOT users: they have no workspace, session or API key in the
# app and their tokens are only accepted by /api/v1/academy routes.


class AcademyLearner(UUIDMixin, TimestampMixin, Base):
    """A learning-site account: name + verified email, no password."""

    __tablename__ = "academy_learners"

    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    locale: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AcademyLoginToken(UUIDMixin, TimestampMixin, Base):
    """Single-use 6-digit email code. Only an HMAC-SHA256 (keyed with the JWT secret) is stored.

    ``pending_name`` is the name typed when the code was requested; it is
    applied only once the code is entered right, so asking for a code with
    someone else's address cannot rename that person's account. ``attempts``
    counts wrong guesses; the code dies after a few.
    """

    __tablename__ = "academy_login_tokens"

    learner_id: Mapped[str] = mapped_column(
        ForeignKey("academy_learners.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    pending_name: Mapped[str | None] = mapped_column(String(120))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AcademySession(UUIDMixin, TimestampMixin, Base):
    """Opaque bearer session of the learning site (hash only)."""

    __tablename__ = "academy_sessions"

    learner_id: Mapped[str] = mapped_column(
        ForeignKey("academy_learners.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AcademyProgress(UUIDMixin, TimestampMixin, Base):
    """One completed course step (``step`` = ``"<module>/<step>"``)."""

    __tablename__ = "academy_progress"
    __table_args__ = (
        UniqueConstraint("learner_id", "course_id", "step", name="uq_academy_progress_step"),
    )

    learner_id: Mapped[str] = mapped_column(
        ForeignKey("academy_learners.id", ondelete="CASCADE"), nullable=False, index=True
    )
    course_id: Mapped[str] = mapped_column(String(64), nullable=False)
    step: Mapped[str] = mapped_column(String(160), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AcademyExamAttempt(UUIDMixin, TimestampMixin, Base):
    """One exam attempt. ``plan`` (drawn question ids + option order) never leaves the server."""

    __tablename__ = "academy_exam_attempts"
    __table_args__ = (Index("ix_academy_attempts_learner_course", "learner_id", "course_id"),)

    learner_id: Mapped[str] = mapped_column(
        ForeignKey("academy_learners.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[str] = mapped_column(String(64), nullable=False)
    course_version: Mapped[int] = mapped_column(Integer, nullable=False)
    locale: Mapped[str] = mapped_column(String(8), nullable=False)
    plan: Mapped[list] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    result: Mapped[dict | None] = mapped_column(JSON)
    # Answers saved as the candidate goes ({"q1": ["a"]}); an expired attempt
    # is graded with these.
    answers: Mapped[dict | None] = mapped_column(JSON)


class AcademyExamStart(Base):
    """When an exam was last started, per HASHED email and course.

    Deliberately not tied to the learner row: erasing the account must not
    reset the wait. Holds no name and no address, only an HMAC.
    """

    __tablename__ = "academy_exam_starts"

    email_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AcademyCertificate(UUIDMixin, TimestampMixin, Base):
    """A passed course: one per learner and course, publicly verifiable by ``code``."""

    __tablename__ = "academy_certificates"
    __table_args__ = (
        UniqueConstraint("learner_id", "course_id", name="uq_academy_certificate_course"),
    )

    code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    learner_id: Mapped[str] = mapped_column(
        ForeignKey("academy_learners.id", ondelete="CASCADE"), nullable=False, index=True
    )
    course_id: Mapped[str] = mapped_column(String(64), nullable=False)
    course_version: Mapped[int] = mapped_column(Integer, nullable=False)
    learner_name: Mapped[str] = mapped_column(String(120), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_id: Mapped[str | None] = mapped_column(String(36))


class RunShare(UUIDMixin, TimestampMixin, Base):
    """A public read-only link to a frozen snapshot of one run's results.

    Only the SHA-256 of the token is stored (the token is shown once, at
    creation). ``payload`` is the allowlisted snapshot; the public page reads
    nothing else, so it never touches the dataset or a model.
    """

    __tablename__ = "run_shares"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    show_column_names: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    show_dataset_name: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    include_all_models: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    show_class_labels: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # ``rendering`` until the worker has drawn the charts, then ``ready`` (or ``failed``:
    # the link still shows the ranking). ``image_count`` is kept here so a view never
    # loads the image blobs.
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="rendering", server_default="rendering")
    image_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    image_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    images: Mapped[list[RunShareImage]] = relationship(
        back_populates="share", cascade="all, delete-orphan", order_by="RunShareImage.position"
    )


class DataChatTurn(UUIDMixin, TimestampMixin, Base):
    """One question (or builder query) and its answer on a data source, per user.

    ``plan`` is the validated query plan, ``result`` the capped table it
    produced. The chart is rebuilt from both on read. Bounded per user and
    source (``ask_history_max``) and deletable by its owner.
    """

    __tablename__ = "data_chat_turns"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # llm | builder
    source: Mapped[str] = mapped_column(String(12), nullable=False)
    question: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[dict | None] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    summary: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(128))
    error_code: Mapped[str | None] = mapped_column(String(64))
    # Which approved metric definitions (and versions) the answer used, or that it was ad hoc.
    metric_info: Mapped[dict | None] = mapped_column(JSON)


class RlsPolicy(UUIDMixin, TimestampMixin, Base):
    """A row-level security policy: ``column op value`` evaluated for the viewer (``bi_security``).

    ``value_source`` is ``{"attr": key}``, ``{"role": true}``, ``{"user": true}`` or
    ``{"literal": [..]}``; ``subjects`` lists who the policy applies to.
    """

    __tablename__ = "rls_policies"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="data_source")
    target_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    column: Mapped[str] = mapped_column(String(120), nullable=False)
    op: Mapped[str] = mapped_column(String(8), nullable=False, default="eq")
    value_source: Mapped[dict] = mapped_column(JSON, nullable=False)
    subjects: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class MemberAttribute(UUIDMixin, TimestampMixin, Base):
    """One key / values attribute of a workspace member, read by row-security policies."""

    __tablename__ = "member_attributes"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", "key", name="uq_member_attr"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    values: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class EmbedToken(UUIDMixin, TimestampMixin, Base):
    """Revocation and audit row of a signed embed token (the token itself is not stored)."""

    __tablename__ = "embed_tokens"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    object_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    label: Mapped[str | None] = mapped_column(String(120))
    origins: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    attrs: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class MetricDefinition(UUIDMixin, TimestampMixin, Base):
    """A governed business metric ("Net sales") on one data source (package ``metrics``).

    The content lives in :class:`MetricVersion` rows: a draft is edited in place,
    an approved version is never changed (an edit makes a new draft version).
    """

    __tablename__ = "metric_definitions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "data_source_id", "slug", name="uq_metric_slug"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slug: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    seeded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MetricVersion(UUIDMixin, TimestampMixin, Base):
    """One version of a metric definition: ``status`` draft | approved | superseded."""

    __tablename__ = "metric_versions"
    __table_args__ = (UniqueConstraint("metric_id", "version", name="uq_metric_version"),)

    metric_id: Mapped[str] = mapped_column(
        ForeignKey("metric_definitions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SemanticModel(UUIDMixin, TimestampMixin, Base):
    """A workspace-scoped semantic model: tables, relationships, measures (package ``semantic``).

    The content lives in :class:`SemanticModelVersion` rows (immutable); ``current_version``
    is the one queries use unless they ask for another.
    """

    __tablename__ = "semantic_models"
    __table_args__ = (UniqueConstraint("workspace_id", "slug", name="uq_semantic_model_slug"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slug: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SemanticModelVersion(UUIDMixin, TimestampMixin, Base):
    """One saved version of a semantic model's spec (never edited afterwards)."""

    __tablename__ = "semantic_model_versions"
    __table_args__ = (UniqueConstraint("model_id", "version", name="uq_semantic_model_version"),)

    model_id: Mapped[str] = mapped_column(
        ForeignKey("semantic_models.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Dashboard(UUIDMixin, TimestampMixin, Base):
    """A workspace dashboard (package ``dashboards``): panels over governed metrics and saved queries.

    The content lives in :class:`DashboardVersion` rows; every edit adds one.
    """

    __tablename__ = "dashboards"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DashboardVersion(UUIDMixin, TimestampMixin, Base):
    """One saved document of a dashboard (title, global filters, panels)."""

    __tablename__ = "dashboard_versions"
    __table_args__ = (UniqueConstraint("dashboard_id", "version", name="uq_dashboard_version"),)

    dashboard_id: Mapped[str] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DashboardShare(UUIDMixin, TimestampMixin, Base):
    """A public read-only link to a frozen render of a dashboard (only the token's SHA-256 is stored)."""

    __tablename__ = "dashboard_shares"

    dashboard_id: Mapped[str] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    filters: Mapped[dict | None] = mapped_column(JSON)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)


class LLMExtractJob(UUIDMixin, TimestampMixin, Base):
    """Zero-shot labeling / extraction on a text column (package ``llm_extract``).

    Created by a preview (status ``previewed``), started by the user's approval, run by a
    worker thread or the queue. ``results`` is the checkpoint (row index -> validated
    result) written after every model batch, which is what makes a job resumable. The cell
    text itself is never stored; ``preview`` keeps a 120 character snippet per previewed row.
    """

    __tablename__ = "llm_extract_jobs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    # previewed | queued | running | paused | succeeded | failed | cancelled
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="previewed")
    stop_reason: Mapped[str | None] = mapped_column(String(24))
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    text_column: Mapped[str] = mapped_column(String(256), nullable=False)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    done_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    undetermined_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    budget_tokens: Mapped[int | None] = mapped_column(Integer)
    provider: Mapped[str | None] = mapped_column(String(32))
    preview: Mapped[dict | None] = mapped_column(JSON)
    results: Mapped[dict | None] = mapped_column(JSON)
    # Human review: row index -> {"verdict": correct|incorrect, "values": corrected, "by", "at"}.
    reviews: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(64))
    output_dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL")
    )
    output_columns: Mapped[list | None] = mapped_column(JSON)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HpoStudy(UUIDMixin, TimestampMixin, Base):
    """A hyperparameter optimization study (package ``hpo``).

    ``kind`` is ``model`` (tunes the model of a trial of a run, the server evaluates
    candidates) or ``external`` (a script, compute agent or custom training job asks for
    candidates and reports values over REST). ``spec`` holds the validated objectives,
    constraints, search space, sampler, pruner and budget; the trials live in
    ``hpo_trials`` and are the only state a sampler or pruner needs, which is what makes
    a study resumable and shareable between workers.
    """

    __tablename__ = "hpo_studies"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="model")
    # created | queued | running | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="created", index=True)
    stop_reason: Mapped[str | None] = mapped_column(String(24))
    source_run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    source_trial_id: Mapped[str | None] = mapped_column(ForeignKey("trials.id", ondelete="SET NULL"))
    model_id: Mapped[str | None] = mapped_column(String(64))
    task: Mapped[str | None] = mapped_column(String(24))
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(String(300))
    # Trial created by "train the best configuration" (a follow-on trial of the source run).
    final_trial_id: Mapped[str | None] = mapped_column(String(36))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HpoTrial(UUIDMixin, TimestampMixin, Base):
    """One candidate of a study: its parameters, reported values and result."""

    __tablename__ = "hpo_trials"
    __table_args__ = (UniqueConstraint("study_id", "number", name="uq_hpo_trial_number"),)

    study_id: Mapped[str] = mapped_column(
        ForeignKey("hpo_studies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # running | complete | pruned | fail
    state: Mapped[str] = mapped_column(String(10), nullable=False, default="running")
    params: Mapped[dict] = mapped_column(JSON, nullable=False)
    values: Mapped[list | None] = mapped_column(JSON)
    metrics: Mapped[dict | None] = mapped_column(JSON)
    intermediate: Mapped[dict | None] = mapped_column(JSON)
    feasible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    worker: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RagDocument(UUIDMixin, TimestampMixin, Base):
    """One document of a workspace's knowledge base ("Ask your documents").

    Only the extracted text is kept (as ``RagChunk`` rows), never the original file.
    """

    __tablename__ = "rag_documents"
    __table_args__ = (UniqueConstraint("workspace_id", "sha256", name="uq_rag_document_sha"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pages: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dense: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RagChunk(UUIDMixin, Base):
    """A passage of a document: its text, term counts for BM25 and an optional vector."""

    __tablename__ = "rag_chunks"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("rag_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    terms: Mapped[dict] = mapped_column(JSON, nullable=False)
    n_terms: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[bytes | None] = mapped_column(LargeBinary)
    embed_model: Mapped[str | None] = mapped_column(String(64))


class RunShareImage(UUIDMixin, Base):
    """One rendered chart (PNG) frozen with a share."""

    __tablename__ = "run_share_images"

    share_id: Mapped[str] = mapped_column(
        ForeignKey("run_shares.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    png: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    share: Mapped[RunShare] = relationship(back_populates="images")


# -----------------------------------------------------------------------------
# tracking: runs logged from the user's own code
# -----------------------------------------------------------------------------

_BigId = BigInteger().with_variant(Integer, "sqlite")


class TrackingRun(Base):
    """Extra data of a ``Run`` with ``source == "code"`` (name and the counters the caps use)."""

    __tablename__ = "tracking_runs"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str | None] = mapped_column(String(256))
    param_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tag_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metric_keys: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metric_points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    file_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_metric_key: Mapped[str | None] = mapped_column(String(250))
    last_metric_value: Mapped[float | None] = mapped_column(Float)
    # Nested runs: the run this one was started under (a sweep, a CV fold, ...).
    parent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    # Free markdown notes about the run (the protocol's ``mlflow.note.content`` tag lands here).
    notes: Mapped[str | None] = mapped_column(Text)
    # Soft delete: hidden from lists and search until restored.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrackingKV(Base):
    """One param or tag of a tracked run."""

    __tablename__ = "tracking_kv"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)  # param | tag
    key: Mapped[str] = mapped_column(String(250), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")


class TrackingMetric(Base):
    """One logged point of a metric (``step`` is the x axis, ``ts_ms`` the wall clock)."""

    __tablename__ = "tracking_metrics"
    __table_args__ = (Index("ix_tracking_metrics_run_key_step", "run_id", "key", "step"),)

    id: Mapped[int] = mapped_column(_BigId, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(250), nullable=False)
    # NULL is NaN (SQLite cannot store NaN); infinities are stored as they are.
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    step: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    ts_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)


class TrackingFile(UUIDMixin, TimestampMixin, Base):
    """A file uploaded to a tracked run; ``uri`` is the object-store location."""

    __tablename__ = "tracking_files"
    __table_args__ = (UniqueConstraint("run_id", "name", name="uq_tracking_file_name"),)

    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64))
    content_type: Mapped[str | None] = mapped_column(String(128))


class TrackingExperiment(Base):
    """Tags and lifecycle of a tracking experiment (created on first use)."""

    __tablename__ = "tracking_experiments"

    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), primary_key=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tags: Mapped[dict | None] = mapped_column(JSON)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrackingMetricLatest(Base):
    """Last value of each metric of a run (highest step, then latest logged): search and sort read it."""

    __tablename__ = "tracking_metric_latest"
    __table_args__ = (Index("ix_tracking_metric_latest_key_value", "key", "value"),)

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(250), primary_key=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)  # NULL is NaN
    step: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    ts_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Id of the ``tracking_metrics`` row the value came from (ties on step: the later row wins).
    point_id: Mapped[int] = mapped_column(_BigId, nullable=False, default=0)


class TrackingInput(Base):
    """A dataset a tracked run used: a dataset version of this workspace or an outside description."""

    __tablename__ = "tracking_inputs"
    __table_args__ = (
        UniqueConstraint("run_id", "name", "digest", "context", name="uq_tracking_input"),
    )

    id: Mapped[int] = mapped_column(_BigId, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[str | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    digest: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    source_type: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str | None] = mapped_column(Text)
    schema_json: Mapped[dict | None] = mapped_column(JSON)
    profile: Mapped[dict | None] = mapped_column(JSON)
    context: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class TrackingLoggedModel(UUIDMixin, TimestampMixin, Base):
    """A model logged from code: its files, flavor, signature and input example (never loaded)."""

    __tablename__ = "tracking_logged_models"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    flavor: Mapped[str | None] = mapped_column(String(64))
    model_type: Mapped[str | None] = mapped_column(String(64))
    # pending (files still uploading) | ready | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    signature: Mapped[dict | None] = mapped_column(JSON)
    input_example: Mapped[dict | list | None] = mapped_column(JSON)
    params: Mapped[dict | None] = mapped_column(JSON)
    tags: Mapped[dict | None] = mapped_column(JSON)
    metrics: Mapped[list | None] = mapped_column(JSON)
    file_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    file_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrackingModelFile(UUIDMixin, TimestampMixin, Base):
    """A file of a logged model; ``uri`` is the object-store location."""

    __tablename__ = "tracking_model_files"
    __table_args__ = (UniqueConstraint("model_id", "name", name="uq_tracking_model_file"),)

    model_id: Mapped[str] = mapped_column(
        ForeignKey("tracking_logged_models.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64))
    content_type: Mapped[str | None] = mapped_column(String(128))


class RegisteredModelAlias(Base):
    """A named pointer (``champion``, ``candidate``...) to one version of a registered model."""

    __tablename__ = "registered_model_aliases"

    registered_model_id: Mapped[str] = mapped_column(
        ForeignKey("registered_models.id", ondelete="CASCADE"), primary_key=True
    )
    alias: Mapped[str] = mapped_column(String(256), primary_key=True)
    version_id: Mapped[str] = mapped_column(
        ForeignKey("registered_model_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )


class TrackingReport(UUIDMixin, TimestampMixin, Base):
    """A shareable document mixing text with live charts and tables of tracked runs."""

    __tablename__ = "tracking_reports"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TrackingReportVersion(UUIDMixin, Base):
    """One saved version of a report (every save adds one; old versions never change)."""

    __tablename__ = "tracking_report_versions"
    __table_args__ = (UniqueConstraint("report_id", "version", name="uq_tracking_report_version"),)

    report_id: Mapped[str] = mapped_column(
        ForeignKey("tracking_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    note: Mapped[str | None] = mapped_column(String(280))
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class TrackingAlertRule(UUIDMixin, TimestampMixin, Base):
    """A threshold on a metric of live runs: opens an event (and notifies) when it is crossed."""

    __tablename__ = "tracking_alert_rules"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    experiment_id: Mapped[str | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(250), nullable=False)
    op: Mapped[str] = mapped_column(String(4), nullable=False)  # gt | gte | lt | lte
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    consecutive: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    channels: Mapped[list | None] = mapped_column(JSON)  # [{"kind": email|slack|webhook, "config": {...}}]
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TrackingAlertEvent(UUIDMixin, Base):
    """One breach of a rule by one run; resolved when a later point is back inside the threshold."""

    __tablename__ = "tracking_alert_events"
    __table_args__ = (Index("ix_tracking_alert_events_rule_run", "rule_id", "run_id"),)

    rule_id: Mapped[str] = mapped_column(
        ForeignKey("tracking_alert_rules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_key: Mapped[str] = mapped_column(String(250), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    step: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")  # open | resolved
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery: Mapped[dict | None] = mapped_column(JSON)
    breach_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class TrackingDashboard(UUIDMixin, TimestampMixin, Base):
    """A saved board of panels (charts over the runs and metrics of one project)."""

    __tablename__ = "tracking_dashboards"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_tracking_dashboard_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    panels: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TrackingImport(UUIDMixin, TimestampMixin, Base):
    """A job bringing runs in from another tracking server or from export files."""

    __tablename__ = "tracking_imports"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # mlflow | wandb
    # Where the runs came from (a URL without credentials, or file names). Never a token.
    source: Mapped[str | None] = mapped_column(String(1024))
    # queued | running | succeeded | failed | partial
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    options: Mapped[dict | None] = mapped_column(JSON)
    counts: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrialDecision(UUIDMixin, TimestampMixin, Base):
    """What each outcome is worth for one yes/no model, and the threshold chosen.

    ``values`` are the person's numbers; ``summary`` is computed from the
    model's holdout when saved (never from training rows) and is all the PDF
    report and the prediction ``decision`` read.
    """

    __tablename__ = "trial_decisions"

    trial_id: Mapped[str] = mapped_column(
        ForeignKey("trials.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    positive_class: Mapped[str] = mapped_column(String(200), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    values: Mapped[dict] = mapped_column(JSON, nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
class PublicForm(UUIDMixin, TimestampMixin, Base):
    """A public prediction form of one deployment (one per deployment).

    Only the SHA-256 of the token is stored (shown once, at creation and at
    rotation). ``fields`` is the editable schema the public page renders and
    validates against; it never holds training rows, only the categories of
    choice fields, numeric bounds and the editor's fixed defaults.
    """

    __tablename__ = "public_forms"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    # Loaded only by the logo route (deferred): page views never read the blob.
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_type: Mapped[str | None] = mapped_column(String(16))
    # Version of the logo (hash prefix): its ETag and the cache key of its URL; NULL = no logo.
    logo_etag: Mapped[str | None] = mapped_column(String(32))
    fields: Mapped[list] = mapped_column(JSON, nullable=False)
    decision: Mapped[dict | None] = mapped_column(JSON)
    meta: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    predictions_total: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PublicFormUsage(Base):
    """Predictions made through a workspace's public forms in one UTC month (``YYYY-MM``)."""

    __tablename__ = "public_form_usage"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


# -----------------------------------------------------------------------------
# agency mode: clients, white-label profile, client view links
# -----------------------------------------------------------------------------


class Client(UUIDMixin, TimestampMixin, Base):
    """One client of an agency workspace: a name, contact, brand colour and logo.

    Projects point at it through ``projects.client_id``. It is not a tenancy
    level: roles, quotas and billing stay on the workspace and the project.
    """

    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_client_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(120))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    brand_color: Mapped[str | None] = mapped_column(String(7))
    # Loaded only by the logo routes (deferred): lists never read the blob.
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_type: Mapped[str | None] = mapped_column(String(16))
    logo_etag: Mapped[str | None] = mapped_column(String(32))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    links: Mapped[list[ClientLink]] = relationship(
        back_populates="client", cascade="all, delete-orphan"
    )


class AgencyProfile(UUIDMixin, TimestampMixin, Base):
    """The agency's own name and logo ("prepared by"), one per workspace."""

    __tablename__ = "agency_profiles"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    name: Mapped[str | None] = mapped_column(String(80))
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_type: Mapped[str | None] = mapped_column(String(16))
    logo_etag: Mapped[str | None] = mapped_column(String(32))
    show_prepared_by: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class ClientLink(UUIDMixin, TimestampMixin, Base):
    """A read-only, expiring, revocable link to one client's results.

    Only the SHA-256 of the token is stored (shown once, at creation).
    """

    __tablename__ = "client_links"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_id: Mapped[str] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(80), nullable=False, default="", server_default="")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    view_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    client: Mapped[Client] = relationship(back_populates="links")


class DeploymentCompliance(UUIDMixin, TimestampMixin, Base):
    """EU compliance pack data of one deployment (documentation support only).

    One row per deployment, created on the first save. No row means today's
    behaviour: inputs and outputs are logged and kept, nothing is masked.
    """

    __tablename__ = "deployment_compliance"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Model card fields the owner writes.
    intended_use: Mapped[str | None] = mapped_column(Text)
    out_of_scope: Mapped[str | None] = mapped_column(Text)
    limitations: Mapped[str | None] = mapped_column(Text)
    human_oversight: Mapped[str | None] = mapped_column(Text)
    contact: Mapped[str | None] = mapped_column(String(300))
    # AI risk self-assessment: ``{question_id: yes|no|unsure}`` and its outcome.
    risk_answers: Mapped[dict | None] = mapped_column(JSON)
    risk_category: Mapped[str | None] = mapped_column(String(16))
    risk_version: Mapped[str | None] = mapped_column(String(16))
    risk_assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    risk_assessed_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Record keeping (what a prediction log keeps about the people in the data).
    rk_inputs: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    rk_outputs: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    rk_retention_days: Mapped[int | None] = mapped_column(Integer)
    rk_masked_columns: Mapped[list | None] = mapped_column(JSON)
    # Who the customer is for the AI Act: ``provider`` (built the model) or ``deployer`` (uses it).
    ai_role: Mapped[str | None] = mapped_column(String(16))
    ai_role_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SuppressionEntry(UUIDMixin, TimestampMixin, Base):
    """One person who objected to marketing profiling (GDPR Art. 21): a salted hash, never the email."""

    __tablename__ = "suppression_entries"
    __table_args__ = (
        UniqueConstraint("workspace_id", "key_hash", name="uq_suppression_workspace_key"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class SuppressionExclusion(UUIDMixin, TimestampMixin, Base):
    """Audit row: an output left ``rows_excluded`` rows out because of the opt-out list."""

    __tablename__ = "suppression_exclusions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    rows_excluded: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class Recommender(UUIDMixin, TimestampMixin, Base):
    """A product recommender trained from an interactions table.

    ``metrics`` holds the offline evaluation (precision@k and recall@k of the
    model against the "most popular" baseline), notes and sampling counts;
    ``model_b64`` is the compressed factor matrices (``recsys/engine.py``,
    ``npz`` without pickle, base64), deferred so list pages never read it.
    """

    __tablename__ = "recommenders"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_recommender_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    user_column: Mapped[str] = mapped_column(String(200), nullable=False)
    item_column: Mapped[str] = mapped_column(String(200), nullable=False)
    value_column: Mapped[str | None] = mapped_column(String(200))
    time_column: Mapped[str | None] = mapped_column(String(200))
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    k: Mapped[int] = mapped_column(Integer, nullable=False, default=10, server_default="10")
    n_users: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    n_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    n_interactions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Base64 of the compressed factors: text, so the JSON backup round-trips it.
    model_b64: Mapped[str | None] = mapped_column(Text, deferred=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    # Business rules. ``allow_repeat``: None = follow what the data shows (``metrics["repeat"]``),
    # True / False = the person's choice. ``auto_refresh``: rebuild when the data source refreshes.
    allow_repeat: Mapped[bool | None] = mapped_column(Boolean)
    auto_refresh: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    refresh_info: Mapped[dict | None] = mapped_column(JSON)
    catalog_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    catalog_summary: Mapped[dict | None] = mapped_column(JSON)


class RecommenderCatalogItem(UUIDMixin, Base):
    """One product of a recommender's optional catalogue (stock, discontinued, category, margin)."""

    __tablename__ = "recommender_catalog_items"
    __table_args__ = (UniqueConstraint("recommender_id", "item_id", name="uq_recsys_catalog_item"),)

    recommender_id: Mapped[str] = mapped_column(
        ForeignKey("recommenders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id: Mapped[str] = mapped_column(String(120), nullable=False)
    available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    discontinued: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    category: Mapped[str | None] = mapped_column(String(120))
    margin: Mapped[float | None] = mapped_column(Float)


# -----------------------------------------------------------------------------
# Model monitoring v2 + production explanations (WAVE12-MONITOR2)
# -----------------------------------------------------------------------------


class ModelMonitor(UUIDMixin, TimestampMixin, Base):
    """Monitoring v2 settings of one deployment, its cached baseline and the alert-rule state.

    ``config`` is validated by :mod:`pycaret_server.monitor2.config`; ``baseline`` is the
    compact reference profile (buckets, levels, ranges, attributions) built from the model's
    holdout or a reference window, rebuilt when the deployment's model changes;
    ``state`` keeps, per alert rule, the breach / clean streaks and the last window seen.
    """

    __tablename__ = "model_monitors"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    baseline: Mapped[dict | None] = mapped_column(JSON)
    state: Mapped[dict | None] = mapped_column(JSON)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class MonitorWindow(UUIDMixin, TimestampMixin, Base):
    """Every monitoring signal of one deployment over one hour / day / week of online traffic."""

    __tablename__ = "monitor_windows"
    __table_args__ = (
        UniqueConstraint(
            "deployment_id", "granularity", "window_start", name="uq_monitor_windows_slot"
        ),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    granularity: Mapped[str] = mapped_column(String(8), nullable=False)  # hour | day | week
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # closed: the window is over; open: still receiving traffic (shown, never alerted on).
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="closed")
    # final | provisional (labels may still arrive) | insufficient | none
    perf_status: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    n_logs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    n_labelled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    details: Mapped[dict | None] = mapped_column(JSON)


class MonitorGroundTruth(UUIDMixin, Base):
    """The real answer for one served prediction, sent later and joined by prediction id."""

    __tablename__ = "monitor_ground_truth"
    __table_args__ = (
        UniqueConstraint("deployment_id", "prediction_id", name="uq_monitor_ground_truth_pred"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prediction_id: Mapped[str] = mapped_column(String(200), nullable=False)
    value: Mapped[str] = mapped_column(String(200), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class MonitorAlert(UUIDMixin, TimestampMixin, Base):
    """One incident of a monitoring v2 alert rule (open until it clears, with hysteresis)."""

    __tablename__ = "monitor_alerts"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule_name: Mapped[str] = mapped_column(String(128), nullable=False)
    metric: Mapped[str] = mapped_column(String(80), nullable=False)
    comparator: Mapped[str] = mapped_column(String(8), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    # open | acknowledged | resolved
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", index=True)
    last_value: Mapped[float | None] = mapped_column(Float)
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Delivery per channel, e.g. {"slack": "sent", "email": "error: ..."}; retrain outcome.
    notifications: Mapped[dict | None] = mapped_column(JSON)
    retrain: Mapped[dict | None] = mapped_column(JSON)


class PredictionExplanation(UUIDMixin, Base):
    """Explanation (per-feature contributions) of one sampled production prediction."""

    __tablename__ = "prediction_explanations"
    __table_args__ = (
        Index("ix_prediction_explanations_dep_created", "deployment_id", "created_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False
    )
    prediction_id: Mapped[str] = mapped_column(String(200), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    explained_class: Mapped[str | None] = mapped_column(String(200))
    base_value: Mapped[float | None] = mapped_column(Float)
    value: Mapped[float | None] = mapped_column(Float)
    contributions: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


# -----------------------------------------------------------------------------
# code-first training (dltrain): environments, code bundles, jobs, model packages
# -----------------------------------------------------------------------------


class TrainingEnvironment(UUIDMixin, TimestampMixin, Base):
    """A named, versioned software environment for training jobs and package serving.

    Versions are immutable: a change is a new row with ``version + 1``. ``spec_hash`` is
    the sha256 of the canonical spec; agents cache built environments under it.
    """

    __tablename__ = "training_environments"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", "version", name="uq_training_env_version"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # ``pip`` | ``conda`` | ``image``.
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    python_version: Mapped[str | None] = mapped_column(String(16))
    spec: Mapped[str] = mapped_column(Text, nullable=False, default="")
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    gpu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    description: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class TrainingCodeBundle(UUIDMixin, TimestampMixin, Base):
    """An uploaded folder (zip / tar.gz) a training job runs. Stored, never executed here."""

    __tablename__ = "training_code_bundles"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(256), nullable=False)
    # ``zip`` | ``tar``.
    archive: Mapped[str] = mapped_column(String(8), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class TrainingEnvironmentBuild(UUIDMixin, TimestampMixin, Base):
    """One container image a compute agent built (or resolved) for a training environment version.

    Unique per ``(environment_id, agent_id, image_digest)``: the same build seen again only
    bumps ``last_used_at`` and ``use_count``. The image itself stays on the agent's Docker host.
    """

    __tablename__ = "training_environment_builds"
    __table_args__ = (
        UniqueConstraint("environment_id", "agent_id", "image_digest", name="uq_training_env_build"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    environment_id: Mapped[str] = mapped_column(
        ForeignKey("training_environments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    spec_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    image_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    image_digest: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    # ``built`` (Dockerfile built from the spec) | ``pulled`` | ``local``.
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="built")
    base_image: Mapped[str | None] = mapped_column(String(255))
    build_seconds: Mapped[float | None] = mapped_column(Float)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # Where the agent pushed the image (workspace registry) and the digest the registry reported.
    registry_ref: Mapped[str | None] = mapped_column(String(255))
    registry_digest: Mapped[str | None] = mapped_column(String(160), index=True)
    # Retention: set when an agent removed this digest from the registry; a refused delete keeps
    # ``registry_delete_error`` (short reason) and ``registry_delete_tried_at`` (retried once a day).
    registry_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    registry_delete_tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    registry_delete_error: Mapped[str | None] = mapped_column(String(120))
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TrainingRegistry(UUIDMixin, TimestampMixin, Base):
    """The one optional container registry of a workspace, where agents push built environment images.

    The password lives in ``secrets`` (encrypted); it is decrypted only when a compute agent claims
    a job and is never returned by the API.
    """

    __tablename__ = "training_registries"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    # ``host[:port][/path]``, no scheme.
    url: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_id: Mapped[str | None] = mapped_column(String(36))
    updated_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class TrainingJob(UUIDMixin, TimestampMixin, Base):
    """User code run on the workspace's own compute agents (one ``jobs`` row per node).

    ``spec`` keeps what the person asked for (source, command, inputs, hyperparameters,
    resources, distribution, agent pins); the columns are what the scheduler and the
    list need. Secrets are never stored here: connections and the git token are looked up
    when a node is claimed.
    """

    __tablename__ = "training_jobs"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # ``queued`` | ``running`` | ``succeeded`` | ``failed`` | ``cancelled``.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    environment_id: Mapped[str | None] = mapped_column(
        ForeignKey("training_environments.id", ondelete="SET NULL"), index=True
    )
    nodes: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    gpu_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=4 * 3600)
    tracking_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    # The short-lived ``track`` key the job's code logs with (revoked at the end).
    api_key_id: Mapped[str | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="SET NULL"), index=True
    )
    package_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # The container image the job's code ran in (reported by the agent): ``sha256:<hex>`` digest,
    # the reference it was started from, and how the agent got it (``built`` | ``pulled`` | ``local``).
    image_digest: Mapped[str | None] = mapped_column(String(160), index=True)
    image_ref: Mapped[str | None] = mapped_column(String(255))
    image_source: Mapped[str | None] = mapped_column(String(16))
    # The same image in the workspace registry, when the agent pushed it (``repo:tag`` / ``sha256:...``).
    image_registry_ref: Mapped[str | None] = mapped_column(String(255))
    image_registry_digest: Mapped[str | None] = mapped_column(String(160))
    gpu_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    retry_of: Mapped[str | None] = mapped_column(String(36), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class TrainingJobLog(Base):
    """One log line a node of a training job printed (bounded per job)."""

    __tablename__ = "training_job_logs"
    __table_args__ = (Index("ix_training_job_logs_job_id_id", "training_job_id", "id"),)

    id: Mapped[int] = mapped_column(_BigId, primary_key=True, autoincrement=True)
    training_job_id: Mapped[str] = mapped_column(
        ForeignKey("training_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # ``stdout`` | ``stderr`` | ``system``.
    stream: Mapped[str] = mapped_column(String(8), nullable=False, default="stdout")
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ModelPackage(UUIDMixin, TimestampMixin, Base):
    """A framework model in our package format (trained by a job or imported).

    The files live under the agent quarantine prefix: the server reads the JSON manifest
    it was sent and never opens the model files (ONNX goes through the sandbox only).
    """

    __tablename__ = "model_packages"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    flavor: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    framework: Mapped[str | None] = mapped_column(String(64))
    framework_version: Mapped[str | None] = mapped_column(String(32))
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    stored_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    # ``tar`` (a package folder) | ``file`` (one imported model file).
    archive: Mapped[str] = mapped_column(String(8), nullable=False, default="tar")
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    gpu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    environment_id: Mapped[str | None] = mapped_column(
        ForeignKey("training_environments.id", ondelete="SET NULL"), index=True
    )
    # ``training_job`` | ``import``.
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="import")
    training_job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    registered_model_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("registered_model_versions.id", ondelete="SET NULL"), index=True
    )
    server_model_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="SET NULL"), index=True
    )
    # Bytes of the server model built from an ONNX package (counted toward storage
    # while ``server_model_id`` points at it).
    server_model_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    # Serving on an agent: ``off`` | ``starting`` | ``ready`` | ``failed``.
    serving_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="off", server_default="off"
    )
    serving_job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    serving_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("compute_agents.id", ondelete="SET NULL"), index=True
    )
    serving_gpu: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    serving_error: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class PackageRequest(UUIDMixin, TimestampMixin, Base):
    """One REST prediction waiting for (or answered by) the agent serving a package."""

    __tablename__ = "package_requests"

    package_id: Mapped[str] = mapped_column(
        ForeignKey("model_packages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # ``pending`` | ``taken`` | ``done`` | ``failed``.
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", index=True)
    payload: Mapped[dict | None] = mapped_column(JSON)
    response: Mapped[dict | None] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# -----------------------------------------------------------------------------
# feature store (``pycaret_server.featstore``)
# -----------------------------------------------------------------------------


class FeatureView(UUIDMixin, TimestampMixin, Base):
    """One version of a named set of features defined over a data source.

    A definition change (source, entity keys, timestamp, features, lookback)
    adds a new row with ``version + 1`` and moves ``is_latest``; older versions
    stay readable and keep serving the deployments and training sets pinned to
    them. Description, owner, tags, the online flag and the schedule are edited
    in place. ``project_id`` NULL = workspace-wide (workspace roles apply),
    otherwise project roles apply.
    """

    __tablename__ = "feature_views"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", "version", name="uq_feature_view_version"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_latest: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true(), index=True
    )
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    tags: Mapped[list | None] = mapped_column(JSON)
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    entity_keys: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    timestamp_column: Mapped[str | None] = mapped_column(String(200))
    # ``[{"name", "dtype", "description"}]``; ``name`` is a column of the source.
    features: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    ttl_seconds: Mapped[int | None] = mapped_column(Integer)
    online_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # Where the online values live: ``db`` (a table of the application database) or ``redis``.
    online_store: Mapped[str] = mapped_column(
        String(8), nullable=False, default="db", server_default="db"
    )
    # Redis store: the generation a refresh is writing; readers follow ``redis_generation``.
    redis_generation: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="active", server_default="active"
    )
    # The ``ScheduledJob`` (kind ``feature_materialize``) that refreshes the online store.
    schedule_job_id: Mapped[str | None] = mapped_column(String(36))
    last_materialized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_materialization_status: Mapped[str | None] = mapped_column(String(16))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    # Values of the error sentence (``ApiError.params``), so the UI can fill it in.
    last_error_params: Mapped[dict | None] = mapped_column(JSON)
    online_row_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    newest_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Latest per-feature statistics and the reference sample drift is measured against.
    stats: Mapped[dict | None] = mapped_column(JSON)
    baseline: Mapped[dict | None] = mapped_column(JSON, deferred=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class FeatureOnlineRow(UUIDMixin, Base):
    """The newest feature values of one entity in one feature view (the online store)."""

    __tablename__ = "feature_online_rows"
    __table_args__ = (
        UniqueConstraint("feature_view_id", "entity_key", name="uq_feature_online_key"),
    )

    feature_view_id: Mapped[str] = mapped_column(
        ForeignKey("feature_views.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Canonical JSON list of the key values as text, in ``entity_keys`` order.
    entity_key: Mapped[str] = mapped_column(String(512), nullable=False)
    values: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    materialized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FeatureMaterialization(UUIDMixin, TimestampMixin, Base):
    """One refresh of a feature view's online store: counts, statistics and drift."""

    __tablename__ = "feature_materializations"

    feature_view_id: Mapped[str] = mapped_column(
        ForeignKey("feature_views.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)  # manual | schedule
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # running | ok | error
    rows_read: Mapped[int | None] = mapped_column(Integer)
    rows_written: Mapped[int | None] = mapped_column(Integer)
    rows_deleted: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict | None] = mapped_column(JSON)
    drift: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class FeatureTrainingSet(UUIDMixin, TimestampMixin, Base):
    """A point-in-time correct training table built from a label table and feature views."""

    __tablename__ = "feature_training_sets"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    label_data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    output_data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    # ``{entity key: label column}`` and the label table's time column (NULL = now).
    key_map: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    timestamp_column: Mapped[str | None] = mapped_column(String(200))
    # ``[{"feature_view_id", "name", "version", "features": [...]}]``
    feature_refs: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # ``{feature_view_id: rows with a match}`` plus notes (renamed columns).
    summary: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class DeploymentFeatureLookup(UUIDMixin, TimestampMixin, Base):
    """Features a deployment reads from the online store at prediction time."""

    __tablename__ = "deployment_feature_lookups"
    __table_args__ = (
        UniqueConstraint("deployment_id", "feature_view_id", name="uq_deployment_feature_view"),
    )

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    feature_view_id: Mapped[str] = mapped_column(
        ForeignKey("feature_views.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    features: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # ``{entity key: request field}``; a key missing here is read from the field of its own name.
    key_map: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# -----------------------------------------------------------------------------
# data labeling (package ``pycaret_server.labeling``)
# -----------------------------------------------------------------------------


class LabelingProject(UUIDMixin, TimestampMixin, Base):
    """People label the rows / texts / images of one dataset version.

    ``schema`` holds the label list and the instructions, ``settings`` the
    pre-label, active-learning and export bookkeeping. The items are copies of
    what the annotators see (text capped, a few columns), never the whole file.
    """

    __tablename__ = "labeling_projects"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_labeling_project_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    data_source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"))
    source_hash: Mapped[str | None] = mapped_column(String(64))
    modality: Mapped[str] = mapped_column(String(10), nullable=False)  # tabular | text | image
    # classification | multilabel | spans | boxes
    task: Mapped[str] = mapped_column(String(16), nullable=False)
    schema: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    text_column: Mapped[str | None] = mapped_column(String(256))
    display_columns: Mapped[list | None] = mapped_column(JSON)
    annotators_per_item: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    consensus: Mapped[str] = mapped_column(String(10), nullable=False, default="unanimous")
    show_suggestions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    settings: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class LabelingMember(UUIDMixin, TimestampMixin, Base):
    """A workspace member who annotates or reviews one labeling project."""

    __tablename__ = "labeling_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_labeling_member"),)

    project_id: Mapped[str] = mapped_column(
        ForeignKey("labeling_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(10), nullable=False)  # annotator | reviewer


class LabelingItem(UUIDMixin, TimestampMixin, Base):
    """One thing to label. ``final_label`` is set once annotators agree or a reviewer decides."""

    __tablename__ = "labeling_items"
    __table_args__ = (
        UniqueConstraint("project_id", "ordinal", name="uq_labeling_item_ordinal"),
        Index("ix_labeling_items_project_status", "project_id", "status"),
    )

    project_id: Mapped[str] = mapped_column(
        ForeignKey("labeling_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    n_annotations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priority: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    suggestion: Mapped[dict | None] = mapped_column(JSON)
    final_label: Mapped[dict | None] = mapped_column(JSON)
    final_source: Mapped[str | None] = mapped_column(String(16))
    final_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    final_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    final_note: Mapped[str | None] = mapped_column(String(500))


class LabelingAssignment(UUIDMixin, TimestampMixin, Base):
    """An item handed to one annotator: the only way an annotator can see an item."""

    __tablename__ = "labeling_assignments"
    __table_args__ = (UniqueConstraint("item_id", "user_id", name="uq_labeling_assignment"),)

    project_id: Mapped[str] = mapped_column(
        ForeignKey("labeling_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id: Mapped[str] = mapped_column(
        ForeignKey("labeling_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="assigned")


class LabelingAnnotation(UUIDMixin, TimestampMixin, Base):
    """One person's answer for one item."""

    __tablename__ = "labeling_annotations"
    __table_args__ = (UniqueConstraint("item_id", "user_id", name="uq_labeling_annotation"),)

    project_id: Mapped[str] = mapped_column(
        ForeignKey("labeling_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id: Mapped[str] = mapped_column(
        ForeignKey("labeling_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[dict] = mapped_column(JSON, nullable=False)
    used_suggestion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    seconds: Mapped[float | None] = mapped_column(Float)

class FairnessCheck(UUIDMixin, TimestampMixin, Base):
    """One scheduled or manual fairness check of a deployment's recent decisions.

    `summary` is the whole result (`fairness/lending.py` shape); `flags` are
    the flag keys of this check and `new_flags` those the previous check did not
    have (what the alert announced).
    """

    __tablename__ = "fairness_checks"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trial_id: Mapped[str | None] = mapped_column(String(36), index=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="scheduled")
    # ok | inconclusive | flag | insufficient
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    rows_scored: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    new_flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)
    notifications: Mapped[dict | None] = mapped_column(JSON)


class ValidationReport(UUIDMixin, TimestampMixin, Base):
    """A model validation report or an ongoing-monitoring report of one exact model version.

    ``kind`` is ``validation`` (written by a validator for a trial, from its
    holdout and an optional out-of-time sample) or ``monitoring`` (computed on
    a deployment's recent scored data and outcomes, on a schedule). A
    ``draft`` can be edited and re-run; ``final`` is frozen: ``content_sha256``
    is the hash of everything the report says, and nothing changes it again.
    ``artifact_sha256`` ties the report to the model file it measured.
    """

    __tablename__ = "validation_reports"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title: Mapped[str | None] = mapped_column(String(200))
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    trial_id: Mapped[str | None] = mapped_column(
        ForeignKey("trials.id", ondelete="SET NULL"), index=True
    )
    deployment_id: Mapped[str | None] = mapped_column(
        ForeignKey("deployments.id", ondelete="SET NULL"), index=True
    )
    pipeline_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="SET NULL")
    )
    artifact_sha256: Mapped[str | None] = mapped_column(String(64))
    texts: Mapped[dict | None] = mapped_column(JSON)
    config: Mapped[dict | None] = mapped_column(JSON)
    results: Mapped[dict | None] = mapped_column(JSON)
    overall: Mapped[str | None] = mapped_column(String(8))
    computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    content_sha256: Mapped[str | None] = mapped_column(String(64))


class DeploymentReasonCodes(UUIDMixin, TimestampMixin, Base):
    """The adverse-action reason code table of one deployment (one row per deployment).

    ``entries`` is the editable table (code, model inputs it covers, customer-facing
    text in English and Spanish, whether it may be given as a reason). ``version``
    goes up on every save so an outcome can be tied to the table that produced it.
    ``last_check`` is the stability check of the model's holdout, ``reference`` how
    the baseline was built when the table was last used.
    """

    __tablename__ = "deployment_reason_codes"

    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Which answer of the deployment's yes/no rule is the one that harms the person.
    adverse_decision: Mapped[str] = mapped_column(
        String(3), nullable=False, default="yes", server_default="yes"
    )
    top_n: Mapped[int] = mapped_column(Integer, nullable=False, default=4, server_default="4")
    method: Mapped[str] = mapped_column(
        String(24), nullable=False, default="shapley", server_default="shapley"
    )
    baseline: Mapped[str] = mapped_column(
        String(12), nullable=False, default="approved", server_default="approved"
    )
    language: Mapped[str] = mapped_column(
        String(2), nullable=False, default="en", server_default="en"
    )
    settings: Mapped[dict | None] = mapped_column(JSON)
    entries: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    reference: Mapped[dict | None] = mapped_column(JSON)
    last_check: Mapped[dict | None] = mapped_column(JSON)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# -----------------------------------------------------------------------------
# reproducibility (wave 13): what a run was trained on, with, and where
# -----------------------------------------------------------------------------


class ReproEnvironment(UUIDMixin, TimestampMixin, Base):
    """One captured Python environment, stored once and shared by every record that matches.

    ``env_hash`` is the sha256 of the sorted package list plus the Python version, so two
    trials that ran on the same worker image point at the same row. Immutable.
    """

    __tablename__ = "repro_environments"

    env_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    python_version: Mapped[str] = mapped_column(String(32), nullable=False)
    platform_name: Mapped[str | None] = mapped_column(String(160))
    #: ``["name==version", ...]`` sorted, the full pip freeze of the process that trained.
    packages: Mapped[list | None] = mapped_column(JSON)
    #: The libraries that decide a model's numbers: ``{"pycaret": "4.0.0", "scikit-learn": ...}``.
    engine_versions: Mapped[dict | None] = mapped_column(JSON)


class ReproRecord(UUIDMixin, TimestampMixin, Base):
    """Immutable provenance of a run (``scope='run'``) or one of its trials (``scope='trial'``).

    The run record holds what was asked for (data, pipeline spec, code, seeds); the trial record
    holds where it ran (worker environment, container image, hardware). Written once.
    """

    __tablename__ = "repro_records"
    __table_args__ = (UniqueConstraint("run_id", "scope_key", name="uq_repro_record_scope"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    trial_id: Mapped[str | None] = mapped_column(
        ForeignKey("trials.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[str] = mapped_column(String(8), nullable=False, default="run")
    #: ``"run"`` or the trial id: the uniqueness key (NULLs are distinct in SQL).
    scope_key: Mapped[str] = mapped_column(String(40), nullable=False)
    #: ``server`` (our worker), ``agent`` (a compute agent) or ``client`` (logged by user code).
    origin: Mapped[str] = mapped_column(String(8), nullable=False, default="server")
    # --- data
    data_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    #: ``computed`` (hashed at run start) or ``dataset_version`` (a stored version's hash).
    data_hash_source: Mapped[str | None] = mapped_column(String(20))
    data_version: Mapped[int | None] = mapped_column(Integer)
    dataset_id: Mapped[str | None] = mapped_column(String(36))
    data_source_id: Mapped[str | None] = mapped_column(String(36))
    #: Where the rows came from: kind, query / table / url, snapshot uri, row and byte counts.
    data_ref: Mapped[dict | None] = mapped_column(JSON)
    # --- pipeline spec
    pipeline_spec_id: Mapped[str | None] = mapped_column(String(36))
    pipeline_spec_version: Mapped[int | None] = mapped_column(Integer)
    spec_hash: Mapped[str | None] = mapped_column(String(64))
    # --- code
    git_commit: Mapped[str | None] = mapped_column(String(64))
    git_dirty: Mapped[bool | None] = mapped_column(Boolean)
    git_repo: Mapped[str | None] = mapped_column(String(300))
    # --- environment
    environment_id: Mapped[str | None] = mapped_column(
        ForeignKey("repro_environments.id", ondelete="RESTRICT"), index=True
    )
    image_digest: Mapped[str | None] = mapped_column(String(100))
    seeds: Mapped[dict | None] = mapped_column(JSON)
    hardware: Mapped[dict | None] = mapped_column(JSON)
    #: ``[{"code", "severity", "params"}]`` from ``repro.determinism``.
    warnings: Mapped[list | None] = mapped_column(JSON)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RunReproduction(UUIDMixin, TimestampMixin, Base):
    """A request to run a run again with the same inputs, and the comparison once it ends."""

    __tablename__ = "run_reproductions"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    new_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
    #: ``running`` | ``reproduced`` | ``diverged`` | ``failed`` | ``cancelled``
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running", index=True)
    rtol: Mapped[float] = mapped_column(Float, nullable=False, default=1e-6)
    atol: Mapped[float] = mapped_column(Float, nullable=False, default=1e-9)
    #: Notes taken when it was requested: data hash match, environment drift, forced overrides.
    request_info: Mapped[dict | None] = mapped_column(JSON)
    report: Mapped[dict | None] = mapped_column(JSON)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# -----------------------------------------------------------------------------
# cost management (wave 13): usage of the customer's own compute, priced by them
# -----------------------------------------------------------------------------


class CostPrice(UUIDMixin, TimestampMixin, Base):
    """The customer's own unit prices for one compute target (micro-units of ``currency``)."""

    __tablename__ = "cost_prices"
    __table_args__ = (UniqueConstraint("workspace_id", "target", name="uq_cost_price_target"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: ``default`` | ``server`` | ``agent:<agent id>`` | ``notebook`` | ``deployment``
    target: Mapped[str] = mapped_column(String(60), nullable=False)
    cpu_hour_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    gpu_hour_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    mem_gb_hour_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: Size of an always-on resource (a deployment, a notebook) that reports none.
    default_cpu_cores: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    default_mem_gb: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CostUsage(UUIDMixin, Base):
    """Compute used by one trial, notebook session or deployment slice, priced when recorded.

    Plain id columns (no foreign keys, except the workspace): history outlives the project,
    experiment or user it was attributed to.
    """

    __tablename__ = "cost_usage"
    __table_args__ = (
        UniqueConstraint("subject_kind", "subject_id", "bucket", name="uq_cost_usage_slice"),
        Index("ix_cost_usage_ws_ended", "workspace_id", "ended_at"),
    )

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(String(36), index=True)
    experiment_id: Mapped[str | None] = mapped_column(String(36), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), index=True)
    #: ``trial`` | ``notebook`` | ``deployment`` (| ``job`` for other queued work)
    subject_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    #: ``final`` for work that ends, ``YYYY-MM-DD`` for a day of an always-on resource.
    bucket: Mapped[str] = mapped_column(String(16), nullable=False, default="final")
    target: Mapped[str] = mapped_column(String(60), nullable=False, default="server")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cpu_cores: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gpu_count: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mem_gb: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cpu_hours: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gpu_hours: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mem_gb_hours: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cost_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    #: ``worker`` | ``agent`` | ``serving`` | ``estimated``
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="worker")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class CostBudget(UUIDMixin, TimestampMixin, Base):
    """A monthly spending limit on a workspace, project, experiment or user."""

    __tablename__ = "cost_budgets"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: ``workspace`` | ``project`` | ``experiment`` | ``user``
    scope_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="workspace")
    scope_id: Mapped[str | None] = mapped_column(String(36))
    amount_micro: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    warn_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    #: When spent reaches the amount, refuse new training runs of the scope (HTTP 402).
    block_new_jobs: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    include_llm: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class CostBudgetAlert(UUIDMixin, Base):
    """One alert of a budget in a month: ``warn`` once, ``exceeded`` once."""

    __tablename__ = "cost_budget_alerts"
    __table_args__ = (
        UniqueConstraint("budget_id", "period_key", "level", name="uq_cost_budget_alert"),
    )

    budget_id: Mapped[str] = mapped_column(
        ForeignKey("cost_budgets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period_key: Mapped[str] = mapped_column(String(7), nullable=False)
    level: Mapped[str] = mapped_column(String(10), nullable=False)
    spent_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    amount_micro: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class SavedQuery(UUIDMixin, TimestampMixin, Base):
    """A named query of the SQL editor: text or visual design, parameters, a source.

    The current content lives here; every change to it also writes a
    :class:`SavedQueryVersion`, so an older text can be read and run again.
    The source is a connection (SQL database) or an uploaded data source.
    """

    __tablename__ = "saved_queries"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_saved_query_name"),)

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL"), index=True
    )
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    # sql | visual
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    sql_text: Mapped[str | None] = mapped_column(Text)
    spec: Mapped[dict | None] = mapped_column(JSON)
    parameters: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SavedQueryVersion(UUIDMixin, Base):
    """One stored state of a saved query (version 1 is the first save)."""

    __tablename__ = "saved_query_versions"
    __table_args__ = (UniqueConstraint("saved_query_id", "version", name="uq_saved_query_version"),)

    saved_query_id: Mapped[str] = mapped_column(
        ForeignKey("saved_queries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    sql_text: Mapped[str | None] = mapped_column(Text)
    spec: Mapped[dict | None] = mapped_column(JSON)
    parameters: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    connection_id: Mapped[str | None] = mapped_column(String(36))
    data_source_id: Mapped[str | None] = mapped_column(String(36))
    note: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class ReportSchedule(UUIDMixin, TimestampMixin, Base):
    """A scheduled report or threshold alert on a governed metric or a saved query plan.

    ``source`` is ``{"kind": "metric" | "query_plan" | ..., ...}`` (see
    ``pycaret_server.analyst_reports.sources``). ``timetable`` is a pred-schedule
    timetable or ``{"frequency": "interval", "every_minutes": n}`` in ``timezone``.
    ``delivery`` is ``{"email": {"enabled", "user_ids"}, "webhook": {"enabled"}}``.
    ``mode`` ``report`` delivers every run; ``alert`` delivers only when ``alert``
    (``{"op", "value", "cooldown_minutes"}``) breaches. ``state`` keeps
    ``last_value`` (the previous scheduled run), ``breached`` and ``last_fired_at``.
    ``created_by`` is the identity runs act as.
    """

    __tablename__ = "report_schedules"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_source_id: Mapped[str | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(String(2), nullable=False, default="en")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    mode: Mapped[str] = mapped_column(String(8), nullable=False, default="report")
    source: Mapped[dict] = mapped_column(JSON, nullable=False)
    timetable: Mapped[dict] = mapped_column(JSON, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    delivery: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    alert: Mapped[dict | None] = mapped_column(JSON)
    state: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    failure_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ReportRun(UUIDMixin, TimestampMixin, Base):
    """One run of a :class:`ReportSchedule`: what happened and who got it."""

    __tablename__ = "report_runs"

    schedule_id: Mapped[str] = mapped_column(
        ForeignKey("report_schedules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # running | succeeded | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    # schedule | manual
    trigger: Mapped[str] = mapped_column(String(10), nullable=False, default="schedule")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    rows: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[float | None] = mapped_column(Float)
    previous_value: Mapped[float | None] = mapped_column(Float)
    alert_fired: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_params: Mapped[dict | None] = mapped_column(JSON)
    #: ``{"email": [addresses], "webhook": n}`` of what was really delivered.
    delivered_to: Mapped[dict | None] = mapped_column(JSON)
    #: ``{"email": {...}, "webhook": {...}, "alert": {...}}``: per-channel status.
    details: Mapped[dict | None] = mapped_column(JSON)
