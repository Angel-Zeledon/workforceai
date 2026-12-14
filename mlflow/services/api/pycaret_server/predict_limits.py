"""Body-size cap on the deployment predict routes, enforced before parsing.

``public`` deployments accept anonymous bodies, so the size is bounded while
the body is read: a declared ``Content-Length`` over the cap is refused at
once, and a body without one (chunked) is counted as it streams and refused
the moment it crosses the cap. Bodies within the cap are buffered (at most the
cap) and replayed to the app. Pure ASGI, like ``ingest_limit``; it sits inside
``PredictCorsMiddleware`` so a refusal still carries the CORS headers a
browser needs to read it.
"""

from __future__ import annotations

import re

from fastapi import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError, api_error_handler

_PREDICT = re.compile(
    r"^/api/v1/(deployments/[^/]+|inference/[^/]+/[^/]+)/predict/?$",
)


def is_predict_path(path: str) -> bool:
    return _PREDICT.match(path) is not None


def _too_large(limit: int) -> ApiError:
    mb = max(1, limit // (1024 * 1024))
    return ApiError(
        413,
        "request_body_too_large_max_mb",
        f"request body is too large (max {mb} MB); send fewer rows per call",
        max_mb=mb,
    )


class PredictBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or not is_predict_path(scope["path"])
        ):
            await self.app(scope, receive, send)
            return

        limit = get_settings().predict_max_body_bytes

        async def refuse() -> None:
            resp = await api_error_handler(Request(scope), _too_large(limit))
            await resp(scope, receive, send)

        for name, value in scope["headers"]:
            if name == b"content-length" and value.isdigit() and int(value) > limit:
                await refuse()
                return

        messages: list[Message] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            total += len(message.get("body", b""))
            if total > limit:
                await refuse()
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
