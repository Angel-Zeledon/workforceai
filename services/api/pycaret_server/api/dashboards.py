"""Dashboards: versioned documents of panels over governed metrics and saved Ask-your-data queries.

Routes (all under ``/api/v1``):

- ``GET  /workspaces/{id}/dashboards`` / ``POST`` list, create (writers).
- ``GET|PATCH|DELETE /dashboards/{id}``  read, save a new version (``base_version`` must be current), archive.
- ``GET  /dashboards/{id}/versions`` and ``POST /dashboards/{id}/restore``.
- ``GET  /dashboards/{id}/render?filters=&version=``  compute every panel on the server.
- ``GET|POST /dashboards/{id}/shares`` and ``DELETE /dashboard-shares/{id}``  read-only snapshot links.
- Public (no login): ``GET /api/v1/public/dashboards/{token}`` and the HTML page ``GET /s/d/{token}``.

Every panel runs through the Ask-your-data executor (our own pandas code, no eval, row / time caps); a panel
that fails carries its own coded error and never fails the render. The public link reads a frozen snapshot only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api import shares as shares_api
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.audit import record_event
from pycaret_server.billing import plans
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.dashboards import limits as dash_limits
from pycaret_server.dashboards import page as dash_page
from pycaret_server.dashboards import render as renderer
from pycaret_server.dashboards import service
from pycaret_server.dashboards import spec as specmod
from pycaret_server.dashboards.spec import SpecError
from pycaret_server.db import Dashboard, DashboardShare, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.sharing import page as share_page

router = APIRouter(tags=["dashboards"])
#: Mounted without a prefix: the public HTML page lives at ``/s/d/<token>``.
pages_router = APIRouter(tags=["dashboards"], include_in_schema=False)


class DashboardBody(BaseModel):
    spec: dict[str, Any] = Field(
        description=(
            'The document: {"title": "Sales", "filters": [{"id": "period", "type": "date_range", "label": "Period", '
            '"default": {"last_days": 90}}, {"id": "region", "type": "categorical", "label": "Region", "column": "region"}], '
            '"panels": [{"id": "net", "kind": "kpi", "title": "Net sales", "data_source_id": "<id>", "metric": "net-sales"}, '
            '{"id": "by-month", "kind": "line", "title": "By month", "data_source_id": "<id>", "metric": "net-sales", '
            '"group_by": {"column": "created_at", "part": "month"}}, {"id": "note", "kind": "text", "text": "Plain text"}]}. '
            "Kinds: kpi, table, bar, line, pie, text, scatter, area, stacked_bar, stacked_area, combo, heatmap, funnel, gauge, "
            "map, retention. A data panel has a metric (an approved metric slug), a plan (an Ask-your-data query plan), "
            "a saved query, a semantic model request ({semantic: {model_id, request}}) or a pivot (pivot_id, or data_source_id "
            "with pivot_spec). Optional: theme, calculations (per-dashboard formulas), per panel format (conditional rules), "
            "calc, on_click, drill, stale_after_hours, mobile. At most 24 panels and 6 filters."
        )
    )
    note: str | None = Field(default=None, max_length=300)


class DashboardPatch(DashboardBody):
    base_version: int = Field(ge=1, description="The version you edited; a newer one makes this a 409.")


class RestoreBody(BaseModel):
    version: int = Field(ge=1)


class ShareBody(BaseModel):
    expires_in_days: int | None = Field(default=30, description="7, 30, 90 or null for no expiry.")
    filters: dict[str, Any] | None = Field(default=None, description="Filter values frozen into the snapshot.")


# ----------------------------------------------------------------- helpers


def _spec_error(exc: SpecError) -> ApiError:
    p = exc.params
    if exc.kind == "limit":
        what = str(p.get("what", "panels"))[:20]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_spec_limit",
            f"a dashboard may have at most {p.get('max', 0)} {what}",
            what=what,
            max=p.get("max", 0),
        )
    if exc.kind == "panel":
        panel = str(p.get("panel", ""))[:32]
        field = str(p.get("field", ""))[:80]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_panel_invalid",
            f"panel {panel!r} is not valid at {field}",
            panel=panel,
            field=field,
        )
    if exc.kind == "filter":
        field = str(p.get("field", ""))[:80]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_filter_invalid",
            f"the filter is not valid at {field}",
            field=field,
        )
    field = str(p.get("field", "spec"))[:80]
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "dashboard_spec_invalid",
        f"the dashboard is not valid at {field}",
        field=field,
    )


def _validated(db: Session, user: Any, workspace_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    try:
        spec = specmod.validate(raw)
    except SpecError as exc:
        raise _spec_error(exc) from exc
    service.deep_validate(db, user, workspace_id, spec)
    return spec


def _get(db: Session, dashboard_id: str) -> Dashboard:
    d = service.get_active(db, dashboard_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dashboard_not_found", "dashboard not found")
    return d


def _read(db: Session, user: Any, dashboard_id: str) -> Dashboard:
    d = _get(db, dashboard_id)
    _require_access(user, db, d.workspace_id)
    return d


def _write(db: Session, user: Any, dashboard_id: str) -> Dashboard:
    d = _get(db, dashboard_id)
    require_workspace_writer(user, db, d.workspace_id)
    return d


def _spec_of(db: Session, d: Dashboard, version: int | None) -> tuple[int, dict[str, Any]]:
    number = d.current_version if version is None else version
    row = service.version_row(db, d.id, number)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "dashboard_version_not_found",
            f"version {number} of this dashboard does not exist",
            version=number,
        )
    return number, row.spec


def _request_filters(spec: dict[str, Any], raw: str | None) -> dict[str, Any]:
    """The ``filters`` query value, parsed and checked against the dashboard's filter definitions."""
    if not raw:
        return {}
    try:
        if len(raw) > 4000:
            raise specmod.SpecError("spec", "filters: too long", field="filters")
        parsed = specmod.request_filters(json.loads(raw))
        ids = {f["id"]: f for f in spec["filters"]}
        if "date" in parsed and not any(f["type"] == "date_range" for f in spec["filters"]):
            raise specmod.SpecError("spec", "no date filter", field="filters.date")
        for fid in parsed.get("values", {}):
            if fid not in ids or ids[fid]["type"] != "categorical":
                raise specmod.SpecError("spec", "unknown filter", field=f"filters.values.{fid}"[:80])
        return parsed
    except (SpecError, ValueError) as exc:
        field = str(exc.params.get("field", "filters")) if isinstance(exc, SpecError) else "filters"
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_filters_invalid",
            f"the filter values are not valid at {field}",
            field=field[:80],
        ) from exc


def _limit_render(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "dashboard_render",
        str(user.id),
        s.rate_limit_dashboard_render_user,
        s.rate_limit_dashboard_render_window_seconds,
    )


def _render(db: Session, user: Any, d: Dashboard, version: int | None, filters: dict[str, Any]) -> dict[str, Any]:
    number, spec = _spec_of(db, d, version)
    out = renderer.render(db, user, d.workspace_id, spec, filters)
    return {
        "id": d.id,
        "name": d.name,
        "version": number,
        "title": spec["title"],
        "description": spec.get("description"),
        "filter_defs": spec["filters"],
        "theme": spec.get("theme"),
        "calculations": spec.get("calculations", []),
        **out,
    }


# ------------------------------------------------------------------ CRUD


@router.get("/workspaces/{workspace_id}/dashboards", summary="List dashboards")
def list_dashboards(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Every dashboard of the workspace, with how many it may still add."""
    m = _require_access(user, db, workspace_id)
    role = getattr(m, "role", "owner")
    from pycaret_server.perms import service as perms

    visible = perms.filter_visible(db, user, workspace_id, "dashboard", service.active_dashboards(db, workspace_id))
    items = [service.serialise(db, d) for d in visible]
    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return {
        "items": items,
        "can_write": user.is_superuser or role not in ("viewer", "service_account"),
        "max_dashboards": None if lim is None else lim.max_dashboards,
        "limits": {"panels": specmod.MAX_PANELS, "filters": specmod.MAX_FILTERS},
    }


@router.post(
    "/workspaces/{workspace_id}/dashboards",
    status_code=status.HTTP_201_CREATED,
    summary="Create a dashboard",
)
def create_dashboard(
    workspace_id: str,
    body: DashboardBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Save version 1. Metrics and plans are checked against the real data sources."""
    require_workspace_writer(user, db, workspace_id)
    dash_limits.check_dashboard_quota(db, workspace_id)
    spec = _validated(db, user, workspace_id, body.spec)
    d = service.create(db, workspace_id, user.id, spec, body.note)
    record_event(
        db,
        "dashboards.create",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="dashboard",
        target_id=d.id,
        payload={"panels": len(spec["panels"])},
    )
    db.commit()
    return service.serialise(db, d, spec=spec, detail=True)


@router.get("/dashboards/{dashboard_id}", summary="Get a dashboard")
def get_dashboard(
    dashboard_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    version: Annotated[int | None, Query(ge=1, description="An older version (default: current).")] = None,
) -> dict[str, Any]:
    d = _read(db, user, dashboard_id)
    number, spec = _spec_of(db, d, version)
    out = service.serialise(db, d, spec=spec, detail=True)
    out["version"] = number
    return out


@router.patch("/dashboards/{dashboard_id}", summary="Save a new version")
def patch_dashboard(
    dashboard_id: str,
    body: DashboardPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Every save is a new version. ``base_version`` must be the current one (else 409)."""
    d = _write(db, user, dashboard_id)
    if body.base_version != d.current_version:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "dashboard_version_conflict",
            f"someone saved version {d.current_version} meanwhile; reload before saving",
            current=d.current_version,
        )
    spec = _validated(db, user, d.workspace_id, body.spec)
    service.add_version(db, d, user.id, spec, body.note)
    record_event(
        db,
        "dashboards.edit",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="dashboard",
        target_id=d.id,
        payload={"version": d.current_version, "panels": len(spec["panels"])},
    )
    db.commit()
    return service.serialise(db, d, spec=spec, detail=True)


@router.delete(
    "/dashboards/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a dashboard"
)
def delete_dashboard(
    dashboard_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Archive it: it disappears from the list and its public links stop working."""
    d = _write(db, user, dashboard_id)
    now = datetime.now(UTC)
    d.archived_at = now
    for s in db.scalars(select(DashboardShare).where(DashboardShare.dashboard_id == d.id, DashboardShare.revoked_at.is_(None))):
        s.revoked_at, s.revoked_by, s.payload = now, user.id, {}
    record_event(
        db,
        "dashboards.delete",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="dashboard",
        target_id=d.id,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/dashboards/{dashboard_id}/versions", summary="Versions of a dashboard")
def list_versions(
    dashboard_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    d = _read(db, user, dashboard_id)
    rows = service.versions_of(db, d.id)
    names = service._names(db, {r.created_by for r in rows})  # noqa: SLF001
    return {"current_version": d.current_version, "items": [service.serialise_version(r, names) for r in rows]}


@router.post("/dashboards/{dashboard_id}/restore", summary="Restore an older version")
def restore_version(
    dashboard_id: str,
    body: RestoreBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Copy an old version as a new current one (history is never rewritten)."""
    d = _write(db, user, dashboard_id)
    _number, spec = _spec_of(db, d, body.version)
    spec = _validated(db, user, d.workspace_id, spec)
    service.add_version(db, d, user.id, spec, f"restored from version {body.version}")
    record_event(
        db,
        "dashboards.restore",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="dashboard",
        target_id=d.id,
        payload={"from": body.version, "version": d.current_version},
    )
    db.commit()
    return service.serialise(db, d, spec=spec, detail=True)


@router.get("/dashboards/{dashboard_id}/render", summary="Compute a dashboard")
def render_dashboard(
    dashboard_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    filters: Annotated[
        str | None,
        Query(description='JSON: {"date": {"from": "2026-01-01", "to": "2026-03-31"} | {"last_days": 30}, "values": {"<filter id>": ["a", "b"]}, "cross": {"<column>": {"values": ["x"], "from": "<panel id>"}}}'),
    ] = None,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> dict[str, Any]:
    """Every panel computed from the data now. A failing panel carries ``error`` and the rest still render."""
    d = _read(db, user, dashboard_id)
    _limit_render(request, user)
    _number, spec = _spec_of(db, d, version)
    return _render(db, user, d, version, _request_filters(spec, filters))


# ------------------------------------------------------------------ shares


def _share_row(s: DashboardShare) -> dict[str, Any]:
    return {
        "id": s.id,
        "dashboard_id": s.dashboard_id,
        "version": s.version,
        "created_at": service._iso(s.created_at),  # noqa: SLF001
        "created_by": s.created_by,
        "expires_at": service._iso(s.expires_at),  # noqa: SLF001
    }


def _active_filter(now: datetime) -> list[Any]:
    return [DashboardShare.revoked_at.is_(None), (DashboardShare.expires_at.is_(None)) | (DashboardShare.expires_at > now)]


@router.get("/dashboards/{dashboard_id}/shares", summary="Active public links of a dashboard")
def list_shares(
    dashboard_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Links that still work. The secret part is never returned again."""
    d = _read(db, user, dashboard_id)
    rows = db.scalars(
        select(DashboardShare)
        .where(DashboardShare.dashboard_id == d.id, *_active_filter(datetime.now(UTC)))
        .order_by(DashboardShare.created_at.desc())
    ).all()
    return {
        "sharing_enabled": shares_api.sharing_enabled(db.get(Workspace, d.workspace_id)),
        "items": [_share_row(s) for s in rows],
    }


@router.post(
    "/dashboards/{dashboard_id}/shares",
    status_code=status.HTTP_201_CREATED,
    summary="Share a frozen snapshot of a dashboard",
)
def create_share(
    dashboard_id: str,
    body: ShareBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Compute the dashboard now and freeze the result behind a secret link (shown once).

    The public page never opens a data source: it shows only this snapshot (panel titles, text and the
    computed tables), without ids, sources or metric names.
    """
    settings = get_settings()
    d = _write(db, user, dashboard_id)
    from pycaret_server.perms import service as perms

    perms.require_sources_readable(db, user, "dashboard", d)  # a public link shares the results
    ws = db.get(Workspace, d.workspace_id)
    shares_api._require_ready(ws)  # noqa: SLF001
    if body.expires_in_days not in (7, 30, 90, None):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "dashboard_share_expiry_invalid",
            "the expiry must be 7, 30 or 90 days, or none",
        )
    enforce_limit(
        request,
        "share:create",
        str(user.id),
        settings.rate_limit_share_create,
        settings.rate_limit_share_create_window_seconds,
    )
    now = datetime.now(UTC)
    active = int(
        db.scalar(
            select(func.count())
            .select_from(DashboardShare)
            .where(DashboardShare.workspace_id == d.workspace_id, *_active_filter(now))
        )
        or 0
    )
    if active >= settings.dashboard_share_max_active:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "dashboard_share_limit",
            f"this workspace has {settings.dashboard_share_max_active} active dashboard links; turn one off to create another",
            max=settings.dashboard_share_max_active,
        )
    _number, spec = _spec_of(db, d, None)
    frozen = _request_filters(spec, json.dumps(body.filters) if body.filters else None)
    rendered = renderer.render(db, user, d.workspace_id, spec, frozen)
    payload = service.public_payload(spec, rendered)
    if len(json.dumps(payload, default=str)) > settings.dashboard_share_max_bytes:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "dashboard_share_too_large",
            "this snapshot is too large to share; reduce the rows or panels",
            max_bytes=settings.dashboard_share_max_bytes,
        )
    token = shares_api.new_token()
    share = DashboardShare(
        dashboard_id=d.id,
        workspace_id=d.workspace_id,
        created_by=user.id,
        token_hash=shares_api.hash_token(token),
        version=d.current_version,
        filters=frozen or None,
        expires_at=now + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
        payload=payload,
    )
    db.add(share)
    db.flush()
    record_event(
        db,
        "dashboards.share",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="dashboard",
        target_id=d.id,
        payload={"share": share.id, "version": d.current_version},
    )
    db.commit()
    base = shares_api.public_base_url()
    return {**_share_row(share), "token": token, "path": f"/s/d/{token}", "url": f"{base}/s/d/{token}"}


@router.delete(
    "/dashboard-shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Turn a dashboard link off"
)
def revoke_share(
    share_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Allowed for a workspace admin or the person who made the link. Its snapshot is deleted."""
    share = db.get(DashboardShare, share_id)
    if share is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "share_not_found", "link not found")
    m = _require_access(user, db, share.workspace_id)
    is_admin = bool(user.is_superuser) or (m is not None and m.role in ADMIN_ROLES)
    if not is_admin:
        if share.created_by != user.id:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "share_revoke_not_allowed",
                "only the person who made this link or a workspace admin can turn it off",
            )
        require_workspace_writer(user, db, share.workspace_id)
    if share.revoked_at is None:
        share.revoked_at, share.revoked_by, share.payload = datetime.now(UTC), user.id, {}
        record_event(
            db,
            "dashboards.unshare",
            request=request,
            user_id=user.id,
            workspace_id=share.workspace_id,
            target_type="dashboard",
            target_id=share.dashboard_id,
            payload={"share": share.id},
        )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ public


def _live_share(db: Session, token: str) -> DashboardShare | None:
    """The share for ``token`` when it works (same conditions as a run share, plus the dashboard still exists)."""
    if shares_api.public_base_url() is None or not shares_api.TOKEN_RE.match(token):
        return None
    share = db.scalar(select(DashboardShare).where(DashboardShare.token_hash == shares_api.hash_token(token)))
    if share is None or share.revoked_at is not None:
        return None
    exp = shares_api._utc(share.expires_at)  # noqa: SLF001
    if exp is not None and exp <= datetime.now(UTC):
        return None
    if not shares_api.sharing_enabled(db.get(Workspace, share.workspace_id)):
        return None
    if not shares_api._creator_still_in(db, share):  # noqa: SLF001
        return None
    d = db.get(Dashboard, share.dashboard_id)
    if d is None or d.archived_at is not None:
        return None
    return share


@router.get(
    "/public/dashboards/{token}",
    summary="A shared dashboard snapshot (public, no authentication)",
    responses={404: {"description": "Unknown, revoked or expired link."}},
)
def public_dashboard_json(token: str, request: Request, db: Annotated[Session, Depends(get_db)]) -> Response:
    ip = shares_api._view_guard(request)  # noqa: SLF001
    share = _live_share(db, token)
    if share is None:
        shares_api._miss(request, ip)  # noqa: SLF001
        return shares_api._not_found_json()  # noqa: SLF001
    created = shares_api._utc(share.created_at)  # noqa: SLF001
    body = {
        "snapshot": share.payload,
        "shared_at": created.date().isoformat() if created else None,
        "expires_at": service._iso(share.expires_at),  # noqa: SLF001
    }
    headers = {**shares_api.public_headers(cache=True), "Vary": "Accept-Language"}
    return JSONResponse(body, headers=headers)


@pages_router.get("/s/d/{token}", response_class=HTMLResponse)
def public_dashboard_page(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    ip = shares_api._view_guard(request)  # noqa: SLF001
    chosen = share_page.pick_lang(lang, request.headers.get("accept-language"))
    headers = {**shares_api.public_headers(cache=False), "Content-Security-Policy": dash_page.CSP}
    share = _live_share(db, token)
    if share is None:
        shares_api._miss(request, ip)  # noqa: SLF001
        return HTMLResponse(dash_page.render_gone(chosen), status_code=404, headers=headers)
    created = shares_api._utc(share.created_at)  # noqa: SLF001
    html = dash_page.render_page(
        share.payload, lang=chosen, shared_on=created.date().isoformat() if created else ""
    )
    headers = {**shares_api.public_headers(cache=True), "Vary": "Accept-Language", "Content-Security-Policy": dash_page.CSP}
    return HTMLResponse(html, headers=headers)



# ------------------------------------------------------------------ embedded dashboard (bi-rls tokens)


@pages_router.get("/embed/d/{token}", response_class=HTMLResponse)
def embedded_dashboard_page(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    """A live dashboard inside another site's ``<iframe>``, opened by a signed embed token.

    The token (kind ``dashboard``) names the dashboard, the sites allowed to frame it and the
    row-security attributes of the people who see it; panels are rendered with the token's
    viewer, never the creator's rows. Bad, expired, revoked or foreign-site tokens get the
    same "gone" page.
    """
    from pycaret_server import bi_security
    from pycaret_server.api import bi_security as bi_security_api
    from pycaret_server.db import EmbedToken, User

    chosen = share_page.pick_lang(lang, request.headers.get("accept-language"))
    gone_headers = {**shares_api.public_headers(cache=False), "Content-Security-Policy": dash_page.CSP}
    try:
        claims = bi_security_api._open(request, db, token, kind="dashboard")  # noqa: SLF001
    except ApiError:
        return HTMLResponse(dash_page.render_gone(chosen), status_code=404, headers=gone_headers)
    d = db.get(Dashboard, claims.object_id)
    row = db.get(EmbedToken, claims.jti)
    creator = db.get(User, row.created_by) if row is not None and row.created_by else None
    from pycaret_server.perms import service as perms

    if (
        d is None
        or d.archived_at is not None
        or d.workspace_id != claims.workspace_id
        or creator is None
        or perms.level_of(db, creator, "dashboard", d) < perms.VIEWER  # the creator lost access: the embed stops
    ):
        return HTMLResponse(dash_page.render_gone(chosen), status_code=404, headers=gone_headers)
    _number, spec = _spec_of(db, d, None)
    rendered = renderer.render(
        db, creator, d.workspace_id, spec, _request_filters(spec, None), viewer=bi_security.viewer_from_embed(claims)
    )
    html = dash_page.render_page(service.public_payload(spec, rendered), lang=chosen, shared_on="")
    base_csp = dash_page.CSP.replace("frame-ancestors 'none'", bi_security.frame_ancestors(claims.origins))
    headers = {**bi_security.embed_headers(claims.origins), "Content-Security-Policy": base_csp, "Vary": "Accept-Language"}
    return HTMLResponse(html, headers=headers)
