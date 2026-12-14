"""Workspace SAML 2.0 single sign-on routes.

Admin side, under ``/workspaces/{workspace_id}/saml``: read, save and remove
the workspace's SAML identity provider, and parse IdP metadata (pasted XML or
a URL fetched through the egress guard) to fill the form. Public side, under
``/auth/saml/{workspace_id}``: SP ``metadata`` (XML for the IdP), ``login``
(HTTP-Redirect AuthnRequest, the request id bound to this browser in a signed
cookie), ``acs`` (the IdP posts the Response here) and ``slo`` (single logout,
HTTP-Redirect: the IdP's LogoutRequest or its answer to ours). ``POST
/auth/logout/sso`` ends the session and, for a SAML sign-in, returns the IdP
logout URL. Protocol checks live in
:mod:`pycaret_server.saml`; accounts are provisioned exactly like OIDC SSO
(:func:`pycaret_server.sso.resolve_federated_user`). Browser-flow errors go
back to ``/login?sso_error=<code>``; success lands on
``/auth/google/callback#rt=<token>`` like every other sign-in hand-off.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit, saml, sso
from pycaret_server.api.sso import SsoRole
from pycaret_server.api.workspaces import _require_owner_or_admin as _require_admin
from pycaret_server.auth import CurrentUser, create_refresh_token
from pycaret_server.db import Session as UserSession
from pycaret_server.db import (
    SamlLoginSession,
    UserIdentity,
    Workspace,
    WorkspaceMember,
    WorkspaceSamlConfig,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import limit_by_ip

admin_router = APIRouter(prefix="/workspaces/{workspace_id}/saml", tags=["saml"])
public_router = APIRouter(prefix="/auth/saml/{workspace_id}", tags=["saml"])
logout_router = APIRouter(prefix="/auth", tags=["saml"])
DbDep = Annotated[Session, Depends(get_db)]
_LIMIT = Depends(limit_by_ip("login", "rate_limit_login_ip", "rate_limit_login_window_seconds"))
_log = logging.getLogger(__name__)


# ------------------------------------------------------------------ shapes


class CertInfo(BaseModel):
    fingerprint_sha256: str
    subject: str
    not_after: datetime


class SamlConfigRead(BaseModel):
    enabled: bool
    idp_entity_id: str
    idp_sso_url: str
    idp_certs: list[CertInfo]
    allowed_domains: list[str]
    default_role: str
    enforce_sso: bool
    allow_idp_initiated: bool
    email_attribute: str | None = None
    name_attribute: str | None = None
    groups_attribute: str | None = None
    sp_entity_id: str = Field(description="Give this to the identity provider (also called Audience).")
    acs_url: str = Field(description="Assertion Consumer Service URL to register at the identity provider.")
    metadata_url: str = Field(description="SP metadata the identity provider can import.")
    login_url: str
    slo_url: str = Field(description="Our single logout URL (HTTP-Redirect) to register at the identity provider.")
    idp_slo_url: str | None = Field(default=None, description="The identity provider's single logout URL.")
    sign_requests: bool = Field(
        default=True, description="Sign sign-in and logout requests with the certificate below."
    )
    sp_cert_pem: str = Field(
        description="Our certificate: verifies our signed requests; the identity provider may encrypt to it."
    )


class SamlServiceProvider(BaseModel):
    """The values an identity provider needs, available before any configuration exists."""

    sp_entity_id: str = Field(description="Give this to the identity provider (also called Audience).")
    acs_url: str = Field(description="Assertion Consumer Service URL to register at the identity provider.")
    metadata_url: str = Field(description="SP metadata the identity provider can import.")
    login_url: str = Field(description="Starts a sign-in through this workspace's identity provider.")
    slo_url: str = Field(description="Our single logout URL (HTTP-Redirect).")


class SamlConfigWrite(BaseModel):
    enabled: bool = True
    idp_entity_id: str = Field(min_length=1, max_length=512)
    idp_sso_url: str = Field(min_length=8, max_length=1024, description="HTTP-Redirect SSO URL (https).")
    idp_certs: list[str] | None = Field(
        default=None,
        max_length=saml.MAX_IDP_CERTS,
        description="PEM certificates that sign responses; several during a rotation. Omit to keep.",
    )
    allowed_domains: list[str] = Field(min_length=1, max_length=20)
    default_role: SsoRole = "member"
    enforce_sso: bool = False
    allow_idp_initiated: bool = False
    email_attribute: str | None = Field(default=None, max_length=256)
    name_attribute: str | None = Field(default=None, max_length=256)
    groups_attribute: str | None = Field(default=None, max_length=256)
    idp_slo_url: str | None = Field(
        default=None, max_length=1024, description="HTTP-Redirect single logout URL (https); empty: none."
    )
    sign_requests: bool = True


class MetadataImport(BaseModel):
    xml: str | None = Field(default=None, max_length=saml.MAX_METADATA_BYTES)
    url: str | None = Field(default=None, max_length=1024)


class MetadataParsed(BaseModel):
    idp_entity_id: str
    idp_sso_url: str
    idp_certs: list[str]
    idp_slo_url: str | None = None


class SsoLogout(BaseModel):
    refresh_token: str = Field(max_length=4096)


class SsoLogoutResult(BaseModel):
    redirect_url: str | None = Field(
        default=None, description="Send the browser here so the identity provider ends its session too."
    )


# ----------------------------------------------------------------- helpers


def _saml_api_error(e: sso.SsoError) -> ApiError:
    if e.code == "saml_cert_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "saml_cert_invalid",
            "A certificate is not a valid X.509 certificate (PEM or base64).",
        )
    if e.code == "saml_metadata_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "saml_metadata_invalid",
            "This is not identity provider metadata with an HTTP-Redirect sign-in URL and a "
            "signing certificate.",
        )
    if e.code == "sso_idp_url_blocked":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sso_idp_url_blocked",
            "The identity provider URL is not allowed (https and a public host are required).",
        )
    if e.code == "sso_domain_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "sso_domain_invalid", "That is not a valid email domain."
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


def _config(db: Session, workspace_id: str) -> WorkspaceSamlConfig | None:
    return db.scalar(select(WorkspaceSamlConfig).where(WorkspaceSamlConfig.workspace_id == workspace_id))


def _read(cfg: WorkspaceSamlConfig) -> SamlConfigRead:
    ws = cfg.workspace_id
    return SamlConfigRead(
        enabled=cfg.enabled,
        idp_entity_id=cfg.idp_entity_id,
        idp_sso_url=cfg.idp_sso_url,
        idp_certs=[CertInfo(**saml.describe_cert(c)) for c in cfg.idp_certs or []],
        allowed_domains=list(cfg.allowed_domains or []),
        default_role=cfg.default_role,
        enforce_sso=cfg.enforce_sso,
        allow_idp_initiated=cfg.allow_idp_initiated,
        email_attribute=cfg.email_attribute,
        name_attribute=cfg.name_attribute,
        groups_attribute=cfg.groups_attribute,
        sp_entity_id=saml.sp_entity_id(ws),
        acs_url=saml.acs_url(ws),
        metadata_url=saml.sp_entity_id(ws),
        login_url=saml.login_url(ws),
        slo_url=saml.slo_url(ws),
        idp_slo_url=cfg.idp_slo_url,
        sign_requests=bool(cfg.sign_requests),
        sp_cert_pem=cfg.sp_cert_pem,
    )


def _not_available() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "sso_not_available",
        "Single sign-on needs the server's public base URL to be set.",
    )


def _clean(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


# ------------------------------------------------------------------- admin


@admin_router.get("", response_model=SamlConfigRead | None)
def get_saml(workspace_id: str, user: CurrentUser, db: DbDep) -> SamlConfigRead | None:
    """The workspace's SAML identity provider (``null`` when none is configured)."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    cfg = _config(db, workspace_id)
    return _read(cfg) if cfg is not None else None


@admin_router.get("/service-provider", response_model=SamlServiceProvider)
def get_service_provider(workspace_id: str, user: CurrentUser, db: DbDep) -> SamlServiceProvider:
    """Our SP values, so an admin can register them at the IdP before saving anything."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    if not sso.available():
        raise _not_available()
    return SamlServiceProvider(
        sp_entity_id=saml.sp_entity_id(workspace_id),
        acs_url=saml.acs_url(workspace_id),
        metadata_url=saml.sp_entity_id(workspace_id),
        login_url=saml.login_url(workspace_id),
        slo_url=saml.slo_url(workspace_id),
    )


@admin_router.put("", response_model=SamlConfigRead)
def put_saml(
    workspace_id: str, payload: SamlConfigWrite, request: Request, user: CurrentUser, db: DbDep
) -> SamlConfigRead:
    """Create or update the workspace's SAML identity provider."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    if not sso.available():
        raise _not_available()
    cfg = _config(db, workspace_id)
    try:
        domains = sso.normalise_domains(payload.allowed_domains)
        sso_url = payload.idp_sso_url.strip()
        sso.check_idp_url(sso_url)
        slo = _clean(payload.idp_slo_url)
        if slo is not None:
            try:
                sso.check_idp_url(slo)
            except sso.SsoError as e:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "saml_slo_url_invalid",
                    "The identity provider's logout URL must be an https address.",
                ) from e
        certs = (
            saml.normalise_certs(payload.idp_certs)
            if payload.idp_certs is not None or cfg is None
            else list(cfg.idp_certs or [])
        )
    except sso.SsoError as e:
        raise _saml_api_error(e) from e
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
        taken = saml.domain_conflict(db, domains, workspace_id)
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
    entity_id = payload.idp_entity_id.strip()
    if cfg is None:
        key_enc, cert = saml.generate_sp_keypair(workspace_id)
        cfg = WorkspaceSamlConfig(workspace_id=workspace_id, sp_private_key_enc=key_enc, sp_cert_pem=cert)
        db.add(cfg)
    elif cfg.idp_entity_id != entity_id:
        # NameIDs are only meaningful to the IdP that issued them.
        for ident in db.scalars(
            select(UserIdentity).where(UserIdentity.provider == saml.provider_key(workspace_id))
        ):
            db.delete(ident)
    cfg.idp_entity_id = entity_id
    cfg.idp_sso_url = sso_url
    cfg.idp_certs = certs
    cfg.allowed_domains = domains
    cfg.default_role = payload.default_role
    cfg.enabled = payload.enabled
    cfg.enforce_sso = payload.enforce_sso
    cfg.allow_idp_initiated = payload.allow_idp_initiated
    cfg.email_attribute = _clean(payload.email_attribute)
    cfg.name_attribute = _clean(payload.name_attribute)
    cfg.groups_attribute = _clean(payload.groups_attribute)
    cfg.idp_slo_url = slo
    cfg.sign_requests = payload.sign_requests
    audit.record_event(
        db,
        "saml.config.update",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={
            "created": created,
            "idp_entity_id": entity_id,
            "certificates": len(certs),
            "allowed_domains": domains,
            "default_role": payload.default_role,
            "enabled": payload.enabled,
            "enforce_sso": payload.enforce_sso,
            "allow_idp_initiated": payload.allow_idp_initiated,
            "single_logout": slo is not None,
            "sign_requests": payload.sign_requests,
        },
    )
    db.commit()
    db.refresh(cfg)
    return _read(cfg)


@admin_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_saml(workspace_id: str, request: Request, user: CurrentUser, db: DbDep) -> None:
    """Remove the SAML identity provider; password sign-in works again for everyone."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    cfg = _config(db, workspace_id)
    if cfg is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "saml_not_configured", "no SAML identity provider")
    db.delete(cfg)
    audit.record_event(
        db, "saml.config.delete", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="workspace", target_id=workspace_id,
    )  # fmt: skip
    db.commit()


@admin_router.post("/metadata", response_model=MetadataParsed)
def import_metadata(
    workspace_id: str, payload: MetadataImport, user: CurrentUser, db: DbDep
) -> MetadataParsed:
    """Read IdP metadata (pasted XML or an https URL) into form values; nothing is saved."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    if bool(payload.xml) == bool(payload.url):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "saml_metadata_source_required",
            "Paste the metadata XML or give its URL (one of the two).",
        )
    try:
        meta = saml.fetch_idp_metadata(payload.url.strip()) if payload.url else saml.parse_idp_metadata(
            payload.xml or ""
        )
    except sso.SsoError as e:
        raise _saml_api_error(e) from e
    return MetadataParsed(
        idp_entity_id=meta.entity_id, idp_sso_url=meta.sso_url, idp_certs=meta.certs, idp_slo_url=meta.slo_url
    )


# ------------------------------------------------------------------ public


def _redirect(path: str) -> RedirectResponse:
    r = RedirectResponse(sso.public_base() + path, status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


def _fail(code: str) -> RedirectResponse:
    from urllib.parse import urlencode

    r = _redirect(f"/login?{urlencode({'sso_error': code})}")
    r.delete_cookie(saml.COOKIE_NAME, path=saml.COOKIE_PATH)
    return r


def _enabled_config(db: Session, workspace_id: str) -> WorkspaceSamlConfig | None:
    return db.scalar(
        select(WorkspaceSamlConfig).where(
            WorkspaceSamlConfig.workspace_id == workspace_id, WorkspaceSamlConfig.enabled.is_(True)
        )
    )


def begin_login(cfg: WorkspaceSamlConfig) -> RedirectResponse:
    """Redirect to the IdP with a fresh AuthnRequest and bind its id to this browser."""
    flow = saml.new_flow(cfg.workspace_id)
    r = RedirectResponse(saml.redirect_url(cfg, flow), status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    secure = sso.cookie_secure()
    r.set_cookie(
        saml.COOKIE_NAME,
        saml.encode_flow(flow),
        max_age=saml.FLOW_TTL_SECONDS,
        path=saml.COOKIE_PATH,
        httponly=True,
        secure=secure,
        # The IdP answers with a cross-site POST: a Lax cookie would not come back.
        # Browsers only accept SameSite=None with Secure (https installs).
        samesite="none" if secure else "lax",
    )
    return r


@public_router.get("/metadata", dependencies=[_LIMIT])
def sp_metadata(workspace_id: str, db: DbDep) -> Response:
    """SP metadata (entity id, ACS URL, encryption certificate) to import at the IdP."""
    cfg = _config(db, workspace_id)
    if cfg is None or not sso.available():
        raise ApiError(status.HTTP_404_NOT_FOUND, "saml_not_configured", "no SAML identity provider")
    return Response(
        saml.sp_metadata_xml(cfg),
        media_type="application/samlmetadata+xml",
        headers={"Cache-Control": "no-cache"},
    )


@public_router.get("/login", dependencies=[_LIMIT])
def login(workspace_id: str, db: DbDep) -> RedirectResponse:
    """SP-initiated sign-in: redirect to the workspace's identity provider."""
    cfg = _enabled_config(db, workspace_id) if sso.available() else None
    if cfg is None:
        return _fail("saml_not_configured")
    return begin_login(cfg)


@public_router.post("/acs", dependencies=[_LIMIT])
async def acs(workspace_id: str, request: Request, db: DbDep) -> RedirectResponse:
    """Assertion Consumer Service: the IdP posts ``SAMLResponse`` (+ ``RelayState``) here."""
    from starlette.concurrency import run_in_threadpool

    if not sso.available():
        return _fail("saml_not_configured")
    try:
        form = await request.form(max_files=0, max_fields=8, max_part_size=saml.MAX_RESPONSE_BYTES * 2)
    except Exception:  # noqa: BLE001 - malformed or oversize body
        return _fail("saml_response_invalid")
    response_b64 = str(form.get("SAMLResponse") or "")
    relay_state = str(form.get("RelayState") or "")
    cookie = request.cookies.get(saml.COOKIE_NAME)
    return await run_in_threadpool(_finish, db, request, workspace_id, response_b64, relay_state, cookie)


def _finish(
    db: Session,
    request: Request,
    workspace_id: str,
    response_b64: str,
    relay_state: str,
    cookie: str | None,
) -> RedirectResponse:
    try:
        cfg = _enabled_config(db, workspace_id)
        if cfg is None:
            raise saml.SamlError("saml_not_configured", "config removed or disabled")
        flow = saml.decode_flow(cookie, workspace_id)
        if flow is not None and relay_state != flow.relay_state:
            # The response does not belong to the request this browser started.
            raise saml.SamlError("saml_flow_invalid", "RelayState mismatch")
        assertion = saml.consume_response(db, cfg, response_b64, flow)
        identity = saml.identity_from(cfg, assertion)
        user = sso.resolve_federated_user(
            db,
            workspace_id=cfg.workspace_id,
            provider=saml.provider_key(cfg.workspace_id),
            domains=saml.effective_domains(cfg),
            default_role=cfg.default_role,
            identity=identity,
            source="saml",
            request=request,
        )
        user.last_login_at = datetime.now(UTC)
        plain, token_hash, expires_at = create_refresh_token()
        session = UserSession(
            user_id=user.id,
            refresh_token_hash=token_hash,
            expires_at=expires_at,
            mfa=False,
            auth_method="sso",
        )
        db.add(session)
        db.flush()
        # For single logout: the IdP names its session by NameID + SessionIndex.
        db.add(
            SamlLoginSession(
                session_id=session.id,
                workspace_id=cfg.workspace_id,
                name_id=assertion.name_id[:512],
                name_id_format=(assertion.name_id_format or None) and assertion.name_id_format[:256],
                session_index=assertion.session_index,
            )
        )
        audit.record_event(
            db,
            "auth.saml.login.success",
            request=request,
            user_id=user.id,
            workspace_id=cfg.workspace_id,
            target_type="user",
            target_id=user.id,
            payload={"idp_initiated": flow is None},
        )
        db.commit()
    except (sso.SsoError, TypeError, ValueError, RuntimeError, KeyError) as exc:
        db.rollback()
        e = (
            exc
            if isinstance(exc, sso.SsoError)
            else sso.SsoError("saml_response_invalid", f"unexpected {type(exc).__name__}")
        )
        _log.info("saml sign-in refused: %s (%s)", e.code, e.detail)
        audit.record_event_detached(
            "auth.saml.login.failure",
            request=request,
            workspace_id=workspace_id,
            status_code=401,
            payload={"code": e.code},
        )
        return _fail(e.code)
    from urllib.parse import urlencode

    r = _redirect(f"/auth/google/callback#{urlencode({'rt': plain})}")
    r.delete_cookie(saml.COOKIE_NAME, path=saml.COOKIE_PATH)
    return r


# ------------------------------------------------------------ single logout


def _signed_out(code: str | None = None) -> RedirectResponse:
    from urllib.parse import urlencode

    return _redirect("/login?" + urlencode({"sso_error": code} if code else {"signed_out": "1"}))


@logout_router.post("/logout/sso", response_model=SsoLogoutResult)
def sso_logout(payload: SsoLogout, request: Request, db: DbDep) -> SsoLogoutResult:
    """Sign out like ``POST /auth/logout``; after a SAML sign-in, also where to end the IdP session."""
    from pycaret_server.auth import hash_refresh_token

    session = db.scalar(
        select(UserSession).where(UserSession.refresh_token_hash == hash_refresh_token(payload.refresh_token))
    )
    if session is None:
        return SsoLogoutResult()
    url: str | None = None
    link = db.scalar(select(SamlLoginSession).where(SamlLoginSession.session_id == session.id))
    if link is not None and sso.available():
        cfg = _enabled_config(db, link.workspace_id)
        if cfg is not None and cfg.idp_slo_url:
            url = saml.logout_redirect_url(cfg, link.name_id, link.name_id_format, link.session_index)
    if session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        audit.record_event(
            db, "auth.logout", request=request, user_id=session.user_id, target_type="user",
            target_id=session.user_id, payload={"single_logout": url is not None},
        )  # fmt: skip
    db.commit()
    return SsoLogoutResult(redirect_url=url)


@public_router.get("/slo", dependencies=[_LIMIT])
def single_logout(workspace_id: str, request: Request, db: DbDep) -> RedirectResponse:
    """The IdP's LogoutRequest (end our sessions, answer it) or its LogoutResponse to ours."""
    now = datetime.now(UTC)
    cfg = _enabled_config(db, workspace_id) if sso.available() else None
    if cfg is None:
        return _signed_out("saml_not_configured")
    try:
        msg = saml.read_redirect_message(cfg, request.url.query, now=now)
        if msg.kind == "LogoutResponse":
            saml.check_logout_response(cfg, msg)
            return _signed_out()
        req = saml.logout_request_from(db, cfg, msg, now=now)
        links = list(
            db.scalars(
                select(SamlLoginSession).where(
                    SamlLoginSession.workspace_id == workspace_id, SamlLoginSession.name_id == req.name_id
                )
            )
        )
        if req.session_indexes:
            links = [x for x in links if x.session_index in req.session_indexes]
        revoked = 0
        users: set[str] = set()
        for link in links:
            s = db.get(UserSession, link.session_id)
            if s is not None and s.revoked_at is None:
                s.revoked_at = now
                revoked += 1
                users.add(s.user_id)
        audit.record_event(
            db, "auth.saml.logout", request=request, workspace_id=workspace_id,
            target_type="workspace", target_id=workspace_id,
            payload={"idp_initiated": True, "sessions": revoked, "users": len(users)},
        )  # fmt: skip
        db.commit()
    except sso.SsoError as e:
        db.rollback()
        _log.info("saml logout refused: %s (%s)", e.code, e.detail)
        audit.record_event_detached(
            "auth.saml.logout.failure", request=request, workspace_id=workspace_id,
            status_code=400, payload={"code": e.code},
        )  # fmt: skip
        code = "saml_logout_failed" if e.code == "saml_logout_failed" else "saml_logout_invalid"
        return _signed_out(code)
    if not cfg.idp_slo_url:
        return _signed_out()
    url = saml.redirect_binding_url(
        cfg, cfg.idp_slo_url, "SAMLResponse", saml.logout_response_xml(cfg, req.request_id), msg.relay_state
    )
    r = RedirectResponse(url, status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    return r
