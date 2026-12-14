"""Public status page data (no auth): JSON and an Atom feed of incidents."""

from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Query, Request, Response

from pycaret_server import mailer, status_page
from pycaret_server.ratelimit import client_ip, enforce_limit

router = APIRouter(prefix="/public", tags=["Public"])


@router.get("/status", summary="Service status (public)")
def public_status(request: Request) -> Response:
    """Overall state, per-component state, latency, 90 days of daily uptime and recent incidents.

    No sign-in, no personal data; cacheable (``ETag`` + ``Cache-Control``).
    """
    enforce_limit(request, "public-status", client_ip(request), 120, 60)
    body = json.dumps(status_page.report(), separators=(",", ":"), sort_keys=True)
    etag = '"' + hashlib.sha1(body.encode()).hexdigest()[:16] + '"'  # noqa: S324 - cache validator
    headers = {"Cache-Control": "public, max-age=30", "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@router.get("/status/feed.xml", summary="Service status incidents (Atom)")
def public_status_feed(request: Request, lang: str = Query("en", pattern="^(en|es)$")) -> Response:
    """Atom feed with one entry per recent incident and its update timeline (``lang`` en or es)."""
    enforce_limit(request, "public-status", client_ip(request), 120, 60)
    return Response(
        status_page.atom_feed(mailer.web_base_url(), lang),
        media_type="application/atom+xml",
        headers={"Cache-Control": "public, max-age=300"},
    )
