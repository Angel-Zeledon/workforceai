"""Hosted ``/mcp`` endpoint (PYCARET_MCP_ENABLED): off by default, admitted by
``mcp_gate``, and every tool call goes back through the REST API with the
caller's key. Ends with a real MCP client session over in-process ASGI."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

pytest.importorskip("mlflow_es_mcp")

ACCEPT = "application/json, text/event-stream"


def _make_client(tmp_path, monkeypatch, *, enabled: bool) -> TestClient:
    db_file = tmp_path / "mcp.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_MCP_ENABLED", "true" if enabled else "false")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    return TestClient(create_app())


@pytest.fixture
def enabled(tmp_path, monkeypatch) -> Generator[TestClient]:
    monkeypatch.setenv("PYCARET_MCP_ALLOWED_HOSTS", "testserver")
    with _make_client(tmp_path, monkeypatch, enabled=True) as client:
        yield client


def _rpc(client: TestClient, method: str, params: dict, key: str | None):
    headers = {"Accept": ACCEPT}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return client.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    )


def _bootstrap(client: TestClient) -> str:
    boot = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert boot.status_code == 201
    return boot.json()["access_token"]


def _key(client: TestClient, token: str, scopes, workspace_id: str | None = None) -> str:
    r = client.post(
        "/api/v1/auth/api-keys",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "mcp", "scopes": list(scopes), "workspace_id": workspace_id},
    )
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _tool(client: TestClient, key: str, tool: str, /, **args) -> dict:
    r = _rpc(client, "tools/call", {"name": tool, "arguments": args}, key)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _ok(client: TestClient, key: str, tool: str, /, **args) -> dict:
    result = _tool(client, key, tool, **args)
    assert result["isError"] is False, result
    return result["structuredContent"]


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def test_mount_is_off_by_default(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, enabled=False) as client:
        assert client.post("/mcp", json={}).status_code == 404


def test_mounted_mcp_obeys_rest_auth(enabled: TestClient):
    token = _bootstrap(enabled)
    key = _key(enabled, token, ["read", "write", "predict"])

    tools = _rpc(enabled, "tools/list", {}, key).json()["result"]["tools"]
    assert {"start_training_run", "list_deployments"} <= {t["name"] for t in tools}
    ws = _ok(enabled, key, "list_workspaces")["workspaces"]
    assert [w["name"] for w in ws] == ["Default"]
    assert _ok(enabled, key, "list_deployments")["deployments"] == []

    # Scopes are the REST API's: a read key looks but does not write.
    read = _key(enabled, token, ["read"])
    args = {"workspace_id": ws[0]["workspace_id"], "name": "t", "csv_text": "a,b\n1,2\n"}
    denied = _tool(enabled, read, "upload_dataset", **args)
    assert denied["isError"] is True and "required scope" in denied["content"][0]["text"]

    # Inner REST calls are dispatched in process with the MCP caller's own
    # address, so the audit log (and per-IP limits) see the real client
    # ("testclient" under TestClient), never loopback.
    _ok(enabled, key, "upload_dataset", **args)
    from pycaret_server.db import AuditLog

    with _db() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.path.like("%/data-sources/upload"))).all()
        done = [r for r in rows if r.user_id is not None and r.status_code == 201]
        assert [r.ip_address for r in done] == ["testclient"]
        assert done[0].user_agent.startswith("mlflow-es-mcp/")
        # The MCP envelope itself (which carries the CSV) is not stored.
        assert db.scalars(select(AuditLog).where(AuditLog.path == "/mcp")).all() == []


def test_unauthenticated_requests_stop_at_the_gate(enabled: TestClient, monkeypatch):
    from pycaret_server.mcp_gate import McpGate

    token = _bootstrap(enabled)
    route = next(r for r in enabled.app.routes if getattr(r, "path", "") == "/mcp")
    assert isinstance(route.app, McpGate)

    async def never(scope, receive, send):  # pragma: no cover - must not run
        raise AssertionError("MCP code ran for an unauthenticated request")

    monkeypatch.setattr(route.app, "app", never)
    missing = _rpc(enabled, "tools/list", {}, None)
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"].startswith("Bearer")
    assert missing.json()["error"] == "missing_credentials"
    assert _rpc(enabled, "tools/list", {}, "pck_forged").json()["error"] == "invalid_api_key"
    # Session tokens are for the web app; cookies and query strings are not read.
    assert _rpc(enabled, "tools/list", {}, token).status_code == 401
    enabled.cookies.set("access_token", token)
    key = _key(enabled, token, ["read"])
    assert enabled.post(f"/mcp?api_key={key}", json={}).status_code == 401
    assert enabled.post("/mcp", headers={"X-API-Key": key}, json={}).status_code == 401
    for method in ("GET", "DELETE", "PUT"):
        r = enabled.request(method, "/mcp")
        assert r.status_code == 405 and r.headers["allow"] == "POST"


def test_revoked_demo_and_inactive_owners_are_refused(enabled: TestClient):
    from pycaret_server.db import ApiKey, User

    token = _bootstrap(enabled)
    key = _key(enabled, token, ["read"])
    assert _rpc(enabled, "tools/list", {}, key).status_code == 200

    with _db() as db:
        user = db.query(User).one()
        user.is_demo = True
        user.demo_expires_at = datetime(2099, 1, 1, tzinfo=UTC)
        db.commit()
    assert _rpc(enabled, "tools/list", {}, key).json()["error"] == "demo_restricted"
    with _db() as db:
        user = db.query(User).one()
        user.is_demo, user.is_active = False, False
        db.commit()
    assert _rpc(enabled, "tools/list", {}, key).status_code == 401
    with _db() as db:
        db.query(User).one().is_active = True
        db.query(ApiKey).one().revoked_at = datetime.now(UTC)
        db.commit()
    assert _rpc(enabled, "tools/list", {}, key).json()["error"] == "api_key_revoked"


def test_workspace_bound_key_over_mcp(enabled: TestClient):
    token = _bootstrap(enabled)
    h = {"Authorization": f"Bearer {token}"}
    first = enabled.get("/api/v1/workspaces", headers=h).json()[0]["id"]
    other = enabled.post("/api/v1/workspaces", json={"name": "Other"}, headers=h).json()["id"]
    key = _key(enabled, token, ["read", "write", "predict"], workspace_id=other)
    seen = _ok(enabled, key, "list_workspaces")["workspaces"]
    assert [w["workspace_id"] for w in seen] == [other]
    for name in ("list_datasets", "list_models", "list_deployments"):
        assert _tool(enabled, key, name, workspace_id=first)["isError"] is True, name
    up = _tool(enabled, key, "upload_dataset", workspace_id=first, name="x", csv_text="a,b\n1,2\n")
    assert up["isError"] is True


@pytest.mark.parametrize("setting", ["RATE_LIMIT_MCP_IP", "RATE_LIMIT_MCP_FAILURES"])
def test_bad_keys_are_rate_limited_per_ip(tmp_path, monkeypatch, setting):
    monkeypatch.setenv("PYCARET_MCP_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv(f"PYCARET_{setting}", "2")
    with _make_client(tmp_path, monkeypatch, enabled=True) as client:
        got = [_rpc(client, "tools/list", {}, f"pck_bad{i}") for i in range(3)]
        assert [r.status_code for r in got] == [401, 401, 429]
        assert int(got[-1].headers["retry-after"]) >= 1


def test_requests_are_rate_limited_per_key(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_MCP_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_MCP_KEY", "2")
    with _make_client(tmp_path, monkeypatch, enabled=True) as client:
        token = _bootstrap(client)
        key, spare = _key(client, token, ["read"]), _key(client, token, ["read"])
        codes = [_rpc(client, "tools/list", {}, key).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        assert _rpc(client, "tools/list", {}, spare).status_code == 200


def test_a_key_cannot_hold_many_calls_at_once(monkeypatch):
    from pycaret_server import mcp_gate

    monkeypatch.setattr(mcp_gate, "_admit", lambda scope: "key-1")

    async def main() -> list[int]:
        gate_open = asyncio.Event()
        entered = asyncio.Semaphore(0)

        async def slow(scope, receive, send):
            entered.release()
            await gate_open.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        gate = mcp_gate.McpGate(slow)
        statuses: list[int] = []

        async def call() -> None:
            async def send(message):
                if message["type"] == "http.response.start":
                    statuses.append(message["status"])

            await gate({"type": "http", "method": "POST", "headers": []}, None, send)

        running = [asyncio.create_task(call()) for _ in range(4)]
        for _ in range(4):
            await entered.acquire()
        await call()
        gate_open.set()
        await asyncio.gather(*running)
        assert gate._in_flight == {}
        return statuses

    assert asyncio.run(main()) == [429, 200, 200, 200, 200]


def test_keys_never_reach_the_logs(enabled: TestClient, caplog):
    token = _bootstrap(enabled)
    key = _key(enabled, token, ["read"])
    forged = "pck_" + "z" * 40
    with caplog.at_level(logging.DEBUG):
        _tool(enabled, key, "list_workspaces")
        _tool(enabled, key, "list_datasets", workspace_id="nope")
        _rpc(enabled, "tools/list", {}, forged)
    assert caplog.text and key not in caplog.text and forged not in caplog.text


def test_oversized_body_is_refused(enabled: TestClient):
    key = _key(enabled, _bootstrap(enabled), ["read"])
    r = enabled.post(
        "/mcp",
        headers={"Accept": ACCEPT, "Authorization": f"Bearer {key}"},
        content=b"x" * (4 * 1024 * 1024 + 1),
    )
    assert r.status_code == 413


def test_unlisted_host_and_origin_are_rejected(enabled: TestClient):
    key = _key(enabled, _bootstrap(enabled), ["read"])
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    h = {"Accept": ACCEPT, "Authorization": f"Bearer {key}"}
    assert enabled.post("/mcp", headers={**h, "Host": "evil.example"}, json=body).status_code == 421
    bad = enabled.post("/mcp", headers={**h, "Origin": "https://evil.example"}, json=body)
    assert bad.status_code == 403


def test_public_base_url_host_is_allowed_without_more_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("PYCARET_MCP_ALLOWED_HOSTS", raising=False)
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", "https://labs.mymlflow.com")
    with _make_client(tmp_path, monkeypatch, enabled=True) as client:
        key = _key(client, _bootstrap(client), ["read"])
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        h = {"Accept": ACCEPT, "Authorization": f"Bearer {key}"}
        good = client.post("/mcp", headers={**h, "Host": "labs.mymlflow.com"}, json=body)
        assert good.status_code == 200
        assert client.post("/mcp", headers=h, json=body).status_code == 421


def test_real_mcp_client_session(tmp_path, monkeypatch):
    """The official client: initialize, list tools, call some, over Streamable HTTP."""
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    monkeypatch.setenv("PYCARET_MCP_ALLOWED_HOSTS", "app.test")
    app = _make_client(tmp_path, monkeypatch, enabled=True).app

    async def main():
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://app.test", timeout=60
            ) as http,
        ):
            boot = await http.post(
                "/api/v1/setup/bootstrap",
                json={
                    "email": "admin@example.com",
                    "password": "supersecret",
                    "display_name": "Admin",
                    "workspace_name": "Default",
                },
            )
            minted = await http.post(
                "/api/v1/auth/api-keys",
                headers={"Authorization": f"Bearer {boot.json()['access_token']}"},
                json={"name": "mcp", "scopes": ["read", "write"]},
            )
            http.headers["Authorization"] = f"Bearer {minted.json()['token']}"
            async with (
                streamable_http_client("http://app.test/mcp", http_client=http) as streams,
                ClientSession(streams[0], streams[1]) as session,
            ):
                info = await session.initialize()
                tools = await session.list_tools()
                out = await session.call_tool("list_projects", {})
                preview = await session.call_tool(
                    "start_training_run",
                    {"project_id": "p", "dataset_id": "d", "target": "y"},
                )
                return info, tools, out, preview

    info, tools, out, preview = asyncio.run(main())
    assert info.server_info.name == "mlflow-es"
    assert "data written by other people" in info.instructions
    # Compare with the tool names the package declares (its TOOL_SCOPES map, keyed by
    # every registered tool), so adding a tool does not break this test.
    from mlflow_es_mcp.server import TOOL_SCOPES

    assert {t.name for t in tools.tools} == set(TOOL_SCOPES)
    assert out.structured_content["workspaces"][0]["name"] == "Default"
    assert preview.structured_content["status"] == "preview"
