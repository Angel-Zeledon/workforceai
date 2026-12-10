"""Workspace SSO routes (OpenID Connect).

Admin side, under ``/workspaces/{workspace_id}/sso``: read, save, remove and
test the workspace's identity provider. Public side, under ``/auth/sso``:
``discover`` (does this email belong to an SSO workspace?), ``start`` and
``callback`` (browser navigations that answer redirects). All logic lives in
:mod:`pycaret_server.sso`; errors in the browser flow go back to ``/login`` as
``?sso_error=<code>`` and success lands on ``/auth/google/callback#rt=<token>``
(the same page that redeems a Google sign-in).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit, crypto, sso
from pycaret_server.api.workspaces import _require_owner_or_admin as _require_admin
from pycaret_server.auth import CurrentUser, create_refresh_token
from pycaret_server.billing.plans import require_team_feature
from pycaret_server.db import Session as UserSession
from pycaret_server.db import (
    UserIdentity,
    Workspace,
    WorkspaceMember,
    WorkspaceSsoConfig,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import limit_by_ip

public_router = APIRouter(prefix="/auth/sso", tags=["sso"])
admin_router = APIRouter(prefix="/workspaces/{workspace_id}/sso", tags=["sso"])
_log = logging.getLogger(__name__)

_LIMIT = Depends(limit_by_ip("login", "rate_limit_login_ip", "rate_limit_login_window_seconds"))
SsoRole = Literal["viewer", "annotator", "analyst", "member", "data_scientist", "ml_engineer"]


# ------------------------------------------------------------------ admin


class SsoConfigRead(BaseModel):
    configured: bool
    enabled: bool = False
    issuer: str | None = None
    client_id: str | None = None
    client_secret_set: bool = False
    allowed_domains: list[str] = Field(default_factory=list)
    default_role: str = "member"
    enforce_sso: bool = False
    redirect_uri: str | None = Field(
        default=None, description="Register this exact URL at the identity provider."
    )
    available: bool = Field(description="False until the server has a public base URL.")


class SsoConfigWrite(BaseModel):
    issuer: str = Field(min_length=8, max_length=512, description="OIDC issuer URL (discovery).")
    client_id: str = Field(min_length=1, max_length=256)
    client_secret: str | None = Field(
        default=None,
        min_length=1,
        max_length=1024,
        description="Required the first time; omit on update to keep the stored secret.",
    )
    allowed_domains: list[str] = Field(min_length=1, max_length=20)
    default_role: SsoRole = "member"
    enabled: bool = True
    enforce_sso: bool = False


class SsoTestResult(BaseModel):
    ok: bool
    code: str | None = None


def _sso_error(e: sso.SsoError) -> ApiError:
    """The admin-facing API error for a refusal of the save / test path."""
    if e.code == "sso_idp_url_blocked":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sso_idp_url_blocked",
            "The identity provider URL is not allowed (https and a public host are required).",
        )
    if e.code == "sso_discovery_invalid":
        return ApiError(
            status.HTTP_502_BAD_GATEWAY,
            "sso_discovery_invalid",
            "The identity provider's discovery document is incomplete.",
        )
    if e.code == "sso_issuer_mismatch":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sso_issuer_mismatch",
            "The discovery document names a different issuer than the one entered.",
        )
    if e.code == "sso_domain_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sso_domain_invalid",
            "That is not a valid email domain.",
        )
    if e.code == "sso_domain_public":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sso_domain_public",
            "Free email domains such as gmail.com cannot be used for single sign-on.",
        )
    return ApiError(
        status.HTTP_502_BAD_GATEWAY,
        "sso_provider_unavailable",
        "The identity provider did not answer correctly.",
    )


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _read(cfg: WorkspaceSsoConfig | None) -> SsoConfigRead:
    avail = sso.available()
    if cfg is None:
        return SsoConfigRead(
            configured=False,
            available=avail,
            redirect_uri=sso.redirect_uri() if avail else None,
        )
    return SsoConfigRead(
        configured=True,
        enabled=cfg.enabled,
        issuer=cfg.issuer,
        client_id=cfg.client_id,
        client_secret_set=bool(cfg.client_secret_enc),
        allowed_domains=list(cfg.allowed_domains or []),
        default_role=cfg.default_role,
        enforce_sso=cfg.enforce_sso,
        redirect_uri=sso.redirect_uri() if avail else None,
        available=avail,
    )


@admin_router.get("", response_model=SsoConfigRead)
def get_sso(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> SsoConfigRead:
    """The workspace's single sign-on settings (the client secret is never returned)."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    cfg = db.scalar(
        select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.workspace_id == workspace_id)
    )
    return _read(cfg)


@admin_router.put("", response_model=SsoConfigRead)
def put_sso(
    workspace_id: str,
    payload: SsoConfigWrite,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> SsoConfigRead:
    """Create or update the workspace's OpenID Connect provider."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    require_team_feature(db, workspace_id, "Single sign-on")
    if not sso.available():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "sso_not_available",
            "Single sign-on needs the server's public base URL to be set.",
        )
    cfg = db.scalar(
        select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.workspace_id == workspace_id)
    )
    if cfg is None and not payload.client_secret:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sso_secret_required",
            "The client secret is required the first time.",
        )
    try:
        domains = sso.normalise_domains(payload.allowed_domains)
        issuer = payload.issuer.strip()
        sso.discover(issuer, force=True)  # egress guard + the issuer must match itself
    except sso.SsoError as e:
        raise _sso_error(e) from e
    if payload.enabled:
        unverified = [d for d in domains if d not in sso.operator_domains()]
        if unverified:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "sso_domain_unverified",
                f"The domain {unverified[0]} is not verified for single sign-on on this "
                "installation. Ask the operator to approve it.",
                domain=unverified[0],
            )
        taken = sso.domain_claimed_elsewhere(db, domains, workspace_id)
        if taken:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "sso_domain_taken",
                f"The domain {taken} already belongs to another workspace's sign-in.",
                domain=taken,
            )
    if payload.enforce_sso:
        has_owner = db.scalar(
            select(WorkspaceMember.id).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.role == "owner"
            )
        )
        if not payload.enabled or has_owner is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "sso_enforce_needs_owner",
                "Enforcing single sign-on needs it enabled and at least one owner, "
                "who keeps password sign-in as the break-glass account.",
            )
    created = cfg is None
    if cfg is None:
        cfg = WorkspaceSsoConfig(workspace_id=workspace_id, client_secret_enc="")
        db.add(cfg)
    before_enforce = cfg.enforce_sso
    if not created and (cfg.issuer != issuer or cfg.client_id != payload.client_id.strip()):
        # Subjects are only meaningful to the IdP that issued them.
        for ident in db.scalars(
            select(UserIdentity).where(UserIdentity.provider == sso.provider_key(workspace_id))
        ):
            db.delete(ident)
    cfg.issuer = issuer
    cfg.client_id = payload.client_id.strip()
    if payload.client_secret:
        cfg.client_secret_enc = crypto.encrypt(payload.client_secret)
    cfg.allowed_domains = domains
    cfg.default_role = payload.default_role
    cfg.enabled = payload.enabled
    cfg.enforce_sso = payload.enforce_sso
    audit.record_event(
        db,
        "sso.config.update",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={
            "created": created,
            "issuer": issuer,
            "client_id": cfg.client_id,
            "idp_auth_changed": bool(payload.client_secret),
            "allowed_domains": domains,
            "default_role": payload.default_role,
            "enabled": payload.enabled,
            "enforce_sso": payload.enforce_sso,
            "enforce_changed": before_enforce != payload.enforce_sso,
        },
    )
    db.commit()
    db.refresh(cfg)
    return _read(cfg)


@admin_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_sso(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Remove the identity provider; password sign-in works again for everyone."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    cfg = db.scalar(
        select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.workspace_id == workspace_id)
    )
    if cfg is None:
        return
    db.delete(cfg)
    audit.record_event(
        db,
        "sso.config.delete",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={"issuer": cfg.issuer},
    )
    db.commit()


@admin_router.post("/test", response_model=SsoTestResult)
def test_sso(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> SsoTestResult:
    """Fetch the saved provider's discovery document and keys; no sign-in happens."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    cfg = db.scalar(
        select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.workspace_id == workspace_id)
    )
    if cfg is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "sso_not_configured", "no SSO configured")
    try:
        doc = sso.discover(cfg.issuer, force=True)
        sso._fetch_jwks(doc["jwks_uri"], force=True)
    except sso.SsoError as e:
        return SsoTestResult(ok=False, code=e.code)
    return SsoTestResult(ok=True)


# ----------------------------------------------------------------- public


class DiscoverRequest(BaseModel):
    email: EmailStr


class DiscoverResponse(BaseModel):
    sso: bool = Field(description="True when the email's domain signs in through an identity provider.")
    enforced: bool = Field(default=False, description="Password sign-in is off for ordinary members.")


def _redirect(path: str) -> RedirectResponse:
    r = RedirectResponse(sso.public_base() + path, status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


def _fail(code: str) -> RedirectResponse:
    r = _redirect(f"/login?{urlencode({'sso_error': code})}")
    r.delete_cookie(sso.COOKIE_NAME, path=sso.COOKIE_PATH)
    return r


@public_router.post("/discover", response_model=DiscoverResponse, dependencies=[_LIMIT])
def discover(
    payload: DiscoverRequest, db: Annotated[Session, Depends(get_db)]
) -> DiscoverResponse:
    """Does this email sign in through a workspace's identity provider? (No workspace is named.)"""
    if not sso.available():
        return DiscoverResponse(sso=False)
    domain = sso.email_domain(str(payload.email))
    cfg = sso.find_config_for_domain(db, domain) if domain else None
    if cfg is None:
        from pycaret_server import saml

        scfg = saml.find_config_for_domain(db, domain) if domain else None
        if scfg is None:
            return DiscoverResponse(sso=False)
        return DiscoverResponse(sso=True, enforced=scfg.enforce_sso)
    return DiscoverResponse(sso=True, enforced=cfg.enforce_sso)


@public_router.get("/start", dependencies=[_LIMIT])
def start(email: Annotated[EmailStr, Query()], db: Annotated[Session, Depends(get_db)]):
    """Redirect to the identity provider of the email's domain."""
    domain = sso.email_domain(str(email))
    cfg = sso.find_config_for_domain(db, domain) if sso.available() and domain else None
    if cfg is None:
        from pycaret_server import saml
        from pycaret_server.api.saml import begin_login

        scfg = saml.find_config_for_domain(db, domain) if sso.available() and domain else None
        if scfg is not None:
            return begin_login(scfg)  # SAML workspace: HTTP-Redirect AuthnRequest
        return _fail("sso_not_configured")
    flow = sso.new_flow(cfg.workspace_id)
    try:
        url = sso.authorization_url(cfg, flow, login_hint=str(email))
    except sso.SsoError as e:
        _log.info("sso start refused: %s (%s)", e.code, e.detail)
        return _fail(e.code)
    r = RedirectResponse(url, status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    r.set_cookie(
        sso.COOKIE_NAME,
        sso.encode_flow(flow),
        max_age=sso.FLOW_TTL_SECONDS,
        path=sso.COOKIE_PATH,
        httponly=True,
        secure=sso.cookie_secure(),
        samesite="lax",  # the callback is a top-level GET from the IdP
    )
    return r


@public_router.get("/callback", dependencies=[_LIMIT])
def callback(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    if not sso.available():
        return _fail("sso_not_configured")
    workspace_id: str | None = None
    try:
        flow = sso.decode_flow(request.cookies.get(sso.COOKIE_NAME), state)
        workspace_id = flow.workspace_id
        cfg = db.scalar(
            select(WorkspaceSsoConfig).where(
                WorkspaceSsoConfig.workspace_id == flow.workspace_id,
                WorkspaceSsoConfig.enabled.is_(True),
            )
        )
        if cfg is None:
            raise sso.SsoError("sso_not_configured", "config removed or disabled")
        if error or not code:
            raise sso.SsoError("sso_cancelled", f"provider error: {error or 'no code'}")
        identity = sso.exchange_code(cfg, code, flow)
        user = sso.resolve_user(db, cfg, identity)
        user.last_login_at = datetime.now(UTC)
        plain, token_hash, expires_at = create_refresh_token()
        db.add(
            UserSession(
                user_id=user.id,
                refresh_token_hash=token_hash,
                expires_at=expires_at,
                mfa=False,
                auth_method="sso",
            )
        )
        audit.record_event(
            db,
            "auth.sso.login.success",
            request=request,
            user_id=user.id,
            workspace_id=cfg.workspace_id,
            target_type="user",
            target_id=user.id,
        )
        db.commit()
    except (sso.SsoError, TypeError, ValueError, RuntimeError, KeyError) as exc:
        db.rollback()
        e = (
            exc
            if isinstance(exc, sso.SsoError)
            else sso.SsoError("sso_exchange_failed", f"unexpected {type(exc).__name__}")
        )
        _log.info("sso sign-in refused: %s (%s)", e.code, e.detail)
        audit.record_event_detached(
            "auth.sso.login.failure",
            request=request,
            workspace_id=workspace_id,
            status_code=401,
            payload={"code": e.code},
        )
        return _fail(e.code)
    r = _redirect(f"/auth/google/callback#{urlencode({'rt': plain})}")
    r.delete_cookie(sso.COOKIE_NAME, path=sso.COOKIE_PATH)
    return r
