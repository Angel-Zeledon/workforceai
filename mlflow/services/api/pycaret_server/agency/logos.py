"""Logos of clients and of the agency: same safety as a public form's logo.

The body is sniffed against its declared type, limited in bytes and pixels,
decoded and drawn again as a small PNG (no metadata, no surprises). SVG is
refused. The error codes are the form logo's, so the clients see one set of
messages for "your logo is wrong".
"""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import Request, status
from fastapi.responses import Response

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError


async def read_logo_body(request: Request) -> tuple[bytes, str]:
    """``(image bytes, declared content type)`` of a logo upload, size-capped while streaming."""
    from pycaret_server.api.public_forms import _read_capped

    cap = get_settings().form_logo_max_bytes
    data = await _read_capped(request, cap)
    if data is None:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "form_logo_too_large",
            f"the logo must be at most {cap // 1000} KB",
            max_kb=cap // 1000,
        )
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return data, ctype


def set_logo(row: Any, data: bytes, ctype: str) -> None:
    """Validate, re-encode and set ``logo`` / ``logo_type`` / ``logo_etag`` on ``row`` (no commit)."""
    from pycaret_server.api.public_forms import _clean_logo

    png = _clean_logo(data, ctype)
    row.logo = png
    row.logo_type = "image/png"
    row.logo_etag = hashlib.sha256(png).hexdigest()[:16]


def clear_logo(row: Any) -> None:
    row.logo = None
    row.logo_type = None
    row.logo_etag = None


def logo_response(
    request: Request,
    blob: bytes | None,
    etag: str | None,
    ctype: str | None,
    v: str | None,
    headers: dict[str, str],
) -> Response:
    """The image with an ETag; ``?v=<etag>`` URLs are cached for a year (the bytes never change)."""
    if blob is None or etag is None:
        return Response(status_code=404, headers=headers)
    tag = f'"{etag}"'
    out = {**headers, "ETag": tag}
    out["Cache-Control"] = (
        "private, max-age=31536000, immutable" if v == etag else "private, no-cache"
    )
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=out)
    return Response(blob, media_type=ctype or "image/png", headers=out)
