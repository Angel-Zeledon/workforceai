"""Workspace single sign-on over OpenID Connect.

Generic OIDC (Microsoft Entra ID, Google Workspace, Okta, Keycloak): the
workspace admin gives an issuer URL, client id and secret; endpoints and keys
come from the issuer's discovery document. Same flow and hand-off as
:mod:`pycaret_server.google_auth` (authorization code + PKCE S256, state and
nonce in a browser-bound signed cookie, the session lands on the web app as a
refresh token in a URL fragment), but everything provider-specific is per
workspace. This is enterprise SSO routed by email domain, not a public
"sign in with" button, and it provisions people into that one workspace only.

Security rules kept here:

* every IdP URL (issuer, discovery document endpoints, JWKS) passes the egress
  policy and every request goes through the guarded HTTP client (connect-time
  IP pin, no redirects, no environment proxies), with timeouts and a size cap;
* the ID token is RS256 only, checked for signature (JWKS cached, one forced
  refresh on an unknown ``kid``), ``iss`` equal to the configured issuer,
  ``aud`` (and ``azp``), ``exp``/``iat`` and ``nonce``;
* ``email_verified`` must be true (Entra has no such claim: its optional
  ``xms_edov`` is accepted) and the email domain must be one the workspace
  lists;
* an existing account is never linked by email (no proof the workspace owns the
  domain, so linking would be an account takeover); only new accounts are
  provisioned, and only into this workspace.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import crypto
from pycaret_server.config import get_settings
from pycaret_server.db import (
    User,
    UserIdentity,
    WorkspaceMember,
    WorkspaceSsoConfig,
)
from pycaret_server.google_auth import pkce_challenge
from pycaret_server.security import egress

_log = logging.getLogger(__name__)

CALLBACK_PATH = "/api/v1/auth/sso/callback"
COOKIE_NAME = "mlflow_sso_oauth"
COOKIE_PATH = "/api/v1/auth/sso"
FLOW_TTL_SECONDS = 600
HTTP_TIMEOUT_S = 10.0
MAX_RESPONSE_BYTES = 256 * 1024
_CACHE_TTL_S = 3600
#: Roles a new SSO member may get: never one that can administer the workspace.
DEFAULT_ROLES = ("viewer", "member", "data_scientist", "ml_engineer")

#: Free mail providers: a workspace cannot claim them (it would capture everyone's sign-in).
PUBLIC_MAIL_DOMAINS = frozenset(
    {
        "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com",
        "yahoo.com", "yahoo.es", "ymail.com", "icloud.com", "me.com", "mac.com", "aol.com",
        "proton.me", "protonmail.com", "pm.me", "gmx.com", "gmx.net", "gmx.de", "mail.com",
        "zoho.com", "yandex.com", "yandex.ru", "qq.com", "163.com", "126.com", "mail.ru",
        "hotmail.es", "outlook.es", "live.com.mx", "fastmail.com", "tutanota.com",
    }
)  # fmt: skip
_DOMAIN_RE = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")

#: Tests swap this for an ``httpx.MockTransport``; no real IdP is called from the suite.
_transport: httpx.BaseTransport | None = None


class SsoError(Exception):
    """A refusal with a stable code (``auth.sso.errors.<code>`` in the web app)."""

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
    groups: tuple[str, ...] = ()  # IdP groups (OIDC ``groups`` claim / SAML attribute)


# -- configuration helpers --------------------------------------------------


def available() -> bool:
    """SSO needs the public base URL to build the redirect URI from."""
    return bool(get_settings().public_base_url)


def public_base() -> str:
    return (get_settings().public_base_url or "").rstrip("/")


def redirect_uri() -> str:
    """``<public base URL>/api/v1/auth/sso/callback``, never from request headers."""
    return public_base() + CALLBACK_PATH


def cookie_secure() -> bool:
    return public_base().startswith("https://")


def email_domain(email: str) -> str | None:
    email = (email or "").strip().lower()
    if email.count("@") != 1:
        return None
    local, domain = email.split("@")
    return domain if local and domain else None


def normalise_domains(raw: list[str]) -> list[str]:
    """Lower-cased, de-duplicated domains; :class:`SsoError` for a bad entry."""
    out: list[str] = []
    for item in raw:
        d = str(item).strip().lower().lstrip("@").rstrip(".")
        if not _DOMAIN_RE.match(d) or d.replace(".", "").isdigit():
            raise SsoError("sso_domain_invalid", d[:64])
        if d in PUBLIC_MAIL_DOMAINS:
            raise SsoError("sso_domain_public", d)
        if d not in out:
            out.append(d)
    if not out:
        raise SsoError("sso_domain_invalid", "no domain")
    return out


def operator_domains() -> frozenset[str]:
    """Domains the operator verified (``PYCARET_SSO_ALLOWED_DOMAINS``); the only ones SSO may use."""
    raw = get_settings().sso_allowed_domains or ""
    return frozenset(d.strip().lower().lstrip("@").rstrip(".") for d in raw.split(",") if d.strip())


def effective_domains(cfg: WorkspaceSsoConfig) -> list[str]:
    """The config's domains that are also operator-verified."""
    ok = operator_domains()
    return [d for d in (cfg.allowed_domains or []) if d in ok]


def find_config_for_domain(db: Session, domain: str) -> WorkspaceSsoConfig | None:
    """The enabled config that claims ``domain`` (and whose claim the operator verified)."""
    for cfg in db.scalars(select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.enabled.is_(True))):
        if domain in effective_domains(cfg):
            return cfg
    return None


def domain_claimed_elsewhere(db: Session, domains: list[str], workspace_id: str) -> str | None:
    """A domain of ``domains`` an enabled config of ANOTHER workspace already claims."""
    for cfg in db.scalars(
        select(WorkspaceSsoConfig).where(
            WorkspaceSsoConfig.enabled.is_(True), WorkspaceSsoConfig.workspace_id != workspace_id
        )
    ):
        for d in cfg.allowed_domains or []:
            if d in domains:
                return d
    from pycaret_server.db import WorkspaceSamlConfig

    for scfg in db.scalars(select(WorkspaceSamlConfig).where(WorkspaceSamlConfig.enabled.is_(True))):
        for d in scfg.allowed_domains or []:
            if d in domains:
                return d
    return None


def provider_key(workspace_id: str) -> str:
    return f"oidc:{workspace_id}"


# -- HTTP to the IdP --------------------------------------------------------


def _client() -> httpx.Client:
    if _transport is not None:
        return httpx.Client(timeout=HTTP_TIMEOUT_S, transport=_transport)
    return egress.guarded_http_client(timeout=HTTP_TIMEOUT_S)


def check_idp_url(url: str) -> None:
    """Egress policy for an IdP URL: https (http only where the operator opened it), no internal hosts."""
    try:
        egress.check_llm_base_url(url)
    except egress.EgressBlockedError as e:
        raise SsoError("sso_idp_url_blocked", str(e)) from e
    parts = urlsplit(url)
    if parts.fragment:
        raise SsoError("sso_idp_url_blocked", "fragment in URL")


def _get_json(url: str) -> dict:
    check_idp_url(url)
    try:
        with _client() as c:
            r = c.get(url, headers={"Accept": "application/json"})
    except egress.EgressBlockedError as e:
        raise SsoError("sso_idp_url_blocked", str(e)) from e
    except httpx.HTTPError as e:
        raise SsoError("sso_provider_unavailable", type(e).__name__) from e
    if r.status_code != 200 or len(r.content) > MAX_RESPONSE_BYTES:
        raise SsoError("sso_provider_unavailable", f"{url} answered {r.status_code}")
    try:
        data = r.json()
    except ValueError as e:
        raise SsoError("sso_provider_unavailable", "not JSON") from e
    if not isinstance(data, dict):
        raise SsoError("sso_provider_unavailable", "unexpected JSON")
    return data


_lock = threading.Lock()
_discovery_cache: dict[str, tuple[float, dict]] = {}
_jwks_cache: dict[str, tuple[float, dict]] = {}
_CACHE_MAX = 256


def clear_caches() -> None:
    with _lock:
        _discovery_cache.clear()
        _jwks_cache.clear()


def _cached(cache: dict, key: str, force: bool) -> dict | None:
    with _lock:
        hit = cache.get(key)
        if hit and not force and time.time() - hit[0] < _CACHE_TTL_S:
            return hit[1]
    return None


def _store(cache: dict, key: str, value: dict) -> None:
    with _lock:
        if len(cache) >= _CACHE_MAX:
            cache.pop(min(cache, key=lambda k: cache[k][0]))
        cache[key] = (time.time(), value)


def discover(issuer: str, *, force: bool = False) -> dict:
    """The issuer's discovery document, validated (and cached for an hour)."""
    issuer = issuer.strip()
    hit = _cached(_discovery_cache, issuer, force)
    if hit is not None:
        return hit
    check_idp_url(issuer)
    doc = _get_json(issuer.rstrip("/") + "/.well-known/openid-configuration")
    if doc.get("issuer") != issuer:
        raise SsoError("sso_issuer_mismatch", f"discovery issuer {doc.get('issuer')!r}")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        value = doc.get(key)
        if not isinstance(value, str) or not value:
            raise SsoError("sso_discovery_invalid", f"missing {key}")
        check_idp_url(value)
    _store(_discovery_cache, issuer, doc)
    return doc


def _fetch_jwks(jwks_uri: str, *, force: bool = False) -> dict:
    hit = _cached(_jwks_cache, jwks_uri, force)
    if hit is not None:
        return hit
    data = _get_json(jwks_uri)
    if not isinstance(data.get("keys"), list):
        raise SsoError("sso_provider_unavailable", "JWKS has no keys")
    _store(_jwks_cache, jwks_uri, data)
    return data


def _signing_key(jwks_uri: str, kid: str | None) -> Any:
    # A kid missing from the cache may mean the IdP rotated keys: refetch once.
    for force in (False, True):
        for jwk in _fetch_jwks(jwks_uri, force=force).get("keys", []):
            if isinstance(jwk, dict) and jwk.get("kid") == kid and jwk.get("kty") == "RSA":
                try:
                    return jwt.PyJWK.from_dict(jwk).key
                except jwt.PyJWTError as e:
                    raise SsoError("sso_token_invalid", "unusable JWKS key") from e
    raise SsoError("sso_token_invalid", f"no JWKS key for kid {kid!r}")


def _truthy(v: Any) -> bool:
    return v is True or (isinstance(v, str) and v.lower() == "true")


def verify_id_token(
    id_token: str, *, jwks_uri: str, issuer: str, audience: str, nonce: str
) -> dict:
    """Signature (RS256 via the issuer's JWKS), issuer, audience, expiry and nonce."""
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256":
            raise SsoError("sso_token_invalid", "unexpected id_token algorithm")
        claims = jwt.decode(
            id_token,
            _signing_key(jwks_uri, header.get("kid")),
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            leeway=30,
        )
    except SsoError:
        raise
    except jwt.InvalidIssuerError as e:
        raise SsoError("sso_token_invalid", "wrong issuer") from e
    except jwt.InvalidTokenError as e:
        raise SsoError("sso_token_invalid", f"id_token rejected: {type(e).__name__}") from e
    aud = claims.get("aud")
    if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != audience:
        raise SsoError("sso_token_invalid", "azp does not match the client id")
    if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
        raise SsoError("sso_state_invalid", "nonce mismatch")
    return claims


def exchange_code(cfg: WorkspaceSsoConfig, code: str, flow: Flow) -> Identity:
    doc = discover(cfg.issuer)
    try:
        secret = crypto.decrypt(cfg.client_secret_enc)
    except Exception as e:  # key rotated / corrupt value: a coded refusal, not a 500
        raise SsoError("sso_exchange_failed", "client secret cannot be decrypted") from e
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(),
        "code_verifier": flow.code_verifier,
    }
    auth: httpx.BasicAuth | None = None
    methods = doc.get("token_endpoint_auth_methods_supported")
    if isinstance(methods, list) and "client_secret_post" not in methods and (
        "client_secret_basic" in methods
    ):
        auth = httpx.BasicAuth(cfg.client_id, secret)
    else:
        data["client_id"] = cfg.client_id
        data["client_secret"] = secret
    try:
        with _client() as c:
            r = c.post(doc["token_endpoint"], data=data, auth=auth)  # type: ignore[arg-type]
    except egress.EgressBlockedError as e:
        raise SsoError("sso_idp_url_blocked", str(e)) from e
    except httpx.HTTPError as e:
        raise SsoError("sso_provider_unavailable", type(e).__name__) from e
    if r.status_code != 200 or len(r.content) > MAX_RESPONSE_BYTES:
        raise SsoError("sso_exchange_failed", f"token endpoint answered {r.status_code}")
    try:
        id_token = r.json()["id_token"]
    except (ValueError, KeyError, TypeError) as e:
        raise SsoError("sso_exchange_failed", "no id_token in the response") from e
    claims = verify_id_token(
        id_token,
        jwks_uri=doc["jwks_uri"],
        issuer=cfg.issuer,
        audience=cfg.client_id,
        nonce=flow.nonce,
    )
    email = (claims.get("email") or "").strip().lower() or None
    return Identity(
        subject=str(claims["sub"]),
        email=email,
        email_verified=_truthy(claims.get("email_verified")) or _truthy(claims.get("xms_edov")),
        name=(claims.get("name") or "").strip() or None,
        groups=_claim_groups(claims.get("groups")),
    )


def _claim_groups(value: Any) -> tuple[str, ...]:
    from pycaret_server import group_roles

    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return ()
    return tuple(group_roles.clean_groups(value))


# -- state cookie -----------------------------------------------------------


@dataclass(frozen=True)
class Flow:
    workspace_id: str
    state: str
    nonce: str
    code_verifier: str


def new_flow(workspace_id: str) -> Flow:
    return Flow(
        workspace_id=workspace_id,
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(64),  # 43..128 unreserved chars, RFC 7636
    )


def encode_flow(flow: Flow) -> str:
    s = get_settings()
    return jwt.encode(
        {
            "typ": "sso_oauth",
            "ws": flow.workspace_id,
            "st": flow.state,
            "nonce": flow.nonce,
            "cv": flow.code_verifier,
            "exp": int(time.time()) + FLOW_TTL_SECONDS,
        },
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )


def decode_flow(cookie: str | None, state: str | None) -> Flow:
    """The flow this callback belongs to. Every failure is one code."""
    bad = SsoError("sso_state_invalid", "state or browser binding mismatch")
    if not cookie or not state:
        raise bad
    s = get_settings()
    try:
        c = jwt.decode(cookie, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.InvalidTokenError as e:
        raise bad from e
    if c.get("typ") != "sso_oauth" or not secrets.compare_digest(str(c.get("st", "")).encode(), state.encode()):
        raise bad
    return Flow(c["ws"], c["st"], c["nonce"], c["cv"])


def authorization_url(cfg: WorkspaceSsoConfig, flow: Flow, login_hint: str | None = None) -> str:
    doc = discover(cfg.issuer)
    params = {
        "client_id": cfg.client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": pkce_challenge(flow.code_verifier),
        "code_challenge_method": "S256",
    }
    if login_hint:
        params["login_hint"] = login_hint[:256]
    sep = "&" if "?" in doc["authorization_endpoint"] else "?"
    return f"{doc['authorization_endpoint']}{sep}{urlencode(params)}"


# -- accounts ---------------------------------------------------------------


def resolve_user(
    db: Session, cfg: WorkspaceSsoConfig, identity: Identity, *, request: Any = None
) -> User:
    """Find or provision the user for ``identity`` in ``cfg``'s workspace (caller commits)."""
    return resolve_federated_user(
        db,
        workspace_id=cfg.workspace_id,
        provider=provider_key(cfg.workspace_id),
        domains=effective_domains(cfg),
        default_role=cfg.default_role,
        identity=identity,
        source="oidc",
        request=request,
    )


def resolve_federated_user(
    db: Session,
    *,
    workspace_id: str,
    provider: str,
    domains: list[str],
    default_role: str,
    identity: Identity,
    source: str,
    request: Any = None,
) -> User:
    """Just-in-time provisioning shared by OIDC and SAML (caller commits).

    The identity is linked to one workspace's identity provider; a new
    account joins that workspace with the role its groups map to (or the
    provider's default role); an existing member's role follows the groups
    when the workspace turned group role sync on.
    """
    from pycaret_server import group_roles

    linked = db.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == provider, UserIdentity.subject == identity.subject
        )
    )
    if not identity.email:
        raise SsoError("sso_email_missing", "the IdP returned no email")
    if not identity.email_verified:
        raise SsoError("sso_email_unverified", "the IdP has not verified this email")
    domain = email_domain(identity.email)
    if domain is None or domain not in domains:
        raise SsoError("sso_domain_not_allowed", f"domain {domain!r}")
    email = identity.email

    if linked is not None:
        user = db.get(User, linked.user_id)
        if user is None or not user.is_active or user.is_demo:
            raise SsoError("sso_account_inactive", "user inactive")
        # An account that later got its own credentials (password, Google) is no
        # longer one this IdP may sign in as: the IdP could be a squatter's.
        other = db.scalar(
            select(UserIdentity.id).where(
                UserIdentity.user_id == user.id,
                UserIdentity.provider != provider,
                # Provisioned by this workspace's SCIM: the same identity provider.
                UserIdentity.provider != f"scim:{workspace_id}",
            )
        )
        if user.password_hash is not None or other is not None:
            raise SsoError("sso_account_exists", "account has other credentials")
        member = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user.id,
            )
        )
        if member is None:
            # Removed on purpose by a workspace admin: never re-added silently.
            raise SsoError("sso_member_removed", "no longer a member")
        group_roles.sync_member(
            db, member, identity.groups, default_role, source=source, request=request
        )
        return user

    existing = db.scalar(select(User).where(func.lower(User.email) == email))
    if existing is not None:
        scim_linked = _scim_provisioned(db, existing, workspace_id)
        if not scim_linked:
            raise SsoError("sso_account_exists", "an account with this email already exists")
        # Created by this workspace's SCIM: its first SSO sign-in links the identity.
        if not existing.is_active or existing.is_demo:
            raise SsoError("sso_account_inactive", "user inactive")
        member = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == existing.id,
            )
        )
        if member is None:
            raise SsoError("sso_member_removed", "no longer a member")
        db.add(
            UserIdentity(user_id=existing.id, provider=provider, subject=identity.subject, email=email)
        )
        group_roles.sync_member(
            db, member, identity.groups, default_role, source=source, request=request
        )
        return existing

    settings = get_settings()
    now = datetime.now(UTC)
    user = User(
        email=email,
        display_name=identity.name,
        password_hash=None,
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
        raise SsoError("sso_exchange_failed", "concurrent sign-in, try again") from e
    role, custom_role_id = group_roles.initial_role(
        db, workspace_id, identity.groups, default_role
    )
    db.add(
        WorkspaceMember(
            workspace_id=workspace_id,
            user_id=user.id,
            role=role,
            custom_role_id=custom_role_id,
        )
    )
    db.add(UserIdentity(user_id=user.id, provider=provider, subject=identity.subject, email=email))
    return user


def _scim_provisioned(db: Session, user: User, workspace_id: str) -> bool:
    """True for a password-less account this workspace's SCIM created and nothing else claims."""
    if user.password_hash is not None:
        return False
    providers = set(db.scalars(select(UserIdentity.provider).where(UserIdentity.user_id == user.id)))
    return providers == {f"scim:{workspace_id}"}


def password_login_blocked(db: Session, user: User) -> bool:
    """True when ``user`` belongs to a workspace's SSO scope that enforces SSO and is not its owner.

    The scope is the workspace's verified SSO domains (or an identity created by that
    workspace's IdP): a member merely invited from elsewhere is never locked out, and
    nothing here depends on other workspaces. Platform superusers are exempt.
    """
    if user.is_superuser:
        return False
    domain = email_domain(user.email or "")
    rows = db.execute(
        select(WorkspaceMember.role, WorkspaceSsoConfig, WorkspaceMember.workspace_id)
        .join(
            WorkspaceSsoConfig,
            WorkspaceSsoConfig.workspace_id == WorkspaceMember.workspace_id,
        )
        .where(
            WorkspaceMember.user_id == user.id,
            WorkspaceSsoConfig.enabled.is_(True),
            WorkspaceSsoConfig.enforce_sso.is_(True),
        )
    ).all()
    for role, cfg, ws_id in rows:
        if role == "owner":
            continue
        if domain is not None and domain in effective_domains(cfg):
            return True
        if db.scalar(
            select(UserIdentity.id).where(
                UserIdentity.user_id == user.id, UserIdentity.provider == provider_key(ws_id)
            )
        ):
            return True
    return _saml_password_login_blocked(db, user, domain)


def _saml_password_login_blocked(db: Session, user: User, domain: str | None) -> bool:
    """The same rule for workspaces that sign in through SAML."""
    from pycaret_server.db import WorkspaceSamlConfig

    rows = db.execute(
        select(WorkspaceMember.role, WorkspaceSamlConfig)
        .join(WorkspaceSamlConfig, WorkspaceSamlConfig.workspace_id == WorkspaceMember.workspace_id)
        .where(
            WorkspaceMember.user_id == user.id,
            WorkspaceSamlConfig.enabled.is_(True),
            WorkspaceSamlConfig.enforce_sso.is_(True),
        )
    ).all()
    ok = operator_domains()
    for role, cfg in rows:
        if role == "owner":
            continue
        if domain is not None and domain in (cfg.allowed_domains or []) and domain in ok:
            return True
        if db.scalar(
            select(UserIdentity.id).where(
                UserIdentity.user_id == user.id, UserIdentity.provider == f"saml:{cfg.workspace_id}"
            )
        ):
            return True
    return False
