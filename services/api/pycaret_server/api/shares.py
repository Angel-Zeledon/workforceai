"""Public read-only share links for run results.

Authenticated side (under ``/api/v1``): an editor creates a link from a run's
results, anyone who can see the run lists its links, the creator or a
workspace admin revokes one, a workspace admin turns public sharing off.

Public side (no authentication, no cookies): ``GET /s/{token}`` is the HTML
page, ``GET /s/{token}/chart/{n}.png`` its images and
``GET /api/v1/public/shares/{token}`` the same data as JSON. They read only the
frozen snapshot stored at share time; they never open the dataset, a model or
the user's account. An unknown, revoked or expired token (or a workspace that
turned sharing off) answers the same 404.

The token is 32 random bytes, url-safe; only its SHA-256 is stored, so it is
shown once, when the link is made.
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
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_run_role
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Project,
    RunShare,
    RunShareImage,
    Trial,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import check_limit, client_ip, enforce_limit, record_hit
from pycaret_server.sharing import page, snapshot

log = logging.getLogger(__name__)

router = APIRouter(tags=["Sharing"])
#: Mounted without a prefix: the HTML page and its images live under ``/s``.
pages_router = APIRouter(tags=["Public"], include_in_schema=False)

TOKEN_BYTES = 32
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
EXPIRY_DAYS = (7, 30, 90)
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


def _count_active(db: Session, workspace_id: str) -> int:
    rows = db.scalars(
        select(RunShare).where(RunShare.workspace_id == workspace_id, RunShare.revoked_at.is_(None))
    ).all()
    now = datetime.now(UTC)
    return sum(1 for s in rows if is_live(s, now))


def _row(share: RunShare, *, with_run: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": share.id,
        "created_at": _utc(share.created_at).isoformat() if share.created_at else None,
        "created_by": share.created_by,
        "expires_at": _utc(share.expires_at).isoformat() if share.expires_at else None,
        "show_column_names": share.show_column_names,
        "show_dataset_name": share.show_dataset_name,
        "include_all_models": share.include_all_models,
        "pipeline_name": (share.payload or {}).get("pipeline_name"),
    }
    if with_run:
        out["run_id"] = share.run_id
    return out


# --------------------------------------------------------------- schemas


class ShareCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    show_column_names: bool = True
    show_dataset_name: bool = False
    include_all_models: bool = False
    #: 7, 30 or 90 days, or ``null`` for a link that never expires.
    expires_in_days: Literal[7, 30, 90] | None = 30


class ShareCreated(BaseModel):
    id: str
    token: str
    path: str
    expires_at: str | None
    show_column_names: bool
    show_dataset_name: bool
    include_all_models: bool
    charts: int


class SharingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    public_sharing_enabled: bool


# --------------------------------------------------------- authenticated


def _workspace_of(db: Session, project: Project) -> Workspace:
    ws = db.get(Workspace, project.workspace_id)
    if ws is None:  # a project always has one; defensive
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "run not found")
    return ws


@router.post(
    "/runs/{run_id}/shares",
    response_model=ShareCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a public read-only link to a run's results",
    responses={
        403: {"description": "Not an editor of the project, or public sharing is turned off."},
        409: {"description": "Run not finished, or too many active links."},
        429: {"description": "Too many links created recently."},
    },
)
def create_share(
    run_id: str,
    body: ShareCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ShareCreated:
    """Freeze the run's results (ranking, steps, main charts) behind a secret link.

    Needs the editor role on the project. The response holds the link's token
    once; it is not stored and cannot be shown again. The link works without
    signing in until it expires or is revoked.
    """
    settings = get_settings()
    run, experiment, project = require_run_role(db, user, run_id, "editor")
    ws = _workspace_of(db, project)
    if not sharing_enabled(ws):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "public_sharing_disabled",
            "public sharing is turned off for this workspace",
        )
    enforce_limit(
        request,
        "share:create",
        str(user.id),
        settings.rate_limit_share_create,
        settings.rate_limit_share_create_window_seconds,
    )
    if _count_active(db, ws.id) >= settings.share_max_active_per_workspace:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "share_limit_reached",
            f"this workspace has {settings.share_max_active_per_workspace} active public links; revoke one to create another",
            max=settings.share_max_active_per_workspace,
        )
    trials = _ranked_trials(db, run.id)
    if not trials:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "share_run_has_no_results",
            "this run has no finished models to share yet",
        )

    from pycaret_server.api.plots import load_run_frame
    from pycaret_server.sharing import charts

    frame = None
    try:
        frame = load_run_frame(run, db)
    except Exception:  # noqa: BLE001 - the snapshot is still useful without the shape
        log.warning("share: dataset load failed", exc_info=True)
    payload = snapshot.build_payload(
        db,
        run,
        experiment,
        trials,
        frame,
        workspace_id=ws.id,
        show_column_names=body.show_column_names,
        show_dataset_name=body.show_dataset_name,
    )
    plan = snapshot.chart_plan(
        payload["task"],
        payload["ranking"],
        show_column_names=body.show_column_names,
        include_all_models=body.include_all_models,
    )
    rendered = charts.render_all(
        plan,
        trials,
        task=payload["task"],
        frame=frame,
        target=snapshot.target_of(run.snapshot or {}),
        snap=run.snapshot or {},
        budget_seconds=settings.share_render_budget_seconds,
    )
    payload["charts"] = [
        {"position": pos, "kind": kind, "model": idx} for pos, (idx, kind, _png) in enumerate(rendered)
    ]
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
        include_all_models=body.include_all_models,
        expires_at=now + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
        payload=payload,
    )
    db.add(share)
    db.flush()
    for pos, (_idx, _kind, png) in enumerate(rendered):
        db.add(RunShareImage(share_id=share.id, position=pos, png=png))
    db.commit()
    return ShareCreated(
        id=share.id,
        token=token,
        path=f"/s/{token}",
        expires_at=_utc(share.expires_at).isoformat() if share.expires_at else None,
        show_column_names=share.show_column_names,
        show_dataset_name=share.show_dataset_name,
        include_all_models=share.include_all_models,
        charts=len(rendered),
    )


def _ranked_trials(db: Session, run_id: str) -> list[Trial]:
    """Succeeded trials of the run, best first (baseline included, last of the ranked)."""
    rows = db.scalars(
        select(Trial)
        .where(Trial.run_id == run_id, Trial.status == "succeeded")
        .order_by(Trial.rank.asc().nulls_last(), Trial.created_at.asc())
    ).all()
    rows.sort(key=lambda t: (t.is_baseline, t.rank is None))
    return list(rows)


@router.get(
    "/runs/{run_id}/shares",
    summary="Active public links of a run",
)
def list_run_shares(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Links that still work. The secret part is never returned again."""
    run, _e, project = require_run_role(db, user, run_id, "viewer")
    ws = _workspace_of(db, project)
    rows = db.scalars(
        select(RunShare)
        .where(RunShare.run_id == run.id, RunShare.revoked_at.is_(None))
        .order_by(RunShare.created_at.desc())
    ).all()
    now = datetime.now(UTC)
    return {
        "sharing_enabled": sharing_enabled(ws),
        "items": [_row(s) for s in rows if is_live(s, now)],
    }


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
    still edit the project.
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
    if share.revoked_at is None:
        share.revoked_at = datetime.now(UTC)
        share.revoked_by = user.id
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
        .where(RunShare.workspace_id == workspace_id, RunShare.revoked_at.is_(None))
        .order_by(RunShare.created_at.desc())
    ).all()
    now = datetime.now(UTC)
    return {
        "sharing_enabled": sharing_enabled(ws),
        "max_active": get_settings().share_max_active_per_workspace,
        "items": [_row(s, with_run=True) for s in rows if is_live(s, now)],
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
    """Off: no new links, and existing links stop answering (they come back if it is turned on)."""
    _require_admin(user, db, workspace_id)
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    cfg = dict(ws.config or {})
    cfg[SETTING_KEY] = body.public_sharing_enabled
    ws.config = cfg
    db.commit()
    return body


# ------------------------------------------------------------------ public


def find_live_share(db: Session, token: str) -> RunShare | None:
    """The share for ``token`` when it works (not revoked, not expired, sharing on)."""
    if not TOKEN_RE.match(token):
        return None
    share = db.scalar(select(RunShare).where(RunShare.token_hash == hash_token(token)))
    if share is None or not is_live(share):
        return None
    if not sharing_enabled(db.get(Workspace, share.workspace_id)):
        return None
    return share


def _guard(request: Request) -> str:
    """Per-address limits for the public routes; returns the address key."""
    s = get_settings()
    ip = client_ip(request, s)
    enforce_limit(
        request, "share:view", ip, s.rate_limit_share_view_ip, s.rate_limit_share_view_window_seconds
    )
    check_limit(
        request, "share:miss", ip, s.rate_limit_share_miss_ip, s.rate_limit_share_miss_window_seconds
    )
    return ip


def _miss(request: Request, ip: str) -> None:
    s = get_settings()
    record_hit(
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
        "Cache-Control": f"public, max-age={seconds}" if cache and seconds else "no-store",
    }


def _not_found_json() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={
            "detail": "link not found",
            "code": "share_not_found",
            "params": {},
        },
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
    ip = _guard(request)
    share = find_live_share(db, token)
    if share is None:
        _miss(request, ip)
        return _not_found_json()
    body = {
        "snapshot": share.payload,
        "shared_at": _utc(share.created_at).date().isoformat() if share.created_at else None,
        "expires_at": _utc(share.expires_at).isoformat() if share.expires_at else None,
        "images": len(share.images),
    }
    return JSONResponse(body, headers={**public_headers(cache=True), "Vary": "Accept-Language"})


def _base_url(request: Request) -> str:
    s = get_settings()
    return (s.public_base_url or str(request.base_url)).rstrip("/")


@pages_router.get("/s/{token}", response_class=HTMLResponse)
def public_share_page(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    ip = _guard(request)
    chosen = page.pick_lang(lang, request.headers.get("accept-language"))
    share = find_live_share(db, token)
    if share is None:
        _miss(request, ip)
        return HTMLResponse(
            page.render_gone(chosen), status_code=404, headers=public_headers(cache=False)
        )
    base = _base_url(request)
    exp = _utc(share.expires_at)
    html = page.render_page(
        share.payload,
        lang=chosen,
        token=token,
        shared_on=_utc(share.created_at).date().isoformat() if share.created_at else "",
        expires_on=exp.date().isoformat() if exp else None,
        signup_url=f"{base}/signup",
        base_url=base,
        n_images=len(share.images),
    )
    return HTMLResponse(
        html, headers={**public_headers(cache=True), "Vary": "Accept-Language"}
    )


@pages_router.get("/s/{token}/chart/{position}.png")
def public_share_chart(
    token: str, position: int, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    ip = _guard(request)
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
