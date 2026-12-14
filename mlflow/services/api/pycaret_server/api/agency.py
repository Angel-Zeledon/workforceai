"""Agency mode: clients of a workspace, the agency's own profile, client view links, usage.

A client is a label on projects (``projects.client_id``), not a tenancy level:
who can read or write a project does not change. Everything here is part of
every account (the number of clients is capped by the evaluation limits); managing clients,
logos, links and the usage export needs a workspace admin, reading the list of
clients any workspace member.

The public side of a client link lives in ``api/client_portal.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from pycaret_server.agency import core, logos, usage
from pycaret_server.api.project_access import effective_roles
from pycaret_server.api.shares import _utc, hash_token, new_token, public_base_url, sharing_enabled
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing import plans as plan_mod
from pycaret_server.config import get_settings
from pycaret_server.db import AgencyProfile, Client, ClientLink, Project, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["agency"])


# ----------------------------------------------------------------- schemas


class ClientCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=80, description="Client name, unique per workspace.")
    contact_name: str | None = Field(default=None, max_length=120)
    contact_email: str | None = Field(default=None, max_length=254)
    brand_color: str | None = Field(
        default=None, max_length=7, description="Brand colour as #rrggbb (blank = none)."
    )


class ClientUpdate(BaseModel):
    """Partial update: omitted fields stay as they are; ``null`` clears an optional field."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    contact_name: str | None = Field(default=None, max_length=120)
    contact_email: str | None = Field(default=None, max_length=254)
    brand_color: str | None = Field(default=None, max_length=7)


class AgencyUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str | None = Field(default=None, max_length=80, description='The "prepared by" name.')
    show_prepared_by: bool | None = None


class LinkCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    label: str = Field(default="", max_length=80, description="Who the link is for (your note).")
    expires_in_days: int | None = Field(
        default=None, ge=1, le=366, description="Days until it stops working (default 30, max 365)."
    )


# ----------------------------------------------------------------- helpers


def _ws(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _manage_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "agency:manage",
        str(user.id),
        s.rate_limit_agency_manage,
        s.rate_limit_agency_manage_window_seconds,
    )


def _admin(db: Session, user: Any, workspace_id: str) -> None:
    _ws(db, workspace_id)
    _require_admin(user, db, workspace_id)


def _email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    v = value.strip()
    if "@" not in v or " " in v or v.startswith("@") or v.endswith("@") or v.count("@") != 1:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "client_email_invalid",
            "the contact email does not look like an email address",
        )
    return v


def _text(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


def _client_row(c: Client, project_count: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": c.id,
        "workspace_id": c.workspace_id,
        "name": c.name,
        "contact_name": c.contact_name,
        "contact_email": c.contact_email,
        "brand_color": c.brand_color,
        "has_logo": c.logo_etag is not None,
        "logo_version": c.logo_etag,
        "created_at": _utc(c.created_at).isoformat() if c.created_at else None,
    }
    if project_count is not None:
        out["project_count"] = project_count
    return out


def _agency_row(p: AgencyProfile | None) -> dict[str, Any]:
    return {
        "name": p.name if p else None,
        "show_prepared_by": bool(p.show_prepared_by) if p else False,
        "has_logo": bool(p and p.logo_etag),
        "logo_version": p.logo_etag if p else None,
    }


def _commit_unique(db: Session, name: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "client_name_exists",
            f"a client named {name!r} already exists",
            name=name,
        ) from None


def _name_free(db: Session, workspace_id: str, name: str, *, except_id: str | None = None) -> None:
    q = select(Client.id).where(Client.workspace_id == workspace_id, Client.name == name)
    if except_id:
        q = q.where(Client.id != except_id)
    if db.scalar(q) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "client_name_exists",
            f"a client named {name!r} already exists",
            name=name,
        )


# ----------------------------------------------------------------- clients


@router.get("/clients", summary="Clients of the workspace")
def list_clients(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=80, description="Filter by name.")] = None,
) -> dict[str, Any]:
    """Every client with the number of projects the caller can read. Any workspace member."""
    _ws(db, workspace_id)
    _require_access(user, db, workspace_id)
    stmt = select(Client).where(Client.workspace_id == workspace_id).order_by(func.lower(Client.name))
    if q:
        stmt = stmt.where(func.lower(Client.name).contains(q.strip().lower()))
    clients = list(db.scalars(stmt).all())
    projects = list(
        db.scalars(
            select(Project).where(
                Project.workspace_id == workspace_id, Project.client_id.is_not(None)
            )
        ).all()
    )
    roles = effective_roles(db, user, workspace_id, projects)
    counts: dict[str, int] = {}
    for p in projects:
        if roles.get(p.id) is not None and p.client_id:
            counts[p.client_id] = counts.get(p.client_id, 0) + 1
    return {
        "enabled": core.agency_allowed(db, workspace_id),
        "clients": [_client_row(c, counts.get(c.id, 0)) for c in clients],
        "agency": _agency_row(core.profile_of(db, workspace_id)),
        "max_clients": get_settings().agency_max_clients,
    }


@router.post(
    "/clients",
    status_code=status.HTTP_201_CREATED,
    summary="Add a client",
    responses={
        402: {"description": "The workspace plan does not include agency mode (Team)."},
        409: {"description": "Name already used, or the client limit is reached."},
    },
)
def create_client(
    workspace_id: str,
    body: ClientCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Workspace admins only. Colour is validated; the logo is a separate upload."""
    _admin(db, user, workspace_id)
    core.require_agency(db, workspace_id)
    _manage_limit(request, user)
    cap = get_settings().agency_max_clients
    n = db.scalar(select(func.count(Client.id)).where(Client.workspace_id == workspace_id)) or 0
    if n >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "client_limit_reached",
            f"this workspace has {cap} clients, the maximum",
            max=cap,
        )
    _plan, _limits = plan_mod._workspace_limits(db, workspace_id)
    plan_cap = None if _limits is None else _limits.max_agency_clients
    if plan_cap is not None and n >= plan_cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "client_limit_reached",
            f"this workspace has {plan_cap} clients, the maximum of the evaluation; "
            "ask sales@mlflow.es for a license",
            max=plan_cap,
        )
    _name_free(db, workspace_id, body.name)
    c = Client(
        workspace_id=workspace_id,
        name=body.name,
        contact_name=_text(body.contact_name),
        contact_email=_email(body.contact_email),
        brand_color=core.clean_color(body.brand_color),
        created_by=user.id,
    )
    db.add(c)
    _commit_unique(db, body.name)
    return _client_row(c, 0)


@router.get("/clients/usage", summary="Usage per client and project (for billing)")
def clients_usage(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    month: Annotated[str | None, Query(description="UTC month, 2026-12. Default: this month.")] = None,
) -> dict[str, Any]:
    """Runs, trials, compute seconds, predictions (rows) and storage per project of each client.

    Workspace admins only. Measures; it does not charge anything.
    """
    _admin(db, user, workspace_id)
    _usage_limit(request, user)
    return usage.summary(db, workspace_id, month)


def _usage_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "agency:usage",
        str(user.id),
        s.rate_limit_agency_usage,
        s.rate_limit_agency_usage_window_seconds,
    )


@router.get(
    "/clients/usage.csv",
    summary="Usage per client and project as a CSV file",
    responses={200: {"content": {"text/csv": {}}}},
)
def clients_usage_csv(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    month: Annotated[str | None, Query(description="UTC month, 2026-12. Default: this month.")] = None,
) -> Response:
    """Same numbers as the JSON route, one row per project plus a total per client."""
    _admin(db, user, workspace_id)
    _usage_limit(request, user)
    data = usage.summary(db, workspace_id, month)
    return PlainTextResponse(
        usage.to_csv(data),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="usage-{data["month"]}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/clients/{client_id}", summary="One client")
def get_client(
    workspace_id: str,
    client_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _ws(db, workspace_id)
    _require_access(user, db, workspace_id)
    return _client_row(core.get_client(db, workspace_id, client_id))


@router.patch("/clients/{client_id}", summary="Edit a client")
def update_client(
    workspace_id: str,
    client_id: str,
    body: ClientUpdate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _admin(db, user, workspace_id)
    core.require_agency(db, workspace_id)
    _manage_limit(request, user)
    c = core.get_client(db, workspace_id, client_id)
    f = body.model_fields_set
    if "name" in f and body.name is not None and body.name != c.name:
        _name_free(db, workspace_id, body.name, except_id=c.id)
        c.name = body.name
    if "contact_name" in f:
        c.contact_name = _text(body.contact_name)
    if "contact_email" in f:
        c.contact_email = _email(body.contact_email)
    if "brand_color" in f:
        c.brand_color = core.clean_color(body.brand_color)
    _commit_unique(db, c.name)
    return _client_row(c)


@router.delete(
    "/clients/{client_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a client (its projects stay, without a client)",
)
def delete_client(
    workspace_id: str,
    client_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Its view links stop working. Projects are kept and lose the client label."""
    _admin(db, user, workspace_id)
    _manage_limit(request, user)
    c = core.get_client(db, workspace_id, client_id)
    db.execute(update(Project).where(Project.client_id == c.id).values(client_id=None))
    db.delete(c)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -------------------------------------------------------------------- logos


@router.put("/clients/{client_id}/logo", summary="Set a client's logo (raw image body)")
async def put_client_logo(
    workspace_id: str,
    client_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The body is the image; ``Content-Type`` names its type (PNG, JPEG or WebP; SVG is refused).

    Browser session only. Decoded, limited in pixels and stored again as a small PNG.
    """

    def check() -> Client:
        _admin(db, user, workspace_id)
        core.require_agency(db, workspace_id)
        _manage_limit(request, user)
        return core.get_client(db, workspace_id, client_id)

    c = await run_in_threadpool(check)
    data, ctype = await logos.read_logo_body(request)

    def store() -> dict[str, Any]:
        logos.set_logo(c, data, ctype)
        db.commit()
        return _client_row(c)

    return await run_in_threadpool(store)


@router.delete(
    "/clients/{client_id}/logo",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a client's logo",
)
def delete_client_logo(
    workspace_id: str,
    client_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    _admin(db, user, workspace_id)
    c = core.get_client(db, workspace_id, client_id)
    logos.clear_logo(c)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/clients/{client_id}/logo",
    summary="A client's logo",
    responses={200: {"content": {"image/png": {}}}, 404: {"description": "No logo."}},
)
def get_client_logo(
    workspace_id: str,
    client_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    _ws(db, workspace_id)
    _require_access(user, db, workspace_id)
    c = core.get_client(db, workspace_id, client_id)
    blob = db.scalar(select(Client.logo).where(Client.id == c.id))
    return logos.logo_response(request, blob, c.logo_etag, c.logo_type, v, {})


# ------------------------------------------------------------ agency profile


def _profile_for_write(db: Session, workspace_id: str) -> AgencyProfile:
    p = core.profile_of(db, workspace_id)
    if p is None:
        p = AgencyProfile(workspace_id=workspace_id)
        db.add(p)
        db.flush()
    return p


@router.get("/agency", summary='The agency\'s own name and logo ("prepared by")')
def get_agency(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _ws(db, workspace_id)
    _require_access(user, db, workspace_id)
    return _agency_row(core.profile_of(db, workspace_id))


@router.put("/agency", summary='Set the "prepared by" name and whether reports show it')
def put_agency(
    workspace_id: str,
    body: AgencyUpdate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _admin(db, user, workspace_id)
    core.require_agency(db, workspace_id)
    _manage_limit(request, user)
    p = _profile_for_write(db, workspace_id)
    f = body.model_fields_set
    if "name" in f:
        p.name = _text(body.name)
    if "show_prepared_by" in f and body.show_prepared_by is not None:
        p.show_prepared_by = body.show_prepared_by
    db.commit()
    return _agency_row(p)


@router.put("/agency/logo", summary="Set the agency logo (raw image body)")
async def put_agency_logo(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Same rules as a client logo. Browser session only."""

    def check() -> None:
        _admin(db, user, workspace_id)
        core.require_agency(db, workspace_id)
        _manage_limit(request, user)

    await run_in_threadpool(check)
    data, ctype = await logos.read_logo_body(request)

    def store() -> dict[str, Any]:
        p = _profile_for_write(db, workspace_id)
        logos.set_logo(p, data, ctype)
        db.commit()
        return _agency_row(p)

    return await run_in_threadpool(store)


@router.delete(
    "/agency/logo", status_code=status.HTTP_204_NO_CONTENT, summary="Remove the agency logo"
)
def delete_agency_logo(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    _admin(db, user, workspace_id)
    p = core.profile_of(db, workspace_id)
    if p is not None:
        logos.clear_logo(p)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/agency/logo",
    summary="The agency logo",
    responses={200: {"content": {"image/png": {}}}, 404: {"description": "No logo."}},
)
def get_agency_logo(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    _ws(db, workspace_id)
    _require_access(user, db, workspace_id)
    p = core.profile_of(db, workspace_id)
    if p is None:
        return Response(status_code=404)
    blob = db.scalar(select(AgencyProfile.logo).where(AgencyProfile.id == p.id))
    return logos.logo_response(request, blob, p.logo_etag, p.logo_type, v, {})


# --------------------------------------------------------- client view links


def link_is_live(link: ClientLink, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    exp = _utc(link.expires_at)
    return link.revoked_at is None and exp is not None and exp > now


def _link_row(link: ClientLink) -> dict[str, Any]:
    return {
        "id": link.id,
        "client_id": link.client_id,
        "label": link.label,
        "created_at": _utc(link.created_at).isoformat() if link.created_at else None,
        "expires_at": _utc(link.expires_at).isoformat() if link.expires_at else None,
        "revoked_at": _utc(link.revoked_at).isoformat() if link.revoked_at else None,
        "last_viewed_at": _utc(link.last_viewed_at).isoformat() if link.last_viewed_at else None,
        "view_count": link.view_count,
        "active": link_is_live(link),
    }


@router.get("/clients/{client_id}/links", summary="View links of a client")
def list_links(
    workspace_id: str,
    client_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Newest first, with revoked and expired ones. The secret part is never returned again."""
    _admin(db, user, workspace_id)
    c = core.get_client(db, workspace_id, client_id)
    rows = db.scalars(
        select(ClientLink).where(ClientLink.client_id == c.id).order_by(ClientLink.created_at.desc())
    ).all()
    return {"links": [_link_row(r) for r in rows]}


@router.post(
    "/clients/{client_id}/links",
    status_code=status.HTTP_201_CREATED,
    summary="Create a read-only link for a client",
    responses={
        402: {"description": "The workspace plan does not include agency mode (Team)."},
        403: {"description": "Public sharing is turned off for the workspace."},
        409: {"description": "Too many active links for this client."},
        503: {"description": "The server has no public address configured."},
    },
)
def create_link(
    workspace_id: str,
    client_id: str,
    body: LinkCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The client sees their projects' results, reports and prediction counts, nothing else.

    Workspace admins and a browser session only. The token is returned once; it expires
    (default 30 days, max 365) and can be revoked. It stops working if its creator leaves
    the workspace, if public sharing is turned off, or if the plan no longer includes agency mode.
    """
    s = get_settings()
    ws = _ws(db, workspace_id)
    _require_admin(user, db, workspace_id)
    core.require_agency(db, workspace_id)
    if not sharing_enabled(ws):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "public_sharing_disabled",
            "public sharing is turned off for this workspace",
        )
    base = public_base_url()
    if base is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "public_sharing_unavailable",
            "public links are not available: the server has no public address configured",
        )
    _manage_limit(request, user)
    c = core.get_client(db, workspace_id, client_id)
    now = datetime.now(UTC)
    active = [
        r for r in db.scalars(select(ClientLink).where(ClientLink.client_id == c.id)).all()
        if link_is_live(r, now)
    ]
    if len(active) >= s.agency_max_links_per_client:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "client_link_limit_reached",
            f"this client has {s.agency_max_links_per_client} active links; revoke one to create another",
            max=s.agency_max_links_per_client,
        )
    days = min(body.expires_in_days or s.agency_link_default_days, s.agency_link_max_days)
    token = new_token()
    link = ClientLink(
        workspace_id=workspace_id,
        client_id=c.id,
        label=body.label.strip(),
        token_hash=hash_token(token),
        created_by=user.id,
        expires_at=now + timedelta(days=days),
    )
    db.add(link)
    db.commit()
    return {**_link_row(link), "token": token, "path": f"/c/{token}", "url": f"{base}/c/{token}"}


@router.delete(
    "/clients/{client_id}/links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a view link",
)
def revoke_link(
    workspace_id: str,
    client_id: str,
    link_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    _admin(db, user, workspace_id)
    c = core.get_client(db, workspace_id, client_id)
    link = db.get(ClientLink, link_id)
    if link is None or link.client_id != c.id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "client_link_not_found", "link not found"
        )
    if link.revoked_at is None:
        link.revoked_at = datetime.now(UTC)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
