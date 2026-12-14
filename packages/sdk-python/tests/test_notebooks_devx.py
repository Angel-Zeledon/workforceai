"""Notebook servers: SSH keys at start, connect info and the SSH ticket."""

from __future__ import annotations

import json

import pytest
import respx

from mlflow_es import Client
from mlflow_es.errors import MlflowEsError

BASE = "https://api.test"
API = f"{BASE}/api/v1"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFake me@laptop"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for k in ("MLFLOW_ES_URL", "MLFLOW_ES_API_KEY", "MLFLOW_ES_TOKEN", "MLFLOW_ES_WORKSPACE_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MLFLOW_ES_CREDENTIALS_FILE", str(tmp_path / "cfg" / "credentials.json"))


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_start_server_sends_ssh_keys(client: Client) -> None:
    route = respx.post(f"{API}/workspaces/w1/notebook-servers").respond(
        201, json={"id": "s1", "workspace_id": "w1", "status": "pending", "ssh_enabled": True}
    )
    srv = client.notebooks.start_server("w1", flavor="code-server", ssh_public_keys=[KEY])
    body = json.loads(route.calls[0].request.content)
    assert body["ssh_public_keys"] == [KEY]
    assert body["flavor"] == "code-server"
    assert srv.ssh_enabled is True


@respx.mock
def test_start_server_without_keys_omits_the_field(client: Client) -> None:
    route = respx.post(f"{API}/workspaces/w1/notebook-servers").respond(
        201, json={"id": "s1", "workspace_id": "w1", "status": "pending"}
    )
    srv = client.notebooks.start_server("w1")
    assert "ssh_public_keys" not in json.loads(route.calls[0].request.content)
    assert srv.ssh_enabled is False


@respx.mock
def test_connect_returns_the_payload(client: Client) -> None:
    payload = {"server_id": "s1", "ssh": {"available": True, "host_alias": "mymlflow-s1"}}
    respx.get(f"{API}/notebook-servers/s1/connect").respond(200, json=payload)
    assert client.notebooks.connect("s1") == payload


@respx.mock
def test_ssh_ticket_posts_and_returns_the_ticket(client: Client) -> None:
    route = respx.post(f"{API}/notebook-servers/s1/ssh-ticket").respond(
        200, json={"ticket": "t", "expires_in": 60, "path": "/api/v1/notebook-servers/s1/ssh"}
    )
    out = client.notebooks.ssh_ticket("s1")
    assert route.called and out["ticket"] == "t" and out["expires_in"] == 60


@respx.mock
def test_ssh_ticket_not_enabled_is_an_error(client: Client) -> None:
    respx.post(f"{API}/notebook-servers/s1/ssh-ticket").respond(
        409, json={"detail": "off", "code": "notebook_ssh_not_enabled", "params": {}}
    )
    with pytest.raises(MlflowEsError):
        client.notebooks.ssh_ticket("s1")
