"""Two-factor authentication routes.

Account side (interactive session only, under ``/auth/mfa``): status, set up
and confirm an authenticator app, register a security key / passkey, remove a
factor, new recovery codes. Sign-in side: when the password is right and the
account has a factor, ``POST /auth/login`` answers 401 ``mfa_required`` with an
``mfa_token`` (5 minutes); ``POST /auth/login/mfa`` exchanges it plus a code,
a recovery code or a WebAuthn assertion for the session tokens. Logic is in
:mod:`pycaret_server.mfa`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit, crypto, mfa
from pycaret_server.api.schemas import TokenPairResponse
from pycaret_server.auth import CurrentUser, create_access_token, create_refresh_token, verify_password
from pycaret_server.config import get_settings
from pycaret_server.db import (
    User,
    UserMfaFactor,
    UserRecoveryCode,
    Workspace,
    WorkspaceMember,
    WorkspaceSecurityPolicy,
    get_db,
)
from pycaret_server.db import Session as UserSession
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit, limit_by_ip

router = APIRouter(prefix="/auth", tags=["mfa"])
DbDep = Annotated[Session, Depends(get_db)]
_LOGIN_LIMIT = Depends(limit_by_ip("login", "rate_limit_login_ip", "rate_limit_login_window_seconds"))
MAX_ATTEMPTS_PER_TOKEN = 5


# ------------------------------------------------------------------ shapes


class FactorRead(BaseModel):
    id: str
    kind: str = Field(description="`totp` (authenticator app) or `webauthn` (security key / passkey).")
    name: str
    passkey: bool = Field(
        default=False, description="A passkey: signs in on its own, without the password."
    )
    created_at: datetime
    last_used_at: datetime | None = None


class MfaStatus(BaseModel):
    enabled: bool
    methods: list[str]
    factors: list[FactorRead]
    recovery_codes_left: int
    webauthn_available: bool
    required_by: list[str] = Field(
        default_factory=list, description="Workspaces you belong to that require two-factor."
    )


class Reauth(BaseModel):
    password: str | None = Field(
        default=None, max_length=256, description="Required when the account has a password."
    )


class TotpSetup(BaseModel):
    factor_id: str
    secret: str = Field(description="Base32 secret, for typing into the app by hand.")
    otpauth_uri: str = Field(description="Render as a QR code for the authenticator app.")


class TotpConfirm(BaseModel):
    code: str = Field(min_length=6, max_length=12)
    name: str = Field(default="Authenticator app", max_length=64)


class RecoveryCodes(BaseModel):
    recovery_codes: list[str] = Field(description="Shown once. Each works one time.")


class ConfirmResult(BaseModel):
    factor: FactorRead
    recovery_codes: list[str] = Field(
        default_factory=list, description="Only with the first factor (shown once)."
    )


class WebauthnRegisterOptions(Reauth):
    passkey: bool = Field(
        default=False,
        description="Register a passkey (discoverable, verifies you with PIN or biometrics) "
        "that can sign in without the password.",
    )


class PasskeyLogin(BaseModel):
    state: str = Field(max_length=4096)
    credential: dict[str, Any]


class WebauthnOptions(BaseModel):
    options: dict[str, Any] = Field(description="`publicKey` options for the browser.")
    state: str = Field(description="Send back unchanged with the browser's answer.")


class WebauthnRegister(BaseModel):
    state: str = Field(max_length=4096)
    name: str = Field(default="Security key", min_length=1, max_length=64)
    credential: dict[str, Any]


class WebauthnAssertion(BaseModel):
    state: str = Field(max_length=4096)
    credential: dict[str, Any]


class LoginMfaRequest(BaseModel):
    mfa_token: str = Field(max_length=4096)
    code: str | None = Field(default=None, max_length=12, description="Authenticator app code.")
    recovery_code: str | None = Field(default=None, max_length=32)
    webauthn: WebauthnAssertion | None = None


class LoginMfaOptionsRequest(BaseModel):
    mfa_token: str = Field(max_length=4096)


# ----------------------------------------------------------------- helpers


def _read(f: UserMfaFactor) -> FactorRead:
    return FactorRead(
        id=f.id,
        kind=f.kind,
        name=f.name,
        passkey=bool(getattr(f, "passkey", False)),
        created_at=f.created_at,
        last_used_at=f.last_used_at,
    )


def _refused(code: str) -> ApiError:
    messages = {
        "mfa_code_invalid": "That code is not valid. Check the time on your phone and try again.",
        "mfa_token_invalid": "The sign-in step expired or is not valid. Sign in again.",
        "mfa_token_expired": "The sign-in step expired. Sign in again.",
        "webauthn_invalid": "The security key answer could not be verified.",
        "webauthn_unsupported_key": "This security key uses a type of key we do not support.",
    }
    return ApiError(
        status.HTTP_401_UNAUTHORIZED if code.startswith("mfa_token") else status.HTTP_400_BAD_REQUEST,
        code,
        messages.get(code, "The second factor was refused."),
    )


def _reauth(user: User, payload: Reauth | None) -> None:
    """A password re-check before changing factors (skipped for password-less SSO accounts)."""
    if user.password_hash is None:
        return
    if payload is None or not payload.password or not verify_password(payload.password, user.password_hash):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "password_confirmation_required",
            "Confirm your current password to change two-factor settings.",
        )


def _required_by(db: Session, user_id: str) -> list[str]:
    rows = db.execute(
        select(Workspace.name)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .join(WorkspaceSecurityPolicy, WorkspaceSecurityPolicy.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id, WorkspaceSecurityPolicy.require_mfa.is_(True))
        .order_by(Workspace.name)
    ).all()
    return [r[0] for r in rows]


def _status(db: Session, user: User) -> MfaStatus:
    fs = mfa.factors(db, user.id)
    return MfaStatus(
        enabled=bool(fs),
        methods=mfa.methods(db, user.id),
        factors=[_read(f) for f in fs],
        recovery_codes_left=mfa.recovery_codes_left(db, user.id),
        webauthn_available=mfa.webauthn_available(),
        required_by=_required_by(db, user.id),
    )


def issue_session(
    db: Session, user: User, *, mfa_passed: bool, auth_method: str, request: Request | None = None
) -> TokenPairResponse:
    """Mint the access + refresh pair for a completed sign-in (caller has not committed)."""
    settings = get_settings()
    plain, token_hash, expires_at = create_refresh_token()
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=token_hash,
            expires_at=expires_at,
            mfa=mfa_passed,
            auth_method=auth_method,
        )
    )
    user.last_login_at = datetime.now(UTC)
    return TokenPairResponse(
        access_token=create_access_token(
            user_id=user.id,
            email=user.email,
            is_superuser=user.is_superuser,
            token_version=user.token_version or 0,
            mfa=mfa_passed,
            auth_method=auth_method,
        ),
        refresh_token=plain,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


def mfa_challenge(db: Session, user: User, *, auth_method: str = "pwd") -> ApiError:
    """The 401 that asks for the second factor (password already accepted)."""
    return ApiError(
        status.HTTP_401_UNAUTHORIZED,
        "mfa_required",
        "Enter the code from your authenticator app or use your security key.",
        mfa_token=mfa.issue_mfa_token(user.id, user.token_version or 0, auth_method),
        methods=mfa.methods(db, user.id),
    )


# ----------------------------------------------------------------- account


@router.get("/mfa", response_model=MfaStatus)
def mfa_status(user: CurrentUser, db: DbDep) -> MfaStatus:
    """Your second factors, recovery codes left, and workspaces that require two-factor."""
    return _status(db, user)


@router.post("/mfa/totp/setup", response_model=TotpSetup)
def totp_setup(payload: Reauth, user: CurrentUser, db: DbDep) -> TotpSetup:
    """Start adding an authenticator app: a new secret, confirmed with a first code."""
    _reauth(user, payload)
    if any(f.kind == "totp" for f in mfa.factors(db, user.id)):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "mfa_totp_exists",
            "An authenticator app is already set up. Remove it first to add another.",
        )
    for pending in mfa.factors(db, user.id, confirmed_only=False):
        if pending.confirmed_at is None:
            db.delete(pending)
    secret = mfa.new_totp_secret()
    f = UserMfaFactor(
        user_id=user.id, kind="totp", name="Authenticator app", secret_enc=crypto.encrypt(secret)
    )
    db.add(f)
    db.commit()
    return TotpSetup(factor_id=f.id, secret=secret, otpauth_uri=mfa.otpauth_uri(secret, user.email))


@router.post("/mfa/totp/confirm", response_model=ConfirmResult)
def totp_confirm(
    payload: TotpConfirm, request: Request, user: CurrentUser, db: DbDep
) -> ConfirmResult:
    """Finish adding the authenticator app with a code it shows now."""
    settings = get_settings()
    enforce_limit(request, "mfa-confirm", user.id, 10, settings.rate_limit_login_window_seconds)
    pending = db.scalar(
        select(UserMfaFactor).where(
            UserMfaFactor.user_id == user.id,
            UserMfaFactor.kind == "totp",
            UserMfaFactor.confirmed_at.is_(None),
        )
    )
    if pending is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "mfa_setup_not_started", "Start the setup again."
        )
    first = not mfa.has_factor(db, user.id)
    if not mfa.consume_totp(db, pending, payload.code):
        db.rollback()
        raise _refused("mfa_code_invalid")
    pending.confirmed_at = datetime.now(UTC)
    pending.name = payload.name.strip() or "Authenticator app"
    codes = mfa.new_recovery_codes(db, user.id) if first else []
    audit.record_event(
        db, "auth.mfa.enable", request=request, user_id=user.id, target_type="user",
        target_id=user.id, payload={"kind": "totp"},
    )  # fmt: skip
    db.commit()
    db.refresh(pending)
    return ConfirmResult(factor=_read(pending), recovery_codes=codes)


@router.post("/mfa/webauthn/register/options", response_model=WebauthnOptions)
def webauthn_register_options(
    payload: WebauthnRegisterOptions, user: CurrentUser, db: DbDep
) -> WebauthnOptions:
    """Options for the browser to create a security key or (``passkey: true``) a passkey."""
    _reauth(user, payload)
    if not mfa.webauthn_available():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "webauthn_not_available",
            "Security keys need the server's public address to be set.",
        )
    existing = [f for f in mfa.factors(db, user.id) if f.kind == "webauthn"]
    if len(existing) >= mfa.MAX_WEBAUTHN_FACTORS:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "webauthn_limit",
            f"You can register at most {mfa.MAX_WEBAUTHN_FACTORS} security keys.",
            limit=mfa.MAX_WEBAUTHN_FACTORS,
        )
    options, state = mfa.registration_options(user, existing, passkey=payload.passkey)
    return WebauthnOptions(options=options, state=state)


@router.post("/mfa/webauthn/register/verify", response_model=ConfirmResult)
def webauthn_register_verify(
    payload: WebauthnRegister, request: Request, user: CurrentUser, db: DbDep
) -> ConfirmResult:
    """Save the new security key / passkey after checking the browser's answer."""
    try:
        cred_id, public_key, count = mfa.verify_registration(
            payload.state, user.id, payload.credential
        )
        passkey = mfa.state_is_passkey(payload.state)
    except mfa.MfaError as e:
        raise _refused(e.code) from e
    if db.scalar(select(UserMfaFactor.id).where(UserMfaFactor.credential_id == cred_id)):
        raise ApiError(
            status.HTTP_409_CONFLICT, "webauthn_already_registered", "This key is already registered."
        )
    first = not mfa.has_factor(db, user.id)
    f = UserMfaFactor(
        user_id=user.id,
        kind="webauthn",
        name=payload.name.strip(),
        credential_id=cred_id,
        public_key=public_key,
        sign_count=count,
        passkey=passkey,
        confirmed_at=datetime.now(UTC),
    )
    db.add(f)
    codes = mfa.new_recovery_codes(db, user.id) if first else []
    audit.record_event(
        db, "auth.mfa.enable", request=request, user_id=user.id, target_type="user",
        target_id=user.id, payload={"kind": "webauthn", "passkey": passkey},
    )  # fmt: skip
    db.commit()
    db.refresh(f)
    return ConfirmResult(factor=_read(f), recovery_codes=codes)


@router.post("/mfa/factors/{factor_id}/remove", response_model=MfaStatus)
def remove_factor(
    factor_id: str, payload: Reauth, request: Request, user: CurrentUser, db: DbDep
) -> MfaStatus:
    """Remove a second factor (removing the last one also deletes the recovery codes)."""
    _reauth(user, payload)
    f = db.get(UserMfaFactor, factor_id)
    if f is None or f.user_id != user.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "mfa_factor_not_found", "factor not found")
    db.delete(f)
    db.flush()
    if not mfa.has_factor(db, user.id):
        for rc in db.scalars(select(UserRecoveryCode).where(UserRecoveryCode.user_id == user.id)):
            db.delete(rc)
    audit.record_event(
        db, "auth.mfa.disable", request=request, user_id=user.id, target_type="user",
        target_id=user.id, payload={"kind": f.kind},
    )  # fmt: skip
    db.commit()
    return _status(db, user)


@router.post("/mfa/recovery-codes", response_model=RecoveryCodes)
def regenerate_recovery_codes(
    payload: Reauth, request: Request, user: CurrentUser, db: DbDep
) -> RecoveryCodes:
    """Replace your recovery codes (the old ones stop working)."""
    _reauth(user, payload)
    if not mfa.has_factor(db, user.id):
        raise ApiError(
            status.HTTP_409_CONFLICT, "mfa_not_enabled", "Set up two-factor authentication first."
        )
    codes = mfa.new_recovery_codes(db, user.id)
    audit.record_event(
        db, "auth.mfa.recovery_codes", request=request, user_id=user.id, target_type="user",
        target_id=user.id,
    )  # fmt: skip
    db.commit()
    return RecoveryCodes(recovery_codes=codes)


# ----------------------------------------------------------------- sign-in


def _pending_user(db: Session, request: Request, token: str) -> tuple[User, dict]:
    try:
        claims = mfa.read_mfa_token(token)
    except mfa.MfaError as e:
        raise _refused(e.code) from e
    settings = get_settings()
    enforce_limit(
        request,
        "mfa-attempt",
        str(claims.get("jti")),
        MAX_ATTEMPTS_PER_TOKEN,
        mfa.MFA_TOKEN_TTL_S,
    )
    enforce_limit(
        request,
        "mfa-user",
        str(claims.get("sub")),
        settings.rate_limit_login_email,
        settings.rate_limit_login_window_seconds,
    )
    user = db.get(User, str(claims.get("sub")))
    if user is None or not user.is_active or (user.token_version or 0) != int(claims.get("tv", -1)):
        raise _refused("mfa_token_invalid")
    return user, claims


@router.post("/login/mfa/webauthn/options", response_model=WebauthnOptions, dependencies=[_LOGIN_LIMIT])
def login_webauthn_options(payload: LoginMfaOptionsRequest, request: Request, db: DbDep) -> WebauthnOptions:
    """Challenge for signing in with a security key (after the password step)."""
    try:
        claims = mfa.read_mfa_token(payload.mfa_token)
    except mfa.MfaError as e:
        raise _refused(e.code) from e
    creds = [f for f in mfa.factors(db, str(claims.get("sub"))) if f.kind == "webauthn"]
    if not creds or not mfa.webauthn_available():
        raise ApiError(
            status.HTTP_409_CONFLICT, "webauthn_not_available", "No security key is registered."
        )
    options, state = mfa.authentication_options(str(claims["sub"]), creds, str(claims.get("jti")))
    return WebauthnOptions(options=options, state=state)


@router.post("/login/mfa", response_model=TokenPairResponse, dependencies=[_LOGIN_LIMIT])
def login_mfa(payload: LoginMfaRequest, request: Request, db: DbDep) -> TokenPairResponse:
    """Second sign-in step: the ``mfa_token`` from the password step plus one factor."""
    user, claims = _pending_user(db, request, payload.mfa_token)
    method = None
    try:
        if payload.code:
            totp = next((f for f in mfa.factors(db, user.id) if f.kind == "totp"), None)
            if totp is not None and mfa.consume_totp(db, totp, payload.code):
                method = "totp"
        elif payload.recovery_code:
            if mfa.consume_recovery_code(db, user.id, payload.recovery_code):
                method = "recovery_code"
        elif payload.webauthn is not None:
            mfa.verify_assertion(
                db, payload.webauthn.state, user.id, str(claims.get("jti")), payload.webauthn.credential
            )
            method = "webauthn"
    except mfa.MfaError as e:
        db.rollback()
        audit.record_event_detached(
            "auth.login.failure", request=request, user_id=user.id, status_code=400,
            payload={"reason": e.code},
        )  # fmt: skip
        raise _refused(e.code) from e
    if method is None:
        db.rollback()
        audit.record_event_detached(
            "auth.login.failure", request=request, user_id=user.id, status_code=400,
            payload={"reason": "mfa_code_invalid"},
        )  # fmt: skip
        raise _refused("mfa_code_invalid")
    pair = issue_session(
        db, user, mfa_passed=True, auth_method=str(claims.get("am") or "pwd"), request=request
    )
    audit.record_event(
        db, "auth.login.success", request=request, user_id=user.id, target_type="user",
        target_id=user.id, payload={"mfa": method},
    )  # fmt: skip
    db.commit()
    return pair


# ----------------------------------------------------- password-less (passkey)


@router.post("/passkey/options", response_model=WebauthnOptions, dependencies=[_LOGIN_LIMIT])
def passkey_options() -> WebauthnOptions:
    """Challenge for signing in with a passkey instead of email and password."""
    if not mfa.webauthn_available():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "webauthn_not_available",
            "Security keys need the server's public address to be set.",
        )
    options, state = mfa.passkey_options()
    return WebauthnOptions(options=options, state=state)


def _passkey_refused() -> ApiError:
    return ApiError(
        status.HTTP_400_BAD_REQUEST,
        "passkey_invalid",
        "This passkey could not be verified. Try again or sign in with your password.",
    )


@router.post("/passkey/login", response_model=TokenPairResponse, dependencies=[_LOGIN_LIMIT])
def passkey_login(payload: PasskeyLogin, request: Request, db: DbDep) -> TokenPairResponse:
    """Sign in with a passkey: no password, and it counts as two-factor (possession + PIN/biometrics)."""
    try:
        claims = mfa.read_passkey_state(payload.state)
    except mfa.MfaError as e:
        raise _refused(e.code) from e
    from pycaret_server import saml as saml_core

    try:
        # One successful answer per challenge, on any replica: a captured
        # assertion cannot be replayed (many passkeys keep their counter at 0).
        now = datetime.now(UTC)
        saml_core.record_assertion(
            db, "passkey-challenge", str(claims.get("jti")),
            datetime.fromtimestamp(int(claims.get("exp", 0)), UTC), now=now,
        )  # fmt: skip
        factor = mfa.verify_passkey(db, payload.state, payload.credential)
    except (mfa.MfaError, saml_core.SamlError) as e:
        db.rollback()
        audit.record_event_detached(
            "auth.login.failure", request=request, status_code=400,
            payload={"reason": "passkey_invalid", "detail": getattr(e, "code", "")},
        )  # fmt: skip
        raise _passkey_refused() from e
    user = db.get(User, factor.user_id)
    if user is None:
        db.rollback()
        raise _passkey_refused()
    if not user.is_active:
        db.rollback()
        raise ApiError(status.HTTP_403_FORBIDDEN, "user_inactive", "user inactive")
    from pycaret_server import demo, sso

    if demo.is_expired(user):
        db.rollback()
        raise demo.expired_error()
    if sso.password_login_blocked(db, user):
        db.rollback()
        audit.record_event_detached(
            "auth.login.failure", request=request, user_id=user.id, status_code=403,
            payload={"reason": "sso_required", "method": "passkey"},
        )  # fmt: skip
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "sso_required",
            "Your workspace requires single sign-on. Sign in with your organization account.",
        )
    pair = issue_session(db, user, mfa_passed=True, auth_method="passkey", request=request)
    audit.record_event(
        db, "auth.login.success", request=request, user_id=user.id, target_type="user",
        target_id=user.id, payload={"method": "passkey"},
    )  # fmt: skip
    db.commit()
    return pair


# ------------------------------------------------------------------ admin

admin_router = APIRouter(tags=["mfa"])


class MfaResetResult(BaseModel):
    removed_factors: int = Field(description="Second factors removed (recovery codes go with them).")


@admin_router.post("/admin/users/{user_id}/mfa/reset", response_model=MfaResetResult)
def admin_reset_mfa(user_id: str, request: Request, user: CurrentUser, db: DbDep) -> MfaResetResult:
    """Installation admins: remove every second factor of an account that lost its device.

    The account's recovery codes are deleted and every session and access
    token is revoked, so the person signs in again with the password and can
    enrol a new factor (a workspace that requires two-factor asks them to).
    """
    if not user.is_superuser:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_endpoint_requires_a_platform_superuser",
            "this endpoint requires a platform superuser",
        )
    target = db.get(User, user_id)
    if target is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "user_not_found", "user not found")
    removed = 0
    for f in db.scalars(select(UserMfaFactor).where(UserMfaFactor.user_id == target.id)):
        db.delete(f)
        removed += 1
    for rc in db.scalars(select(UserRecoveryCode).where(UserRecoveryCode.user_id == target.id)):
        db.delete(rc)
    now = datetime.now(UTC)
    for s in db.scalars(
        select(UserSession).where(UserSession.user_id == target.id, UserSession.revoked_at.is_(None))
    ):
        s.revoked_at = now
    target.token_version = (target.token_version or 0) + 1
    audit.record_event(
        db, "auth.mfa.admin_reset", request=request, user_id=user.id, target_type="user",
        target_id=target.id, payload={"removed_factors": removed},
    )  # fmt: skip
    db.commit()
    return MfaResetResult(removed_factors=removed)
