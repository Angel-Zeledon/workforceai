"""JWT access + refresh token helpers.

Access tokens are stateless JWTs with a short TTL (default 60 min). Refresh
tokens are random strings whose SHA-256 hash is stored in the ``sessions``
table; the client holds the plaintext. On refresh, the server looks up the
row by hash and issues a new access token.

Revocation: delete / mark revoked the ``sessions`` row for that hash.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from pycaret_server.config import get_settings


@dataclass(frozen=True)
class TokenPayload:
    """Decoded access-token contents."""

    sub: str  # user id
    email: str
    is_superuser: bool
    exp: int
    iat: int
    typ: str  # "access" | "refresh"
    tv: int = 0  # the user's token_version when minted (AU-3)
    mfa: bool = False  # the sign-in passed a second factor
    am: str | None = None  # how the session started: pwd / sso / google / demo


def _now_ts() -> int:
    return int(datetime.now(UTC).timestamp())


def create_access_token(
    *,
    user_id: str,
    email: str,
    is_superuser: bool = False,
    ttl_minutes: int | None = None,
    token_version: int = 0,
    mfa: bool = False,
    auth_method: str | None = None,
) -> str:
    """Encode a signed access JWT for ``user_id``.

    ``token_version`` is the user's current ``User.token_version``; the
    token stops working as soon as that counter moves on.
    """
    ttl_minutes = ttl_minutes or get_settings().access_token_ttl_minutes
    now = _now_ts()
    claims: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "is_superuser": is_superuser,
        "typ": "access",
        "tv": int(token_version),
        "mfa": bool(mfa),
        "iat": now,
        "exp": now + ttl_minutes * 60,
    }
    if auth_method:
        claims["am"] = auth_method
    return jwt.encode(claims, get_settings().jwt_secret, algorithm=get_settings().jwt_algorithm)


def create_refresh_token() -> tuple[str, str, datetime]:
    """Mint a new refresh token.

    Returns ``(plaintext_token, sha256_hash, expires_at)``. The server stores
    the hash in ``sessions.refresh_token_hash``; the client holds the plaintext.
    """
    plaintext = secrets.token_urlsafe(48)
    token_hash = hash_refresh_token(plaintext)
    expires_at = datetime.now(UTC) + timedelta(days=get_settings().refresh_token_ttl_days)
    return plaintext, token_hash, expires_at


def hash_refresh_token(plaintext: str) -> str:
    """SHA-256 of a refresh token — stored server-side."""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def decode_token(token: str) -> TokenPayload:
    """Decode and verify a JWT. Raises jwt.InvalidTokenError on any failure."""
    claims = jwt.decode(
        token,
        get_settings().jwt_secret,
        algorithms=[get_settings().jwt_algorithm],
    )
    return TokenPayload(
        sub=claims["sub"],
        email=claims["email"],
        is_superuser=bool(claims.get("is_superuser", False)),
        exp=int(claims["exp"]),
        iat=int(claims["iat"]),
        typ=claims.get("typ", "access"),
        tv=int(claims.get("tv", 0)),
        mfa=claims.get("mfa") is True,
        am=claims.get("am") if isinstance(claims.get("am"), str) else None,
    )
