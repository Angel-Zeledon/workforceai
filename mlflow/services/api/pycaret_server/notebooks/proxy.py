"""Upstream access for the notebook proxy: through an agent tunnel, or straight to a dev container.

Both give the route the same two calls, ``http`` and ``open_ws``, so the route code does not care where the
server runs. The Jupyter token is added here (after the platform's own credentials were stripped).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from pycaret_server.db import NotebookServer
from pycaret_server.notebooks import servers
from pycaret_server.notebooks.tunnel import (
    TunnelError,
    broker,
    clean_response_headers,
    forward_headers,
)


class NotConnected(TunnelError):
    """The server is running but its tunnel (or container) is not reachable right now."""


@dataclass
class UpstreamResponse:
    status: int
    headers: list[tuple[str, str]]
    body: AsyncIterator[bytes]


def _token_header(srv: NotebookServer) -> list[tuple[str, str]]:
    return [("Authorization", f"token {servers.jupyter_token(srv)}")]


async def http(
    srv: NotebookServer,
    method: str,
    path: str,
    query: str,
    headers: list[tuple[str, str]],
    body: bytes | None,
    *,
    client: Any = None,
) -> UpstreamResponse:
    if srv.runtime == "agent":
        conn = await broker.resolve(srv.id)
        if conn is None:
            raise NotConnected("the notebook server is not connected yet")
        resp = await conn.http(method, path, query, headers, body, extra_headers=_token_header(srv))
        return UpstreamResponse(resp.status, resp.headers, resp.body())
    if not srv.upstream:
        raise NotConnected("the notebook server has no address")
    import httpx

    url = f"http://{srv.upstream}{path}" + (f"?{query}" if query else "")
    hdrs = forward_headers(headers) + [list(h) for h in _token_header(srv)]
    own = client is None
    cl = client or httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0), follow_redirects=False)
    try:
        req = cl.build_request(method, url, headers=[(k, v) for k, v in hdrs], content=body)
        up = await cl.send(req, stream=True)
    except httpx.HTTPError as exc:
        if own:
            await cl.aclose()
        raise NotConnected("the notebook server did not answer") from exc

    async def gen() -> AsyncIterator[bytes]:
        try:
            async for chunk in up.aiter_raw():
                yield chunk
        finally:
            await up.aclose()
            if own:
                await cl.aclose()

    return UpstreamResponse(up.status_code, clean_response_headers(list(up.headers.items())), gen())


class _DirectWs:
    """A browser WebSocket relayed to a container the API host can reach (dev runtime)."""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self.subprotocol: str | None = getattr(ws, "subprotocol", None)
        self.closed = False

    async def send_text(self, text: str) -> None:
        await self._ws.send(text)

    async def send_bytes(self, data: bytes) -> None:
        await self._ws.send(data)

    async def recv(self, timeout: float | None = None) -> dict[str, Any]:
        try:
            msg = await asyncio.wait_for(self._ws.recv(), timeout)
        except Exception:  # noqa: BLE001 - closed or timed out: end the relay
            self.closed = True
            return {"t": "ws_close", "code": 1000}
        if isinstance(msg, bytes):
            import base64

            return {"t": "ws_msg", "data": base64.b64encode(msg).decode("ascii")}
        return {"t": "ws_msg", "text": msg}

    async def close(self, code: int = 1000) -> None:
        self.closed = True
        try:
            await self._ws.close(code)
        except Exception:  # noqa: BLE001
            pass


async def open_ws(
    srv: NotebookServer,
    path: str,
    query: str,
    headers: list[tuple[str, str]],
    subprotocols: list[str],
    *,
    target: str | None = None,
) -> Any:
    if target is not None and srv.runtime != "agent":
        raise NotConnected("this relay is only available through a compute agent")
    if srv.runtime == "agent":
        conn = await broker.resolve(srv.id)
        if conn is None:
            raise NotConnected("the notebook server is not connected yet")
        if target is not None:
            # No Jupyter token: the bridge is raw TCP to sshd, which has its own key check.
            return await conn.open_ws(path, query, [], [], target=target)
        return await conn.open_ws(path, query, headers, subprotocols, extra_headers=_token_header(srv))
    if not srv.upstream:
        raise NotConnected("the notebook server has no address")
    try:
        import websockets  # shipped with uvicorn[standard]

        url = f"ws://{srv.upstream}{path}" + (f"?{query}" if query else "")
        ws = await websockets.connect(
            url,
            additional_headers=_token_header(srv),
            subprotocols=subprotocols or None,
            max_size=64 * 1024 * 1024,
            open_timeout=10,
        )
    except Exception as exc:  # noqa: BLE001
        raise NotConnected("the notebook server refused the socket") from exc
    return _DirectWs(ws)
