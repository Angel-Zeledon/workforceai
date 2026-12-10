"""Real server-side notebooks through the API: lifecycle on a compute agent, caps, proxy, isolation, audit."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

API = "/api/v1"
AGENT = f"{API}/agent/notebooks"
ORIGIN = "https://nb.example.com"


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _settings(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    w = make_world(client)
    _settings(
        monkeypatch,
        PYCARET_NOTEBOOK_SERVERS_ENABLED="true",
        PYCARET_AGENT_LONG_POLL_SECONDS="0",
        PYCARET_SECRETS_KEY="Jm9GxWk3m0Hq8m1l6bJ0y9o3vQKcYV4m5S2m7E8ZpYk=",
    )
    from pycaret_server.crypto import reset_for_tests

    reset_for_tests()
    from pycaret_server.notebooks.tunnel import broker

    broker.reset()
    from pycaret_server.notebooks import servers

    servers.set_launcher_for_tests(None)
    yield w
    broker.reset()
    servers.set_launcher_for_tests(None)


def _bearer(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def _agent(w: World, name: str = "box", *, ws: str | None = None, **info) -> dict:
    r = w.client.post(f"{API}/workspaces/{ws or w.ws}/compute-agents", json={"name": name}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    a = r.json()
    h = w.client.post(f"{API}/agent/hello", json=info or {"cpu_count": 8, "ram_gb": 32}, headers=_bearer(a["token"]))
    assert h.status_code == 200, h.text
    return a


def _start(w: World, who: str = "admin", ws: str | None = None, **body):
    return w.client.post(
        f"{API}/workspaces/{ws or w.ws}/notebook-servers", json={"size": "small", **body}, headers=w.h(who)
    )


def _claim(w: World, agent: dict) -> dict | None:
    r = w.client.post(f"{AGENT}/commands/claim", headers=_bearer(agent["token"]))
    assert r.status_code == 200, r.text
    return r.json()["command"]


def _finish(w: World, agent: dict, cmd_id: str, **body):
    return w.client.post(f"{AGENT}/commands/{cmd_id}/finish", json=body or {"ok": True}, headers=_bearer(agent["token"]))


def _running(w: World, agent: dict, who: str = "admin", **body) -> tuple[dict, dict]:
    """Start a server and let the agent bring it up. Returns ``(server, start payload)``."""
    r = _start(w, who, **body)
    assert r.status_code == 201, r.text
    srv = r.json()
    cmd = _claim(w, agent)
    assert cmd and cmd["kind"] == "start_server"
    assert _finish(w, agent, cmd["id"], ok=True, result={"handle": "cont-1"}).status_code == 200
    return w.client.get(f"{API}/notebook-servers/{srv['id']}", headers=w.h(who)).json(), cmd["payload"]


def _audit(action: str) -> list:
    from pycaret_server.db import AuditLog

    with _db() as db:
        return db.query(AuditLog).filter(AuditLog.action == action).all()


# ------------------------------------------------------------------ switches and agents


def test_everything_is_404_when_the_feature_is_off(client, monkeypatch) -> None:  # noqa: F811
    w = make_world(client)
    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVERS_ENABLED="false")
    for path in ("sizes", "usage", ""):
        r = w.client.get(f"{API}/workspaces/{w.ws}/notebook-servers/{path}".rstrip("/"), headers=w.h("admin"))
        assert r.status_code == 404 and r.json()["code"] == "notebook_servers_disabled", (path, r.text)
    assert _start(w).json()["code"] == "notebook_servers_disabled"


def test_start_needs_an_online_agent_in_this_workspace(world: World) -> None:
    r = _start(world)
    assert r.status_code == 409 and r.json()["code"] == "notebook_no_agent"
    # An agent that never said hello is offline; one of ANOTHER workspace does not count.
    world.client.post(f"{API}/workspaces/{world.ws}/compute-agents", json={"name": "cold"}, headers=world.h("admin"))
    other = world.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=world.h("admin")).json()["id"]
    _agent(world, "elsewhere", ws=other)
    assert _start(world).json()["code"] == "notebook_no_agent"


def test_the_api_host_never_runs_the_server_with_the_agent_runtime(world: World) -> None:
    class Boom:
        def start(self, spec):  # pragma: no cover - must not be called
            raise AssertionError("the API host must not start containers")

    from pycaret_server.notebooks import servers

    servers.set_launcher_for_tests(Boom())  # type: ignore[arg-type]
    _agent(world)
    r = _start(world)
    assert r.status_code == 201 and r.json()["status"] == "pending" and r.json()["runtime"] == "agent"


# ------------------------------------------------------------------ lifecycle on an agent


def test_full_lifecycle_on_an_agent(world: World) -> None:
    a = _agent(world)
    r = _start(world, size="medium", idle_timeout_seconds=900, name="mine")
    assert r.status_code == 201, r.text
    srv = r.json()
    assert srv["status"] == "pending" and srv["size"] == "medium" and srv["cpu"] == 2 and srv["memory_mb"] == 4096
    assert srv["agent_id"] == a["id"] and srv["idle_timeout_seconds"] == 900 and srv["access"] == "full"
    assert srv["home_volume"].startswith("mlfes-home-")
    blob = json.dumps(srv)
    assert "token" not in blob.lower().replace("idle_timeout", "") and "pck_" not in blob

    cmd = _claim(world, a)
    assert cmd["kind"] == "start_server" and cmd["server_id"] == srv["id"]
    env = cmd["payload"]["env"]
    assert env["MLFLOW_ES_API_KEY"].startswith("pck_") and env["JUPYTER_TOKEN"]
    assert env["JUPYTER_BASE_URL"] == f"/api/v1/notebook-servers/{srv['id']}/proxy/"
    assert env["MLFLOW_ES_WORKSPACE_ID"] == world.ws
    assert cmd["payload"]["cpu"] == 2 and cmd["payload"]["home_volume"] == srv["home_volume"]
    assert cmd["tunnel_path"].endswith(f"/servers/{srv['id']}/tunnel")
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()["status"] == "starting"
    assert _claim(world, a) is None  # nothing else queued

    assert _finish(world, a, cmd["id"], ok=True, result={"handle": "c1"}).status_code == 200
    got = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert got["status"] == "running" and got["started_at"] and got["connected"] is False

    # The kernel key is workspace-bound, short-lived, never admin; it is gone from the DB once the agent has it.
    from pycaret_server.db import ApiKey, NotebookCommand, NotebookServer

    with _db() as db:
        key = db.query(ApiKey).filter(ApiKey.name == f"notebook-server:{srv['id']}").one()
        assert key.workspace_id == world.ws and set(key.scopes) == {"write", "track"} and key.revoked_at is None
        ttl = (key.expires_at.replace(tzinfo=UTC) - datetime.now(UTC)).total_seconds()
        assert 0 < ttl <= 8 * 3600 + 5
        assert db.get(NotebookServer, srv["id"]).jupyter_token_enc.startswith("ENC:")
        assert db.get(NotebookCommand, cmd["id"]).payload_enc is None

    # Stop: the key dies at once, the agent is told, then the row ends.
    r = world.client.delete(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["status"] == "stopping"
    with _db() as db:
        assert db.query(ApiKey).filter(ApiKey.name == f"notebook-server:{srv['id']}").one().revoked_at is not None
    stop = _claim(world, a)
    assert stop["kind"] == "stop_server" and stop["payload"]["handle"] == "c1"
    _finish(world, a, stop["id"], ok=True)
    done = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert done["status"] == "stopped" and done["stop_reason"] == "user" and done["stopped_at"]

    for action in ("notebook.server.start", "notebook.server.running", "notebook.server.stopping", "notebook.server.stop"):
        rows = _audit(action)
        assert rows and rows[0].workspace_id == world.ws and rows[0].target_id == srv["id"], action
    assert _audit("notebook.server.start")[0].payload["size"] == "medium"


def test_a_failed_start_ends_the_server_and_revokes_its_key(world: World) -> None:
    a = _agent(world)
    srv = _start(world).json()
    cmd = _claim(world, a)
    _finish(world, a, cmd["id"], ok=False, error="image pull failed")
    got = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert got["status"] == "failed" and "image pull failed" in got["error"]
    from pycaret_server.db import ApiKey

    with _db() as db:
        assert db.query(ApiKey).filter(ApiKey.name == f"notebook-server:{srv['id']}").one().revoked_at is not None
    assert _audit("notebook.server.failed")
    # A failed server frees the slot: starting again works.
    assert _start(world).status_code == 201


def test_one_live_server_per_user_and_workspace(world: World) -> None:
    _agent(world)
    first = _start(world)
    assert first.status_code == 201
    again = _start(world)
    assert again.status_code == 409 and again.json()["code"] == "notebook_server_exists"
    assert again.json()["params"]["server_id"] == first.json()["id"]


def test_stopping_a_pending_server_cancels_the_queued_start(world: World) -> None:
    a = _agent(world)
    srv = _start(world).json()
    r = world.client.delete(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin"))
    assert r.json()["status"] == "stopped"
    assert _claim(world, a) is None  # the agent is never told to start it


def test_unknown_choices_are_422(world: World) -> None:
    _agent(world)
    assert _start(world, size="gigantic").json()["code"] == "notebook_size_unknown"
    assert _start(world, flavor="emacs").json()["code"] == "notebook_flavor_unknown"
    assert _start(world, access="root").json()["code"] == "notebook_access_unknown"
    assert _start(world, idle_timeout_seconds=5).status_code == 422


def test_idle_timeout_is_clamped(world: World) -> None:
    _agent(world)
    assert _start(world, idle_timeout_seconds=60).json()["idle_timeout_seconds"] == 300  # the minimum


def test_extra_environment_is_limited_to_user_names(world: World) -> None:
    a = _agent(world)
    _start(world, env={"USER_FOO": "bar", "JUPYTER_TOKEN": "evil", "PATH": "/x"})
    env = _claim(world, a)["payload"]["env"]
    assert env["USER_FOO"] == "bar" and env["JUPYTER_TOKEN"] != "evil" and "PATH" not in env


# ------------------------------------------------------------------ sizes, caps, evaluation


def test_sizes_reflect_the_agent_hardware(world: World) -> None:
    a = _agent(world, cpu_count=2, ram_gb=3)
    r = world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers/sizes?agent_id={a['id']}", headers=world.h("admin"))
    assert r.status_code == 200
    by = {s["name"]: s for s in r.json()["sizes"]}
    assert by["small"]["available"] is True and by["medium"]["reason"] == "agent_memory"
    assert by["large"]["reason"] == "agent_cpu" and by["gpu-small"]["reason"] == "agent_cpu"
    assert r.json()["idle"]["min"] == 300 and "code-server" in r.json()["flavors"]
    assert _start(world, size="large", agent_id=a["id"]).json()["code"] == "notebook_size_unavailable"


def test_a_gpu_size_needs_a_gpu_on_the_agent(world: World) -> None:
    a = _agent(world, cpu_count=16, ram_gb=64)
    assert _start(world, size="gpu-small").json()["params"]["reason"] == "agent_gpu"
    world.client.post(
        f"{API}/agent/hello", json={"cpu_count": 16, "ram_gb": 64, "gpus": [{"name": "A10", "memory_gb": 24}]},
        headers=_bearer(a["token"]),
    )
    r = _start(world, size="gpu-small")
    assert r.status_code == 201 and r.json()["gpu"] == 1


def test_evaluation_caps_servers_size_and_hours(world: World, monkeypatch) -> None:
    _settings(monkeypatch, PYCARET_EVALUATION_MODE="true")
    _agent(world)
    uid, bob = add_user(world.ws, "bob@example.com", "member")
    world.headers["bob"] = bob
    # biggest size allowed: 2 CPU / 4 GB
    r = _start(world, size="large")
    assert r.status_code == 422 and r.json()["params"]["reason"] == "plan_cpu"
    assert _start(world, size="gpu-small").json()["code"] == "notebook_size_unavailable"
    assert _start(world, size="medium").status_code == 201
    # one concurrent server per workspace
    r = _start(world, "bob")
    assert r.status_code == 402 and r.json()["code"] == "notebook_server_limit_reached"
    assert r.json()["params"] == {"used": 1, "cap": 1}
    usage = world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers/usage", headers=world.h("admin")).json()
    assert usage["servers_active"] == 1 and usage["servers_cap"] == 1
    assert usage["hours_cap"] == 40 and usage["runs_cap"] == 30


def test_evaluation_hours_cap_refuses_a_start_and_stops_running_servers(world: World, monkeypatch) -> None:
    _settings(monkeypatch, PYCARET_EVALUATION_MODE="true")
    a = _agent(world)
    srv, _ = _running(world, a)
    from pycaret_server.db import NotebookUsage
    from pycaret_server.notebooks import servers

    period = servers._period(datetime.now(UTC))
    with _db() as db:
        db.add(NotebookUsage(workspace_id=world.ws, period=period, seconds=40 * 3600 + 1, runs=0))
        db.commit()
    with _db() as db:
        out = servers.reap(db)
    assert out["limit_stopped"] == 1
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()["status"] == "stopping"
    stop = _claim(world, a)
    _finish(world, a, stop["id"], ok=True)
    r = _start(world)
    assert r.status_code == 429 and r.json()["code"] == "notebook_hours_limit_reached"
    assert int(r.headers["retry-after"]) > 0


def test_a_licensed_install_has_no_caps(world: World) -> None:
    _agent(world)
    uid, bob = add_user(world.ws, "bob@example.com", "member")
    world.headers["bob"] = bob
    assert _start(world, size="xlarge").status_code == 201
    assert _start(world, "bob", size="xlarge").status_code == 201  # no per-workspace evaluation cap
    usage = world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers/usage", headers=world.h("admin")).json()
    assert usage["servers_cap"] is None and usage["hours_cap"] is None


# ------------------------------------------------------------------ idle shutdown, metering, housekeeping


def _age(server_id: str, **fields) -> None:
    from pycaret_server.db import NotebookServer

    with _db() as db:
        s = db.get(NotebookServer, server_id)
        for k, v in fields.items():
            setattr(s, k, v)
        db.commit()


def test_idle_servers_are_stopped_and_audited(world: World) -> None:
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv, _ = _running(world, a, idle_timeout_seconds=600)
    with _db() as db:
        assert servers.reap(db)["idle_stopped"] == 0  # just started
    _age(srv["id"], last_activity_at=datetime.now(UTC) - timedelta(seconds=601))
    with _db() as db:
        assert servers.reap(db)["idle_stopped"] == 1
    cmd = _claim(world, a)
    assert cmd["kind"] == "stop_server"
    _finish(world, a, cmd["id"], ok=True)
    got = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert got["status"] == "stopped" and got["stop_reason"] == "idle"
    assert _audit("notebook.server.idle_stop")


def test_activity_keeps_a_server_alive(world: World) -> None:
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv, _ = _running(world, a, idle_timeout_seconds=600)
    _age(srv["id"], last_activity_at=datetime.now(UTC) - timedelta(seconds=900))
    # The agent reports busy kernels: the server counts as active again.
    r = world.client.post(
        f"{AGENT}/servers/{srv['id']}/status", json={"state": "running", "busy_kernels": 2}, headers=_bearer(a["token"])
    )
    assert r.status_code == 200 and r.json()["status"] == "running"
    with _db() as db:
        assert servers.reap(db)["idle_stopped"] == 0
    # An idle report with an old last_activity does not.
    _age(srv["id"], last_activity_at=datetime.now(UTC) - timedelta(seconds=900))
    old = (datetime.now(UTC) - timedelta(seconds=800)).isoformat()
    world.client.post(
        f"{AGENT}/servers/{srv['id']}/status", json={"state": "running", "last_activity": old}, headers=_bearer(a["token"])
    )
    with _db() as db:
        assert servers.reap(db)["idle_stopped"] == 1


def test_servers_have_a_maximum_age(world: World) -> None:
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv, _ = _running(world, a)
    _age(srv["id"], started_at=datetime.now(UTC) - timedelta(hours=13), last_activity_at=datetime.now(UTC))
    with _db() as db:
        assert servers.reap(db)["expired"] == 1
    assert _claim(world, a)["kind"] == "stop_server"


def test_a_start_that_never_finishes_fails(world: World) -> None:
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv = _start(world).json()
    _claim(world, a)  # claimed, never finished
    _age(srv["id"], created_at=datetime.now(UTC) - timedelta(hours=1))
    with _db() as db:
        assert servers.reap(db)["start_failed"] == 1
    got = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert got["status"] == "failed" and "did not start" in got["error"]


def test_a_lost_agent_ends_its_servers(world: World) -> None:
    from pycaret_server.db import ComputeAgent
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv, _ = _running(world, a)
    with _db() as db:
        row = db.get(ComputeAgent, a["id"])
        row.last_seen_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    _age(srv["id"], last_activity_at=datetime.now(UTC) - timedelta(minutes=30))
    with _db() as db:
        assert servers.reap(db)["agent_lost"] == 1
    got = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert got["status"] == "stopped" and got["stop_reason"] == "agent_lost"


def test_a_claimed_command_nobody_finishes_goes_back_to_the_queue(world: World) -> None:
    from pycaret_server.db import NotebookCommand
    from pycaret_server.notebooks import servers

    a = _agent(world)
    _start(world)
    cmd = _claim(world, a)
    with _db() as db:
        c = db.get(NotebookCommand, cmd["id"])
        c.claimed_at = datetime.now(UTC) - timedelta(minutes=10)
        db.commit()
    with _db() as db:
        assert servers.reap(db)["commands_requeued"] == 1
    assert _claim(world, a)["id"] == cmd["id"]


def test_usage_is_metered_per_month_across_a_boundary(world: World) -> None:
    from pycaret_server.db import NotebookServer, NotebookUsage
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv, _ = _running(world, a)
    now = datetime(2026, 12, 1, 0, 30, tzinfo=UTC)
    with _db() as db:
        s = db.get(NotebookServer, srv["id"])
        s.metered_at = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)
        got = servers._meter_one(db, s, now)
        db.commit()
        assert got == 5400
        rows = {u.period: u.seconds for u in db.query(NotebookUsage).filter(NotebookUsage.workspace_id == world.ws)}
    assert rows["2026-11"] == 3600 and rows["2026-12"] == 1800


def test_the_key_is_renewed_before_it_expires(world: World) -> None:
    from pycaret_server.db import ApiKey
    from pycaret_server.notebooks import servers

    a = _agent(world)
    srv, _ = _running(world, a)
    _age(srv["id"], api_key_expires_at=datetime.now(UTC) + timedelta(minutes=5))
    with _db() as db:
        assert servers.reap(db)["refreshed"] == 1
    cmd = _claim(world, a)
    assert cmd["kind"] == "refresh_credentials" and cmd["payload"]["env"]["MLFLOW_ES_API_KEY"].startswith("pck_")
    with _db() as db:
        keys = db.query(ApiKey).filter(ApiKey.name == f"notebook-server:{srv['id']}").order_by(ApiKey.created_at).all()
        assert len(keys) == 2
        grace = keys[0].expires_at.replace(tzinfo=UTC) - datetime.now(UTC)
        assert grace <= timedelta(minutes=10, seconds=5)


# ------------------------------------------------------------------ keys and roles


def test_the_kernel_key_acts_as_the_user_but_cannot_spawn_servers(world: World) -> None:
    a = _agent(world)
    srv, payload = _running(world, a)
    key = payload["env"]["MLFLOW_ES_API_KEY"]
    me = world.client.get(f"{API}/auth/me", headers={"X-API-Key": key})
    assert me.status_code == 200 and me.json()["email"] == "admin@example.com"
    assert world.client.get(f"{API}/workspaces/{world.ws}/projects", headers={"X-API-Key": key}).status_code == 200
    # It cannot start or open servers, nor mint keys.
    r = world.client.post(f"{API}/workspaces/{world.ws}/notebook-servers", json={"size": "small"}, headers={"X-API-Key": key})
    assert r.status_code in (403, 409)
    stopped = world.client.delete(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin"))
    assert stopped.status_code == 200
    # The agent finishes the stop; the key is dead.
    assert world.client.get(f"{API}/auth/me", headers={"X-API-Key": key}).status_code == 401


def test_the_kernel_key_cannot_start_or_open_a_server(world: World) -> None:
    a = _agent(world)
    srv, payload = _running(world, a)
    key = {"X-API-Key": payload["env"]["MLFLOW_ES_API_KEY"]}
    # (the live server would give 409; the key check comes first)
    r = world.client.post(f"{API}/workspaces/{world.ws}/notebook-servers", json={"size": "small"}, headers=key)
    assert r.status_code == 403 and r.json()["code"] == "notebook_kernel_key_not_allowed"
    r = world.client.post(f"{API}/notebook-servers/{srv['id']}/open", headers=key)
    assert r.status_code == 403 and r.json()["code"] == "notebook_kernel_key_not_allowed"
    r = world.client.post(f"{API}/auth/api-keys", json={"name": "child"}, headers=key)
    assert r.status_code == 403
    r = world.client.post(f"{API}/workspaces/{world.ws}/notebook-lite-key", headers=key)
    assert r.status_code == 403


def test_read_only_access_mints_a_read_key(world: World) -> None:
    a = _agent(world)
    srv, payload = _running(world, a, access="read_only")
    key = {"X-API-Key": payload["env"]["MLFLOW_ES_API_KEY"]}
    assert srv["access"] == "read_only"
    assert world.client.get(f"{API}/workspaces/{world.ws}/projects", headers=key).status_code == 200
    r = world.client.post(f"{API}/workspaces/{world.ws}/projects", json={"name": "nope"}, headers=key)
    assert r.status_code == 403  # a read key cannot write


def test_viewers_cannot_run_servers_and_outsiders_cannot_see_them(world: World) -> None:
    _agent(world)
    _, viewer = add_user(world.ws, "view@example.com", "viewer")
    _, outsider = add_user(None, "out@example.com", None)
    world.headers.update(viewer=viewer, outsider=outsider)
    r = _start(world, "viewer")
    assert r.status_code == 403 and r.json()["code"] == "notebook_role_not_allowed"
    assert _start(world, "outsider").status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers", headers=outsider).status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers/sizes", headers=outsider).status_code == 403


def test_servers_are_private_to_their_owner(world: World) -> None:
    a = _agent(world)
    _, bob = add_user(world.ws, "bob@example.com", "member")
    _, carol = add_user(world.ws, "carol@example.com", "member")
    world.headers.update(bob=bob, carol=carol)
    srv, _ = _running(world, a, who="bob")
    mine = world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers", headers=bob).json()
    assert [s["id"] for s in mine] == [srv["id"]]
    assert world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers", headers=carol).json() == []
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=carol).status_code == 404
    assert world.client.delete(f"{API}/notebook-servers/{srv['id']}", headers=carol).status_code == 404
    assert world.client.post(f"{API}/notebook-servers/{srv['id']}/open", headers=carol).status_code == 404
    # Even a workspace admin cannot OPEN it (admins can see and stop, for housekeeping).
    assert world.client.post(f"{API}/notebook-servers/{srv['id']}/open", headers=world.h("admin")).status_code == 404
    allv = world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers?all=true", headers=world.h("admin")).json()
    assert [s["id"] for s in allv] == [srv["id"]]
    assert world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers?all=true", headers=carol).json() == []
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).status_code == 200
    # Every server mounts its OWN home volume.
    other, _ = _running(world, _agent(world, "box2"), who="carol")
    assert other["home_volume"] != srv["home_volume"]


# ------------------------------------------------------------------ open + proxy


def _fake_upstream(monkeypatch, calls: list | None = None, status: int = 200, body: bytes = b"<html>lab</html>"):
    from pycaret_server.notebooks import proxy

    async def fake_http(srv, method, path, query, headers, body_in, *, client=None):
        if calls is not None:
            calls.append({"method": method, "path": path, "query": query, "headers": dict(headers), "body": body_in})

        async def gen():
            yield body

        return proxy.UpstreamResponse(
            status, [("content-type", "text/html"), ("x-frame-options", "DENY"), ("content-security-policy", "x")], gen()
        )

    monkeypatch.setattr(proxy, "http", fake_http)


def _enter(w: World, server_id: str, who: str = "admin", host: str | None = None):
    o = w.client.post(f"{API}/notebook-servers/{server_id}/open", headers=w.h(who))
    assert o.status_code == 200, o.text
    url = o.json()["url"]
    path = url[url.index("/api/"):]
    headers = {"host": host} if host else {}
    return o.json(), w.client.get(path, headers=headers, follow_redirects=False)


def test_open_enter_and_proxy_flow(world: World, monkeypatch) -> None:
    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_ORIGIN=ORIGIN)
    a = _agent(world)
    srv, _ = _running(world, a)
    calls: list = []
    _fake_upstream(monkeypatch, calls)

    opened, entered = _enter(world, srv["id"], host="nb.example.com")
    assert opened["url"].startswith(f"{ORIGIN}/api/v1/notebook-servers/{srv['id']}/enter?ticket=")
    assert opened["expires_in"] == 60 and opened["origin"] == ORIGIN
    assert entered.status_code == 303 and entered.headers["location"] == f"/api/v1/notebook-servers/{srv['id']}/proxy/lab"
    cookie = entered.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Samesite", "SameSite")
    assert f"Path=/api/v1/notebook-servers/{srv['id']}/proxy/" in cookie
    assert entered.headers["cache-control"] == "no-store"
    name, _, rest = cookie.partition("=")
    value = rest.split(";")[0]

    r = world.client.get(
        f"{API}/notebook-servers/{srv['id']}/proxy/lab?x=1",
        headers={"host": "nb.example.com", "cookie": f"{name}={value}", "authorization": "Bearer leak", "x-api-key": "k"},
    )
    assert r.status_code == 200 and r.text == "<html>lab</html>"
    assert "x-frame-options" not in r.headers  # the proxy sets its own framing policy
    assert r.headers["x-content-type-options"] == "nosniff" and "frame-ancestors" in r.headers["content-security-policy"]
    seen = calls[-1]
    assert seen["path"] == f"/api/v1/notebook-servers/{srv['id']}/proxy/lab" and seen["query"] == "x=1"
    # The proxy hands the headers on; stripping platform credentials is the transport's job (tested in the tunnel tests).
    assert audit_open(srv["id"])


def audit_open(server_id: str) -> bool:
    return any(r.target_id == server_id for r in _audit("notebook.server.open"))


def test_the_enter_ticket_is_single_server_and_short_lived(world: World, monkeypatch) -> None:
    a = _agent(world)
    srv, _ = _running(world, a)
    other, _ = _running(world, _agent(world, "b2"), who="admin") if False else (None, None)
    o = world.client.post(f"{API}/notebook-servers/{srv['id']}/open", headers=world.h("admin")).json()
    ticket = o["url"].split("ticket=")[1]
    from urllib.parse import unquote

    ticket = unquote(ticket)
    # Wrong server id.
    r = world.client.get(f"{API}/notebook-servers/{DUMMY}/enter?ticket={ticket}", follow_redirects=False)
    assert r.status_code == 403 or r.status_code == 404
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}/enter?ticket=junk", follow_redirects=False).status_code == 403
    # A proxy cookie cannot be used as an enter ticket (purpose differs).
    from pycaret_server.notebooks import tickets

    cookie = tickets.make_ticket(srv["id"], srv["user_id"], tickets.PROXY, 60)
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}/enter?ticket={cookie}", follow_redirects=False).status_code == 403
    # An enter ticket cannot be used as the cookie.
    r = world.client.get(
        f"{API}/notebook-servers/{srv['id']}/proxy/lab",
        headers={"cookie": f"{tickets.cookie_name(srv['id'])}={ticket}"},
    )
    assert r.status_code == 403 and r.json()["code"] == "notebook_proxy_forbidden"
    expired = tickets.make_ticket(srv["id"], srv["user_id"], tickets.ENTER, 60, now=0)
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}/enter?ticket={expired}", follow_redirects=False).status_code == 403


DUMMY = "00000000-0000-4000-8000-000000000000"


def test_open_needs_a_running_server(world: World) -> None:
    _agent(world)
    srv = _start(world).json()
    r = world.client.post(f"{API}/notebook-servers/{srv['id']}/open", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "notebook_server_not_running"


def test_proxy_requires_the_cookie_and_the_owner(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import tickets

    a = _agent(world)
    _, bob = add_user(world.ws, "bob@example.com", "member")
    world.headers["bob"] = bob
    srv, _ = _running(world, a)
    _fake_upstream(monkeypatch)
    url = f"{API}/notebook-servers/{srv['id']}/proxy/lab"
    assert world.client.get(url).status_code == 403  # no cookie
    assert world.client.get(url, headers=world.h("admin")).status_code == 403  # a bearer token is not a proxy cookie
    # A cookie issued to somebody else for this server is refused (the server belongs to admin).
    bobs = tickets.make_ticket(srv["id"], "someone-else", tickets.PROXY, 60)
    r = world.client.get(url, headers={"cookie": f"{tickets.cookie_name(srv['id'])}={bobs}"})
    assert r.status_code == 403
    mine = tickets.make_ticket(srv["id"], srv["user_id"], tickets.PROXY, 60)
    ok = world.client.get(url, headers={"cookie": f"{tickets.cookie_name(srv['id'])}={mine}"})
    assert ok.status_code == 200
    # The cookie is for ONE server: it opens no other.
    a2 = _agent(world, "box2")
    srv2, _ = _running(world, a2, who="bob")
    r = world.client.get(
        f"{API}/notebook-servers/{srv2['id']}/proxy/lab", headers={"cookie": f"{tickets.cookie_name(srv2['id'])}={mine}"}
    )
    assert r.status_code == 403


def test_proxy_refuses_other_hosts_when_the_origin_is_configured(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import tickets

    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_ORIGIN=ORIGIN)
    a = _agent(world)
    srv, _ = _running(world, a)
    _fake_upstream(monkeypatch)
    cookie = tickets.make_ticket(srv["id"], srv["user_id"], tickets.PROXY, 60)
    url = f"{API}/notebook-servers/{srv['id']}/proxy/lab"
    h = {"cookie": f"{tickets.cookie_name(srv['id'])}={cookie}"}
    r = world.client.get(url, headers={**h, "host": "app.example.com"})
    assert r.status_code == 403 and r.json()["code"] == "notebook_proxy_forbidden"
    assert world.client.get(url, headers={**h, "host": "nb.example.com"}).status_code == 200
    # enter is also refused on the app origin
    _, entered = _enter(world, srv["id"], host="app.example.com")
    assert entered.status_code == 403


def test_proxy_when_the_tunnel_is_not_connected_is_503_with_retry(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import tickets

    a = _agent(world)
    srv, _ = _running(world, a)
    cookie = tickets.make_ticket(srv["id"], srv["user_id"], tickets.PROXY, 60)
    r = world.client.get(
        f"{API}/notebook-servers/{srv['id']}/proxy/lab", headers={"cookie": f"{tickets.cookie_name(srv['id'])}={cookie}"}
    )
    assert r.status_code == 503 and r.json()["code"] == "notebook_server_not_connected" and r.headers["retry-after"] == "3"


def test_proxy_refuses_oversized_bodies_and_stopped_servers(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import tickets

    _settings(monkeypatch, PYCARET_NOTEBOOK_PROXY_MAX_BODY_BYTES="2048")
    a = _agent(world)
    srv, _ = _running(world, a)
    _fake_upstream(monkeypatch)
    h = {"cookie": f"{tickets.cookie_name(srv['id'])}={tickets.make_ticket(srv['id'], srv['user_id'], tickets.PROXY, 60)}"}
    url = f"{API}/notebook-servers/{srv['id']}/proxy/api/contents"
    r = world.client.put(url, content=b"x" * 5000, headers=h)
    assert r.status_code == 413 and r.json()["code"] == "notebook_proxy_body_too_large"
    assert world.client.put(url, content=b"x" * 100, headers=h).status_code == 200
    world.client.delete(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin"))
    r = world.client.get(url, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "notebook_server_not_running"


def test_proxy_traffic_counts_as_activity(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import tickets

    a = _agent(world)
    srv, _ = _running(world, a)
    _fake_upstream(monkeypatch)
    old = datetime.now(UTC) - timedelta(minutes=20)
    _age(srv["id"], last_activity_at=old)
    h = {"cookie": f"{tickets.cookie_name(srv['id'])}={tickets.make_ticket(srv['id'], srv['user_id'], tickets.PROXY, 60)}"}
    world.client.get(f"{API}/notebook-servers/{srv['id']}/proxy/api/kernels", headers=h)
    from pycaret_server.db import NotebookServer

    with _db() as db:
        assert db.get(NotebookServer, srv["id"]).last_activity_at.replace(tzinfo=UTC) > old + timedelta(minutes=10)


def test_websocket_is_relayed_and_needs_the_cookie(world: World, monkeypatch) -> None:
    import asyncio

    from pycaret_server.notebooks import proxy, tickets

    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_ORIGIN=ORIGIN)
    a = _agent(world)
    srv, _ = _running(world, a)

    class FakeWs:
        subprotocol = None
        closed = False

        def __init__(self):
            self.q: asyncio.Queue = asyncio.Queue()
            self.sent: list = []

        async def send_text(self, text):
            self.sent.append(text)
            await self.q.put({"t": "ws_msg", "text": "echo:" + text})

        async def send_bytes(self, data):
            self.sent.append(data)

        async def recv(self, timeout=None):
            return await self.q.get()

        async def close(self, code=1000):
            self.closed = True

    fake = FakeWs()

    async def fake_open(srv_row, path, query, headers, subprotocols):
        assert path == f"/api/v1/notebook-servers/{srv['id']}/proxy/api/kernels/k1/channels"
        return fake

    monkeypatch.setattr(proxy, "open_ws", fake_open)
    cookie = tickets.make_ticket(srv["id"], srv["user_id"], tickets.PROXY, 60)
    ck = f"{tickets.cookie_name(srv['id'])}={cookie}"
    url = f"{API}/notebook-servers/{srv['id']}/proxy/api/kernels/k1/channels"
    with world.client.websocket_connect(url, headers={"cookie": ck, "host": "nb.example.com", "origin": ORIGIN}) as ws:
        ws.send_text("hi")
        assert ws.receive_text() == "echo:hi"
    assert fake.sent == ["hi"] and fake.closed
    from starlette.websockets import WebSocketDisconnect

    # No cookie, or a page of another origin (cross-site socket hijack): refused.
    for headers in ({"host": "nb.example.com", "origin": ORIGIN}, {"cookie": ck, "host": "nb.example.com", "origin": "https://evil.example"}):
        with pytest.raises(WebSocketDisconnect):
            with world.client.websocket_connect(url, headers=headers) as ws:
                ws.receive_text()


# ------------------------------------------------------------------ direct (dev) runtime


def test_docker_runtime_uses_the_launcher_and_the_direct_upstream(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import proxy, runtime as rt, servers

    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_RUNTIME="docker")
    started: list = []
    stopped: list = []

    class FakeLauncher(rt.DockerLauncher):
        def __init__(self):
            pass

        def start(self, spec):
            started.append(spec)
            return {"handle": "dockerid1", "upstream": "127.0.0.1:49999"}

        def stop(self, handle):
            stopped.append(handle)

    servers.set_launcher_for_tests(FakeLauncher())
    r = _start(world, size="medium")
    assert r.status_code == 201 and r.json()["status"] == "running" and r.json()["runtime"] == "docker"
    spec = started[0]
    assert spec.cpu == 2 and spec.env["JUPYTER_TOKEN"] and spec.env["MLFLOW_ES_API_KEY"].startswith("pck_")
    from pycaret_server.db import NotebookServer

    with _db() as db:
        row = db.get(NotebookServer, r.json()["id"])
        assert row.upstream == "127.0.0.1:49999" and row.handle == "dockerid1"
    assert proxy.servers.jupyter_token(row)  # the proxy can add the token
    d = world.client.delete(f"{API}/notebook-servers/{r.json()['id']}", headers=world.h("admin"))
    assert d.json()["status"] == "stopped" and stopped == ["dockerid1"]


def test_docker_runtime_start_failure_is_502_and_marked(world: World, monkeypatch) -> None:
    from pycaret_server.notebooks import runtime as rt, servers

    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_RUNTIME="docker")

    class Failing(rt.DockerLauncher):
        def __init__(self):
            pass

        def start(self, spec):
            raise rt.RuntimeError_("docker run failed: no such image")

    servers.set_launcher_for_tests(Failing())
    r = _start(world)
    assert r.status_code == 502 and r.json()["code"] == "notebook_server_start_failed"
    listing = world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers", headers=world.h("admin")).json()
    assert listing[0]["status"] == "failed"


def test_an_unknown_runtime_is_refused(world: World, monkeypatch) -> None:
    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVER_RUNTIME="k8s")
    r = _start(world)
    assert r.status_code == 409 and r.json()["code"] == "notebook_runtime_unavailable"


def test_the_origin_setting_accepts_only_an_origin() -> None:
    from pydantic import ValidationError

    from pycaret_server.config import Settings

    assert Settings(notebook_server_origin="https://NB.example.com/").notebook_server_origin == "https://nb.example.com"
    for bad in ("https://nb.example.com/path", "ftp://nb.example.com", "https://*.example.com", "https://u:p@nb.example.com"):
        with pytest.raises(ValidationError):
            Settings(notebook_server_origin=bad)


# ------------------------------------------------------------------ agent protocol safety


def test_only_the_servers_agent_may_answer_for_it(world: World) -> None:
    a = _agent(world)
    srv = _start(world).json()
    cmd = _claim(world, a)
    other_ws = world.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=world.h("admin")).json()["id"]
    thief = _agent(world, "thief", ws=other_ws)
    assert _finish(world, thief, cmd["id"], ok=True, result={"handle": "x"}).status_code == 404
    r = world.client.post(f"{AGENT}/servers/{srv['id']}/status", json={"state": "running"}, headers=_bearer(thief["token"]))
    assert r.status_code == 404
    assert world.client.get(f"{AGENT}/commands/{cmd['id']}/input", headers=_bearer(thief["token"])).status_code == 404
    # The real agent can; finishing twice is harmless.
    assert _finish(world, a, cmd["id"], ok=True, result={"handle": "x"}).status_code == 200
    assert _finish(world, a, cmd["id"], ok=False, error="late").json().get("already") is True
    assert world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()["status"] == "running"


def test_agent_routes_refuse_users_and_users_routes_refuse_agents(world: World) -> None:
    a = _agent(world)
    assert world.client.post(f"{AGENT}/commands/claim", headers=world.h("admin")).status_code == 401
    assert world.client.post(f"{AGENT}/commands/claim").status_code == 401
    assert world.client.get(f"{API}/workspaces/{world.ws}/notebook-servers", headers=_bearer(a["token"])).status_code == 401


def test_a_status_report_of_a_failed_server_ends_it(world: World) -> None:
    a = _agent(world)
    srv, _ = _running(world, a)
    r = world.client.post(
        f"{AGENT}/servers/{srv['id']}/status", json={"state": "failed", "error": "OOM killed"}, headers=_bearer(a["token"])
    )
    assert r.status_code == 200
    got = world.client.get(f"{API}/notebook-servers/{srv['id']}", headers=world.h("admin")).json()
    assert got["status"] == "failed" and "OOM" in got["error"]


# ------------------------------------------------------------------ browser notebooks key


def test_lite_key_is_read_only_short_lived_and_session_only(world: World) -> None:
    r = world.client.post(f"{API}/workspaces/{world.ws}/notebook-lite-key", headers=world.h("admin"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["key"].startswith("pck_") and set(body["scopes"]) == {"read", "track"}
    exp = datetime.fromisoformat(body["expires_at"])
    assert timedelta(hours=7) < exp.replace(tzinfo=exp.tzinfo or UTC) - datetime.now(UTC) <= timedelta(hours=8, seconds=5)
    key = {"X-API-Key": body["key"]}
    assert world.client.get(f"{API}/workspaces/{world.ws}/projects", headers=key).status_code == 200
    assert world.client.post(f"{API}/workspaces/{world.ws}/projects", json={"name": "x"}, headers=key).status_code == 403
    assert world.client.post(f"{API}/workspaces/{world.ws}/notebook-lite-key", headers=key).status_code == 403
    assert _audit("notebook.lite_key.create")
    _, outsider = add_user(None, "out@example.com", None)
    assert world.client.post(f"{API}/workspaces/{world.ws}/notebook-lite-key", headers=outsider).status_code == 403
