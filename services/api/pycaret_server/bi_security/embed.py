"""Signed, expiring embed tokens: a dashboard or data source shown inside another site.

``v1.<base64url(json claims)>.<base64url(HMAC-SHA256)>``, keyed from ``jwt_secret`` with a fixed
label so a login token can never be replayed here (and the reverse). Claims carry the workspace,
what is embedded, the allowed parent origins, the viewer attributes row security reads, and
``iat`` / ``exp``. The database row (``embed_tokens``) only exists to revoke and to audit: the
token itself is not stored.

Verification order: format, signature, expiry, row alive and not revoked, then the origin of the
browser request (when it states one) against the token's allowed origins. Attributes are trusted
only from the signature, never from the request.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import EmbedToken
from pycaret_server.errors import ApiError

#: What a bi-rls embed token may open. Published agents (agents-ship) deliberately keep their own
#: revocable ``age_<id>.<secret>`` chat tokens (``agent_runtime.publish``): those run tools as the
#: publisher with approvals, daily caps and IP limits, while these carry row-security attributes
#: for read-only BI views. The two never accept each other's tokens (INT22b decision).
KINDS = frozenset({"data_source", "dashboard"})
_ORIGIN = re.compile(r"^(https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:\d{1,5})?|http://(localhost|127\.0\.0\.1)(:\d{1,5})?)$")
_LABEL = b"embed-v1"


@dataclass(frozen=True)
class EmbedClaims:
    jti: str
    workspace_id: str
    kind: str
    object_id: str
    origins: tuple[str, ...]
    attrs: dict[str, list[str]] = field(default_factory=dict)
    issued_at: int = 0
    expires_at: int = 0


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _key() -> bytes:
    return hmac.new(get_settings().jwt_secret.encode(), _LABEL, hashlib.sha256).digest()


def _bad(message: str = "invalid embed token") -> ApiError:
    return ApiError(status.HTTP_401_UNAUTHORIZED, "embed_token_invalid", message)


def normalize_origin(raw: str) -> str:
    """``https://host[:port]`` (``http`` only for localhost); no path, no wildcard. Raises 422."""
    text = (raw or "").strip().lower().rstrip("/")
    if not _ORIGIN.match(text) or "*" in text:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "embed_invalid_request",
            "origins must look like https://example.com (no path, no wildcard)",
            field="origins",
        )
    return text


def origin_of(url: str | None) -> str | None:
    """The ``scheme://host[:port]`` of an Origin or Referer value; None when absent or opaque."""
    if not url or url == "null":
        return None
    p = urlsplit(url)
    if not p.scheme or not p.hostname:
        return None
    port = f":{p.port}" if p.port and not (p.scheme, p.port) in (("https", 443), ("http", 80)) else ""
    return f"{p.scheme}://{p.hostname}{port}".lower()


def frame_ancestors(origins: list[str] | tuple[str, ...]) -> str:
    """The CSP header value that lets only these origins frame the page (nobody when empty)."""
    return "frame-ancestors " + (" ".join(origins) if origins else "'none'")


def embed_headers(origins: list[str] | tuple[str, ...]) -> dict[str, str]:
    """Response headers for a page or JSON an embed token opens. No cookies, no CORS, no cache."""
    return {
        "Content-Security-Policy": f"default-src 'self'; {frame_ancestors(origins)}",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex, nofollow",
    }


def active_count(db: Session, workspace_id: str) -> int:
    now = datetime.now(UTC)
    return int(
        db.scalar(
            select(func.count())
            .select_from(EmbedToken)
            .where(
                EmbedToken.workspace_id == workspace_id,
                EmbedToken.revoked_at.is_(None),
                EmbedToken.expires_at > now,
            )
        )
        or 0
    )


def _check_quota(db: Session, workspace_id: str) -> None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    cap = getattr(limits, "max_embed_tokens", None) if limits is not None else None
    if cap is not None and active_count(db, workspace_id) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "embed_token_limit",
            f"this workspace can keep at most {cap} active embed tokens",
            max=cap,
        )


def mint(
    db: Session,
    *,
    workspace_id: str,
    kind: str,
    object_id: str,
    origins: list[str],
    attrs: dict[str, list[str]],
    ttl_seconds: int,
    created_by: str | None,
    label: str | None = None,
) -> tuple[str, EmbedToken]:
    """Create the row and the signed token (returned once; it is not stored)."""
    from pycaret_server.bi_security.rowsec import clean_attrs

    s = get_settings()
    if kind not in KINDS or not object_id or len(object_id) > 64:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "embed_invalid_request", "unknown embed kind", field="kind"
        )
    norm = list(dict.fromkeys(normalize_origin(o) for o in origins))
    if not norm or len(norm) > s.embed_max_origins:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "embed_invalid_request",
            f"give between 1 and {s.embed_max_origins} allowed origins",
            field="origins",
        )
    if not 60 <= ttl_seconds <= s.embed_max_ttl_seconds:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "embed_invalid_request",
            f"lifetime must be between 60 seconds and {s.embed_max_ttl_seconds} seconds",
            field="ttl_seconds",
        )
    _check_quota(db, workspace_id)
    now = datetime.now(UTC)
    row = EmbedToken(
        workspace_id=workspace_id,
        kind=kind,
        object_id=object_id,
        label=(label or "").strip()[:120] or None,
        origins=norm,
        attrs=clean_attrs(attrs),
        created_by=created_by,
        expires_at=now + timedelta(seconds=ttl_seconds),
    )
    db.add(row)
    db.flush()
    claims = {
        "jti": row.id,
        "ws": workspace_id,
        "kind": kind,
        "obj": object_id,
        "aud": norm,
        "attrs": row.attrs,
        "scope": "read",
        "iat": int(now.timestamp()),
        "exp": int(now.timestamp()) + ttl_seconds,
        "n": secrets.token_hex(4),
    }
    body = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
    sig = _b64(hmac.new(_key(), f"v1.{body}".encode(), hashlib.sha256).digest())
    db.commit()
    db.refresh(row)
    return f"v1.{body}.{sig}", row


def verify(
    db: Session,
    token: str,
    *,
    origin: str | None = None,
    kind: str | None = None,
    now: float | None = None,
) -> EmbedClaims:
    """Return the claims of a good token or raise a coded error (401 / 403)."""
    parts = (token or "").split(".")
    if len(parts) != 3 or parts[0] != "v1" or len(token) > 8192:
        raise _bad()
    try:
        given = _unb64(parts[2])
        expected = hmac.new(_key(), f"v1.{parts[1]}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(given, expected):
            raise _bad()
        raw = json.loads(_unb64(parts[1]))
        claims = EmbedClaims(
            jti=str(raw["jti"]),
            workspace_id=str(raw["ws"]),
            kind=str(raw["kind"]),
            object_id=str(raw["obj"]),
            origins=tuple(str(o) for o in raw["aud"]),
            attrs=dict(raw.get("attrs") or {}),
            issued_at=int(raw["iat"]),
            expires_at=int(raw["exp"]),
        )
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - any malformed claim is just "invalid"
        raise _bad() from exc
    if raw.get("scope") != "read" or claims.kind not in KINDS:
        raise _bad()
    if (now if now is not None else time.time()) >= claims.expires_at:
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "embed_token_expired", "this embed token has expired")
    row = db.get(EmbedToken, claims.jti)
    if (
        row is None
        or row.revoked_at is not None
        or row.workspace_id != claims.workspace_id
        or row.object_id != claims.object_id
    ):
        raise _bad("this embed token was revoked")
    if kind is not None and claims.kind != kind:
        raise _bad()
    if origin is not None and origin not in claims.origins:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "embed_origin_not_allowed",
            "this site is not allowed to show this embed",
        )
    return claims


def request_origin(headers: Any) -> str | None:
    """Origin of the browser request: ``Origin``, else the ``Referer``'s origin."""
    return origin_of(headers.get("origin")) or origin_of(headers.get("referer"))
