"""Make request text storable before any route sees it.

Postgres (and UTF-8) cannot hold everything JSON can spell. Three things reach
us from real clients and used to surface as a 500 deep inside a route, or worse
as a row that could never be rendered again:

* a NUL character (an escaped one in JSON, ``%00`` in a URL): Postgres refuses it
  in any text value. The request is refused with a coded 422;
* half of an emoji (a lone surrogate, e.g. a UI that cut a string in the middle
  of one): replaced by U+FFFD, the standard replacement character;
* ``NaN`` / ``Infinity`` / ``1e999`` (Python's ``json.dumps`` of a DataFrame
  with gaps): not JSON. Read as ``null``, which is what they mean in a data row
  and what every other client sends.

Pure ASGI; a JSON body is only re-encoded when a cheap byte scan finds one of
those. Payment webhooks are left alone (their signature covers the raw bytes).
"""

from __future__ import annotations

import json
import math
import re
from typing import Any
from urllib.parse import unquote_to_bytes

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_SUSPECT = re.compile(rb"\\u0000|\\u[dD][89a-fA-F]|NaN|Infinity|[eE]\+?\d{3,}")
# JSON bodies up to this size are scanned (and repaired) in memory; bigger
# ones are passed through untouched, never buffered whole.
_SCAN_CAP = 4 * 1024 * 1024
# Files logged from code are stored byte for byte, whatever their content type.
_RAW_FILE = re.compile(r"^/api/v1/tracking/runs/[^/]+/files/.+$")
# Image predictions carry base64 photos (up to 40 MB): nothing in them needs repairing and
# they must not be buffered here before the route's own admission and size checks.
_IMAGE_BODY = re.compile(r"^/api/v1/(deployments/[^/]+|inference/[^/]+/[^/]+)/predict-image/?$")
_WEBHOOK = re.compile(
    r"^/api/v1/(billing/(stripe|onvo)/webhook|public/(forms|shares)/[^/]+/predict)/?$"
)


class _HasNul(ValueError):
    """The body holds a NUL character."""


def _clean_text(s: str) -> str:
    if "\x00" in s:
        raise _HasNul
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return s.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return s


def clean_json(value: Any) -> Any:
    """``value`` (parsed JSON) with storable text and finite numbers.

    Raises ``ValueError`` for a NUL character.
    """
    if isinstance(value, str):
        return _clean_text(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    if isinstance(value, dict):
        return {_clean_text(k): clean_json(v) for k, v in value.items()}
    return value


def clean_body(body: bytes) -> bytes:
    """The JSON ``body`` with unstorable text repaired (same bytes when clean).

    Raises ``ValueError`` for a NUL character. A body that is not JSON is
    returned as it is: the route answers that itself.
    """
    if not _SUSPECT.search(body):
        return body
    try:
        parsed = json.loads(body)
    except (ValueError, RecursionError):
        return body
    try:
        return json.dumps(clean_json(parsed)).encode("ascii")
    except RecursionError:
        return body


class RequestHygieneMiddleware:
    """Refuse NUL in the URL, repair or refuse unstorable JSON bodies."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw_url = scope.get("raw_path", b"") + b"?" + scope.get("query_string", b"")
        if b"%00" in raw_url and b"\x00" in unquote_to_bytes(raw_url):
            await self._refuse(scope, receive, send)
            return
        content_type = next(
            (v for k, v in scope["headers"] if k == b"content-type"), b""
        ).lower()  # fmt: skip
        path = scope["path"]
        if (
            b"json" not in content_type
            or _WEBHOOK.match(path)
            or _RAW_FILE.match(path)
            or _IMAGE_BODY.match(path)
        ):
            await self.app(scope, receive, send)
            return

        try:
            declared = int(next((v for k, v in scope["headers"] if k == b"content-length"), b""))
        except ValueError:
            declared = None
        if declared is not None and declared > _SCAN_CAP:
            await self.app(scope, receive, send)
            return

        messages: list[Message] = []
        chunks: list[bytes] = []
        total = 0
        complete = False
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            messages.append(message)
            chunk = message.get("body", b"")
            chunks.append(chunk)
            total += len(chunk)
            if not message.get("more_body", False):
                complete = True
                break
            if total > _SCAN_CAP:
                break
        if not complete:
            # Too big to scan: replay what was read, stream the rest untouched.
            pending = list(messages)

            async def passthrough() -> Message:
                return pending.pop(0) if pending else await receive()

            await self.app(scope, passthrough, send)
            return
        try:
            body = clean_body(b"".join(chunks))
        except _HasNul:
            await self._refuse(scope, receive, send)
            return
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send) -> None:
        from pycaret_server.errors import ApiError, api_error_handler

        response = await api_error_handler(
            Request(scope),
            ApiError(
                422,
                "text_has_a_nul_character",
                "the text contains a character that cannot be stored (NUL); "
                "remove it and try again",
            ),
        )
        await response(scope, receive, send)
