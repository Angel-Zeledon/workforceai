"""Tunnel broker across two API replicas (in-memory bus) and the idle-stop seam."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from pycaret_server.notebooks import tunnel
from pycaret_server.notebooks.tunnel_bus import MemoryBus


class FakeAgent:
    """Answers tunnel frames like the agent would, from a send callback."""

    def __init__(self, conn_ref: list[Any]) -> None:
        self.conn_ref = conn_ref
        self.seen: list[dict[str, Any]] = []

    async def send(self, frame: dict[str, Any]) -> None:
        self.seen.append(frame)
        conn = self.conn_ref[0]
        sid = frame["id"]
        if frame["t"] == "req":
            conn.deliver({"t": "res", "id": sid, "status": 200, "headers": [["x-a", "1"]]})
            conn.deliver({"t": "chunk", "id": sid, "data": tunnel.b64(b"hello ")})
            conn.deliver({"t": "chunk", "id": sid, "data": tunnel.b64(b"world")})
            conn.deliver({"t": "end", "id": sid})
        elif frame["t"] == "ws_open":
            conn.deliver({"t": "ws_ok", "id": sid, "subprotocol": None})
        elif frame["t"] == "ws_msg":
            conn.deliver({"t": "ws_msg", "id": sid, "text": "echo:" + frame.get("text", "")})


async def _pair() -> tuple[tunnel.TunnelBroker, tunnel.TunnelBroker, FakeAgent, tunnel.TunnelConnection]:
    bus = MemoryBus()
    a = tunnel.TunnelBroker(bus, replica_id="ra")
    b = tunnel.TunnelBroker(bus, replica_id="rb")
    ref: list[Any] = []
    agent = FakeAgent(ref)
    conn = tunnel.TunnelConnection("srv1", agent.send)
    ref.append(conn)
    await a.aregister(conn)
    return a, b, agent, conn


async def test_local_resolve_returns_the_owned_connection() -> None:
    a, _b, _agent, conn = await _pair()
    assert await a.resolve("srv1") is conn
    a.reset()


async def test_other_replica_relays_http_through_the_owner() -> None:
    a, b, agent, _conn = await _pair()
    remote = await b.resolve("srv1")
    assert remote is not None and remote is not a.get("srv1")
    resp = await remote.http("GET", "/api/status", "", [("Cookie", "secret"), ("Accept", "*/*")], None)
    assert resp.status == 200
    body = b"".join([c async for c in resp.body()])
    assert body == b"hello world"
    sent = agent.seen[0]
    assert sent["id"].startswith("rb.")  # stream ids carry the asking replica
    assert all(k.lower() != "cookie" for k, _ in sent["headers"])
    a.reset()
    b.reset()


async def test_other_replica_relays_websocket_both_ways() -> None:
    a, b, _agent, _conn = await _pair()
    remote = await b.resolve("srv1")
    ws = await remote.open_ws("/api/kernels/k/channels", "", [], [])
    await ws.send_text("hi")
    frame = await ws.recv(timeout=2)
    assert frame == {"t": "ws_msg", "id": frame["id"], "text": "echo:hi"}
    await ws.close()
    a.reset()
    b.reset()


async def test_two_askers_do_not_see_each_others_streams() -> None:
    a, b, _agent, _conn = await _pair()
    bus = b._bus
    c = tunnel.TunnelBroker(bus, replica_id="rc")
    rb, rc = await b.resolve("srv1"), await c.resolve("srv1")
    r1, r2 = await asyncio.gather(
        rb.http("GET", "/x", "", [], None), rc.http("GET", "/y", "", [], None)
    )
    assert b"".join([x async for x in r1.body()]) == b"hello world"
    assert b"".join([x async for x in r2.body()]) == b"hello world"
    for br in (a, b, c):
        br.reset()


async def test_unknown_server_resolves_to_none() -> None:
    a, b, _agent, _conn = await _pair()
    assert await b.resolve("nope") is None
    assert not await b.aconnected("nope") and await b.aconnected("srv1")
    a.reset()
    b.reset()


async def test_unregister_clears_the_owner_so_others_stop_routing() -> None:
    a, b, _agent, conn = await _pair()
    assert await b.resolve("srv1") is not None
    await a.aunregister(conn)
    assert await b.resolve("srv1") is None
    a.reset()
    b.reset()


async def test_owner_that_lost_the_tunnel_answers_with_an_error() -> None:
    a, b, _agent, conn = await _pair()
    remote = await b.resolve("srv1")
    a.unregister(conn)  # local registry empty but the owner key still points at "ra"
    with pytest.raises(tunnel.TunnelError, match="not connected"):
        await remote.http("GET", "/", "", [], None)
    a.reset()
    b.reset()


async def test_reconnect_on_another_replica_moves_the_owner() -> None:
    a, b, _agent, _conn = await _pair()
    ref: list[Any] = []
    agent2 = FakeAgent(ref)
    conn2 = tunnel.TunnelConnection("srv1", agent2.send)
    ref.append(conn2)
    await b.aregister(conn2)
    assert await a.resolve("srv1") is not None and a.get("srv1") is not None  # a still has its stale local one
    assert await a._bus.get_owner("srv1") == "rb"
    a.reset()
    b.reset()


def test_default_broker_is_in_process_without_redis(monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    br = tunnel.TunnelBroker()
    assert br.distributed is False
    get_settings.cache_clear()


def test_redis_mode_selected_by_setting(monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_NOTEBOOK_TUNNEL_BROKER", "memory")
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "redis")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    assert tunnel.TunnelBroker().distributed is False  # explicit memory wins over auto
    get_settings.cache_clear()


def test_stop_idle_notebooks_stops_only_stale_running_servers() -> None:
    from pycaret_server.notebooks import servers

    class Srv:
        def __init__(self, sid: str, last: datetime) -> None:
            self.id, self.status, self.last_activity_at = sid, "running", last
            self.started_at = last
            self.runtime, self.agent_id, self.handle = "docker", None, None
            self.workspace_id = "w"

    now = datetime.now(UTC)
    stale, fresh = Srv("old", now - timedelta(hours=3)), Srv("new", now - timedelta(minutes=5))
    stopped: list[str] = []

    class Db:
        committed = False

        def scalars(self, _q):
            class R:
                def all(self_inner):
                    return [stale, fresh]

            return R()

        def commit(self):
            self.committed = True

    orig = servers._request_stop
    servers._request_stop = lambda db, srv, reason: stopped.append(f"{srv.id}:{reason}")
    try:
        db = Db()
        out = servers.stop_idle_notebooks(db, timedelta(hours=1), now=now)
    finally:
        servers._request_stop = orig
    assert out == ["old"] and stopped == ["old:idle"] and db.committed
    assert json.dumps(out)
