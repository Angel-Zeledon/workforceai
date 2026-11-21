"""Streamable HTTP app: bearer required, credential forwarded per request, no local files."""

from __future__ import annotations

from collections.abc import Generator

import httpx
import pytest
import respx
from starlette.testclient import TestClient

from mlflow_es_mcp.cli import main
from mlflow_es_mcp.http_app import create_http_app
from mlflow_es_mcp.server import ServerConfig

BASE = "https://api.test"
API = f"{BASE}/api/v1"
ACCEPT = "application/json, text/event-stream"


@pytest.fixture
def mcp_http() -> Generator[TestClient]:
    app = create_http_app(
        ServerConfig(base_url=BASE, extra_client_kwargs={"max_retries": 0}),
        allowed_hosts=["testserver"],
    )
    with TestClient(app) as client:
        yield client


def _call(client: TestClient, token: str | None, name: str, args: dict) -> httpx.Response:
    headers = {"Accept": ACCEPT}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        },
    )


def test_missing_bearer_is_401(mcp_http):
    resp = _call(mcp_http, None, "list_projects", {})
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"].startswith("Bearer")
    assert _call(mcp_http, "", "list_projects", {}).status_code == 401


@respx.mock
def test_api_key_and_jwt_forwarded_per_request(mcp_http):
    route = respx.get(f"{API}/workspaces").mock(return_value=httpx.Response(200, json=[]))

    resp = _call(mcp_http, "pck_alice", "list_projects", {})
    assert resp.status_code == 200
    assert resp.json()["result"]["structuredContent"] == {"workspaces": []}
    first = route.calls.last.request.headers
    assert first["x-pycaret-key"] == "pck_alice" and "authorization" not in first

    _call(mcp_http, "eyJ.jwt.sig", "list_projects", {})
    second = route.calls.last.request.headers
    assert second["authorization"] == "Bearer eyJ.jwt.sig" and "x-pycaret-key" not in second


@respx.mock
def test_api_authz_failure_surfaces_as_tool_error(mcp_http):
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(401, json={"detail": "invalid API key"})
    )
    body = _call(mcp_http, "pck_bad", "list_projects", {}).json()
    assert body["result"]["isError"] is True
    assert "invalid API key" in body["result"]["content"][0]["text"]


def test_path_upload_disabled_over_http(mcp_http, tmp_path):
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n")
    body = _call(
        mcp_http,
        "pck_x",
        "upload_dataset",
        {"workspace_id": "w1", "name": "s", "path": str(secret)},
    ).json()
    assert body["result"]["isError"] is True
    assert "stdio" in body["result"]["content"][0]["text"]


def test_cli_stdio_requires_key(monkeypatch, capsys):
    monkeypatch.delenv("MLFLOW_ES_API_KEY", raising=False)
    assert main(["--transport", "stdio"]) == 2
    assert "MLFLOW_ES_API_KEY" in capsys.readouterr().err


def test_host_and_origin_validated_by_default():
    # No allowlist configured: only loopback Host values are accepted.
    app = create_http_app(ServerConfig(base_url=BASE))
    with TestClient(app) as client:
        resp = _call(client, "pck_x", "list_projects", {})
        assert resp.status_code == 421
    app = create_http_app(
        ServerConfig(base_url=BASE),
        allowed_hosts=["mcp.example.com"],
        allowed_origins=["https://app.example.com"],
    )
    with TestClient(app, base_url="http://mcp.example.com") as client:
        headers = {"Accept": ACCEPT, "Authorization": "Bearer pck_x", "Origin": "https://evil.test"}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        assert client.post("/mcp", headers=headers, json=body).status_code == 403
        headers["Origin"] = "https://app.example.com"
        assert client.post("/mcp", headers=headers, json=body).status_code == 200
        del headers["Origin"]  # non-browser clients send none
        assert client.post("/mcp", headers=headers, json=body).status_code == 200


def test_localhost_is_allowed_without_configuration():
    app = create_http_app(ServerConfig(base_url=BASE))
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        headers = {"Accept": ACCEPT, "Authorization": "Bearer pck_x"}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        assert client.post("/mcp", headers=headers, json=body).status_code == 200
