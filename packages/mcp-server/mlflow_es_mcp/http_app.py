"""Streamable HTTP transport as a mountable ASGI app.

The app is stateless (no MCP session affinity), answers in plain JSON, and
requires ``Authorization: Bearer <API key>`` on every request. The credential
is forwarded to the platform per tool call and never stored, so one process
can serve every customer and restarts lose nothing.

Embedding in another ASGI app: a parent does not run a child app's lifespan,
so the parent must enter :func:`lifespan` (it starts the MCP session
manager's task group). Add it as a plain route rather than a ``Mount`` so the
exact URL ``/mcp`` answers instead of redirecting to ``/mcp/``::

    mcp_app = create_http_app(config, path="/mcp")
    parent.router.add_route("/mcp", mcp_app)
    # in the parent's lifespan:
    async with lifespan(mcp_app):
        yield
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from typing import Any

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.types import ASGIApp, Receive, Scope, Send

from mlflow_es_mcp.server import ServerConfig, bearer_from_headers, build_server

ENV_ALLOWED_HOSTS = "MLFLOW_ES_MCP_ALLOWED_HOSTS"
ENV_ALLOWED_ORIGINS = "MLFLOW_ES_MCP_ALLOWED_ORIGINS"

LOOPBACK_HOSTS = ("127.0.0.1", "127.0.0.1:*", "localhost", "localhost:*", "[::1]", "[::1]:*")
LOOPBACK_ORIGINS = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")


class BearerRequired:
    """Reject requests without a bearer credential before MCP parses them.

    A clean ``401`` with ``WWW-Authenticate`` lets MCP clients prompt for a key
    instead of surfacing a tool error on the first call. Validity is still
    decided by the platform API on each tool call.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if bearer_from_headers(headers) is None:
            body = json.dumps(
                {
                    "error": "unauthorized",
                    "detail": "send 'Authorization: Bearer <mymlflow.com API key>'",
                }
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"www-authenticate", b'Bearer realm="mymlflow.com"'),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def _csv_env(name: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


def create_http_app(
    config: ServerConfig | None = None,
    *,
    path: str = "/mcp",
    allowed_hosts: Sequence[str] | None = None,
    allowed_origins: Sequence[str] | None = None,
    **server_kwargs: Any,
) -> Starlette:
    """Build the Streamable HTTP MCP app.

    Parameters
    ----------
    config
        Platform URL / prefix / key header (``MLFLOW_ES_*`` env by default).
        Never taken from the request, so a caller cannot redirect the server's
        outbound calls (and the credential) elsewhere.
    path
        Route of the MCP endpoint inside this app (keep the parent's route path
        when embedding).
    allowed_hosts, allowed_origins
        ``Host`` / ``Origin`` values accepted in addition to loopback
        (``MLFLOW_ES_MCP_ALLOWED_HOSTS`` / ``..._ORIGINS``, comma-separated;
        ``name:*`` matches any port). Validation is always on: a request whose
        ``Host`` is not listed gets 421 and a browser ``Origin`` that is not
        listed gets 403. Requests without ``Origin`` (every non-browser MCP
        client) are accepted. Behind a proxy, list the public host name.
    """
    hosts = list(allowed_hosts) if allowed_hosts is not None else _csv_env(ENV_ALLOWED_HOSTS)
    origins = (
        list(allowed_origins) if allowed_origins is not None else _csv_env(ENV_ALLOWED_ORIGINS)
    )
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[*LOOPBACK_HOSTS, *hosts],
        allowed_origins=[*LOOPBACK_ORIGINS, *origins],
    )
    server = build_server(config, mode="http", **server_kwargs)
    app = server.streamable_http_app(
        streamable_http_path=path,
        stateless_http=True,
        json_response=True,
        transport_security=security,
        # Ignored once transport_security is given; kept non-loopback so the
        # SDK never substitutes its own localhost-only policy.
        host="0.0.0.0",
    )
    app.add_middleware(BearerRequired)
    return app


def lifespan(app: Starlette) -> AbstractAsyncContextManager[Any]:
    """The MCP app's lifespan context, for parents that mount it."""
    return app.router.lifespan_context(app)
