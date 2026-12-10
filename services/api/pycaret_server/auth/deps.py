"""FastAPI dependencies for authenticated routes.

Two authentication shapes are accepted by every protected route:

1. **Bearer JWT** — the primary path used by the web UI. Short-lived access
   token in the ``Authorization: Bearer <jwt>`` header, with refresh rotation
   via ``/auth/refresh``.

2. **API key** — programmatic access for scripts, CI pipelines + MCP clients. A
   personal key (see ``api_keys.py``) passed in the ``X-API-Key`` header
   (``X-PyCaret-Key`` is the legacy alias, still accepted). We look up the
   SHA-256 hash, reject revoked / expired rows, bump ``last_used_at``. The
   key's scopes, the superuser-bypass rule and the per-key rate limit live
   in ``auth.scopes.apply_api_key_policy`` (AU-4 + public API). A key bound to
   a workspace only acts inside it; see ``auth.workspace_binding``.

An access token's ``tv`` claim must equal ``User.token_version`` (AU-3):
password change / reset and refresh-token reuse bump the counter, which
cuts off every outstanding access token with no clock-precision gap.

Temporary demo accounts past their expiry get 401 ``demo_expired`` here, and
routes a demo may not use get 403 ``demo_restricted``; see
``pycaret_server/demo.py``.

Accounts whose email still needs verifying are refused (403
``email_unverified``) by :func:`get_current_user`; see
``pycaret_server/email_verification.py``.

Both routes resolve to the same `User` model. Route signatures don't care
which credential the caller used; everything after this file is credential-
agnostic.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import authz, demo
from pycaret_server.auth.scopes import apply_api_key_policy
from pycaret_server.auth.tokens import TokenPayload, decode_token
from pycaret_server.auth.workspace_binding import bind_session
from pycaret_server.db import ApiKey, User, get_db
from pycaret_server.errors import ApiError

_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    bearerFormat="JWT",
    description="Short-lived access token from `POST /api/v1/auth/login` (web sessions).",
)
#: API key header. ``X-PyCaret-Key`` is the legacy name, still accepted.
API_KEY_HEADER = "X-API-Key"
LEGACY_API_KEY_HEADER = "X-PyCaret-Key"
_api_key_header = APIKeyHeader(
    name=API_KEY_HEADER,
    auto_error=False,
    scheme_name="ApiKeyAuth",
    description="Personal API key (`pck_...`) created in the app under Account > API keys.",
)
_legacy_api_key_header = APIKeyHeader(
    name=LEGACY_API_KEY_HEADER,
    auto_error=False,
    scheme_name="LegacyApiKeyAuth",
    description=f"Deprecated alias of `{API_KEY_HEADER}`; kept for existing scripts.",
)


def token_is_current(user: User, payload: TokenPayload) -> bool:
    """False when the access token was minted for an older token version."""
    return payload.tv == (user.token_version or 0)


def bump_token_version(user: User) -> None:
    """Invalidate every outstanding access token of ``user`` (caller commits)."""
    user.token_version = (user.token_version or 0) + 1


def _auth_error(code: str, detail: str) -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED, code, detail, headers={"WWW-Authenticate": "Bearer"}
    )


def _resolve_api_key(
    db: Session, header_value: str, *, touch: bool = True
) -> tuple[User, ApiKey]:
    """Validate an API key header value and return the associated user and key.

    Checks (in order): key exists, not revoked, not expired, user exists and
    is active. Updates ``last_used_at`` on success, and limits ``db`` to the
    key's workspace when it is bound to one (every later authorization check
    of this request runs on that session). ``touch=False`` only checks (no
    ``last_used_at`` write, no workspace binding): the pre-body upload gate.
    """
    token_hash = hashlib.sha256(header_value.encode("utf-8")).hexdigest()
    key = db.scalar(select(ApiKey).where(ApiKey.token_hash == token_hash))
    if key is None:
        raise _auth_error("invalid_api_key", "invalid API key")
    if key.revoked_at is not None:
        raise _auth_error("api_key_revoked", "API key revoked")
    if key.expires_at is not None:
        expires = key.expires_at
        # SQLite strips tz info on DateTime(timezone=True) round-trips. Coerce
        # back so the compare below is apples-to-apples.
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            raise _auth_error("api_key_expired", "API key expired")
    user = db.get(User, key.user_id) if key.user_id else None
    if user is None or not user.is_active:
        raise _auth_error("api_key_user_inactive", "API key's user not found or inactive")

    if not touch:
        return user, key
    # Touch the last-used timestamp so operators can spot dormant keys.
    # Don't fail the request on a commit failure — the auth decision is made.
    try:
        key.last_used_at = datetime.now(UTC)
        db.commit()
    except Exception:
        db.rollback()
    if key.workspace_id is not None:
        bind_session(db, key.workspace_id)
    return user, key


def get_current_user_allow_unverified(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
    api_key: Annotated[str | None, Security(_api_key_header)] = None,
    x_pycaret_key: Annotated[str | None, Security(_legacy_api_key_header)] = None,
) -> User:
    """Resolve the authenticated user, verified email or not.

    Only for the routes an unverified user needs to get verified (``GET
    /auth/me``, verify, resend). Everything else uses
    :func:`get_current_user`.

    Accepts either ``Authorization: Bearer <jwt>`` (primary) or
    ``X-API-Key: <pck_…>`` (programmatic; ``X-PyCaret-Key`` is the legacy
    alias). If both are present, the
    bearer JWT takes precedence — matches the common developer pattern of
    having a long-lived key in their env plus a short-lived session token
    while they're clicking around in the UI.

    Stashes the resolved user onto ``request.state.audit_user`` so the
    audit-log middleware can attribute the row. Best-effort — a route that
    doesn't depend on ``CurrentUser`` won't have this set, and the
    middleware tolerates that.
    """
    # 1) Bearer JWT wins when present.
    if creds is not None:
        try:
            payload: TokenPayload = decode_token(creds.credentials)
        except jwt.ExpiredSignatureError as e:
            raise _auth_error("access_token_expired", "access token expired") from e
        except jwt.InvalidTokenError as e:
            raise _auth_error("invalid_access_token", "invalid access token") from e
        if payload.typ != "access":
            raise _auth_error("wrong_token_type", "wrong token type (expected access)")
        user = db.get(User, payload.sub)
        if user is None or not user.is_active:
            raise _auth_error("user_inactive", "user not found or inactive")
        if not token_is_current(user, payload):
            raise _auth_error("access_token_revoked", "access token revoked")
        # Demo accounts: expiry (401 demo_expired) and restricted routes.
        demo.enforce_request_policy(request, user)
        request.state.audit_user = user
        authz.prepare_request(request, db, user, strength=_session_strength(payload))
        return user

    # 2) Fall back to the API key header.
    raw_key = api_key or x_pycaret_key
    if raw_key:
        user, key = _resolve_api_key(db, raw_key)
        demo.enforce_request_policy(request, user)
        # A key never stands in for a verified email, not even on the
        # verify / resend routes (those are a browser-session flow).
        _require_verified(user)
        apply_api_key_policy(request, user, key)
        request.state.audit_user = user
        request.state.audit_api_key_id = getattr(key, "id", None)
        _prepare_key_request(request, db, user)
        return user

    raise _auth_error("missing_credentials", "missing Authorization or X-API-Key header")


def _session_strength(payload: TokenPayload) -> str:
    if payload.mfa:
        return authz.STRENGTH_MFA
    if payload.am == "sso":
        return authz.STRENGTH_SSO
    return authz.STRENGTH_PASSWORD


def _prepare_key_request(request: Request, db: Session, user: User) -> None:
    """Workspace permissions for an API-key call; the key counts as MFA when its owner enrolled."""
    from pycaret_server import mfa

    enrolled = mfa.has_factor(db, user.id)
    authz.prepare_request(
        request,
        db,
        user,
        strength=authz.STRENGTH_KEY_ENROLLED if enrolled else authz.STRENGTH_KEY,
        enrolled=enrolled,
    )


def _require_verified(user: User) -> None:
    from pycaret_server.email_verification import UNVERIFIED_CODE, is_pending

    if is_pending(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            UNVERIFIED_CODE,
            "Verify your email address to continue.",
            legacy_detail={
                "code": UNVERIFIED_CODE,
                "message": "Verify your email address to continue.",
            },
        )


def get_current_user(
    user: Annotated[User, Depends(get_current_user_allow_unverified)],
) -> User:
    """Resolve the authenticated user and require a verified email.

    The verification gate lives here, in the one dependency every protected
    route already has, so it is default-deny: a new route is gated without
    anyone remembering to opt in, and only the handful of routes that take
    :data:`CurrentUserAllowUnverified` are reachable while unverified. The
    403 carries ``detail.code == "email_unverified"`` so the web app can
    show its verify screen instead of a generic error.
    """
    _require_verified(user)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentUserAllowUnverified = Annotated[User, Depends(get_current_user_allow_unverified)]


def get_current_user_bearer_key(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
    api_key: Annotated[str | None, Security(_api_key_header)] = None,
    x_pycaret_key: Annotated[str | None, Security(_legacy_api_key_header)] = None,
) -> User:
    """Like :func:`get_current_user`, but also takes an API key as ``Authorization: Bearer pck_...``.

    Only for the routes of the MLflow-protocol layer: those clients can only
    send their token as a bearer token. A bearer that is not a ``pck_`` key is
    handled exactly as everywhere else (a session JWT).
    """
    if creds is not None and creds.credentials.startswith("pck_"):
        user, key = _resolve_api_key(db, creds.credentials)
        demo.enforce_request_policy(request, user)
        _require_verified(user)
        apply_api_key_policy(request, user, key)
        request.state.audit_user = user
        _prepare_key_request(request, db, user)
        return user
    user = get_current_user_allow_unverified(request, creds, db, api_key, x_pycaret_key)
    _require_verified(user)
    return user


BearerKeyUser = Annotated[User, Depends(get_current_user_bearer_key)]


def get_optional_user(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
    api_key: Annotated[str | None, Security(_api_key_header)] = None,
    x_pycaret_key: Annotated[str | None, Security(_legacy_api_key_header)] = None,
) -> User | None:
    """Like :func:`get_current_user`, but ``None`` when no credential is sent.

    Only for routes that may be anonymous for some resources (calls to a
    ``public`` deployment). A credential that *is* sent is still fully
    validated (bad, expired or revoked -> 401, wrong scope -> 403), so a
    broken key never silently downgrades to an anonymous call.
    """
    if creds is None and not (api_key or x_pycaret_key):
        return None
    user = get_current_user_allow_unverified(request, creds, db, api_key, x_pycaret_key)
    _require_verified(user)
    return user


OptionalUser = Annotated[User | None, Depends(get_optional_user)]


def require_admin(user: CurrentUser) -> User:
    """Dependency: resolve current user AND require superuser.

    Workspace-level `admin` role is enforced per-route inside the route body;
    this dependency is for cross-workspace / installation-admin checks only.
    """
    if not user.is_superuser:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "admin_privilege_required", "admin privilege required"
        )
    return user
