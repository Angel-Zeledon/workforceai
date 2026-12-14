"""Reverse tunnel between the API and a compute agent's notebook server.

The agent opens ONE outbound WebSocket per running server (``/agent/notebooks/servers/{id}/tunnel``);
nothing listens for the API. The API multiplexes browser HTTP requests and WebSockets over it as JSON
text frames (bodies are base64). Frames:

  API -> agent   req{id,method,path,query,headers,body}  ws_open{id,path,query,headers,subprotocols[,target:"ssh"]}
                 ws_msg{id,text|data}  ws_close{id,code}
  agent -> API   res{id,status,headers}  chunk{id,data}  end{id}  ws_ok{id,subprotocol}
                 ws_msg{id,text|data}  ws_close{id,code}  err{id,message}  ping{}

The tunnel socket lives in one API process. With one replica (default) the broker is purely in-process. With
several, ``PYCARET_NOTEBOOK_TUNNEL_BROKER=redis`` (or ``auto`` + ``RUNS_BACKEND=redis``) makes the replica that
owns the socket publish an owner key, and any other replica relays frames to it over Redis pub/sub (see
``tunnel_bus``), so no sticky routing is needed. Stream ids of relayed requests carry the asking replica's id
as ``<replica>.<n>`` so the owner can route the agent's answers back.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pycaret_server.notebooks.tunnel_bus import IN_CHANNEL, OUT_CHANNEL, RedisBus, TunnelBus

_log = logging.getLogger("pycaret.notebooks.tunnel")

#: Request headers never forwarded to the notebook server (credentials of the platform, hop-by-hop).
STRIP_REQUEST_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "x-api-key",
        "x-pycaret-key",
        "connection",
        "keep-alive",
        "proxy-authorization",
        "proxy-authenticate",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "content-length",
        "host",
        "sec-websocket-key",
        "sec-websocket-version",
        "sec-websocket-extensions",
        "sec-websocket-protocol",
    }
)
#: Response headers the API does not pass back.
STRIP_RESPONSE_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "transfer-encoding",
        "content-length",
        "content-encoding",
        "server",
        "x-frame-options",
        "content-security-policy",
    }
)


#: Values of the ``target`` field of a ``ws_open`` frame (none = the server's web port).
WS_TARGETS = frozenset({"ssh"})


class TunnelError(RuntimeError):
    """The tunnel is not connected, closed, or the notebook server did not answer."""


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def forward_headers(headers: list[tuple[str, str]] | dict[str, str]) -> list[list[str]]:
    """Request headers safe to hand to the notebook server (no platform credentials)."""
    items = headers.items() if isinstance(headers, dict) else headers
    return [[k, v] for k, v in items if k.lower() not in STRIP_REQUEST_HEADERS]


def clean_response_headers(headers: list[list[str]] | list[tuple[str, str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for pair in headers or []:
        if len(pair) != 2:
            continue
        k, v = str(pair[0]), str(pair[1])
        if k.lower() in STRIP_RESPONSE_HEADERS or "\n" in v or "\r" in v or "\n" in k:
            continue
        out.append((k, v))
    return out


@dataclass
class TunnelResponse:
    status: int
    headers: list[tuple[str, str]]
    _stream: _Stream
    _conn: TunnelConnection

    async def body(self) -> AsyncIterator[bytes]:
        try:
            while True:
                frame = await self._stream.get(self._conn.timeout)
                kind = frame.get("t")
                if kind == "chunk":
                    yield unb64(frame.get("data") or "")
                elif kind == "end":
                    return
                elif kind == "err":
                    raise TunnelError(str(frame.get("message") or "the notebook server failed"))
        finally:
            self._conn._drop(self._stream.id)


class _Stream:
    def __init__(self, sid: str) -> None:
        self.id = sid
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)

    async def get(self, timeout: float) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except TimeoutError as exc:
            raise TunnelError("the notebook server took too long to answer") from exc


class WsStream:
    """One browser WebSocket relayed through the tunnel."""

    def __init__(self, stream: _Stream, conn: TunnelConnection) -> None:
        self._s = stream
        self._c = conn
        self.subprotocol: str | None = None
        self.closed = False

    async def send_text(self, text: str) -> None:
        await self._c._send({"t": "ws_msg", "id": self._s.id, "text": text})

    async def send_bytes(self, data: bytes) -> None:
        await self._c._send({"t": "ws_msg", "id": self._s.id, "data": b64(data)})

    async def recv(self, timeout: float | None = None) -> dict[str, Any]:
        """Next ``ws_msg`` / ``ws_close`` frame from the server (``timeout`` None = wait)."""
        if timeout is None:
            frame = await self._s.queue.get()
        else:
            frame = await self._s.get(timeout)
        if frame.get("t") in ("ws_close", "err"):
            self.closed = True
        return frame

    async def close(self, code: int = 1000) -> None:
        if not self.closed:
            self.closed = True
            try:
                await self._c._send({"t": "ws_close", "id": self._s.id, "code": code})
            except TunnelError:
                pass
        self._c._drop(self._s.id)


class TunnelConnection:
    """The agent's end of a server tunnel, as seen from the API."""

    def __init__(
        self,
        server_id: str,
        send: Callable[[dict[str, Any]], Awaitable[None]],
        *,
        max_streams: int = 64,
        timeout: float = 60.0,
        id_prefix: str = "",
    ) -> None:
        self.server_id = server_id
        self._send_fn = send
        self.max_streams = max_streams
        self.timeout = timeout
        self.closed = False
        self.id_prefix = id_prefix
        #: Called for agent frames whose stream is not ours (a relayed request of another replica).
        self.on_foreign: Callable[[dict[str, Any]], None] | None = None
        self._streams: dict[str, _Stream] = {}
        self._ids = itertools.count(1)

    async def _send(self, frame: dict[str, Any]) -> None:
        if self.closed:
            raise TunnelError("the notebook server tunnel is closed")
        try:
            await self._send_fn(frame)
        except Exception as exc:  # noqa: BLE001 - a dead socket is a closed tunnel
            self.close()
            raise TunnelError("the notebook server tunnel is closed") from exc

    def _open(self) -> _Stream:
        if self.closed:
            raise TunnelError("the notebook server tunnel is closed")
        if len(self._streams) >= self.max_streams:
            raise TunnelError("too many open requests to this notebook server")
        s = _Stream(f"{self.id_prefix}s{next(self._ids)}")
        self._streams[s.id] = s
        return s

    def _drop(self, sid: str) -> None:
        self._streams.pop(sid, None)

    @property
    def open_streams(self) -> int:
        return len(self._streams)

    async def http(
        self,
        method: str,
        path: str,
        query: str,
        headers: list[tuple[str, str]] | dict[str, str],
        body: bytes | None,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> TunnelResponse:
        s = self._open()
        try:
            await self._send(
                {
                    "t": "req",
                    "id": s.id,
                    "method": method,
                    "path": path,
                    "query": query,
                    "headers": forward_headers(headers) + [[k, v] for k, v in extra_headers or []],
                    "body": b64(body) if body else None,
                }
            )
            frame = await s.get(self.timeout)
        except BaseException:
            self._drop(s.id)
            raise
        if frame.get("t") == "err":
            self._drop(s.id)
            raise TunnelError(str(frame.get("message") or "the notebook server failed"))
        if frame.get("t") != "res":
            self._drop(s.id)
            raise TunnelError("unexpected answer from the notebook server")
        status = int(frame.get("status") or 502)
        return TunnelResponse(status, clean_response_headers(frame.get("headers") or []), s, self)

    async def open_ws(
        self,
        path: str,
        query: str,
        headers: list[tuple[str, str]] | dict[str, str],
        subprotocols: list[str],
        extra_headers: list[tuple[str, str]] | None = None,
        target: str | None = None,
    ) -> WsStream:
        if target is not None and target not in WS_TARGETS:
            raise TunnelError("unknown tunnel target")
        s = self._open()
        try:
            frame_out: dict[str, Any] = {
                "t": "ws_open",
                "id": s.id,
                "path": path,
                "query": query,
                "headers": forward_headers(headers) + [[k, v] for k, v in extra_headers or []],
                "subprotocols": subprotocols,
            }
            if target is not None:
                # ``ssh``: the agent bridges the stream to the server's sshd as raw TCP bytes.
                frame_out["target"] = target
            await self._send(frame_out)
            frame = await s.get(self.timeout)
        except BaseException:
            self._drop(s.id)
            raise
        if frame.get("t") != "ws_ok":
            self._drop(s.id)
            raise TunnelError(str(frame.get("message") or "the notebook server refused the socket"))
        ws = WsStream(s, self)
        ws.subprotocol = frame.get("subprotocol") or None
        return ws

    def deliver(self, frame: dict[str, Any]) -> None:
        """Called by the agent socket reader for each frame; unknown streams are ignored."""
        sid = frame.get("id")
        if not isinstance(sid, str):
            return
        s = self._streams.get(sid)
        if s is None:
            if "." in sid and self.on_foreign is not None:
                self.on_foreign(frame)
            return
        try:
            s.queue.put_nowait(frame)
        except asyncio.QueueFull:
            # A reader that cannot keep up: end the stream instead of buffering without bound.
            self._streams.pop(sid, None)

    def close(self) -> None:
        self.closed = True
        for s in list(self._streams.values()):
            try:
                s.queue.put_nowait({"t": "err", "id": s.id, "message": "the tunnel closed"})
            except asyncio.QueueFull:
                pass
        self._streams.clear()


class TunnelBroker:
    """Registry of live tunnels by server id (one per server; a new one replaces the old).

    ``get`` / ``connected`` only see tunnels held by this process. ``resolve`` also finds tunnels held by
    another replica (when a bus is configured) and returns a connection that relays through it.
    """

    def __init__(self, bus: TunnelBus | None = None, *, owner_ttl: int = 30, replica_id: str | None = None) -> None:
        self._conns: dict[str, TunnelConnection] = {}
        self._bus = bus
        self._bus_resolved = bus is not None
        self.owner_ttl = owner_ttl
        self.replica_id = replica_id or uuid.uuid4().hex[:12]
        self._remotes: dict[str, tuple[str, TunnelConnection]] = {}
        self._tasks: list[asyncio.Future[None]] = []
        self._outbox: asyncio.Queue[tuple[str, str]] | None = None

    # ---- bus selection
    def _get_bus(self) -> TunnelBus | None:
        if not self._bus_resolved:
            self._bus_resolved = True
            from pycaret_server.config import get_settings

            s = get_settings()
            mode = (s.notebook_tunnel_broker or "auto").lower()
            if mode == "redis" or (mode == "auto" and s.runs_backend == "redis"):
                self._bus = RedisBus(s.redis_url)
            self.owner_ttl = s.notebook_tunnel_owner_ttl_seconds
        return self._bus

    @property
    def distributed(self) -> bool:
        """True when several replicas may hold tunnels (status cannot rely on the local registry)."""
        return self._get_bus() is not None

    # ---- local registry (sync; single process)
    def register(self, conn: TunnelConnection) -> None:
        old = self._conns.get(conn.server_id)
        self._conns[conn.server_id] = conn
        if old is not None and old is not conn:
            old.close()

    def unregister(self, conn: TunnelConnection) -> None:
        if self._conns.get(conn.server_id) is conn:
            del self._conns[conn.server_id]
        conn.close()

    def get(self, server_id: str) -> TunnelConnection | None:
        c = self._conns.get(server_id)
        return c if c is not None and not c.closed else None

    def connected(self, server_id: str) -> bool:
        return self.get(server_id) is not None

    def reset(self) -> None:
        for c in list(self._conns.values()):
            c.close()
        self._conns.clear()
        self._remotes.clear()
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()
        self._outbox = None

    # ---- cross-replica (async)
    async def aregister(self, conn: TunnelConnection) -> None:
        """Register the tunnel held by this process and, with a bus, announce this replica as its owner."""
        self.register(conn)
        bus = self._get_bus()
        if bus is None:
            return
        self._start(bus)
        conn.on_foreign = lambda frame, sid=conn.server_id: self._forward_foreign(sid, frame)
        await bus.set_owner(conn.server_id, self.replica_id, self.owner_ttl)

    async def aunregister(self, conn: TunnelConnection) -> None:
        mine = self._conns.get(conn.server_id) is conn
        self.unregister(conn)
        bus = self._get_bus()
        if bus is not None and mine:
            try:
                await bus.del_owner(conn.server_id, self.replica_id)
            except Exception:  # noqa: BLE001 - the key expires on its own
                _log.warning("tunnel owner key of %s not removed", conn.server_id[:8])

    async def resolve(self, server_id: str) -> TunnelConnection | None:
        """The connection to use for ``server_id``: local, relayed through its owner replica, or None."""
        local = self.get(server_id)
        if local is not None:
            return local
        bus = self._get_bus()
        if bus is None:
            return None
        owner = await bus.get_owner(server_id)
        if not owner or owner == self.replica_id:
            self._remotes.pop(server_id, None)
            return None
        self._start(bus)
        cached = self._remotes.get(server_id)
        if cached is not None and cached[0] == owner and not cached[1].closed:
            return cached[1]
        if cached is not None:
            cached[1].close()

        async def send(frame: dict[str, Any]) -> None:
            await bus.publish(
                IN_CHANNEL.format(replica=owner),
                json.dumps({"server_id": server_id, "from": self.replica_id, "frame": frame}, separators=(",", ":")),
            )

        remote = TunnelConnection(server_id, send, id_prefix=f"{self.replica_id}.")
        self._remotes[server_id] = (owner, remote)
        return remote

    async def aconnected(self, server_id: str) -> bool:
        return await self.resolve(server_id) is not None

    # ---- plumbing
    def _start(self, bus: TunnelBus) -> None:
        if self._tasks:
            return
        self._outbox = asyncio.Queue()
        self._tasks = [
            bus.listen(IN_CHANNEL.format(replica=self.replica_id), self._on_request),
            bus.listen(OUT_CHANNEL.format(replica=self.replica_id), self._on_answer),
            asyncio.ensure_future(self._pump(bus)),
            asyncio.ensure_future(self._refresh_loop(bus)),
        ]

    def _forward_foreign(self, server_id: str, frame: dict[str, Any]) -> None:
        """Owner side: an agent frame for a stream opened by another replica goes back over the bus."""
        target = str(frame.get("id") or "").split(".", 1)[0]
        if self._outbox is None or not target:
            return
        self._outbox.put_nowait(
            (OUT_CHANNEL.format(replica=target), json.dumps({"server_id": server_id, "frame": frame}, separators=(",", ":")))
        )

    async def _pump(self, bus: TunnelBus) -> None:
        """Publish owner->asker frames strictly in order (one task, one queue)."""
        assert self._outbox is not None
        while True:
            channel, message = await self._outbox.get()
            try:
                await bus.publish(channel, message)
            except Exception as exc:  # noqa: BLE001
                _log.warning("tunnel relay publish failed: %s", exc)

    async def _on_request(self, raw: str) -> None:
        """Owner side: a frame from another replica for the tunnel this process holds."""
        try:
            msg = json.loads(raw)
            frame, server_id, asker = msg["frame"], msg["server_id"], msg["from"]
        except (ValueError, KeyError, TypeError):
            return
        conn = self.get(server_id)
        err = None
        if conn is None:
            err = "the notebook server is not connected"
        else:
            try:
                await conn._send(frame)
            except TunnelError as exc:
                err = str(exc)
        if err is not None and isinstance(frame, dict) and frame.get("t") in ("req", "ws_open") and self._outbox:
            self._outbox.put_nowait(
                (
                    OUT_CHANNEL.format(replica=asker),
                    json.dumps({"server_id": server_id, "frame": {"t": "err", "id": frame.get("id"), "message": err}}),
                )
            )

    async def _on_answer(self, raw: str) -> None:
        """Asker side: an agent frame relayed by the owner."""
        try:
            msg = json.loads(raw)
            server_id, frame = msg["server_id"], msg["frame"]
        except (ValueError, KeyError, TypeError):
            return
        cached = self._remotes.get(server_id)
        if cached is not None:
            cached[1].deliver(frame)

    async def _refresh_loop(self, bus: TunnelBus) -> None:
        while True:
            await asyncio.sleep(max(1.0, self.owner_ttl / 3))
            for sid, conn in list(self._conns.items()):
                try:
                    if conn.closed:
                        continue
                    if not await bus.refresh_owner(sid, self.replica_id, self.owner_ttl):
                        # Another replica took the agent's newer tunnel: this one is stale.
                        self.unregister(conn)
                except Exception as exc:  # noqa: BLE001
                    _log.warning("tunnel owner refresh failed: %s", exc)


broker = TunnelBroker()
