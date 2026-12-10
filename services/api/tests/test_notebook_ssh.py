"""VS Code and SSH on notebook servers: keys, connect info, tickets, the SSH relay, the agent's TCP bridge."""

from __future__ import annotations

import asyncio
import base64
import socket
import threading

import pytest
from _project_world import World, client  # noqa: F401
from test_notebook_servers_api import API, _agent, _audit, _claim, _finish, _running, _settings, _start, world  # noqa: F401

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFake me@laptop"
KEY2 = "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBFake1234567890= other"


def _stop(w: World, agent: dict, srv: dict) -> None:
    """Stop a server the way the UI does and let the agent confirm, so the user may start another."""
    assert w.client.delete(f"{API}/notebook-servers/{srv['id']}", headers=w.h("admin")).status_code == 200
    cmd = _claim(w, agent)
    if cmd is not None:
        _finish(w, agent, cmd["id"], ok=True)


# ------------------------------------------------------------------ key validation


def test_clean_ssh_keys_accepts_openssh_public_keys() -> None:
    from pycaret_server.notebooks import servers

    assert servers.clean_ssh_keys(None) == []
    assert servers.clean_ssh_keys([KEY, f"  {KEY2}  ", KEY]) == [KEY, KEY2]
    assert servers.clean_ssh_keys(["ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDfakefakefakefake"]) != []


@pytest.mark.parametrize(
    "bad",
    [
        ["not a key"],
        [""],
        ['command="rm -rf /" ' + KEY],
        [KEY + "\nssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAnother"],
        [KEY] * 6,
        ["ssh-dss AAAAB3NzaC1kc3MAAACBAFakeFakeFake"],
        ["ssh-ed25519 " + "A" * 2100],
        "ssh-ed25519 AAAA",
    ],
)
def test_clean_ssh_keys_refuses_everything_else(bad) -> None:
    from pycaret_server.errors import ApiError
    from pycaret_server.notebooks import servers

    with pytest.raises(ApiError) as exc:
        servers.clean_ssh_keys(bad if isinstance(bad, list) else bad)
    assert exc.value.code == "notebook_ssh_key_invalid" and exc.value.status_code == 422


# ------------------------------------------------------------------ start


def test_start_with_keys_turns_ssh_on_and_hands_the_keys_to_the_container(world: World) -> None:
    a = _agent(world)
    srv, payload = _running(world, a, ssh_public_keys=[KEY, KEY2])
    assert srv["ssh_enabled"] is True and payload["ssh"] is True
    env = payload["env"]
    assert base64.b64decode(env["MLFLOW_SSH_AUTHORIZED_KEYS_B64"]).decode().split("\n") == [KEY, KEY2]
    assert _audit("notebook.server.start")


def test_start_without_keys_leaves_ssh_off(world: World) -> None:
    a = _agent(world)
    srv, payload = _running(world, a)
    assert srv["ssh_enabled"] is False and not payload["ssh"]
    assert "MLFLOW_SSH_AUTHORIZED_KEYS_B64" not in payload["env"]


def test_a_user_cannot_inject_the_keys_variable_through_env(world: World) -> None:
    from pycaret_server.notebooks import runtime as rt

    assert "MLFLOW_SSH_AUTHORIZED_KEYS_B64" in rt.RESERVED_ENV
    assert rt.clean_user_env({"MLFLOW_SSH_AUTHORIZED_KEYS_B64": "eA=="}) == {}


def test_invalid_keys_are_422_with_the_code(world: World) -> None:
    _agent(world)
    r = _start(world, ssh_public_keys=["nope"])
    assert r.status_code == 422 and r.json()["code"] == "notebook_ssh_key_invalid"
    r = _start(world, ssh_public_keys=[KEY] * 6)
    assert r.status_code == 422


def test_ssh_needs_the_agent_runtime(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import runtime as rt, servers

    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_RUNTIME="docker")

    class Launcher(rt.DockerLauncher):
        def __init__(self) -> None:
            pass

    servers.set_launcher_for_tests(Launcher())
    r = _start(world, ssh_public_keys=[KEY])
    assert r.status_code == 409 and r.json()["code"] == "notebook_ssh_unavailable"


# ------------------------------------------------------------------ runtime


def test_the_container_publishes_sshd_only_when_asked_and_only_on_loopback() -> None:
    from pycaret_server.notebooks import runtime as rt

    base = dict(server_id="s1", image="img:1", flavor="jupyterlab", cpu=1, memory_mb=2048, gpu=0,
                home_volume="vol", env={"A": "b"})
    plain = rt.build_container_args(rt.ServerSpec(**base))
    assert not any(str(rt.SSH_PORT) in a for a in plain)
    with_ssh = rt.build_container_args(rt.ServerSpec(**base, ssh=True))
    assert f"127.0.0.1::{rt.SSH_PORT}" in with_ssh


def test_the_launcher_reports_the_ssh_upstream() -> None:
    from types import SimpleNamespace

    from pycaret_server.notebooks import runtime as rt

    def runner(argv, env, input_text=None, timeout=120):
        if "port" in argv:
            port = "2222" if argv[-1].startswith("2222") else "8888"
            return SimpleNamespace(returncode=0, stdout=f"127.0.0.1:{'41001' if port == '8888' else '41002'}\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="cid123\n", stderr="")

    spec = rt.ServerSpec(server_id="s1", image="img:1", flavor="jupyterlab", cpu=1, memory_mb=2048, gpu=0,
                         home_volume="vol", env={}, ssh=True)
    info = rt.DockerLauncher(runner=runner).start(spec)
    assert info["upstream"] == "127.0.0.1:41001" and info["ssh_upstream"] == "127.0.0.1:41002"


# ------------------------------------------------------------------ connect


def test_connect_describes_vscode_and_ssh(world: World) -> None:
    a = _agent(world)
    srv, _ = _running(world, a, flavor="code-server", ssh_public_keys=[KEY])
    r = world.client.get(f"{API}/notebook-servers/{srv['id']}/connect", headers=world.h("admin"))
    assert r.status_code == 200, r.text
    c = r.json()
    alias = "mymlflow-" + srv["id"].replace("-", "")[:8]
    assert c["vscode"] == {"available": True, "reason_code": None}
    assert c["ssh"]["available"] is True and c["ssh"]["host_alias"] == alias and c["ssh"]["user"] == "jovyan"
    assert c["ssh"]["proxy_command"] == f"mymlflow ssh-proxy {srv['id']}"
    assert f"Host {alias}" in c["ssh"]["ssh_config"] and "ProxyCommand mymlflow ssh-proxy" in c["ssh"]["ssh_config"]
    assert c["ssh"]["vscode_remote_uri"] == f"vscode://vscode-remote/ssh-remote+{alias}/home/jovyan/work"
    assert c["open_endpoint"] == f"/notebook-servers/{srv['id']}/open"


def test_connect_says_why_something_is_not_available(world: World) -> None:
    a = _agent(world)
    srv, _ = _running(world, a)
    c = world.client.get(f"{API}/notebook-servers/{srv['id']}/connect", headers=world.h("admin")).json()
    assert c["vscode"] == {"available": False, "reason_code": "notebook_flavor_not_code_server"}
    assert c["ssh"]["enabled"] is False and c["ssh"]["reason_code"] == "notebook_ssh_not_enabled"


def test_connect_is_for_the_owner_only_and_not_for_the_kernel_key(world: World) -> None:
    a = _agent(world)
    srv, payload = _running(world, a, ssh_public_keys=[KEY])
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}/connect").status_code in (401, 403)
    key = {"X-API-Key": payload["env"]["MLFLOW_ES_API_KEY"]}
    r = world.client.get(f"{API}/notebook-servers/{srv['id']}/connect", headers=key)
    assert r.status_code == 403 and r.json()["code"] == "notebook_kernel_key_not_allowed"


# ------------------------------------------------------------------ ticket


def test_ssh_ticket_statuses(world: World) -> None:
    from pycaret_server.notebooks import tickets

    a = _agent(world)
    plain, _ = _running(world, a)
    r = world.client.post(f"{API}/notebook-servers/{plain['id']}/ssh-ticket", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "notebook_ssh_not_enabled"
    _stop(world, a, plain)

    pending = _start(world, ssh_public_keys=[KEY]).json()
    r = world.client.post(f"{API}/notebook-servers/{pending['id']}/ssh-ticket", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "notebook_server_not_running"
    world.client.delete(f"{API}/notebook-servers/{pending['id']}", headers=world.h("admin"))

    srv, _ = _running(world, a, ssh_public_keys=[KEY])
    r = world.client.post(f"{API}/notebook-servers/{srv['id']}/ssh-ticket", headers=world.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["expires_in"] == 60 and body["path"] == f"/api/v1/notebook-servers/{srv['id']}/ssh"
    assert tickets.verify_ticket(body["ticket"], srv["id"], tickets.SSH) == srv["user_id"]
    # A ticket is for one purpose and one server only.
    assert tickets.verify_ticket(body["ticket"], srv["id"], tickets.PROXY) is None
    assert tickets.verify_ticket(body["ticket"], "other", tickets.SSH) is None
    assert tickets.verify_ticket(body["ticket"], srv["id"], tickets.SSH, now=10**11) is None


def test_ssh_ticket_is_owner_only(world: World) -> None:
    srv, _ = _running(world, _agent(world), ssh_public_keys=[KEY])
    r = world.client.post(f"{API}/notebook-servers/{srv['id']}/ssh-ticket")
    assert r.status_code in (401, 403)


# ------------------------------------------------------------------ websocket relay


class FakeSsh:
    """What ``proxy.open_ws`` returns: echoes the bytes it is sent (as the agent would relay sshd)."""

    subprotocol = None

    def __init__(self) -> None:
        self.q: asyncio.Queue = asyncio.Queue()
        self.sent: list[bytes] = []
        self.closed = False

    async def send_text(self, text):  # pragma: no cover - the relay never sends text
        raise AssertionError("text frame")

    async def send_bytes(self, data):
        self.sent.append(data)
        await self.q.put({"t": "ws_msg", "data": base64.b64encode(b"echo:" + data).decode()})

    async def recv(self, timeout=None):
        return await self.q.get()

    async def close(self, code=1000):
        self.closed = True


def _ticket(srv: dict, purpose: str = "ssh") -> str:
    from pycaret_server.notebooks import tickets

    return tickets.make_ticket(srv["id"], srv["user_id"], purpose, 60)


def test_the_ssh_websocket_relays_raw_bytes_through_the_tunnel(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import proxy

    srv, _ = _running(world, _agent(world), ssh_public_keys=[KEY])
    fake = FakeSsh()
    seen: dict = {}

    async def fake_open(srv_row, path, query, headers, subprotocols, *, target=None):
        seen["target"] = target
        seen["headers"] = headers
        return fake

    monkeypatch.setattr(proxy, "open_ws", fake_open)
    url = f"{API}/notebook-servers/{srv['id']}/ssh?ticket={_ticket(srv)}"
    with world.client.websocket_connect(url) as ws:
        ws.send_bytes(b"SSH-2.0-test\r\n")
        assert ws.receive_bytes() == b"echo:SSH-2.0-test\r\n"
    assert seen["target"] == "ssh" and seen["headers"] == []  # no cookie or token reaches the bridge
    assert fake.sent == [b"SSH-2.0-test\r\n"] and fake.closed
    assert _audit("notebook.server.ssh")


def test_the_ssh_websocket_refuses_bad_tickets_and_servers(world: World, monkeypatch) -> None:
    from starlette.websockets import WebSocketDisconnect

    from pycaret_server.notebooks import proxy

    async def boom(*a, **k):  # pragma: no cover
        raise AssertionError("must not open")

    monkeypatch.setattr(proxy, "open_ws", boom)
    a = _agent(world)
    srv, _ = _running(world, a, ssh_public_keys=[KEY])
    base = f"{API}/notebook-servers/{srv['id']}/ssh"
    for url in (base, f"{base}?ticket=garbage", f"{base}?ticket={_ticket(srv, 'proxy')}",
                f"{base}?ticket={_ticket({**srv, 'user_id': 'someone-else'})}"):
        with pytest.raises(WebSocketDisconnect):
            with world.client.websocket_connect(url) as ws:
                ws.receive_bytes()
    # A server started without SSH never relays, even with a valid ticket.
    _stop(world, a, srv)
    plain, _ = _running(world, a)
    with pytest.raises(WebSocketDisconnect):
        with world.client.websocket_connect(f"{API}/notebook-servers/{plain['id']}/ssh?ticket={_ticket(plain)}") as ws:
            ws.receive_bytes()


def test_the_ssh_websocket_ends_on_text_frames(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import proxy

    srv, _ = _running(world, _agent(world), ssh_public_keys=[KEY])
    fake = FakeSsh()

    async def fake_open(*a, target=None, **k):
        return fake

    monkeypatch.setattr(proxy, "open_ws", fake_open)
    with world.client.websocket_connect(f"{API}/notebook-servers/{srv['id']}/ssh?ticket={_ticket(srv)}") as ws:
        ws.send_text("not bytes")
    assert fake.sent == [] and fake.closed


# ------------------------------------------------------------------ tunnel frame


async def test_open_ws_with_target_sends_the_field_and_refuses_unknown_targets() -> None:
    from pycaret_server.notebooks import tunnel

    seen: list = []
    ref: list = []

    async def send(frame):
        seen.append(frame)
        if frame["t"] == "ws_open":
            ref[0].deliver({"t": "ws_ok", "id": frame["id"], "subprotocol": None})

    conn = tunnel.TunnelConnection("srv1", send)
    ref.append(conn)
    ws = await conn.open_ws("/", "", [], [], target="ssh")
    assert seen[0]["target"] == "ssh"
    await ws.close()
    with pytest.raises(tunnel.TunnelError):
        await conn.open_ws("/", "", [], [], target="shell")
    await conn.open_ws("/x", "", [], [])
    assert "target" not in seen[-1]


# ------------------------------------------------------------------ the agent's TCP bridge


def _echo_server() -> tuple[int, threading.Event]:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(2)
    done = threading.Event()

    def run() -> None:
        conn, _ = srv.accept()
        with conn:
            while True:
                data = conn.recv(1024)
                if not data:
                    break
                conn.sendall(b"sshd:" + data)
        done.set()
        srv.close()

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1], done


def _client(ssh_upstream: str | None):
    from pycaret_server.agents.notebook_host import TunnelClient

    frames: list[dict] = []
    tc = TunnelClient(url="http://x", path="/p", client=None, upstream="127.0.0.1:1", server_id="srv1",
                      ssh_upstream=ssh_upstream)
    tc.send = frames.append  # type: ignore[method-assign]
    return tc, frames


def _wait(cond, seconds: float = 3.0) -> None:
    import time

    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)


def test_the_agent_bridges_ws_frames_to_sshd_as_raw_tcp() -> None:
    port, done = _echo_server()
    tc, frames = _client(f"127.0.0.1:{port}")
    tc.on_frame({"t": "ws_open", "id": "s1", "path": "/", "query": "", "headers": [], "subprotocols": [],
                 "target": "ssh"})
    assert frames[0] == {"t": "ws_ok", "id": "s1", "subprotocol": None}
    tc.on_frame({"t": "ws_msg", "id": "s1", "data": base64.b64encode(b"hello").decode()})
    _wait(lambda: any(f["t"] == "ws_msg" for f in frames))
    got = [base64.b64decode(f["data"]) for f in frames if f["t"] == "ws_msg"]
    assert b"".join(got) == b"sshd:hello"
    tc.on_frame({"t": "ws_close", "id": "s1", "code": 1000})
    assert done.wait(3.0)
    _wait(lambda: any(f["t"] == "ws_close" for f in frames))
    assert not tc._upstream_tcp


def test_the_agent_refuses_unknown_targets_and_servers_without_ssh() -> None:
    tc, frames = _client(None)
    tc.on_frame({"t": "ws_open", "id": "a", "path": "/", "query": "", "headers": [], "target": "ssh"})
    assert frames[-1]["t"] == "err" and frames[-1]["id"] == "a"
    tc, frames = _client("127.0.0.1:9")
    tc.on_frame({"t": "ws_open", "id": "b", "path": "/", "query": "", "headers": [], "target": "shell"})
    assert frames[-1]["t"] == "err" and frames[-1]["id"] == "b" and not tc._upstream_tcp


def test_the_agent_limits_open_ssh_sessions() -> None:
    from pycaret_server.agents import notebook_host

    port, _ = _echo_server()
    tc, frames = _client(f"127.0.0.1:{port}")
    tc._upstream_tcp = {str(i): socket.socket() for i in range(notebook_host.MAX_SSH_STREAMS)}
    tc.on_frame({"t": "ws_open", "id": "z", "path": "/", "query": "", "headers": [], "target": "ssh"})
    assert frames[-1]["t"] == "err"
    for s in tc._upstream_tcp.values():
        s.close()


def test_the_host_starts_the_container_with_ssh_and_passes_the_upstream_to_the_tunnel() -> None:
    from pycaret_server.agents.notebook_host import NotebookHost

    started: dict = {}

    class Launcher:
        def start(self, spec):
            started["spec"] = spec
            return {"handle": "h1", "upstream": "127.0.0.1:1111", "ssh_upstream": "127.0.0.1:2222"}

        def write_file(self, *a):
            pass

    class Tunnel:
        def __init__(self, **kw):
            started["tunnel"] = kw

        def start(self):
            pass

    host = NotebookHost(object(), api_url="http://api", launcher=Launcher(), tunnel_factory=Tunnel,
                        wait_ready=lambda u, t: True)
    host.start_server({}, {"server_id": "s1", "image": "img", "cpu": 1, "memory_mb": 1024, "home_volume": "v",
                           "env": {"JUPYTER_TOKEN": "t"}, "ssh": True})
    assert started["spec"].ssh is True and started["tunnel"]["ssh_upstream"] == "127.0.0.1:2222"


# ------------------------------------------------------------ keep-alive cap


def _srv_row(sid: str):
    from pycaret_server.db import NotebookServer
    from test_notebook_servers_api import _db

    with _db() as db:
        row = db.get(NotebookServer, sid)
        db.expunge(row)
        return row


def test_ssh_keeps_a_server_alive_only_up_to_the_cap(world: World, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.notebooks import servers

    _settings(monkeypatch, PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS="12")
    srv, _ = _running(world, _agent(world), ssh_public_keys=[KEY], idle_timeout_seconds=3600)
    row = _srv_row(srv["id"])
    t0 = datetime.now(UTC)
    servers.ssh_opened(row.id, t0)
    try:
        assert servers.ssh_keeps_alive(row, t0 + timedelta(hours=12, minutes=59))
        assert not servers.ssh_keeps_alive(row, t0 + timedelta(hours=13, seconds=1))  # 1 h idle + 12 h cap
        assert servers.ssh_open_since(row.id) == t0
        servers.ssh_closed(row.id, 1)  # another session is still open: the run continues
        assert servers.ssh_open_since(row.id) == t0
        servers.ssh_closed(row.id, 0)
        assert servers.ssh_open_since(row.id) is None
        assert servers.ssh_keeps_alive(row, t0 + timedelta(hours=40))  # a new run starts fresh
    finally:
        servers.ssh_closed(row.id, 0)


def test_cap_zero_means_ssh_never_keeps_a_server_alive(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import servers

    _settings(monkeypatch, PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS="0")
    srv, _ = _running(world, _agent(world), ssh_public_keys=[KEY])
    row = _srv_row(srv["id"])
    assert not servers.ssh_keeps_alive(row)
    from test_notebook_servers_api import _db

    with _db() as db:
        before = db.get(type(row), row.id).last_activity_at
        assert servers.touch_ssh(db, db.get(type(row), row.id)) is False
        assert db.get(type(row), row.id).last_activity_at == before


def test_touch_ssh_stops_counting_after_the_cap_so_the_idle_stop_fires(world: World, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import NotebookServer
    from pycaret_server.notebooks import servers
    from test_notebook_servers_api import _age, _db

    _settings(monkeypatch, PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS="2")
    a = _agent(world)
    srv, _ = _running(world, a, ssh_public_keys=[KEY], idle_timeout_seconds=600)
    now = datetime.now(UTC)
    servers.ssh_opened(srv["id"], now - timedelta(hours=1))
    try:
        _age(srv["id"], last_activity_at=now - timedelta(seconds=500))
        with _db() as db:
            assert servers.touch_ssh(db, db.get(NotebookServer, srv["id"]), when=now)  # inside the cap
            assert servers.reap(db)["idle_stopped"] == 0
        servers.ssh_closed(srv["id"], 0)
        servers.ssh_opened(srv["id"], now - timedelta(hours=3))  # past 10 min + 2 h
        _age(srv["id"], last_activity_at=now - timedelta(seconds=700))
        with _db() as db:
            assert servers.touch_ssh(db, db.get(NotebookServer, srv["id"]), when=now) is False
            assert servers.reap(db)["idle_stopped"] == 1  # the same rule the cost controls rely on
    finally:
        servers.ssh_closed(srv["id"], 0)


def test_the_relay_registers_open_sessions(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import proxy, servers

    srv, _ = _running(world, _agent(world), ssh_public_keys=[KEY])
    fake = FakeSsh()
    seen: list = []

    async def fake_open(*a, **k):
        return fake

    monkeypatch.setattr(proxy, "open_ws", fake_open)
    url = f"{API}/notebook-servers/{srv['id']}/ssh?ticket={_ticket(srv)}"
    with world.client.websocket_connect(url) as ws:
        seen.append(servers.ssh_open_since(srv["id"]))
        ws.send_bytes(b"x")
        ws.receive_bytes()
    assert seen[0] is not None
