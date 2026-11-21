"""Optional ``/mcp`` mount (PYCARET_MCP_ENABLED): off by default, bearer-gated,
and every tool call goes back through the REST API with the caller's key."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

pytest.importorskip("mlflow_es_mcp")

ACCEPT = "application/json, text/event-stream"


def _make_client(tmp_path, monkeypatch, *, enabled: bool) -> TestClient:
    db_file = tmp_path / "mcp.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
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
    client = _make_client(tmp_path, monkeypatch, enabled=True)
    # The mounted server reaches the API over HTTP; route that loopback call
    # through this same in-process app instead of a socket.
    import mlflow_es_mcp.server as mcp_server

    real = mcp_server.client_for_credential

    def in_process(config, credential):
        config.extra_client_kwargs = {"http_client": client, "max_retries": 0}
        config.base_url = "http://testserver"
        return real(config, credential)

    monkeypatch.setattr(mcp_server, "client_for_credential", in_process)
    with client:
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


def test_mount_is_off_by_default(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch, enabled=False) as client:
        assert client.post("/mcp", json={}).status_code == 404


def test_mounted_mcp_obeys_rest_auth(enabled: TestClient):
    boot = enabled.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert boot.status_code == 201
    token = boot.json()["access_token"]
    key = enabled.post(
        "/api/v1/auth/api-keys",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "mcp"},
    ).json()["token"]

    assert _rpc(enabled, "tools/list", {}, None).status_code == 401

    tools = _rpc(enabled, "tools/list", {}, key).json()["result"]["tools"]
    assert "start_training_run" in {t["name"] for t in tools}

    ok = _rpc(enabled, "tools/call", {"name": "list_projects", "arguments": {}}, key).json()
    workspaces = ok["result"]["structuredContent"]["workspaces"]
    assert [w["name"] for w in workspaces] == ["Default"]

    bad = _rpc(enabled, "tools/call", {"name": "list_projects", "arguments": {}}, "pck_forged")
    assert bad.json()["result"]["isError"] is True
    assert "invalid API key" in bad.json()["result"]["content"][0]["text"]
