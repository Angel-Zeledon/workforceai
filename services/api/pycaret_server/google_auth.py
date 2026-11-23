"""Sign in with Google: OAuth 2.0 authorization code + PKCE over OpenID Connect.

Ported in spirit from the owner's StockAI social login, adapted to this API.

Flow (``api/google_auth.py`` holds the two routes):

1. ``GET /auth/google/start`` makes a random ``state``, ``nonce`` and PKCE
   verifier, keeps them in a short-lived signed HttpOnly cookie (bound to the
   browser that started the flow, so a link cannot be pushed onto a victim's
   browser: login CSRF), and redirects to Google.
2. ``GET /auth/google/callback`` checks the cookie and ``state``, exchanges
   the code (with the PKCE verifier and the client secret) and verifies the
   ``id_token``: signature against Google's JWKS (cached), issuer, audience,
   expiry and ``nonce``. ``email_verified`` must be true.
3. The account is resolved (see :func:`resolve_user`) and a normal session is
   created. The browser lands on ``/auth/google/callback#rt=<refresh>`` and
   the web app redeems it through ``POST /auth/refresh``; the token is in the
   URL fragment, which no server or log sees.

Account rules: a linked ``(google, sub)`` signs in. Otherwise the Google
verified email is matched to an existing user, which is linked only when that
user's email is verified here too (an unverified account may belong to
somebody squatting the address, so there is no link: the owner resets the
password first). No match creates an account only while public sign-up is
open. A Google-verified email counts as verified for the email gate.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import User, UserIdentity, Workspace, WorkspaceMember

_log = logging.getLogger(__name__)

PROVIDER = "google"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
CALLBACK_PATH = "/api/v1/auth/google/callback"
COOKIE_NAME = "mlflow_google_oauth"
COOKIE_PATH = "/api/v1/auth/google"
FLOW_TTL_SECONDS = 600
HTTP_TIMEOUT_S = 10.0
_JWKS_TTL_S = 3600

#: Tests swap this for an ``httpx.MockTransport``; real Google is never called
#: from the suite.
_transport: httpx.BaseTransport | None = None


class GoogleAuthError(Exception):
    """A refusal with a stable code the web app translates (``auth.google.errors.<code>``)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str | None
    email_verified: bool
    name: str | None = None


# -- configuration ----------------------------------------------------------


def is_enabled() -> bool:
    """Client id + secret set, and a public base URL to build the redirect URI from."""
    s = get_settings()
    return bool(
        (s.google_client_id or "").strip()
        and (s.google_client_secret or "").strip()
        and s.public_base_url
    )


def public_base() -> str:
    return (get_settings().public_base_url or "").rstrip("/")


def redirect_uri() -> str:
    """``<public base URL>/api/v1/auth/google/callback``, never from request headers."""
    return public_base() + CALLBACK_PATH


def cookie_secure() -> bool:
    return public_base().startswith("https://")


# -- state cookie -----------------------------------------------------------


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(frozen=True)
class Flow:
    state: str
    nonce: str
    code_verifier: str
    intent: str
    terms: bool


def new_flow(intent: str, terms: bool) -> Flow:
    return Flow(
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(64),  # 43..128 unreserved chars, RFC 7636
        intent=intent if intent in ("login", "signup") else "login",
        terms=bool(terms),
    )


def encode_flow(flow: Flow) -> str:
    s = get_settings()
    return jwt.encode(
        {
            "typ": "google_oauth",
            "st": flow.state,
            "nonce": flow.nonce,
            "cv": flow.code_verifier,
            "intent": flow.intent,
            "terms": flow.terms,
            "exp": int(time.time()) + FLOW_TTL_SECONDS,
        },
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )


def decode_flow(cookie: str | None, state: str | None) -> Flow:
    """The flow this callback belongs to. Every failure is one code."""
    bad = GoogleAuthError("state_invalid", "state or browser binding mismatch")
    if not cookie or not state:
        raise bad
    s = get_settings()
    try:
        c = jwt.decode(cookie, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.InvalidTokenError as e:
        raise bad from e
    if c.get("typ") != "google_oauth" or not secrets.compare_digest(str(c.get("st", "")), state):
        raise bad
    return Flow(c["st"], c["nonce"], c["cv"], c.get("intent", "login"), bool(c.get("terms")))


def peek_intent(cookie: str | None) -> str:
    """Intent of an (even expired) flow cookie, to choose the error page."""
    if not cookie:
        return "login"
    s = get_settings()
    try:
        c = jwt.decode(
            cookie, s.jwt_secret, algorithms=[s.jwt_algorithm], options={"verify_exp": False}
        )
    except jwt.InvalidTokenError:
        return "login"
    return c["intent"] if c.get("intent") in ("login", "signup") else "login"


def authorization_url(flow: Flow) -> str:
    params = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": pkce_challenge(flow.code_verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


# -- Google: token endpoint and id_token ------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(timeout=HTTP_TIMEOUT_S, transport=_transport)


_jwks_lock = threading.Lock()
_jwks_cache: tuple[float, dict] | None = None


def clear_jwks_cache() -> None:
    global _jwks_cache
    with _jwks_lock:
        _jwks_cache = None


def _fetch_jwks(*, force: bool = False) -> dict:
    global _jwks_cache
    with _jwks_lock:
        hit = _jwks_cache
        if hit and not force and time.time() - hit[0] < _JWKS_TTL_S:
            return hit[1]
    try:
        with _client() as c:
            r = c.get(JWKS_URL)
            r.raise_for_status()
            data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise GoogleAuthError(
            "provider_unavailable", f"JWKS fetch failed: {type(e).__name__}"
        ) from e
    with _jwks_lock:
        _jwks_cache = (time.time(), data)
    return data


def _signing_key(kid: str | None) -> Any:
    # A kid missing from the cache may mean Google rotated keys: refetch once.
    for force in (False, True):
        for jwk in _fetch_jwks(force=force).get("keys", []):
            if jwk.get("kid") == kid:
                return jwt.PyJWK.from_dict(jwk).key
    raise GoogleAuthError("token_invalid", f"no JWKS key for kid {kid!r}")


def verify_id_token(id_token: str, *, audience: str, nonce: str) -> dict:
    """Signature (Google JWKS, RS256), issuer, audience, expiry and nonce."""
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256":
            raise GoogleAuthError("token_invalid", "unexpected id_token algorithm")
        claims = jwt.decode(
            id_token,
            _signing_key(header.get("kid")),
            algorithms=["RS256"],
            audience=audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=30,
        )
    except GoogleAuthError:
        raise
    except jwt.InvalidTokenError as e:
        raise GoogleAuthError("token_invalid", f"id_token rejected: {type(e).__name__}") from e
    if claims.get("iss") not in ISSUERS:
        raise GoogleAuthError("token_invalid", "wrong issuer")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise GoogleAuthError("state_invalid", "nonce mismatch")
    return claims


def _truthy(v: Any) -> bool:
    return v is True or (isinstance(v, str) and v.lower() == "true")


def exchange_code(code: str, flow: Flow) -> Identity:
    s = get_settings()
    try:
        with _client() as c:
            r = c.post(
                TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri(),
                    "client_id": s.google_client_id,
                    "client_secret": s.google_client_secret,
                    "code_verifier": flow.code_verifier,
                },
            )
    except httpx.HTTPError as e:
        raise GoogleAuthError("provider_unavailable", type(e).__name__) from e
    if r.status_code != 200:
        raise GoogleAuthError("exchange_failed", f"token endpoint answered {r.status_code}")
    try:
        id_token = r.json()["id_token"]
    except (ValueError, KeyError) as e:
        raise GoogleAuthError("exchange_failed", "no id_token in the response") from e
    claims = verify_id_token(id_token, audience=s.google_client_id or "", nonce=flow.nonce)
    email = (claims.get("email") or "").strip().lower() or None
    return Identity(
        subject=str(claims["sub"]),
        email=email,
        email_verified=_truthy(claims.get("email_verified")),
        name=(claims.get("name") or "").strip() or None,
    )


# -- accounts ---------------------------------------------------------------


def _unique_workspace_name(db: Session, display: str) -> str:
    suffix = "'s workspace"
    base = display[: 128 - len(suffix) - 6]
    name = f"{base}{suffix}"
    n = 1
    while db.scalar(select(Workspace.id).where(Workspace.name == name)) is not None:
        n += 1
        name = f"{base}{suffix} {n}"
    return name


def _require_active(user: User) -> None:
    if not user.is_active or user.is_demo:
        raise GoogleAuthError("account_inactive", "user inactive")


def resolve_user(db: Session, identity: Identity, *, terms_accepted: bool) -> User:
    """Find, link or create the user for ``identity`` (caller commits)."""
    linked = db.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == PROVIDER, UserIdentity.subject == identity.subject
        )
    )
    if linked is not None:
        user = db.get(User, linked.user_id)
        if user is None:  # defensive: the FK cascade removes the row with the user
            raise GoogleAuthError("account_inactive", "linked user missing")
        _require_active(user)
        return user

    if not identity.email:
        raise GoogleAuthError("email_missing", "Google returned no email")
    if not identity.email_verified:
        raise GoogleAuthError("email_unverified", "Google has not verified this email")
    email = identity.email

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is not None:
        _require_active(user)
        if user.email_verified_at is None:
            # Never link to an address nobody proved here: whoever registered
            # it may not own the mailbox and knows its password.
            raise GoogleAuthError("link_unverified", "existing account has an unverified email")
        other = db.scalar(
            select(UserIdentity.id).where(
                UserIdentity.user_id == user.id, UserIdentity.provider == PROVIDER
            )
        )
        if other is not None:
            raise GoogleAuthError("identity_conflict", "account linked to another Google account")
        db.add(
            UserIdentity(user_id=user.id, provider=PROVIDER, subject=identity.subject, email=email)
        )
        return user

    settings = get_settings()
    if not settings.allow_public_signup:
        raise GoogleAuthError("signup_disabled", "public sign-up is disabled")
    if not terms_accepted:
        raise GoogleAuthError("terms_required", "terms not accepted")
    now = datetime.now(UTC)
    user = User(
        email=email,
        display_name=identity.name,
        password_hash=None,  # no password until the person sets one via "forgot password"
        is_active=True,
        is_superuser=False,
        terms_accepted_at=now,
        terms_version=settings.terms_version,
        email_verified_at=now,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as e:  # concurrent first sign-in with the same address
        db.rollback()
        raise GoogleAuthError("exchange_failed", "concurrent sign-up, try again") from e
    ws = Workspace(
        name=_unique_workspace_name(db, identity.name or email.split("@", 1)[0]),
        created_by=user.id,
    )
    db.add(ws)
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="admin"))
    db.add(UserIdentity(user_id=user.id, provider=PROVIDER, subject=identity.subject, email=email))
    return user
