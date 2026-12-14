"""Call an ASGI app in the same process as if the original caller had.

Used when the MCP server is embedded in the platform API (``/mcp``). Making
the SDK's REST calls over loopback HTTP would show every MCP user to the API
as ``127.0.0.1``: per-IP rate limits would bucket all customers together and
the audit log would lose the caller's address. Instead each request is
handed straight to the API's ASGI app with the *outer* request's socket peer
as ``scope["client"]`` and its proxy headers (``X-Forwarded-For`` and
friends) copied over, so the API's own client-IP logic (including
``PYCARET_TRUST_FORWARDED_FOR``) sees exactly what it would see for a direct
REST call. No header is invented and nothing new needs to be trusted: the
values are the ones the edge proxy already set on the outer request.

The SDK is synchronous and tools run in worker threads, so the async ASGI
call is scheduled back onto the server's event loop with
``anyio.from_thread.run``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import anyio.from_thread
import httpx

#: Proxy headers copied from the outer request (lower-case).
FORWARDED_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-host",
    "x-real-ip",
    "forwarded",
)


class InProcessASGITransport(httpx.BaseTransport):
    """Synchronous httpx transport that dispatches into an ASGI app.

    Parameters
    ----------
    app
        The ASGI application (the platform API).
    client
        ``(host, port)`` reported as the request's socket peer.
    forwarded_headers
        Headers added to every request (the outer request's proxy headers).
    """

    def __init__(
        self,
        app: Any,
        *,
        client: tuple[str, int] = ("127.0.0.1", 0),
        forwarded_headers: Mapping[str, str] | None = None,
    ) -> None:
        self.app = app
        self.client = client
        self.forwarded_headers = dict(forwarded_headers or {})

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        body = request.read()
        headers = [
            (k, v) for k, v in request.headers.multi_items() if k.lower() not in FORWARDED_HEADERS
        ] + list(self.forwarded_headers.items())

        async def dispatch() -> tuple[int, list[tuple[str, str]], bytes]:
            transport = httpx.ASGITransport(app=self.app, client=self.client)
            inner = httpx.Request(request.method, request.url, headers=headers, content=body)
            response = await transport.handle_async_request(inner)
            content = await response.aread()
            await response.aclose()
            return response.status_code, response.headers.multi_items(), content

        status, response_headers, content = anyio.from_thread.run(dispatch)
        return httpx.Response(status, headers=response_headers, content=content, request=request)


def in_process_transport_factory(app: Any) -> Callable[[Any], httpx.BaseTransport]:
    """Build per-tool-call transports that carry the MCP caller's address.

    The returned callable takes the tool's MCP ``Context`` and reads the
    underlying Starlette request from it.
    """

    def factory(ctx: Any) -> httpx.BaseTransport:
        outer = getattr(getattr(ctx, "request_context", None), "request", None)
        peer = getattr(outer, "client", None)
        client = (peer.host, peer.port) if peer else ("127.0.0.1", 0)
        headers = getattr(outer, "headers", None) or {}
        forwarded = {h: headers[h] for h in FORWARDED_HEADERS if h in headers}
        return InProcessASGITransport(app, client=client, forwarded_headers=forwarded)

    return factory
