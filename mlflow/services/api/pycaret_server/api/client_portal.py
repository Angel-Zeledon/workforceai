"""The public side of a client view link: ``/c/{token}`` and its JSON twin.

No authentication, no cookies, no CORS. The token is bound to one client: every
read starts from that client's projects, so another client's run, an unassigned
project or another workspace can never be reached; they answer the same 404 as
an unknown, revoked or expired token, a creator who left the workspace, public
sharing turned off, or a plan without agency mode.

Pages are server-rendered HTML with no scripts, under a policy that allows only
the page's own stylesheet and same-origin images.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.agency import core, logos, portal
from pycaret_server.agency.core import Brand
from pycaret_server.agency.pdfbrand import white_label_for_project
from pycaret_server.api.agency import link_is_live
from pycaret_server.api.shares import (
    TOKEN_RE,
    _creator_still_in,
    _miss,
    _utc,
    _view_guard,
    hash_token,
    public_base_url,
    sharing_enabled,
)
from pycaret_server.config import get_settings
from pycaret_server.db import AgencyProfile, Client, ClientLink, Trial, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import client_ip, enforce_limit
from pycaret_server.sharing import page as share_page
from pycaret_server.sharing import snapshot

log = logging.getLogger(__name__)

router = APIRouter(tags=["agency"])
#: Mounted without a prefix: the HTML pages live under ``/c``.
pages_router = APIRouter(tags=["Public"], include_in_schema=False)


# ------------------------------------------------------------------ helpers


def find_live_link(db: Session, token: str) -> tuple[ClientLink, Client, Brand] | None:
    """The link, its client and brand when the token works, else ``None``.

    Live (not revoked, not expired), public sharing on in the workspace, its
    creator still in the workspace, a public address configured, the client
    still there, and a plan that includes agency mode.
    """
    if public_base_url() is None or not TOKEN_RE.match(token):
        return None
    link = db.scalar(select(ClientLink).where(ClientLink.token_hash == hash_token(token)))
    if link is None or not link_is_live(link):
        return None
    if not sharing_enabled(db.get(Workspace, link.workspace_id)):
        return None
    if not _creator_still_in(db, link):  # type: ignore[arg-type] - same two columns as a share
        return None
    client = db.get(Client, link.client_id)
    if client is None or client.workspace_id != link.workspace_id:
        return None
    brand = core.brand_for_client(db, client)
    if brand is None:
        return None
    return link, client, brand


def headers(brand: Brand | None = None, *, cache: bool = False) -> dict[str, str]:
    return {
        "X-Robots-Tag": "noindex, nofollow, noarchive",
        "Content-Security-Policy": portal.csp_of(brand) if brand else share_page.CSP,
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
        "Cache-Control": "private, max-age=60" if cache else "no-store",
        "Vary": "Accept-Language",
    }


def _gone_json() -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"detail": "link not found", "code": "share_not_found", "params": {}},
        headers=headers(),
    )


def _gone_html(lang: str) -> HTMLResponse:
    return HTMLResponse(portal.render_gone(lang), status_code=404, headers=headers())


def _touch(db: Session, link: ClientLink) -> None:
    db.execute(
        update(ClientLink)
        .where(ClientLink.id == link.id)
        .values(view_count=ClientLink.view_count + 1, last_viewed_at=datetime.now(UTC))
    )
    db.commit()


def _urls(token: str, brand: Brand) -> tuple[str | None, str | None]:
    logo = f"/c/{token}/logo?v={brand.logo_version}" if brand.logo_version else None
    agency = (
        f"/c/{token}/agency-logo?v={brand.agency_logo_version}"
        if brand.prepared_by and brand.agency_logo_version
        else None
    )
    return logo, agency


def _open(request: Request, db: Session, token: str):
    """Guard first, then the token; a miss is counted against the address."""
    ip = _view_guard(request)
    found = find_live_link(db, token)
    if found is None:
        _miss(request, ip)
    return found


# --------------------------------------------------------------------- JSON


@router.get(
    "/public/clients/{token}",
    summary="A client's projects, latest results and prediction counts (public link)",
    responses={404: {"description": "Unknown, revoked or expired link."}},
)
def public_client_json(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """What the client page shows, as JSON. Needs no authentication, only the link."""
    found = _open(request, db, token)
    if found is None:
        return _gone_json()
    link, client, brand = found
    _touch(db, link)
    data = portal.overview(db, client)
    return JSONResponse(
        {
            "client": {"name": client.name, **brand.public()},
            "expires_at": _utc(link.expires_at).isoformat() if link.expires_at else None,
            **data,
        },
        headers=headers(brand),
    )


@router.get(
    "/public/clients/{token}/runs/{run_id}",
    summary="The ranking of one run of the client's projects (public link)",
    responses={404: {"description": "Unknown link, or the run is not one of this client's."}},
)
def public_client_run_json(
    token: str, run_id: str, request: Request, db: Annotated[Session, Depends(get_db)]
) -> Response:
    found = _open(request, db, token)
    if found is None:
        return _gone_json()
    _link, client, brand = found
    payload = _run_payload(db, client, run_id)
    if payload is None:
        return _gone_json()
    return JSONResponse({"snapshot": payload[0], "date": payload[1]}, headers=headers(brand))


def _run_payload(db: Session, client: Client, run_id: str) -> tuple[dict[str, Any], str] | None:
    from pycaret_server.sharing.charts import ranked_trials

    hit = portal.run_of_client(db, client, run_id)
    if hit is None:
        return None
    run, experiment, _project = hit
    trials = ranked_trials(db, run.id)
    if not trials:
        return None
    payload = snapshot.build_payload(
        db,
        run,
        experiment,
        trials,
        workspace_id=client.workspace_id,
        show_column_names=False,
        show_dataset_name=False,
    )
    snapshot.validate_payload(payload)
    return payload, run.created_at.date().isoformat() if run.created_at else ""


# --------------------------------------------------------------------- HTML


@pages_router.get("/c/{token}", response_class=HTMLResponse)
def public_client_page(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    chosen = share_page.pick_lang(lang, request.headers.get("accept-language"))
    found = _open(request, db, token)
    if found is None:
        return _gone_html(chosen)
    link, client, brand = found
    _touch(db, link)
    data = portal.overview(db, client)
    logo, agency = _urls(token, brand)
    exp = _utc(link.expires_at)
    html = portal.render_overview(
        data,
        brand=brand,
        lang=chosen,
        token=token,
        expires_on=exp.date().isoformat() if exp else "",
        logo_url=logo,
        agency_logo_url=agency,
    )
    return HTMLResponse(html, headers=headers(brand))


@pages_router.get("/c/{token}/runs/{run_id}", response_class=HTMLResponse)
def public_client_run_page(
    token: str,
    run_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    from pycaret_server.sharing.charts import ranked_trials

    chosen = share_page.pick_lang(lang, request.headers.get("accept-language"))
    found = _open(request, db, token)
    if found is None:
        return _gone_html(chosen)
    link, client, brand = found
    payload = _run_payload(db, client, run_id)
    if payload is None:
        return _gone_html(chosen)
    snap, date = payload
    t = portal.T[chosen]
    best = ranked_trials(db, run_id)[0]
    logo, agency = _urls(token, brand)
    exp = _utc(link.expires_at)
    base = f"/c/{token}"
    actions = (
        f'<p><a class="btn" href="{base}?lang={chosen}">{portal.esc(t["back"])}</a>'
        f'<a class="btn" href="{base}/runs/{portal.esc(run_id)}/trials/{portal.esc(best.id)}/report.pdf?lang={chosen}">'
        f'{portal.esc(t["report"])}</a></p>'
    )
    html = share_page.render_page(
        snap,
        lang=chosen,
        token=token,
        shared_on=date,
        expires_on=exp.date().isoformat() if exp else None,
        signup_url="",
        base_url=public_base_url() or "",
        n_images=0,
        status="portal",
        brand=brand,
        logo_url=logo,
        agency_logo_url=agency,
        base_path=f"{base}/runs/{run_id}",
        actions_html=actions,
    )
    # The share page's stylesheet plus the portal's button styles.
    extra = portal.PORTAL_CSS
    html = html.replace("</style>", f"{extra}</style>", 1)
    head = headers(brand)
    head["Content-Security-Policy"] = portal.csp_of(brand)
    return HTMLResponse(html, headers=head)


@pages_router.get("/c/{token}/runs/{run_id}/trials/{trial_id}/report.pdf")
def public_client_report(
    token: str,
    run_id: str,
    trial_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    lang: str | None = None,
) -> Response:
    """The model report PDF, branded for the client, for a trial of one of the client's runs."""
    from pycaret_server.model_report import facts as report_facts
    from pycaret_server.model_report.text import build

    settings = get_settings()
    chosen = share_page.pick_lang(lang, request.headers.get("accept-language"))
    found = _open(request, db, token)
    if found is None:
        return Response(status_code=404, headers=headers())
    _link, client, _brand = found
    enforce_limit(
        request,
        "client-report",
        client_ip(request, settings),
        settings.rate_limit_model_report,
        settings.rate_limit_model_report_window_seconds,
    )
    hit = portal.run_of_client(db, client, run_id)
    trial = db.get(Trial, trial_id)
    if hit is None or trial is None or trial.run_id != run_id or trial.status != "succeeded":
        return Response(status_code=404, headers=headers())
    run, _experiment, project = hit
    facts = report_facts.gather(run, trial, db, timeout=settings.model_report_timeout_seconds)
    white_label = white_label_for_project(db, project)
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in trial.model_id) or "model"
    db.close()
    pdf = build(facts, chosen, settings.app_name, white_label).render()
    if len(pdf) > 2_000_000:
        raise ApiError(413, "report_too_large", "the report is too large")
    out = headers()
    out["Content-Disposition"] = f'attachment; filename="{stem}_report_{chosen}.pdf"'
    return Response(pdf, media_type="application/pdf", headers=out)


@pages_router.get("/c/{token}/logo")
def public_client_logo(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    found = _open(request, db, token)
    if found is None or found[2].logo_version is None:
        return Response(status_code=404, headers=headers())
    client = found[1]
    blob = db.scalar(select(Client.logo).where(Client.id == client.id))
    return logos.logo_response(request, blob, found[2].logo_version, "image/png", v, headers())


@pages_router.get("/c/{token}/agency-logo")
def public_client_agency_logo(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    v: str | None = None,
) -> Response:
    found = _open(request, db, token)
    if found is None or not found[2].prepared_by or found[2].agency_logo_version is None:
        return Response(status_code=404, headers=headers())
    blob = db.scalar(
        select(AgencyProfile.logo).where(AgencyProfile.workspace_id == found[1].workspace_id)
    )
    return logos.logo_response(
        request, blob, found[2].agency_logo_version, "image/png", v, headers()
    )
