"""SCIM 2.0 provisioning (RFC 7643 / 7644) for one workspace per bearer token.

Identity providers (Okta, Microsoft Entra ID, ...) create, update and
deactivate the workspace's people and groups here:
``/api/v1/scim/v2/{ServiceProviderConfig,ResourceTypes,Schemas,Users,Groups}``.

* **Credential.** A workspace SCIM token (``Authorization: Bearer scim_...``),
  stored as a SHA-256 hash, created and revoked by workspace admins under
  ``/workspaces/{id}/scim-tokens`` (shown once). Not a user session: the
  token can do nothing but provisioning, and only in its workspace.
* **Scope.** Users = members of the workspace plus accounts this workspace's
  SCIM provisioned (they stay visible after deactivation). SCIM never edits
  an account another source owns beyond its membership here: the email and
  name of an existing account change only when SCIM created it.
* **Accounts.** A new user must have an email domain the workspace signs in
  through (OIDC or SAML, operator-verified): the person then signs in with
  single sign-on, and their first sign-in links the SSO identity. The
  account has no password.
* **Deactivation.** ``active: false`` (or DELETE) removes the workspace
  membership and revokes the account's sessions; an account SCIM created
  that belongs to no other workspace is also deactivated. The workspace
  owner is never removed.
* **Groups** feed group -> role mappings: with ``group_role_sync`` on, every
  membership change re-applies the mapped role.
* **Dialects.** Case-insensitive ``op``; path-less ``replace`` with an object;
  booleans as strings (``"False"``); ``members[value eq "id"]`` removal.

Errors use the SCIM error schema, not the API's ``{detail, code, params}``.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from pycaret_server import audit, sso
from pycaret_server.api.workspaces import _require_owner_or_admin as _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    ScimGroup,
    ScimGroupMember,
    ScimToken,
    User,
    UserIdentity,
    Workspace,
    WorkspaceMember,
    WorkspaceSamlConfig,
    WorkspaceSsoConfig,
    get_db,
)
from pycaret_server.db import Session as UserSession
from pycaret_server.errors import ApiError

router = APIRouter(prefix="/scim/v2", tags=["scim"])
admin_router = APIRouter(prefix="/workspaces/{workspace_id}/scim-tokens", tags=["scim"])
DbDep = Annotated[Session, Depends(get_db)]

SCHEMA_USER = "urn:ietf:params:scim:schemas:core:2.0:User"
SCHEMA_GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
SCHEMA_LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCHEMA_PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
SCHEMA_ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
SCHEMA_SPC = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"
SCHEMA_RT = "urn:ietf:params:scim:schemas:core:2.0:ResourceType"
SCHEMA_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Schema"
MEDIA = "application/scim+json"

#: Limits: page size, provisioned accounts per workspace, tokens per workspace,
#: members in one group request, operations in one PATCH, request body bytes.
MAX_PAGE = 200
MAX_SCIM_USERS = 10_000
MAX_TOKENS = 20
MAX_GROUP_MEMBERS = 10_000
MAX_OPERATIONS = 100
MAX_BODY_BYTES = 1024 * 1024
TOKEN_PREFIX = "scim_"
_TOUCH_EVERY = timedelta(minutes=1)


class ScimError(Exception):
    """A refusal in the SCIM error schema (``scimType`` per RFC 7644 § 3.12)."""

    def __init__(self, status_code: int, detail: str, scim_type: str | None = None, headers: dict | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.scim_type = scim_type
        self.headers = headers or {}


def scim_error_response(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ScimError)
    body: dict[str, Any] = {"schemas": [SCHEMA_ERROR], "status": str(exc.status_code), "detail": exc.detail}
    if exc.scim_type:
        body["scimType"] = exc.scim_type
    return JSONResponse(body, status_code=exc.status_code, media_type=MEDIA, headers=exc.headers)


def install(app: Any) -> None:
    """Register the SCIM error handler (call once from the app factory)."""
    app.add_exception_handler(ScimError, scim_error_response)


def _json(data: Any, status_code: int = 200, location: str | None = None) -> JSONResponse:
    headers = {"Location": location} if location else None
    return JSONResponse(data, status_code=status_code, media_type=MEDIA, headers=headers)


# ------------------------------------------------------------------ tokens


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class ScimContext:
    def __init__(self, token: ScimToken, request: Request):
        self.token = token
        self.workspace_id = token.workspace_id
        self.request = request


def scim_auth(request: Request, db: DbDep) -> ScimContext:
    """The workspace a SCIM bearer token provisions (401 / 429 in the SCIM error schema)."""
    raw = request.headers.get("authorization") or ""
    scheme, _, token = raw.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX):
        raise ScimError(401, "A SCIM bearer token is required.", headers={"WWW-Authenticate": "Bearer"})
    row = db.scalar(select(ScimToken).where(ScimToken.token_hash == hash_token(token)))
    if row is None or row.revoked_at is not None:
        raise ScimError(401, "This SCIM token is not valid or was revoked.", headers={"WWW-Authenticate": "Bearer"})
    from pycaret_server.ratelimit import enforce_limit

    try:
        enforce_limit(request, "scim", row.id, get_settings().rate_limit_scim_per_minute, 60)
    except ApiError as e:
        raise ScimError(429, "Too many requests; slow down.", headers=dict(e.headers or {})) from e
    now = datetime.now(UTC)
    last = row.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if last is None or now - last > _TOUCH_EVERY:
        row.last_used_at = now
        db.commit()
    request.state.audit_scim_token_id = row.id
    return ScimContext(row, request)


Ctx = Annotated[ScimContext, Depends(scim_auth)]


async def _body(request: Request) -> Any:
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise ScimError(413, "The request body is too large.", "tooMany")
    try:
        return json.loads(raw or b"{}")
    except ValueError as e:
        raise ScimError(400, "The body is not JSON.", "invalidSyntax") from e


Body = Annotated[Any, Depends(_body)]


# --------------------------------------------------------------- helpers


def _location(request: Request, kind: str, rid: str) -> str:
    base = sso.public_base() or str(request.base_url).rstrip("/")
    return f"{base}/api/v1/scim/v2/{kind}/{rid}"


def _ts(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.strip().lower() in ("true", "false"):
        return v.strip().lower() == "true"
    raise ScimError(400, "Expected a boolean.", "invalidValue")


def _provider(workspace_id: str) -> str:
    return f"scim:{workspace_id}"


def _identity(db: Session, workspace_id: str, user_id: str) -> UserIdentity | None:
    return db.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == _provider(workspace_id), UserIdentity.user_id == user_id
        )
    )


def _member(db: Session, workspace_id: str, user_id: str) -> WorkspaceMember | None:
    return db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
        )
    )


def _scope_ids(db: Session, workspace_id: str) -> Any:
    members = select(WorkspaceMember.user_id).where(WorkspaceMember.workspace_id == workspace_id)
    provisioned = select(UserIdentity.user_id).where(UserIdentity.provider == _provider(workspace_id))
    return members.union(provisioned)


def _user_in_scope(db: Session, workspace_id: str, user_id: str) -> User:
    user = db.get(User, user_id)
    if user is None or (
        _member(db, workspace_id, user_id) is None and _identity(db, workspace_id, user_id) is None
    ):
        raise ScimError(404, "User not found.")
    return user


def _owned(db: Session, workspace_id: str, user: User) -> bool:
    """SCIM created this account (no password, no identity from anywhere else)."""
    return sso._scim_provisioned(db, user, workspace_id)  # noqa: SLF001 - shared rule


def _sso_domains(db: Session, workspace_id: str) -> set[str]:
    out: set[str] = set()
    oidc = db.scalar(select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.workspace_id == workspace_id))
    if oidc is not None and oidc.enabled:
        out.update(sso.effective_domains(oidc))
    s = db.scalar(select(WorkspaceSamlConfig).where(WorkspaceSamlConfig.workspace_id == workspace_id))
    if s is not None and s.enabled:
        ok = sso.operator_domains()
        out.update(d for d in s.allowed_domains or [] if d in ok)
    return out


def _default_role(db: Session, workspace_id: str) -> str:
    s = db.scalar(select(WorkspaceSamlConfig).where(WorkspaceSamlConfig.workspace_id == workspace_id))
    if s is not None and s.enabled:
        return s.default_role
    oidc = db.scalar(select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.workspace_id == workspace_id))
    if oidc is not None and oidc.enabled:
        return oidc.default_role
    return "member"


def _groups_of(db: Session, workspace_id: str, user_id: str) -> list[ScimGroup]:
    return list(
        db.scalars(
            select(ScimGroup)
            .join(ScimGroupMember, ScimGroupMember.group_id == ScimGroup.id)
            .where(ScimGroup.workspace_id == workspace_id, ScimGroupMember.user_id == user_id)
            .order_by(ScimGroup.display_name)
        )
    )


def _user_resource(db: Session, ctx: ScimContext, user: User) -> dict[str, Any]:
    ws = ctx.workspace_id
    ident = _identity(db, ws, user.id)
    member = _member(db, ws, user.id)
    name = user.display_name or ""
    given, _, family = name.partition(" ")
    out: dict[str, Any] = {
        "schemas": [SCHEMA_USER],
        "id": user.id,
        "userName": user.email,
        "displayName": name or None,
        "name": {"formatted": name or None, "givenName": given or None, "familyName": family or None},
        "emails": [{"value": user.email, "type": "work", "primary": True}],
        "active": bool(member is not None and user.is_active),
        "groups": [
            {"value": g.id, "display": g.display_name, "$ref": _location(ctx.request, "Groups", g.id)}
            for g in _groups_of(db, ws, user.id)
        ],
        "meta": {
            "resourceType": "User",
            "created": _ts(user.created_at),
            "lastModified": _ts(user.updated_at),
            "location": _location(ctx.request, "Users", user.id),
        },
    }
    if ident is not None and ident.subject != user.id:
        out["externalId"] = ident.subject
    return out


def _revoke_sessions(db: Session, user: User) -> None:
    now = datetime.now(UTC)
    for s in db.scalars(
        select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    ):
        s.revoked_at = now
    user.token_version = (user.token_version or 0) + 1


def _sync_roles(db: Session, ctx: ScimContext, user_ids: set[str]) -> None:
    """Re-apply group -> role mappings to these members (only with group role sync on)."""
    from pycaret_server import group_roles

    if not user_ids or not group_roles.sync_enabled(db, ctx.workspace_id):
        return
    default = _default_role(db, ctx.workspace_id)
    for uid in sorted(user_ids):
        m = _member(db, ctx.workspace_id, uid)
        if m is None:
            continue
        names = [g.display_name for g in _groups_of(db, ctx.workspace_id, uid)]
        group_roles.sync_member(db, m, names, default, source="scim", request=ctx.request)


def _set_active(db: Session, ctx: ScimContext, user: User, active: bool) -> None:
    ws = ctx.workspace_id
    member = _member(db, ws, user.id)
    if active:
        if member is None:
            from pycaret_server.billing.plans import check_member_invite
            from pycaret_server import group_roles

            try:
                check_member_invite(db, ws)
            except ApiError as e:
                raise ScimError(403, "The workspace has no free seat for this person.") from e
            names = [g.display_name for g in _groups_of(db, ws, user.id)]
            role, custom = group_roles.initial_role(db, ws, names, _default_role(db, ws))
            db.add(WorkspaceMember(workspace_id=ws, user_id=user.id, role=role, custom_role_id=custom))
        if not user.is_active and _owned(db, ws, user):
            user.is_active = True
        return
    if member is not None:
        if member.role == "owner":
            raise ScimError(400, "The workspace owner cannot be deactivated through SCIM.", "mutability")
        db.delete(member)
        db.flush()
    other = db.scalar(select(WorkspaceMember.id).where(WorkspaceMember.user_id == user.id))
    if other is None and _owned(db, ws, user):
        user.is_active = False
    _revoke_sessions(db, user)


# ---------------------------------------------------------------- filters

_FILTER_RE = re.compile(r'^\s*([A-Za-z][\w.:$\[\]" ]*?)\s+(eq)\s+(".*"|true|false|null)\s*$', re.IGNORECASE)


def parse_filter(expr: str | None, allowed: dict[str, str]) -> tuple[str, Any] | None:
    """``(attribute, value)`` for an ``attr eq "value"`` filter (the only form IdPs send here)."""
    if not expr:
        return None
    m = _FILTER_RE.match(expr)
    if m is None:
        raise ScimError(400, "Only 'attribute eq \"value\"' filters are supported.", "invalidFilter")
    attr = allowed.get(m.group(1).strip().lower())
    if attr is None:
        raise ScimError(400, f"Filtering on {m.group(1).strip()!r} is not supported.", "invalidFilter")
    raw = m.group(3)
    if raw.startswith('"'):
        try:
            value: Any = json.loads(raw)
        except ValueError as e:
            raise ScimError(400, "Bad filter value.", "invalidFilter") from e
    else:
        value = {"true": True, "false": False, "null": None}[raw.lower()]
    return attr, value


USER_FILTERS = {
    "username": "userName",
    "externalid": "externalId",
    "emails.value": "email",
    'emails[type eq "work"].value': "email",
    "active": "active",
    "id": "id",
}
GROUP_FILTERS = {"displayname": "displayName", "externalid": "externalId", "id": "id"}


def _page(start_index: int, count: int | None) -> tuple[int, int]:
    start = max(1, start_index)
    size = MAX_PAGE if count is None else max(0, min(count, MAX_PAGE))
    return start, size


def _list(resources: list[dict], total: int, start: int) -> dict[str, Any]:
    return {
        "schemas": [SCHEMA_LIST],
        "totalResults": total,
        "startIndex": start,
        "itemsPerPage": len(resources),
        "Resources": resources,
    }


# ------------------------------------------------------------ discovery


@router.get("/ServiceProviderConfig")
def service_provider_config(ctx: Ctx) -> JSONResponse:
    """What this SCIM server supports (PATCH, filter; no bulk, sort, ETags or password changes)."""
    return _json(
        {
            "schemas": [SCHEMA_SPC],
            "patch": {"supported": True},
            "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
            "filter": {"supported": True, "maxResults": MAX_PAGE},
            "changePassword": {"supported": False},
            "sort": {"supported": False},
            "etag": {"supported": False},
            "authenticationSchemes": [
                {
                    "type": "oauthbearertoken",
                    "name": "Bearer token",
                    "description": "A workspace SCIM token created by a workspace admin.",
                    "primary": True,
                }
            ],
            "meta": {"resourceType": "ServiceProviderConfig"},
        }
    )


def _resource_types(request: Request) -> list[dict[str, Any]]:
    return [
        {
            "schemas": [SCHEMA_RT],
            "id": "User",
            "name": "User",
            "endpoint": "/Users",
            "schema": SCHEMA_USER,
            "meta": {"resourceType": "ResourceType", "location": _location(request, "ResourceTypes", "User")},
        },
        {
            "schemas": [SCHEMA_RT],
            "id": "Group",
            "name": "Group",
            "endpoint": "/Groups",
            "schema": SCHEMA_GROUP,
            "meta": {"resourceType": "ResourceType", "location": _location(request, "ResourceTypes", "Group")},
        },
    ]


@router.get("/ResourceTypes")
def resource_types(ctx: Ctx) -> JSONResponse:
    items = _resource_types(ctx.request)
    return _json(_list(items, len(items), 1))


def _attr(name: str, typ: str = "string", **kw: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": typ,
        "multiValued": kw.pop("multi", False),
        "required": kw.pop("required", False),
        "mutability": kw.pop("mutability", "readWrite"),
        "returned": "default",
        "uniqueness": kw.pop("uniqueness", "none"),
        "caseExact": False,
        **kw,
    }


def _schemas() -> list[dict[str, Any]]:
    return [
        {
            "schemas": [SCHEMA_SCHEMA],
            "id": SCHEMA_USER,
            "name": "User",
            "attributes": [
                _attr("userName", required=True, uniqueness="server"),
                _attr("externalId"),
                _attr("displayName"),
                _attr(
                    "name",
                    "complex",
                    subAttributes=[_attr("formatted"), _attr("givenName"), _attr("familyName")],
                ),
                _attr("emails", "complex", multi=True, subAttributes=[_attr("value"), _attr("type"), _attr("primary", "boolean")]),
                _attr("active", "boolean"),
                _attr("groups", "complex", multi=True, mutability="readOnly", subAttributes=[_attr("value"), _attr("display")]),
            ],
            "meta": {"resourceType": "Schema"},
        },
        {
            "schemas": [SCHEMA_SCHEMA],
            "id": SCHEMA_GROUP,
            "name": "Group",
            "attributes": [
                _attr("displayName", required=True, uniqueness="server"),
                _attr("externalId"),
                _attr("members", "complex", multi=True, subAttributes=[_attr("value"), _attr("display")]),
            ],
            "meta": {"resourceType": "Schema"},
        },
    ]


@router.get("/Schemas")
def schemas(ctx: Ctx) -> JSONResponse:
    items = _schemas()
    return _json(_list(items, len(items), 1))


# ------------------------------------------------------------------ Users


@router.get("/Users")
def list_users(
    ctx: Ctx,
    db: DbDep,
    filter: Annotated[str | None, Query(max_length=512)] = None,  # noqa: A002 - SCIM name
    start_index: Annotated[int, Query(alias="startIndex")] = 1,
    count: Annotated[int | None, Query()] = None,
) -> JSONResponse:
    ws = ctx.workspace_id
    flt = parse_filter(filter, USER_FILTERS)
    stmt = select(User).where(User.id.in_(_scope_ids(db, ws)))
    if flt is not None:
        attr, value = flt
        if attr in ("userName", "email"):
            stmt = stmt.where(func.lower(User.email) == str(value or "").strip().lower())
        elif attr == "id":
            stmt = stmt.where(User.id == str(value))
        elif attr == "externalId":
            stmt = stmt.where(
                User.id.in_(
                    select(UserIdentity.user_id).where(
                        UserIdentity.provider == _provider(ws), UserIdentity.subject == str(value)
                    )
                )
            )
        elif attr == "active":
            members = select(WorkspaceMember.user_id).where(WorkspaceMember.workspace_id == ws)
            stmt = (
                stmt.where(User.id.in_(members), User.is_active.is_(True))
                if value
                else stmt.where(or_(User.id.not_in(members), User.is_active.is_(False)))
            )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    start, size = _page(start_index, count)
    users = list(db.scalars(stmt.order_by(User.created_at, User.id).offset(start - 1).limit(size))) if size else []
    return _json(_list([_user_resource(db, ctx, u) for u in users], total, start))


@router.get("/Users/{user_id}")
def get_user(user_id: str, ctx: Ctx, db: DbDep) -> JSONResponse:
    return _json(_user_resource(db, ctx, _user_in_scope(db, ctx.workspace_id, user_id)))


def _email_of(body: dict[str, Any]) -> str | None:
    emails = body.get("emails")
    if isinstance(emails, list):
        prim = [e for e in emails if isinstance(e, dict) and _truthy(e.get("primary"))]
        for e in prim + [e for e in emails if isinstance(e, dict)]:
            if isinstance(e.get("value"), str) and "@" in e["value"]:
                return e["value"]
    name = body.get("userName")
    return name if isinstance(name, str) and "@" in name else None


def _truthy(v: Any) -> bool:
    try:
        return _bool(v)
    except ScimError:
        return False


def _display_name(body: dict[str, Any]) -> str | None:
    if isinstance(body.get("displayName"), str) and body["displayName"].strip():
        return body["displayName"].strip()[:128]
    name = body.get("name")
    if isinstance(name, dict):
        if isinstance(name.get("formatted"), str) and name["formatted"].strip():
            return name["formatted"].strip()[:128]
        parts = [name.get("givenName"), name.get("familyName")]
        joined = " ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
        return joined[:128] or None
    return None


def _set_external_id(db: Session, ws: str, user: User, external_id: Any) -> None:
    ident = _identity(db, ws, user.id)
    subject = str(external_id).strip()[:255] if external_id not in (None, "") else user.id
    clash = db.scalar(
        select(UserIdentity.id).where(
            UserIdentity.provider == _provider(ws),
            UserIdentity.subject == subject,
            UserIdentity.user_id != user.id,
        )
    )
    if clash is not None:
        raise ScimError(409, "Another user already has this externalId.", "uniqueness")
    if ident is None:
        db.add(UserIdentity(user_id=user.id, provider=_provider(ws), subject=subject, email=user.email))
    else:
        ident.subject = subject


@router.post("/Users")
def create_user(ctx: Ctx, db: DbDep, body: Body) -> JSONResponse:
    ws = ctx.workspace_id
    if not isinstance(body, dict):
        raise ScimError(400, "Expected a User object.", "invalidSyntax")
    email = (_email_of(body) or "").strip().lower()
    if not email or sso.email_domain(email) is None:
        raise ScimError(400, "userName (or a work email) must be an email address.", "invalidValue")
    domain = sso.email_domain(email)
    if domain not in _sso_domains(db, ws):
        raise ScimError(
            400,
            f"The domain {domain} is not one this workspace signs in through (configure SSO or SAML "
            "with an operator-verified domain first).",
            "invalidValue",
        )
    provisioned = int(
        db.scalar(select(func.count()).select_from(UserIdentity).where(UserIdentity.provider == _provider(ws)))
        or 0
    )
    if provisioned >= MAX_SCIM_USERS:
        raise ScimError(403, f"At most {MAX_SCIM_USERS} people can be provisioned in one workspace.", "tooMany")
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is not None:
        if _member(db, ws, user.id) is not None or _identity(db, ws, user.id) is not None:
            raise ScimError(409, "A user with this userName already exists.", "uniqueness")
        if user.is_superuser or user.is_demo:
            raise ScimError(409, "This account cannot be provisioned.", "uniqueness")
    else:
        settings = get_settings()
        now = datetime.now(UTC)
        user = User(
            email=email,
            display_name=_display_name(body),
            password_hash=None,
            is_active=True,
            is_superuser=False,
            terms_accepted_at=now,
            terms_version=settings.terms_version,
            email_verified_at=now,
        )
        db.add(user)
        db.flush()
    _set_external_id(db, ws, user, body.get("externalId"))
    active = _bool(body["active"]) if "active" in body else True
    _set_active(db, ctx, user, active)
    audit.record_event(
        db, "scim.user.create", request=ctx.request, workspace_id=ws, target_type="user",
        target_id=user.id, payload={"active": active},
    )  # fmt: skip
    db.commit()
    db.refresh(user)
    return _json(_user_resource(db, ctx, user), 201, _location(ctx.request, "Users", user.id))


def _apply_user_fields(db: Session, ctx: ScimContext, user: User, fields: dict[str, Any]) -> None:
    """Set the attributes SCIM may change (identity fields only on accounts SCIM owns)."""
    ws = ctx.workspace_id
    owned = _owned(db, ws, user)
    if "externalId" in fields:
        _set_external_id(db, ws, user, fields["externalId"])
    name = _display_name(fields)
    if name is not None and owned:
        user.display_name = name
    email = _email_of(fields)
    if email is not None and email.strip().lower() != (user.email or "").lower():
        email = email.strip().lower()
        if not owned:
            raise ScimError(400, "The email of an account that SCIM did not create cannot be changed.", "mutability")
        if sso.email_domain(email) not in _sso_domains(db, ws):
            raise ScimError(400, "The new email's domain is not one this workspace signs in through.", "invalidValue")
        if db.scalar(select(User.id).where(func.lower(User.email) == email, User.id != user.id)):
            raise ScimError(409, "A user with this userName already exists.", "uniqueness")
        user.email = email
    if "active" in fields:
        _set_active(db, ctx, user, _bool(fields["active"]))


@router.put("/Users/{user_id}")
def replace_user(user_id: str, ctx: Ctx, db: DbDep, body: Body) -> JSONResponse:
    user = _user_in_scope(db, ctx.workspace_id, user_id)
    if not isinstance(body, dict):
        raise ScimError(400, "Expected a User object.", "invalidSyntax")
    fields = dict(body)
    fields.setdefault("active", True)
    _apply_user_fields(db, ctx, user, fields)
    audit.record_event(
        db, "scim.user.update", request=ctx.request, workspace_id=ctx.workspace_id, target_type="user",
        target_id=user.id, payload={"active": fields.get("active")},
    )  # fmt: skip
    db.commit()
    db.refresh(user)
    return _json(_user_resource(db, ctx, user))


_USER_PATHS = {
    "active": "active",
    "displayname": "displayName",
    "externalid": "externalId",
    "username": "userName",
    "name.formatted": "name.formatted",
    "name.givenname": "name.givenName",
    "name.familyname": "name.familyName",
    'emails[type eq "work"].value': "emails",
    "emails": "emails",
    "emails.value": "emails",
}


def _operations(body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, dict) or not isinstance(body.get("Operations"), list):
        raise ScimError(400, "Expected a PatchOp with Operations.", "invalidSyntax")
    ops = body["Operations"]
    if len(ops) > MAX_OPERATIONS:
        raise ScimError(400, f"At most {MAX_OPERATIONS} operations per request.", "tooMany")
    out = []
    for op in ops:
        if not isinstance(op, dict) or str(op.get("op", "")).lower() not in ("add", "replace", "remove"):
            raise ScimError(400, "Each operation needs op add, replace or remove.", "invalidSyntax")
        out.append({"op": str(op["op"]).lower(), "path": op.get("path"), "value": op.get("value")})
    return out


def _user_patch_fields(user: User, ops: list[dict[str, Any]]) -> dict[str, Any]:
    """Fold PatchOp operations into the same field dict PUT uses."""
    fields: dict[str, Any] = {}
    name: dict[str, Any] = {}
    for op in ops:
        path, value = op["path"], op["value"]
        if path in (None, ""):
            if op["op"] == "remove" or not isinstance(value, dict):
                raise ScimError(400, "A path-less operation needs an object value.", "noTarget")
            items = list(value.items())
        else:
            items = [(str(path), value)]
        for key, val in items:
            k = _USER_PATHS.get(key.strip().lower())
            if k is None:
                continue  # attributes we do not store (title, phone numbers, ...)
            if op["op"] == "remove":
                if k == "externalId":
                    fields["externalId"] = None
                continue
            if k.startswith("name."):
                name[k.split(".", 1)[1]] = val
            elif k == "name" and isinstance(val, dict):
                name.update(val)
            elif k == "emails":
                fields["emails"] = val if isinstance(val, list) else [{"value": val, "primary": True}]
            else:
                fields[k] = val
    if name:
        fields["name"] = name
    if "userName" in fields and "emails" not in fields:
        fields["emails"] = [{"value": fields["userName"], "primary": True}]
    return fields


@router.patch("/Users/{user_id}")
def patch_user(user_id: str, ctx: Ctx, db: DbDep, body: Body) -> JSONResponse:
    user = _user_in_scope(db, ctx.workspace_id, user_id)
    fields = _user_patch_fields(user, _operations(body))
    _apply_user_fields(db, ctx, user, fields)
    audit.record_event(
        db, "scim.user.update", request=ctx.request, workspace_id=ctx.workspace_id, target_type="user",
        target_id=user.id, payload={"fields": sorted(fields)[:20]},
    )  # fmt: skip
    db.commit()
    db.refresh(user)
    return _json(_user_resource(db, ctx, user))


@router.delete("/Users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: str, ctx: Ctx, db: DbDep) -> Response:
    """Remove the person from the workspace (same as ``active: false``) and forget the SCIM link."""
    ws = ctx.workspace_id
    user = _user_in_scope(db, ws, user_id)
    _set_active(db, ctx, user, False)
    for gm in db.scalars(
        select(ScimGroupMember)
        .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
        .where(ScimGroup.workspace_id == ws, ScimGroupMember.user_id == user.id)
    ):
        db.delete(gm)
    ident = _identity(db, ws, user.id)
    if ident is not None and not _owned(db, ws, user):
        db.delete(ident)
    audit.record_event(
        db, "scim.user.delete", request=ctx.request, workspace_id=ws, target_type="user", target_id=user.id,
    )  # fmt: skip
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ----------------------------------------------------------------- Groups


def _group(db: Session, ws: str, group_id: str) -> ScimGroup:
    g = db.get(ScimGroup, group_id)
    if g is None or g.workspace_id != ws:
        raise ScimError(404, "Group not found.")
    return g


def _member_ids(db: Session, group_id: str) -> list[str]:
    return list(db.scalars(select(ScimGroupMember.user_id).where(ScimGroupMember.group_id == group_id)))


def _group_resource(db: Session, ctx: ScimContext, g: ScimGroup, *, members: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schemas": [SCHEMA_GROUP],
        "id": g.id,
        "displayName": g.display_name,
        "meta": {
            "resourceType": "Group",
            "created": _ts(g.created_at),
            "lastModified": _ts(g.updated_at),
            "location": _location(ctx.request, "Groups", g.id),
        },
    }
    if g.external_id:
        out["externalId"] = g.external_id
    if members:
        rows = db.execute(
            select(User.id, User.email)
            .join(ScimGroupMember, ScimGroupMember.user_id == User.id)
            .where(ScimGroupMember.group_id == g.id)
            .order_by(User.email)
        ).all()
        out["members"] = [
            {"value": uid, "display": email, "$ref": _location(ctx.request, "Users", uid)} for uid, email in rows
        ]
    return out


def _value_ids(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    out = []
    for it in items:
        v = it.get("value") if isinstance(it, dict) else it
        if isinstance(v, str) and v:
            out.append(v)
    if len(out) > MAX_GROUP_MEMBERS:
        raise ScimError(400, f"At most {MAX_GROUP_MEMBERS} members per request.", "tooMany")
    return out


def _in_scope_ids(db: Session, ws: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    scope = set(db.scalars(select(User.id).where(User.id.in_(ids), User.id.in_(_scope_ids(db, ws)))))
    return scope


def _set_members(db: Session, ws: str, g: ScimGroup, add: set[str], remove: set[str]) -> set[str]:
    """Apply membership changes; returns the user ids whose groups changed."""
    current = set(_member_ids(db, g.id))
    add = _in_scope_ids(db, ws, sorted(add)) - current
    remove = remove & current
    for uid in add:
        db.add(ScimGroupMember(group_id=g.id, user_id=uid))
    if remove:
        for gm in db.scalars(
            select(ScimGroupMember).where(ScimGroupMember.group_id == g.id, ScimGroupMember.user_id.in_(remove))
        ):
            db.delete(gm)
    db.flush()
    return add | remove


def _check_name(db: Session, ws: str, name: Any, exclude: str | None = None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ScimError(400, "displayName is required.", "invalidValue")
    name = name.strip()[:256]
    q = select(ScimGroup.id).where(ScimGroup.workspace_id == ws, func.lower(ScimGroup.display_name) == name.lower())
    if exclude:
        q = q.where(ScimGroup.id != exclude)
    if db.scalar(q) is not None:
        raise ScimError(409, "A group with this displayName already exists.", "uniqueness")
    return name


@router.get("/Groups")
def list_groups(
    ctx: Ctx,
    db: DbDep,
    filter: Annotated[str | None, Query(max_length=512)] = None,  # noqa: A002 - SCIM name
    start_index: Annotated[int, Query(alias="startIndex")] = 1,
    count: Annotated[int | None, Query()] = None,
    excluded_attributes: Annotated[str | None, Query(alias="excludedAttributes", max_length=256)] = None,
) -> JSONResponse:
    ws = ctx.workspace_id
    stmt = select(ScimGroup).where(ScimGroup.workspace_id == ws)
    flt = parse_filter(filter, GROUP_FILTERS)
    if flt is not None:
        attr, value = flt
        if attr == "displayName":
            stmt = stmt.where(func.lower(ScimGroup.display_name) == str(value or "").lower())
        elif attr == "externalId":
            stmt = stmt.where(ScimGroup.external_id == str(value))
        else:
            stmt = stmt.where(ScimGroup.id == str(value))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    start, size = _page(start_index, count)
    rows = list(db.scalars(stmt.order_by(ScimGroup.display_name).offset(start - 1).limit(size))) if size else []
    with_members = "members" not in {a.strip().lower() for a in (excluded_attributes or "").split(",")}
    return _json(_list([_group_resource(db, ctx, g, members=with_members) for g in rows], total, start))


@router.get("/Groups/{group_id}")
def get_group(
    group_id: str,
    ctx: Ctx,
    db: DbDep,
    excluded_attributes: Annotated[str | None, Query(alias="excludedAttributes", max_length=256)] = None,
) -> JSONResponse:
    g = _group(db, ctx.workspace_id, group_id)
    with_members = "members" not in {a.strip().lower() for a in (excluded_attributes or "").split(",")}
    return _json(_group_resource(db, ctx, g, members=with_members))


@router.post("/Groups")
def create_group(ctx: Ctx, db: DbDep, body: Body) -> JSONResponse:
    ws = ctx.workspace_id
    if not isinstance(body, dict):
        raise ScimError(400, "Expected a Group object.", "invalidSyntax")
    name = _check_name(db, ws, body.get("displayName"))
    g = ScimGroup(workspace_id=ws, display_name=name, external_id=(str(body["externalId"])[:256] if body.get("externalId") else None))
    db.add(g)
    db.flush()
    changed = _set_members(db, ws, g, set(_value_ids(body.get("members") or [])), set())
    _sync_roles(db, ctx, changed)
    audit.record_event(
        db, "scim.group.create", request=ctx.request, workspace_id=ws, target_type="scim_group",
        target_id=g.id, payload={"name": name, "members": len(changed)},
    )  # fmt: skip
    db.commit()
    db.refresh(g)
    return _json(_group_resource(db, ctx, g), 201, _location(ctx.request, "Groups", g.id))


@router.put("/Groups/{group_id}")
def replace_group(group_id: str, ctx: Ctx, db: DbDep, body: Body) -> JSONResponse:
    ws = ctx.workspace_id
    g = _group(db, ws, group_id)
    if not isinstance(body, dict):
        raise ScimError(400, "Expected a Group object.", "invalidSyntax")
    old_name = g.display_name
    g.display_name = _check_name(db, ws, body.get("displayName"), exclude=g.id)
    if "externalId" in body:
        g.external_id = str(body["externalId"])[:256] if body["externalId"] else None
    wanted = _in_scope_ids(db, ws, _value_ids(body.get("members") or []))
    current = set(_member_ids(db, g.id))
    changed = _set_members(db, ws, g, wanted - current, current - wanted)
    if old_name != g.display_name:  # a rename changes which mappings match
        changed |= set(_member_ids(db, g.id))
    _sync_roles(db, ctx, changed)
    audit.record_event(
        db, "scim.group.update", request=ctx.request, workspace_id=ws, target_type="scim_group",
        target_id=g.id, payload={"name": g.display_name, "changed_members": len(changed)},
    )  # fmt: skip
    db.commit()
    db.refresh(g)
    return _json(_group_resource(db, ctx, g))


_MEMBER_FILTER = re.compile(r'^members\[\s*value\s+eq\s+"([^"]+)"\s*\]$', re.IGNORECASE)


@router.patch("/Groups/{group_id}")
def patch_group(group_id: str, ctx: Ctx, db: DbDep, body: Body) -> Response:
    ws = ctx.workspace_id
    g = _group(db, ws, group_id)
    changed: set[str] = set()
    renamed = False
    for op in _operations(body):
        path = (op["path"] or "").strip()
        value = op["value"]
        low = path.lower()
        if not path:
            if op["op"] == "remove" or not isinstance(value, dict):
                raise ScimError(400, "A path-less operation needs an object value.", "noTarget")
            for key, val in value.items():
                k = key.lower()
                if k == "displayname":
                    g.display_name = _check_name(db, ws, val, exclude=g.id)
                    renamed = True
                elif k == "externalid":
                    g.external_id = str(val)[:256] if val else None
                elif k == "members":
                    ids = _in_scope_ids(db, ws, _value_ids(val))
                    current = set(_member_ids(db, g.id))
                    if op["op"] == "replace":
                        changed |= _set_members(db, ws, g, ids - current, current - ids)
                    else:
                        changed |= _set_members(db, ws, g, ids, set())
        elif low == "displayname":
            if op["op"] == "remove":
                raise ScimError(400, "displayName is required.", "mutability")
            g.display_name = _check_name(db, ws, value, exclude=g.id)
            renamed = True
        elif low == "externalid":
            g.external_id = None if op["op"] == "remove" or not value else str(value)[:256]
        elif low == "members":
            ids = set(_value_ids(value)) if value is not None else set()
            current = set(_member_ids(db, g.id))
            if op["op"] == "add":
                changed |= _set_members(db, ws, g, ids, set())
            elif op["op"] == "replace":
                ids = _in_scope_ids(db, ws, sorted(ids))
                changed |= _set_members(db, ws, g, ids - current, current - ids)
            else:  # remove: the listed members, or everyone without a value
                changed |= _set_members(db, ws, g, set(), ids if value is not None else current)
        elif (m := _MEMBER_FILTER.match(path)) is not None:
            if op["op"] != "remove":
                raise ScimError(400, "Only remove is supported on a filtered members path.", "invalidPath")
            changed |= _set_members(db, ws, g, set(), {m.group(1)})
        else:
            raise ScimError(400, f"Unsupported path {path!r}.", "invalidPath")
    if renamed:
        changed |= set(_member_ids(db, g.id))
    _sync_roles(db, ctx, changed)
    audit.record_event(
        db, "scim.group.update", request=ctx.request, workspace_id=ws, target_type="scim_group",
        target_id=g.id, payload={"name": g.display_name, "changed_members": len(changed)},
    )  # fmt: skip
    db.commit()
    db.refresh(g)
    return _json(_group_resource(db, ctx, g))


@router.delete("/Groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(group_id: str, ctx: Ctx, db: DbDep) -> Response:
    ws = ctx.workspace_id
    g = _group(db, ws, group_id)
    members = set(_member_ids(db, g.id))
    db.delete(g)
    db.flush()
    _sync_roles(db, ctx, members)
    audit.record_event(
        db, "scim.group.delete", request=ctx.request, workspace_id=ws, target_type="scim_group",
        target_id=group_id, payload={"name": g.display_name},
    )  # fmt: skip
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ----------------------------------------------------- admin: SCIM tokens


class ScimTokenRead(BaseModel):
    id: str
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class ScimTokenList(BaseModel):
    base_url: str = Field(description="Give this URL to the identity provider as the SCIM base URL.")
    tokens: list[ScimTokenRead]


class ScimTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class ScimTokenCreated(ScimTokenRead):
    token: str = Field(description="Shown once. Paste it into the identity provider.")


def _token_read(t: ScimToken) -> ScimTokenRead:
    return ScimTokenRead(
        id=t.id, name=t.name, prefix=t.prefix, created_at=t.created_at, last_used_at=t.last_used_at,
        revoked_at=t.revoked_at,
    )  # fmt: skip


def _admin_ws(db: Session, user: Any, workspace_id: str) -> None:
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)


def base_url() -> str:
    return (sso.public_base() or "") + "/api/v1/scim/v2"


@admin_router.get("", response_model=ScimTokenList)
def list_tokens(workspace_id: str, user: CurrentUser, db: DbDep) -> ScimTokenList:
    """The SCIM base URL and this workspace's provisioning tokens (never the token values)."""
    _admin_ws(db, user, workspace_id)
    rows = db.scalars(
        select(ScimToken).where(ScimToken.workspace_id == workspace_id).order_by(ScimToken.created_at.desc())
    )
    return ScimTokenList(base_url=base_url(), tokens=[_token_read(t) for t in rows])


@admin_router.post("", response_model=ScimTokenCreated, status_code=status.HTTP_201_CREATED)
def create_token(
    workspace_id: str, payload: ScimTokenCreate, request: Request, user: CurrentUser, db: DbDep
) -> ScimTokenCreated:
    """A new provisioning token (shown once). Only from a signed-in session, never an API key."""
    _admin_ws(db, user, workspace_id)
    if getattr(request.state, "audit_api_key_id", None) is not None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "scim_token_needs_session",
            "SCIM tokens can only be created from a signed-in session, not with an API key.",
        )
    active = int(
        db.scalar(
            select(func.count())
            .select_from(ScimToken)
            .where(ScimToken.workspace_id == workspace_id, ScimToken.revoked_at.is_(None))
        )
        or 0
    )
    if active >= MAX_TOKENS:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "scim_token_limit",
            f"A workspace can have at most {MAX_TOKENS} active SCIM tokens. Revoke one first.",
            max=MAX_TOKENS,
        )
    plain = TOKEN_PREFIX + secrets.token_urlsafe(32)
    t = ScimToken(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        token_hash=hash_token(plain),
        prefix=plain[:12],
        created_by=user.id,
    )
    db.add(t)
    audit.record_event(
        db, "scim.token.create", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="scim_token", payload={"name": t.name},
    )  # fmt: skip
    db.commit()
    db.refresh(t)
    return ScimTokenCreated(**_token_read(t).model_dump(), token=plain)


@admin_router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(workspace_id: str, token_id: str, request: Request, user: CurrentUser, db: DbDep) -> None:
    """Revoke a provisioning token; the identity provider's next call gets 401."""
    _admin_ws(db, user, workspace_id)
    t = db.get(ScimToken, token_id)
    if t is None or t.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "scim_token_not_found", "SCIM token not found")
    if t.revoked_at is None:
        t.revoked_at = datetime.now(UTC)
        audit.record_event(
            db, "scim.token.revoke", request=request, user_id=user.id, workspace_id=workspace_id,
            target_type="scim_token", target_id=t.id,
        )  # fmt: skip
        db.commit()
