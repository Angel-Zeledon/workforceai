"""FastAPI dependencies for authenticated routes.

Two authentication shapes are accepted by every protected route:

1. **Bearer JWT** — the primary path used by the web UI. Short-lived access
   token in the ``Authorization: Bearer <jwt>`` header, with refresh rotation
   via ``/auth/refresh``.

2. **API key** — programmatic fallback for CI pipelines + scripts. A personal
   key (see ``api_keys.py``) passed in the ``X-PyCaret-Key`` header. We look
   up the SHA-256 hash, reject revoked / expired rows, bump ``last_used_at``.
   Scopes are enforced here (AU-4): a key whose ``scopes`` lack ``write``
   may only make safe (GET / HEAD / OPTIONS) requests. Workspace-bound keys
   are not supported yet and fail closed.

An access token's ``tv`` claim must equal ``User.token_version`` (AU-3):
password change / reset and refresh-token reuse bump the counter, which
cuts off every outstanding access token with no clock-precision gap.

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
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.auth.tokens import TokenPayload, decode_token
from pycaret_server.db import ApiKey, User, get_db

_bearer = HTTPBearer(auto_error=False)

#: The API key scope vocabulary. ``write`` implies ``read``.
API_KEY_SCOPES = frozenset({"read", "write"})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def token_is_current(user: User, payload: TokenPayload) -> bool:
    """False when the access token was minted for an older token version."""
    return payload.tv == (user.token_version or 0)


def bump_token_version(user: User) -> None:
    """Invalidate every outstanding access token of ``user`` (caller commits)."""
    user.token_version = (user.token_version or 0) + 1


def _auth_error(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _resolve_api_key(db: Session, header_value: str) -> tuple[User, ApiKey]:
    """Validate an ``X-PyCaret-Key`` and return the associated user and key.

    Checks (in order): key exists, not revoked, not expired, not
    workspace-bound, user exists and is active. Updates ``last_used_at``
    on success.
    """
    token_hash = hashlib.sha256(header_value.encode("utf-8")).hexdigest()
    key = db.scalar(select(ApiKey).where(ApiKey.token_hash == token_hash))
    if key is None:
        raise _auth_error("invalid API key")
    if key.revoked_at is not None:
        raise _auth_error("API key revoked")
    if key.expires_at is not None:
        expires = key.expires_at
        # SQLite strips tz info on DateTime(timezone=True) round-trips. Coerce
        # back so the compare below is apples-to-apples.
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            raise _auth_error("API key expired")
    if key.workspace_id is not None:
        # The binding was stored but never enforced, so such a key carried
        # the user's full rights. Fail closed until binding is enforced.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="workspace-bound API keys are not supported yet; create an unbound key",
        )

    user = db.get(User, key.user_id) if key.user_id else None
    if user is None or not user.is_active:
        raise _auth_error("API key's user not found or inactive")

    # Touch the last-used timestamp so operators can spot dormant keys.
    # Don't fail the request on a commit failure — the auth decision is made.
    try:
        key.last_used_at = datetime.now(UTC)
        db.commit()
    except Exception:
        db.rollback()
    return user, key


def _enforce_key_scopes(key: ApiKey, method: str) -> None:
    """403 unless the key may make a ``method`` request.

    No scopes means full rights (keys minted before scopes existed). Any
    other list without ``write`` -- including unknown legacy values -- is
    read-only.
    """
    scopes = set(key.scopes or [])
    if not scopes or "write" in scopes:
        return
    if method.upper() not in _SAFE_METHODS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="this API key is read-only (scope 'write' required)",
        )


def get_current_user_allow_unverified(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
    x_pycaret_key: Annotated[str | None, Header(alias="X-PyCaret-Key")] = None,
) -> User:
    """Resolve the authenticated user, verified email or not.

    Only for the routes an unverified user needs to get verified (``GET
    /auth/me``, verify, resend). Everything else uses
    :func:`get_current_user`.

    Accepts either ``Authorization: Bearer <jwt>`` (primary) or
    ``X-PyCaret-Key: <pck_…>`` (programmatic). If both are present, the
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
            raise _auth_error("access token expired") from e
        except jwt.InvalidTokenError as e:
            raise _auth_error("invalid access token") from e
        if payload.typ != "access":
            raise _auth_error("wrong token type (expected access)")
        user = db.get(User, payload.sub)
        if user is None or not user.is_active:
            raise _auth_error("user not found or inactive")
        if not token_is_current(user, payload):
            raise _auth_error("access token revoked")
        request.state.audit_user = user
        return user

    # 2) Fall back to the API key header.
    if x_pycaret_key:
        user, key = _resolve_api_key(db, x_pycaret_key)
        _enforce_key_scopes(key, request.method)
        request.state.audit_user = user
        return user

    raise _auth_error("missing Authorization or X-PyCaret-Key header")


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
    from pycaret_server.email_verification import UNVERIFIED_CODE, is_pending

    if is_pending(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": UNVERIFIED_CODE,
                "message": "Verify your email address to continue.",
            },
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentUserAllowUnverified = Annotated[User, Depends(get_current_user_allow_unverified)]


def require_admin(user: CurrentUser) -> User:
    """Dependency: resolve current user AND require superuser.

    Workspace-level `admin` role is enforced per-route inside the route body;
    this dependency is for cross-workspace / installation-admin checks only.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="admin privilege required",
        )
    return user
