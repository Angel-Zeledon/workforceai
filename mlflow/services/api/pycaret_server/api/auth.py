"""Authentication routes: login, refresh, logout, me."""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import (
    audit,
    demo,
    email_verification,
    google_auth,
    mailer,
    notifications,
    signup_policy,
    sso,
)
from pycaret_server.api.schemas import (
    AuthConfigResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    DemoInfo,
    DemoRequest,
    DemoSessionResponse,
    ForgotPasswordRequest,
    LoginRequest,
    NotificationPrefs,
    NotificationPrefsResponse,
    ProfileUpdate,
    RefreshRequest,
    ResetPasswordRequest,
    SignupPendingResponse,
    SignupRequest,
    TokenPairResponse,
    UserResponse,
    VerifyEmailRequest,
)
from pycaret_server.auth import (
    CurrentUser,
    CurrentUserAllowUnverified,
    bump_token_version,
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from pycaret_server.config import get_settings
from pycaret_server.db import (
    ApiKey,
    Dataset,
    Experiment,
    PasswordResetToken,
    ProjectMember,
    RecommendationDismissal,
    Run,
    User,
    UserIdentity,
    UserProjectState,
    Workspace,
    WorkspaceMember,
    WorkspaceSsoConfig,
    get_db,
    get_session,
)
from pycaret_server.db import (
    Session as UserSession,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import (
    check_limit,
    client_ip,
    enforce_limit,
    limit_by_ip,
    normalize_email,
    peek_limit,
    record_hit,
)
from pycaret_server.storage.purge import collect_workspace_objects, purge_objects

router = APIRouter(prefix="/auth", tags=["auth"])
_log = logging.getLogger(__name__)


@router.get("/config", response_model=AuthConfigResponse)
def auth_config(db: Annotated[Session, Depends(get_db)]) -> AuthConfigResponse:
    """Public: whether sign-up is open and which terms version applies."""
    settings = get_settings()
    return AuthConfigResponse(
        allow_public_signup=settings.allow_public_signup,
        terms_version=settings.terms_version,
        email_enabled=mailer.email_enabled(),
        email_verification_required=email_verification.verification_required(),
        demo_enabled=settings.demo_enabled,
        google_enabled=google_auth.is_enabled(),
        sso_enabled=sso.available()
        and db.scalar(select(WorkspaceSsoConfig.id).where(WorkspaceSsoConfig.enabled.is_(True)))
        is not None,
        notebook_backend=settings.notebook_backend,
        notebook_origin=(settings.notebook_origin if settings.notebook_backend == "lite" else None),
        notebook_max_bytes=settings.notebook_max_bytes,
        notebook_sample_max_bytes=settings.notebook_sample_max_bytes,
        tracking_onnx_enabled=settings.tracking_onnx_allowed,
        collab_enabled=settings.collab_enabled,
    )


def _personal_workspace_name(db: Session, display_name: str | None, email: str) -> str:
    """Pick a unique ``<name>'s workspace`` (workspace names are globally unique)."""
    suffix = "'s workspace"
    base = ((display_name or "").strip() or email.split("@", 1)[0])[: 128 - len(suffix) - 6]
    name = f"{base}{suffix}"
    n = 1
    while db.scalar(select(Workspace.id).where(Workspace.name == name)) is not None:
        n += 1
        name = f"{base}{suffix} {n}"
    return name


def _create_personal_workspace(
    db: Session, display_name: str | None, email: str, user_id: str
) -> Workspace:
    """Insert the personal workspace, surviving a concurrent name collision.

    The name pick is read-then-insert, so two sign-ups can race to the same
    name; each attempt runs in a savepoint and retries with a random suffix.
    """
    name = _personal_workspace_name(db, display_name, email)
    for _ in range(5):
        workspace = Workspace(name=name, created_by=user_id)
        try:
            with db.begin_nested():
                db.add(workspace)
                db.flush()
        except IntegrityError:
            name = f"{_personal_workspace_name(db, display_name, email)} {secrets.token_hex(2)}"
            continue
        return workspace
    raise ApiError(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "could_not_allocate_a_workspace",
        "could not allocate a workspace",
    )


_SIGNUP_PENDING = (
    "Check your inbox: we sent a link to confirm your email address. Sign in, then open the link."
)


def _signup_pending() -> JSONResponse:
    return JSONResponse(
        SignupPendingResponse(detail=_SIGNUP_PENDING).model_dump(),
        status_code=status.HTTP_202_ACCEPTED,
    )


@router.post(
    "/signup",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    responses={202: {"model": SignupPendingResponse}},
    dependencies=[
        Depends(limit_by_ip("signup", "rate_limit_signup_ip", "rate_limit_signup_window_seconds"))
    ],
)
def signup(
    payload: SignupRequest,
    request: Request,
    background: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
) -> TokenPairResponse | JSONResponse:
    """Public self-service sign-up.

    Creates a regular (non-superuser) user who accepted the current terms
    and a personal workspace they administer. The audit middleware scrubs
    ``password`` from the logged body, so the secret never reaches the
    audit log.

    With email verification on, the answer is 202 with the same body for a
    new and an already registered address (AU-6 revisited): a new account
    gets a verification link, the owner of an existing one gets a "someone
    tried to sign up" notice with sign-in and reset links. Mail goes out
    after the response. No tokens are returned; the client signs in with
    the password it just chose (an unverified user can sign in and is
    gated). Both paths pay one bcrypt hash and share a per-email limit, so
    a 429 says nothing either.

    With verification off, the pre-verification contract stands: 201 with a
    token pair, 409 for a taken address.
    """
    settings = get_settings()
    if not settings.allow_public_signup:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "public_sign_up_is_disabled", "public sign-up is disabled"
        )
    if not payload.accept_terms:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "terms_must_be_accepted", "terms must be accepted"
        )

    email = str(payload.email).lower()
    signup_policy.check_domain(email)
    verify = email_verification.verification_required()
    if verify:
        enforce_limit(
            request,
            "verify-mail:email",
            signup_policy.mail_key(email),
            settings.rate_limit_verify_email,
            settings.rate_limit_verify_window_seconds,
        )
        # Ceiling on account mail from all sign-ups together, so many
        # addresses from many networks cannot use this server as a mail bomb.
        enforce_limit(
            request,
            "signup",
            "global",
            settings.rate_limit_signup_global,
            settings.rate_limit_signup_window_seconds,
        )
    # One generic message regardless of how the existing address was cased.
    # Without verification this 409 confirms the address is registered
    # (security audit AU-6, accepted by owner ruling for that mode).
    conflict = ApiError(
        status.HTTP_409_CONFLICT,
        "an_account_with_this_email_already_exists",
        "an account with this email already exists",
    )
    taken = signup_policy.existing_account(db, email)
    if taken is not None:
        if verify:
            hash_password(payload.password)  # same bcrypt cost as the new-account path
            background.add_task(email_verification.notify_existing_signup, taken.lower())
            return _signup_pending()
        raise conflict

    display_name = (payload.display_name or "").strip() or None
    user = User(
        email=email,
        display_name=display_name,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_superuser=False,
        terms_accepted_at=datetime.now(UTC),
        terms_version=settings.terms_version,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:  # lost a race with a concurrent sign-up
        db.rollback()
        if verify:
            background.add_task(email_verification.notify_existing_signup, email)
            return _signup_pending()
        raise conflict from None

    workspace = _create_personal_workspace(db, display_name, email, user.id)
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="admin"))
    if verify:
        db.commit()
        background.add_task(email_verification.send_verification, user.id)
        return _signup_pending()

    access_token = create_access_token(user_id=user.id, email=user.email, is_superuser=False)
    refresh_plain, refresh_hash, expires_at = create_refresh_token()
    db.add(UserSession(user_id=user.id, refresh_token_hash=refresh_hash, expires_at=expires_at))
    db.commit()

    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post(
    "/login",
    response_model=TokenPairResponse,
    dependencies=[
        Depends(limit_by_ip("login", "rate_limit_login_ip", "rate_limit_login_window_seconds"))
    ],
)
def login(
    payload: LoginRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> TokenPairResponse:
    """Email + password login. Returns access + refresh tokens.

    Rate limits (AU-7), all keyed so that a third party cannot lock a chosen
    account out from their own address:

    - per client IP across emails (``limit_by_ip``, T37);
    - per (email, IP) on every attempt, and on *failed* attempts over a
      longer window;
    - a soft per-email backoff: once an email has collected
      ``rate_limit_login_email_global`` failures from all IPs, an IP that
      has itself failed for that email must wait. An IP with no recent
      failure for the email is never blocked, so a correct password from a
      clean address always gets in.

    The 429 is identical whether or not the account exists. Unknown
    accounts still pay for a bcrypt check, so response time does not
    reveal them (AU-5).
    """
    settings = get_settings()
    email = normalize_email(str(payload.email))
    pair = f"{email}|{client_ip(request, settings)}"
    enforce_limit(
        request,
        "login:email-ip",
        pair,
        settings.rate_limit_login_email,
        settings.rate_limit_login_window_seconds,
    )
    fail_window = settings.rate_limit_login_email_global_window_seconds
    pair_cap = settings.rate_limit_login_email_ip_failures
    global_cap = settings.rate_limit_login_email_global
    check_limit(request, "login:pair-failures", pair, pair_cap, fail_window)
    under_attack = peek_limit(request, "login:email-failures", email, global_cap, fail_window)
    if under_attack and peek_limit(request, "login:pair-failures", pair, 1, fail_window):
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests_try_again_later",
            "too many requests, try again later",
            headers={"Retry-After": str(under_attack)},
        )

    def _fail() -> HTTPException:
        record_hit(request, "login:pair-failures", pair, max(pair_cap, 1), fail_window)
        record_hit(request, "login:email-failures", email, global_cap, fail_window)
        audit.record_event_detached(
            "auth.login.failure",
            request=request,
            status_code=401,
            payload={"email": email[:256], "reason": "invalid_credentials"},
        )
        return ApiError(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "invalid credentials")

    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if user is None or user.password_hash is None:
        verify_password(payload.password, _dummy_password_hash())
        raise _fail()
    if not verify_password(payload.password, user.password_hash):
        raise _fail()
    if not user.is_active:
        raise ApiError(status.HTTP_403_FORBIDDEN, "user_inactive", "user inactive")
    if demo.is_expired(user):
        raise demo.expired_error()
    # Checked after the password, so it tells nothing to someone who does not know it.
    if sso.password_login_blocked(db, user):
        audit.record_event_detached(
            "auth.login.failure",
            request=request,
            user_id=user.id,
            status_code=403,
            payload={"reason": "sso_required"},
        )
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "sso_required",
            "Your workspace requires single sign-on. Sign in with your organization account.",
        )
    # Second factor: the password was right; the session comes from /auth/login/mfa.
    from pycaret_server import mfa as mfa_core
    from pycaret_server.api.mfa import mfa_challenge

    if mfa_core.has_factor(db, user.id):
        raise mfa_challenge(db, user, auth_method="pwd")

    access_token = create_access_token(
        user_id=user.id,
        email=user.email,
        is_superuser=user.is_superuser,
        token_version=user.token_version or 0,
        auth_method="pwd",
    )
    refresh_plain, refresh_hash, expires_at = create_refresh_token()
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=refresh_hash,
            expires_at=expires_at,
            mfa=False,
            auth_method="pwd",
        )
    )
    audit.record_event(
        db,
        "auth.login.success",
        request=request,
        user_id=user.id,
        target_type="user",
        target_id=user.id,
    )
    db.commit()

    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post(
    "/demo",
    response_model=DemoSessionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": "The demo is switched off (`PYCARET_DEMO_ENABLED`)."},
        409: {"description": "`demo_already_used`: this network already had its demo."},
        429: {"description": "`demo_capacity` or the per-IP request limit."},
    },
    dependencies=[
        Depends(limit_by_ip("demo", "rate_limit_demo_ip", "rate_limit_demo_window_seconds"))
    ],
)
def start_demo(
    payload: DemoRequest,  # noqa: ARG001 - validated consent (accept_terms is true)
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> DemoSessionResponse:
    """Create a temporary demo account and sign the caller in.

    No credentials are involved: the answer is a session for a fresh
    account on the reserved ``demo.invalid`` domain, in its own workspace
    seeded with a sample project. It expires after ``PYCARET_DEMO_TTL_HOURS``
    and is limited to one per client network (see ``pycaret_server/demo.py``).
    """
    settings = get_settings()
    account = demo.create_demo(db, request)
    user = account.user
    refresh_plain, refresh_hash, expires_at = create_refresh_token()
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=refresh_hash,
            expires_at=demo.session_expiry(user, expires_at),
        )
    )
    db.commit()
    return DemoSessionResponse(
        access_token=create_access_token(
            user_id=user.id, email=user.email, is_superuser=False, token_version=0
        ),
        refresh_token=refresh_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
        demo=DemoInfo(
            expires_at=user.demo_expires_at,
            workspace_id=account.workspace_id,
            project_id=account.project_id,
            pipeline_spec_id=account.pipeline_spec_id,
        ),
    )


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    """A bcrypt hash nobody knows the password of, for unknown-account logins."""
    return hash_password(secrets.token_urlsafe(32))


def _refresh_reuse_detected(db: Session, session: UserSession, now: datetime) -> None:
    """React to an already-exchanged refresh token being presented again (AU-8).

    Only rows with ``rotated_at`` count: rotation means two parties held
    the token, the legitimate client and whoever copied it. We cannot tell
    which one is asking, so every session of the user is revoked and every
    outstanding access token is cut off. Sessions revoked by logout,
    password change or reset have no ``rotated_at``; a stale client
    presenting one just gets the plain 401. ``refresh`` serves a token rotated
    within ``refresh_reuse_grace_seconds`` again (:func:`_rotated_just_now`).
    """
    rotated = session.rotated_at
    if rotated is None:
        return
    if rotated.tzinfo is None:
        rotated = rotated.replace(tzinfo=UTC)
    grace = timedelta(seconds=get_settings().refresh_reuse_grace_seconds)
    if now - rotated <= grace:
        return
    user = db.get(User, session.user_id)
    if user is None:
        return
    _revoke_sessions(db, user.id)
    bump_token_version(user)
    db.commit()
    _log.warning("refresh token reuse detected for user %s; all sessions revoked", user.id)


def _rotated_just_now(db: Session, session: UserSession, now: datetime) -> bool:
    """True when the token was exchanged seconds ago and its owner is still signed in.

    The browser that exchanged it may never have received the answer (a
    reload, a network cut) or another tab sent it at the same time: a 401
    would sign the person out for nothing. After a sign-out no newer session
    is alive, so the grace never brings one back.
    """
    rotated = demo.as_utc(session.rotated_at)
    grace = timedelta(seconds=get_settings().refresh_reuse_grace_seconds)
    if rotated is None or now - rotated > grace:
        return False
    alive = select(UserSession.id).where(
        UserSession.user_id == session.user_id,
        UserSession.revoked_at.is_(None),
        UserSession.created_at >= rotated - timedelta(seconds=1),
    )
    return db.scalar(alive.limit(1)) is not None


@router.post("/refresh", response_model=TokenPairResponse)
def refresh(
    payload: RefreshRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenPairResponse:
    """Exchange a refresh token for a new access + rotated refresh pair."""
    settings = get_settings()
    rt_hash = hash_refresh_token(payload.refresh_token)

    session: UserSession | None = db.scalar(
        select(UserSession).where(UserSession.refresh_token_hash == rt_hash)
    )
    now = datetime.now(UTC)
    # SQLite strips tz info when reading DateTime(timezone=True); coerce both
    # sides to naive-UTC for comparison so this works against every backend.
    expires = session.expires_at if session else None
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    now_naive_safe = now.replace(tzinfo=now.tzinfo) if expires is None else now
    # An ended demo says so (401 ``demo_expired``) whatever state its session
    # is in: the session itself expires with the demo, and the web app shows
    # its "demo ended" screen only on this code.
    owner = db.get(User, session.user_id) if session is not None else None
    if owner is not None and demo.is_expired(owner):
        if session.revoked_at is None:
            session.revoked_at = now
            db.commit()
        raise demo.expired_error()
    again = session is not None and _rotated_just_now(db, session, now)
    if session is not None and session.revoked_at is not None and not again:
        _refresh_reuse_detected(db, session, now)
    if (
        session is None
        or (session.revoked_at is not None and not again)
        or expires <= now_naive_safe
    ):
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED, "invalid_refresh_token", "invalid refresh token"
        )

    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "user_not_found", "user not found")

    # Rotate — invalidate the old row and mint a fresh one. ``rotated_at``
    # marks the token as exchanged, which is what reuse detection looks for.
    # A repeat keeps the first mark, so the grace cannot be extended.
    if not again:
        session.revoked_at = now
        session.rotated_at = now
    new_plain, new_hash, new_expires = create_refresh_token()
    # The session keeps how it started: a two-factor sign-in stays two-factor.
    session_mfa = bool(getattr(session, "mfa", False))
    session_method = getattr(session, "auth_method", None)
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=new_hash,
            expires_at=demo.session_expiry(user, new_expires),
            mfa=session_mfa,
            auth_method=session_method,
        )
    )
    db.commit()

    return TokenPairResponse(
        access_token=create_access_token(
            user_id=user.id,
            email=user.email,
            is_superuser=user.is_superuser,
            token_version=user.token_version or 0,
            mfa=session_mfa,
            auth_method=session_method,
        ),
        refresh_token=new_plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    payload: RefreshRequest,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Revoke a refresh token. The access token expires on its own."""
    rt_hash = hash_refresh_token(payload.refresh_token)
    session = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == rt_hash))
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        created_at=user.created_at,
        terms_accepted_at=user.terms_accepted_at,
        terms_version=user.terms_version,
        email_verified_at=user.email_verified_at,
        email_verification_pending=email_verification.is_pending(user),
        is_demo=bool(user.is_demo),
        demo_expires_at=demo.as_utc(user.demo_expires_at) if user.is_demo else None,
    )


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUserAllowUnverified) -> UserResponse:
    """Return the authenticated user (also while their email is unverified)."""
    return _user_response(user)


# ------------------------------------------------------- email verification


@router.post(
    "/verify-email",
    dependencies=[
        Depends(limit_by_ip("verify", "rate_limit_verify_ip", "rate_limit_verify_window_seconds"))
    ],
)
def verify_email(
    payload: VerifyEmailRequest,
    user: CurrentUserAllowUnverified,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, bool]:
    """Redeem a verification link as the signed-in owner of the account.

    The token must have been issued to the caller for their current
    address, unused and unexpired; it is claimed by one conditional UPDATE.
    Requiring the session as well as the token means only someone holding
    both the password and the inbox can verify (see
    ``pycaret_server/email_verification.py``). Already verified callers
    with a spent link get the same 400 as any invalid link.
    """
    if not email_verification.consume(db, user, payload.token):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "this_verification_link_is_invalid_or_expired",
            "this verification link is invalid or expired",
        )
    db.commit()
    return {"verified": True}


@router.post(
    "/resend-verification",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[
        Depends(limit_by_ip("verify", "rate_limit_verify_ip", "rate_limit_verify_window_seconds"))
    ],
)
def resend_verification(
    request: Request,
    background: BackgroundTasks,
    user: CurrentUserAllowUnverified,
) -> dict[str, str]:
    """Mail the caller a fresh verification link (older links stop working).

    Signed-in only, so it cannot be aimed at someone else's address. The
    answer is the same whether or not a mail goes out (already verified
    callers get none). Shares the per-email limit with sign-up.
    """
    settings = get_settings()
    if not mailer.email_enabled():
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "email_is_not_configured",
            "email is not configured",
        )
    enforce_limit(
        request,
        "verify-mail:email",
        signup_policy.mail_key(user.email),
        settings.rate_limit_verify_email,
        settings.rate_limit_verify_window_seconds,
    )
    if user.email_verified_at is None:
        background.add_task(email_verification.send_verification, user.id)
    return {"detail": "If your email still needs confirming, a new link is on its way."}


@router.patch("/me", response_model=UserResponse)
def update_me(
    payload: ProfileUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> UserResponse:
    """Update the caller's profile (display name only; email is immutable here)."""
    user.display_name = (payload.display_name or "").strip() or None
    db.commit()
    return _user_response(user)


def _revoke_sessions(db: Session, user_id: str, *, keep_hash: str | None = None) -> None:
    """Revoke every live session of ``user_id`` except the one hashing to ``keep_hash``."""
    now = datetime.now(UTC)
    rows = db.scalars(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    )
    for row in rows:
        if keep_hash is None or row.refresh_token_hash != keep_hash:
            row.revoked_at = now


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Change the caller's password and revoke their other sessions.

    The calling session is identified by the plaintext refresh token in the
    body; without it, all sessions (including the caller's) are revoked.
    Every access token issued before the change stops working.
    """
    if user.password_hash is None or not verify_password(
        payload.current_password, user.password_hash
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "current_password_is_incorrect",
            "current password is incorrect",
        )
    if verify_password(payload.new_password, user.password_hash):
        raise ApiError(
            422,
            "new_password_must_differ_from_the_current",
            "new password must differ from the current password",
        )
    user.password_hash = hash_password(payload.new_password)
    # Cut off every outstanding access token, the caller's included: the
    # kept session refreshes into a new one (AU-3). API keys are left alone
    # by owner ruling; the UI tells the user to review them.
    bump_token_version(user)
    keep = hash_refresh_token(payload.refresh_token) if payload.refresh_token else None
    _revoke_sessions(db, user.id, keep_hash=keep)
    db.commit()
    email_verification.notify_password_changed(user.email, how="changed")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


@router.get("/me/export")
def export_me(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> JSONResponse:
    """Download the caller's data as JSON (metadata only, never raw files or secrets)."""
    memberships = db.execute(
        select(WorkspaceMember, Workspace)
        .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.name)
    ).all()
    datasets = db.scalars(
        select(Dataset).where(Dataset.created_by == user.id).order_by(Dataset.created_at)
    ).all()
    experiments = db.scalars(
        select(Experiment).where(Experiment.created_by == user.id).order_by(Experiment.created_at)
    ).all()
    runs = db.scalars(select(Run).where(Run.created_by == user.id).order_by(Run.created_at)).all()
    keys = db.scalars(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at)
    ).all()
    body = {
        "exported_at": datetime.now(UTC).isoformat(),
        "profile": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "is_active": user.is_active,
            "created_at": _iso(user.created_at),
            "terms_accepted_at": _iso(user.terms_accepted_at),
            "terms_version": user.terms_version,
        },
        "workspace_memberships": [
            {
                "workspace_id": ws.id,
                "workspace_name": ws.name,
                "role": m.role,
                "joined_at": _iso(m.created_at),
            }
            for m, ws in memberships
        ],
        "datasets": [
            {
                "id": d.id,
                "workspace_id": d.workspace_id,
                "name": d.name,
                "version": d.version,
                "row_count": d.row_count,
                "byte_count": d.byte_count,
                "created_at": _iso(d.created_at),
            }
            for d in datasets
        ],
        "experiments": [
            {
                "id": e.id,
                "project_id": e.project_id,
                "name": e.name,
                "task": e.task,
                "target": e.target,
                "created_at": _iso(e.created_at),
            }
            for e in experiments
        ],
        "runs": [
            {
                "id": r.id,
                "experiment_id": r.experiment_id,
                "status": r.status,
                "started_at": _iso(r.started_at),
                "finished_at": _iso(r.finished_at),
                "created_at": _iso(r.created_at),
            }
            for r in runs
        ],
        "api_keys": [
            {
                "id": k.id,
                "name": k.name,
                "prefix": k.prefix,
                "created_at": _iso(k.created_at),
                "last_used_at": _iso(k.last_used_at),
                "revoked_at": _iso(k.revoked_at),
            }
            for k in keys
        ],
    }
    return JSONResponse(
        body,
        headers={"Content-Disposition": 'attachment; filename="pycaret-studio-export.json"'},
    )


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(
    payload: DeleteAccountRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete (deactivate + anonymise) the caller's account.

    Refuses with 409 when the caller is the only admin of a workspace that has
    other members. Otherwise: workspaces where they are the sole member are
    deleted, remaining memberships are removed, sessions and API keys are
    revoked, the password is cleared, and the email becomes
    ``deleted-<id>@invalid``. The user row is kept (deactivated) so rows that
    reference it by foreign key stay valid.
    """
    if payload.confirm_email.strip().lower() != user.email.lower():
        raise ApiError(
            422, "confirmation_email_does_not_match", "confirmation email does not match"
        )

    blocking: list[str] = []
    sole: list[Workspace] = []
    memberships = db.scalars(
        select(WorkspaceMember).where(WorkspaceMember.user_id == user.id)
    ).all()
    for m in memberships:
        ws = db.get(Workspace, m.workspace_id)
        if ws is None:
            continue
        others = db.scalars(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == ws.id, WorkspaceMember.user_id != user.id
            )
        ).all()
        if not others:
            sole.append(ws)
        elif m.role in ("admin", "owner") and not any(
            o.role in ("admin", "owner") for o in others
        ):
            blocking.append(ws.name)
    if blocking:
        names = ", ".join(sorted(blocking))
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "you_are_the_only_admin_of_names",
            f"You are the only admin of {names}, which has other members. "
            "Promote another admin or remove the other members first.",
            names=names,
        )

    owned = sorted(ws.name for ws in db.scalars(select(Workspace).where(Workspace.created_by == user.id))
                   if ws not in sole)
    if owned:
        names = ", ".join(owned)
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "you_own_workspaces_names",
            f"You own {names}, which has other members. Transfer its ownership "
            "(Settings > General) or delete it first.",
            names=names,
        )

    if user.is_superuser:
        other_superusers = db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.is_superuser.is_(True), User.is_active.is_(True), User.id != user.id)
        )
        if not other_superusers:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "you_are_the_last_active_superuser_promote",
                "You are the last active superuser. Promote another superuser first.",
            )

    from pycaret_server.api.ownership import close_transfers_of

    close_transfers_of(db, user)
    stored = collect_workspace_objects(db, [ws.id for ws in sole])
    for ws in sole:
        db.delete(ws)
    db.flush()
    for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.user_id == user.id)).all():
        db.delete(m)
    for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id)).all():
        db.delete(pm)
    db.execute(
        delete(RecommendationDismissal)
        .where(RecommendationDismissal.user_id == user.id)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(UserProjectState)
        .where(UserProjectState.user_id == user.id)
        .execution_options(synchronize_session=False)
    )
    # nav-personas: the person's shell state (persona, recents, pins).
    from pycaret_server.ui_state.models import UserUiState

    db.execute(
        delete(UserUiState)
        .where(UserUiState.user_id == user.id)
        .execution_options(synchronize_session=False)
    )

    # Unlink external sign-in identities (the Google account can sign up again).
    db.execute(
        delete(UserIdentity)
        .where(UserIdentity.user_id == user.id)
        .execution_options(synchronize_session=False)
    )
    now = datetime.now(UTC)
    _revoke_sessions(db, user.id)
    for key in db.scalars(
        select(ApiKey).where(ApiKey.user_id == user.id, ApiKey.revoked_at.is_(None))
    ):
        key.revoked_at = now
    user.is_active = False
    user.password_hash = None
    user.display_name = None
    user.email = f"deleted-{user.id}@invalid"
    db.commit()
    # After the commit: erasure of stored files is best-effort and must not 500.
    purge_objects(stored)


# ------------------------------------------------------- password reset


def _hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _issue_reset(email: str) -> None:
    """Background task: look up the account, mint a token, store it, send mail.

    Runs after the 202 response with its own DB session, so the request does
    the same work (none) whether or not the address has an account; every
    failure is logged and swallowed.
    """
    try:
        settings = get_settings()
        with get_session() as db:
            user = db.scalar(select(User).where(func.lower(User.email) == email))
            if user is None or not user.is_active or user.is_demo:
                return
            # An account opened with Google has no password yet; the owner of
            # its verified mailbox may set one here.
            if user.password_hash is None and user.email_verified_at is None:
                return
            now = datetime.now(UTC)
            # Only the newest link works: invalidate older outstanding tokens,
            # and drop long-spent rows.
            for old in db.scalars(
                select(PasswordResetToken).where(
                    PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
                )
            ):
                old.used_at = now
            db.execute(
                delete(PasswordResetToken)
                .where(PasswordResetToken.expires_at < now - timedelta(days=1))
                .execution_options(synchronize_session=False)
            )
            token = secrets.token_urlsafe(32)
            ttl = settings.password_reset_ttl_minutes
            db.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_hash=_hash_reset_token(token),
                    expires_at=now + timedelta(minutes=ttl),
                )
            )
            db.commit()
            to = user.email
        link = f"{mailer.web_base_url()}/reset-password?token={token}"
        subject, text, page = mailer.password_reset_message(link, ttl)
        mailer.send_email(to, subject, text, page)
    except Exception:  # noqa: BLE001 - nothing here may reach the caller
        _log.exception("password reset issue failed")


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[
        Depends(limit_by_ip("reset", "rate_limit_reset_ip", "rate_limit_reset_window_seconds"))
    ],
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
) -> dict[str, str]:
    """Email a single-use reset link.

    The response never reveals whether the address has an account: the request
    path does no per-account work at all (lookup, token write and send all
    happen in one background task), so body, status and timing are identical.
    Rate limited per IP and per normalised email.
    """
    settings = get_settings()
    if not mailer.email_enabled():
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "email_is_not_configured",
            "email is not configured",
        )
    email = normalize_email(str(payload.email))
    enforce_limit(
        request,
        "reset:email",
        email,
        settings.rate_limit_reset_email,
        settings.rate_limit_reset_window_seconds,
    )
    background.add_task(_issue_reset, email)
    return {"detail": "If an account exists for that email, a reset link is on its way."}


@router.post(
    "/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(
            limit_by_ip("reset-confirm", "rate_limit_reset_ip", "rate_limit_reset_window_seconds")
        )
    ],
)
def reset_password(
    payload: ResetPasswordRequest,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Set a new password from a reset token, then revoke every session.

    The token is consumed with one conditional UPDATE, so two concurrent
    requests with the same token cannot both succeed.
    """
    invalid = ApiError(
        status.HTTP_400_BAD_REQUEST,
        "this_reset_link_is_invalid_or_expired",
        "this reset link is invalid or expired",
    )
    now = datetime.now(UTC)
    token_hash = _hash_reset_token(payload.token)
    claimed = db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise invalid
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash))
    user = db.get(User, row.user_id) if row is not None else None
    if user is None or not user.is_active:
        db.rollback()
        raise invalid

    user.password_hash = hash_password(payload.new_password)
    for t in db.scalars(
        select(PasswordResetToken).where(
            PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
        )
    ):
        t.used_at = now
    _revoke_sessions(db, user.id)
    bump_token_version(user)
    # The link reached this inbox and its holder chose the password: the
    # same proof a verification link gives, and the recovery path for an
    # address somebody else registered first.
    email_verification.mark_verified(db, user, now)
    db.commit()
    email_verification.notify_password_changed(user.email, how="reset")


# ------------------------------------------------- notification preferences


@router.get("/me/notifications", response_model=NotificationPrefsResponse)
def get_notification_prefs(
    user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> NotificationPrefsResponse:
    """The caller's email notification switches."""
    return NotificationPrefsResponse(
        **notifications.get_prefs(db, user.id), email_enabled=mailer.email_enabled()
    )


@router.put("/me/notifications", response_model=NotificationPrefsResponse)
def put_notification_prefs(
    payload: NotificationPrefs,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> NotificationPrefsResponse:
    """Replace the caller's email notification switches."""
    saved = notifications.set_prefs(db, user.id, payload.model_dump())
    return NotificationPrefsResponse(**saved, email_enabled=mailer.email_enabled())
