"""Public read-only share links for run results.

Authenticated side (under ``/api/v1``): an editor previews and creates a link
from a run's results, anyone who can see the run lists its links, the creator
or a workspace admin revokes one, a workspace admin turns public sharing off.

Public side (no authentication, no cookies): ``GET /s/{token}`` is the HTML
page, ``GET /s/{token}/chart/{n}.png`` its images and
``GET /api/v1/public/shares/{token}`` the same data as JSON. They read only the
frozen snapshot stored at share time; they never open the dataset, a model or
the user's account. An unknown, revoked or expired token (or a workspace that
turned sharing off, or a creator who left it) answers the same 404.

Creating a link is quick: the ranking is stored at once (status
``rendering``) and a worker job draws the charts in a child process with a
hard deadline. The token is 32 random bytes, url-safe; only its SHA-256 is
stored, so it is shown once, when the link is made.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.agency import core, logos
from pycaret_server.agency.core import Brand
from pycaret_server.api.project_access import require_run_role
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    AgencyProfile,
    Client,
    Project,
    RunShare,
    RunShareImage,
    User,
    Workspace,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import client_ip, enforce_limit
from pycaret_server.sharing import jobs, page, snapshot
from pycaret_server.sharing.charts import ranked_trials

log = logging.getLogger(__name__)

router = APIRouter(tags=["Sharing"])
#: Mounted without a prefix: the HTML page and its images live under ``/s``.
pages_router = APIRouter(tags=["Public"], include_in_schema=False)

TOKEN_BYTES = 32
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
SETTING_KEY = "public_sharing_enabled"


# ----------------------------------------------------------------- helpers


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def _utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def sharing_enabled(ws: Workspace | None) -> bool:
    """Public sharing is on unless a workspace admin turned it off."""
    if ws is None:
        return False
    return (ws.config or {}).get(SETTING_KEY, True) is not False


def is_live(share: RunShare, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    exp = _utc(share.expires_at)
    return share.revoked_at is None and (exp is None or exp > now)


def public_base_url() -> str | None:
    """The configured public origin (links and previews never use the request's Host)."""
    base = get_settings().public_base_url
    return base.rstrip("/") if base else None


def _row(share: RunShare, *, with_run: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": share.id,
        "created_at": _utc(share.created_at).isoformat() if share.created_at else None,
        "created_by": share.created_by,
        "expires_at": _utc(share.expires_at).isoformat() if share.expires_at else None,
        "show_column_names": share.show_column_names,
        "show_dataset_name": share.show_dataset_name,
        "show_class_labels": share.show_class_labels,
        "include_all_models": share.include_all_models,
        "status": share.status,
        "charts": share.image_count,
        "pipeline_name": (share.payload or {}).get("pipeline_name"),
    }
    if with_run:
        out["run_id"] = share.run_id
    return out


# --------------------------------------------------------------- schemas


class ShareOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    show_column_names: bool = True
    show_dataset_name: bool = False
    #: Class labels (the target's values) in the confusion matrix and curves.
    show_class_labels: bool = False
    include_all_models: bool = False


class ShareCreate(ShareOptions):
    #: 7, 30 or 90 days, or ``null`` for a link that never expires.
    expires_in_days: Literal[7, 30, 90] | None = 30


class ShareCreated(BaseModel):
    id: str
    token: str
    path: str
    url: str
    status: str
    expires_at: str | None
    show_column_names: bool
    show_dataset_name: bool
    show_class_labels: bool
    include_all_models: bool


class SharingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    public_sharing_enabled: bool


# --------------------------------------------------------- authenticated


def _workspace_of(db: Session, project: Project) -> Workspace:
    ws = db.get(Workspace, project.workspace_id)
    if ws is None:  # a project always has one; defensive
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "run not found")
    return ws


def _require_ready(ws: Workspace) -> None:
    if not sharing_enabled(ws):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "public_sharing_disabled",
            "public sharing is turned off for this workspace",
        )
    if public_base_url() is None:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "public_sharing_unavailable",
            "public links are not available: the server has no public address configured",
        )


def _plan_for(
    db: Session, run: Any, experiment: Any, ws: Workspace, opts: ShareOptions
) -> tuple[list[Any], dict[str, Any], list[tuple[int, str]]]:
    trials = ranked_trials(db, run.id)
    if not trials:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "share_run_has_no_results",
            "this run has no finished models to share yet",
        )
    payload = snapshot.build_payload(
        db,
        run,
        experiment,
        trials,
        workspace_id=ws.id,
        show_column_names=opts.show_column_names,
        show_dataset_name=opts.show_dataset_name,
    )
    plan = snapshot.chart_plan(
        payload["task"],
        payload["ranking"],
        show_column_names=opts.show_column_names,
        include_all_models=opts.include_all_models,
    )
    return trials, payload, plan


@router.post(
    "/runs/{run_id}/shares/preview",
    summary="What a public link made with these options would show",
)
def preview_share(
    run_id: str,
    body: ShareOptions,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Nothing is created. Lists the sections, charts, names and options that would be public."""
    run, experiment, project = require_run_role(db, user, run_id, "editor")
    ws = _workspace_of(db, project)
    _require_ready(ws)
    _trials, payload, plan = _plan_for(db, run, experiment, ws, body)
    return snapshot.preview(
        payload,
        plan,
        show_column_names=body.show_column_names,
        show_dataset_name=body.show_dataset_name,
        show_class_labels=body.show_class_labels,
    )


@router.post(
    "/runs/{run_id}/shares",
    response_model=ShareCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a public read-only link to a run's results",
    responses={
        403: {"description": "Not an editor of the project, or public sharing is turned off."},
        409: {"description": "Run not finished, or too many active links."},
        429: {"description": "Too many links created recently, or one is still being prepared."},
    },
)
def create_share(
    run_id: str,
    body: ShareCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ShareCreated:
    """Freeze the run's ranking behind a secret link; the charts follow within a minute.

    Needs the editor role on the project and a browser session (API keys are
    refused). The response holds the link's token once; it is not stored and
    cannot be shown again. The link works without signing in until it expires
    or is revoked, as long as its creator stays in the workspace.
    """
    settings = get_settings()
    run, experiment, project = require_run_role(db, user, run_id, "editor")
    ws = _workspace_of(db, project)
    _require_ready(ws)
    enforce_limit(
        request,
        "share:create",
        str(user.id),
        settings.rate_limit_share_create,
        settings.rate_limit_share_create_window_seconds,
    )
    enforce_limit(
        request, "share:create:ws", ws.id, settings.rate_limit_share_create_workspace_day, 86400
    )
    jobs.lock_admission(db)  # held until the new share is committed
    jobs.revoke_orphans(db, ws.id)  # links of people who left do not use up the cap
    if jobs.count_active(db, ws.id) >= settings.share_max_active_per_workspace:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "share_limit_reached",
            f"this workspace has {settings.share_max_active_per_workspace} active public links; "
            "revoke one to create another",
            max=settings.share_max_active_per_workspace,
        )
    jobs.admit_render(db, ws.id)
    _trials, payload, _plan = _plan_for(db, run, experiment, ws, body)
    snapshot.validate_payload(payload)

    token = new_token()
    now = datetime.now(UTC)
    share = RunShare(
        workspace_id=ws.id,
        run_id=run.id,
        created_by=user.id,
        token_hash=hash_token(token),
        show_column_names=body.show_column_names,
        show_dataset_name=body.show_dataset_name,
        show_class_labels=body.show_class_labels,
        include_all_models=body.include_all_models,
        status="rendering",
        expires_at=now + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
        payload=payload,
    )
    db.add(share)
    db.flush()
    job = jobs.new_job(db, share.id)
    db.commit()
    share_id, job_id = share.id, job.id
    expires = _utc(share.expires_at)
    db.close()  # nothing below waits on the database
    jobs.submit(share_id, job_id)
    return ShareCreated(
        id=share_id,
        token=token,
        path=f"/s/{token}",
        url=f"{public_base_url()}/s/{token}",
        status="rendering",
        expires_at=expires.isoformat() if expires else None,
        show_column_names=body.show_column_names,
        show_dataset_name=body.show_dataset_name,
        show_class_labels=body.show_class_labels,
        include_all_models=body.include_all_models,
    )


@router.get("/runs/{run_id}/shares", summary="Active public links of a run")
def list_run_shares(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Links that still work. The secret part is never returned again."""
    run, _e, project = require_run_role(db, user, run_id, "viewer")
    ws = _workspace_of(db, project)
    rows = db.scalars(
        select(RunShare)
        .where(RunShare.run_id == run.id, *jobs.active_filter())
        .order_by(RunShare.created_at.desc())
    ).all()
    return {"sharing_enabled": sharing_enabled(ws), "items": [_row(s) for s in rows]}


@router.delete(
    "/shares/{share_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Turn a public link off",
)
def revoke_share(
    share_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """The link stops working at once (cached copies may live a minute longer).

    Allowed for a workspace admin, or for the person who made it while they
    still edit the project. Its images are deleted.
    """
    share = db.get(RunShare, share_id)
    if share is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "share_not_found", "link not found")
    m = _require_access(user, db, share.workspace_id)  # 403 for non-members
    is_admin = bool(user.is_superuser) or (m is not None and m.role in ADMIN_ROLES)
    if not is_admin:
        if share.created_by != user.id:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "share_revoke_not_allowed",
                "only the person who made this link or a workspace admin can turn it off",
            )
        require_run_role(db, user, share.run_id, "editor")
    jobs.revoke_shares(db, [RunShare.id == share.id], user.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/workspaces/{workspace_id}/shares", summary="Active public links of a workspace")
def list_workspace_shares(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Every working link in the workspace (workspace admins)."""
    _require_admin(user, db, workspace_id)
    ws = db.get(Workspace, workspace_id)
    rows = db.scalars(
        select(RunShare)
        .where(RunShare.workspace_id == workspace_id, *jobs.active_filter())
        .order_by(RunShare.created_at.desc())
    ).all()
    return {
        "sharing_enabled": sharing_enabled(ws),
        "max_active": get_settings().share_max_active_per_workspace,
        "items": [_row(s, with_run=True) for s in rows],
    }


@router.get(
    "/workspaces/{workspace_id}/share-settings",
    response_model=SharingSettings,
    summary="Is public sharing on for this workspace",
)
def get_sharing_settings(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> SharingSettings:
    _require_access(user, db, workspace_id)
    return SharingSettings(public_sharing_enabled=sharing_enabled(db.get(Workspace, workspace_id)))


@router.put(
    "/workspaces/{workspace_id}/share-settings",
    response_model=SharingSettings,
    summary="Turn public sharing on or off (workspace admins)",
)
def put_sharing_settings(
    workspace_id: str,
    body: SharingSettings,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> SharingSettings:
    """Off: no new links, and every existing link is revoked for good (turning it back on does not revive them)."""
    _require_admin(user, db, workspace_id)
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    cfg = dict(ws.config or {})
    cfg[SETTING_KEY] = body.public_sharing_enabled
    ws.config = cfg
    if not body.public_sharing_enabled:
        jobs.revoke_shares(db, [RunShare.workspace_id == workspace_id], user.id)
        # Public prediction forms are public links too: off for good.
        from pycaret_server.db import PublicForm

        db.execute(
            update(PublicForm).where(PublicForm.workspace_id == workspace_id).values(enabled=False)
        )
    db.commit()
    return body


# ------------------------------------------------------------------ public


def _creator_still_in(db: Session, share: RunShare) -> bool:
    """A link lives only while the person who made it is active in the workspace."""
    if not share.created_by:
        return False
    creator = db.get(User, share.created_by)
    if creator is None or not creator.is_active:
        return False
    if creator.is_superuser:
        return True
    member = db.scalar(
        select(WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == share.workspace_id,
            WorkspaceMember.user_id == creator.id,
        )
    )
    return member is not None


def find_live_share(db: Session, token: str) -> RunShare | None:
    """The share for ``token`` when it works.

    Not revoked, not expired, sharing on in its workspace, its creator still
    in that workspace, and the server knows its public address.
    """
    if public_base_url() is None or not TOKEN_RE.match(token):
        return None
    share = db.scalar(select(RunShare).where(RunShare.token_hash == hash_token(token)))
    if share is None or not is_live(share):
        return None
    if not sharing_enabled(db.get(Workspace, share.workspace_id)):
        return None
    if not _creator_still_in(db, share):
        return None
    return share


def _view_guard(request: Request, *, image: bool = False) -> str:
    """Per-address limit of the public routes (a page counts once, an image on its own scale)."""
    s = get_settings()
    ip = client_ip(request, s)
    if image:
        enforce_limit(
            request, "share:img", ip, s.rate_limit_share_img_ip, s.rate_limit_share_view_window_seconds
        )
    else:
        enforce_limit(
            request,
            "share:view",
            ip,
            s.rate_limit_share_view_ip,
            s.rate_limit_share_view_window_seconds,
        )
    return ip


def _miss(request: Request, ip: str) -> None:
    """Count a request for an unknown link; raises 429 once an address misses too often.

    Only addresses that keep missing are blocked: valid viewers behind the same
    address are not.
    """
    s = get_settings()
    enforce_limit(
        request, "share:miss", ip, s.rate_limit_share_miss_ip, s.rate_limit_share_miss_window_seconds
    )


def public_headers(*, cache: bool) -> dict[str, str]:
    seconds = get_settings().share_cache_seconds
    return {
        "X-Robots-Tag": "noindex, nofollow, noarchive",
        "Content-Security-Policy": page.CSP,
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
        "Cache-Control": f"public, max-age={seconds}" if cache and seconds else "no-store",
    }


def _not_found_json() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"detail": "link not found", "code": "share_not_found", "params": {}},
        headers=public_headers(cache=False),
    )


@router.get(
    "/public/shares/{token}",
    summary="A shared snapshot (public, no authentication)",
    responses={404: {"description": "Unknown, revoked or expired link."}},
)
def public_share_json(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """The frozen snapshot of a shared run as JSON. Same data as the page."""
    ip = _view_guard(request)
    share = find_live_share(db, token)
    if share is None:
        _miss(request, ip)
        return _not_found_json()
    body = {
        "snapshot": share.payload,
        "status": share.status,
        "shared_at": _utc(share.created_at).date().isoformat() if share.created_at else None,
        "expires_at": _utc(share.expires_at).isoformat() if share.expires_at else None,
        "images": share.image_count,
    }
    brand = _brand_of(db, share)
    if brand is not None:  # agency mode: whose report this is (white label)
        body["brand"] = brand.public()
    return JSONResponse(
        body,
        headers={
            **public_headers(cache=share.status != "rendering"),
            "Vary": "Accept-Language",
        },
    )


@pages_router.get("/s/{token}", response_class=HTMLResponse)
def public_share_page(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    ip = _view_guard(request)
    chosen = page.pick_lang(lang, request.headers.get("accept-language"))
    share = find_live_share(db, token)
    if share is None:
        _miss(request, ip)
        return HTMLResponse(
            page.render_gone(chosen), status_code=404, headers=public_headers(cache=False)
        )
    base = public_base_url() or ""
    exp = _utc(share.expires_at)
    brand = _brand_of(db, share)
    html = page.render_page(
        share.payload,
        lang=chosen,
        token=token,
        shared_on=_utc(share.created_at).date().isoformat() if share.created_at else "",
        expires_on=exp.date().isoformat() if exp else None,
        signup_url=f"{base}/signup",
        base_url=base,
        n_images=share.image_count,
        status=share.status,
        brand=brand,
        logo_url=f"/s/{token}/brand/logo?v={brand.logo_version}"
        if brand and brand.logo_version
        else None,
        agency_logo_url=f"/s/{token}/brand/agency-logo?v={brand.agency_logo_version}"
        if brand and brand.prepared_by and brand.agency_logo_version
        else None,
    )
    headers = {**public_headers(cache=share.status != "rendering"), "Vary": "Accept-Language"}
    headers["Content-Security-Policy"] = page.csp_of(brand)
    return HTMLResponse(html, headers=headers)


def _brand_of(db: Session, share: RunShare) -> Brand | None:
    """The client's brand for the run's project (agency mode, Team plan), resolved at view time."""
    return core.brand_for_project(db, core.project_of_run(db, share.run_id))


@pages_router.get("/s/{token}/brand/logo")
def public_share_brand_logo(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    """The client's logo on a branded share page (cached by version)."""
    ip = _view_guard(request, image=True)
    share = find_live_share(db, token)
    brand = _brand_of(db, share) if share is not None else None
    if brand is None or brand.logo_version is None:
        _miss(request, ip)
        return Response(status_code=404, headers=public_headers(cache=False))
    blob = db.scalar(select(Client.logo).where(Client.id == brand.client_id))
    return logos.logo_response(
        request, blob, brand.logo_version, "image/png", v, public_headers(cache=False)
    )


@pages_router.get("/s/{token}/brand/agency-logo")
def public_share_agency_logo(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    """The agency's logo ("prepared by") on a branded share page."""
    ip = _view_guard(request, image=True)
    share = find_live_share(db, token)
    brand = _brand_of(db, share) if share is not None else None
    if brand is None or not brand.prepared_by or brand.agency_logo_version is None:
        _miss(request, ip)
        return Response(status_code=404, headers=public_headers(cache=False))
    ws_id = share.workspace_id
    blob = db.scalar(select(AgencyProfile.logo).where(AgencyProfile.workspace_id == ws_id))
    return logos.logo_response(
        request, blob, brand.agency_logo_version, "image/png", v, public_headers(cache=False)
    )


@pages_router.get("/s/{token}/chart/{position}.png")
def public_share_chart(
    token: str, position: int, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    ip = _view_guard(request, image=True)
    share = find_live_share(db, token)
    img = None
    if share is not None:
        img = db.scalar(
            select(RunShareImage).where(
                RunShareImage.share_id == share.id, RunShareImage.position == position
            )
        )
    if img is None:
        _miss(request, ip)
        return Response(status_code=404, headers=public_headers(cache=False))
    return Response(img.png, media_type="image/png", headers=public_headers(cache=True))
