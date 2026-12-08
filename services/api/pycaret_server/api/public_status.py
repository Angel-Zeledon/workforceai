"""Public status page data: ``GET /api/v1/public/status`` and ``.../status/feed.xml`` (no auth)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from pycaret_server import mailer, status_page
from pycaret_server.ratelimit import enforce_limit, client_ip

router = APIRouter(prefix="/public", tags=["Public"])


@router.get("/status", summary="Service status (public)")
def public_status(request: Request, response: Response) -> dict:
    """Overall state, per-component state and 90 days of daily uptime. No internals."""
    enforce_limit(request, "public-status", client_ip(request), 120, 60)
    response.headers["Cache-Control"] = "public, max-age=30"
    return status_page.report()


@router.get("/status/feed.xml", summary="Service status incidents (Atom)")
def public_status_feed(request: Request) -> Response:
    enforce_limit(request, "public-status", client_ip(request), 120, 60)
    return Response(
        status_page.atom_feed(mailer.web_base_url()),
        media_type="application/atom+xml",
        headers={"Cache-Control": "public, max-age=300"},
    )
