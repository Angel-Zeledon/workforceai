"""Pre-auth body-size cap for the external-deployment ingestion endpoints.

Pure ASGI (no ``BaseHTTPMiddleware``) so an oversize body is refused before
anything downstream buffers it, whether or not the caller sent a valid key.
Bodies within the cap are buffered (<= the cap) and replayed to the app, which
also covers chunked uploads that carry no ``Content-Length``.
"""

from __future__ import annotations

import re

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pycaret_server.config import get_settings

_INGEST_RE = re.compile(r"^/api/v1/external-deployments/[^/]+/(predictions|actuals)/?$")


def is_ingest_path(path: str) -> bool:
    """True for the key-authenticated ingestion endpoints."""
    return _INGEST_RE.match(path) is not None


class IngestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not is_ingest_path(scope["path"])
        ):
            await self.app(scope, receive, send)
            return

        limit = get_settings().monitor_ingest_max_body_bytes
        too_large = JSONResponse({"detail": f"body exceeds {limit} bytes"}, status_code=413)
        for name, value in scope["headers"]:
            if name == b"content-length" and value.isdigit() and int(value) > limit:
                await too_large(scope, receive, send)
                return

        messages: list[Message] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            total += len(message.get("body", b""))
            if total > limit:
                await too_large(scope, receive, send)
                return
            messages.append(message)
            if not message.get("more_body", False):
                break

        replay = iter(messages)

        async def replay_receive() -> Message:
            try:
                return next(replay)
            except StopIteration:
                return await receive()

        await self.app(scope, replay_receive, send)
