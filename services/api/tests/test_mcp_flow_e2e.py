"""The developer path of the hosted MCP against the REAL API (no mocks): the app runs in
process, training runs on the inline backend, and every tool call goes through the gate,
the REST auth and the real routes.

quick_train (CSV) -> leaderboard -> deploy_best -> call the endpoint with the example
body -> predictions + model block; explain_run; a coded error for an unknown target.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from collections.abc import Generator
from urllib.parse import urlparse

import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Test the source tree of the MCP package, not an older installed copy (as its own conftest does).
_SRC = Path(__file__).resolve().parents[3] / "packages" / "mcp-server"
if (_SRC / "mlflow_es_mcp" / "devpath.py").exists() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
    for _name in [m for m in sys.modules if m.split(".")[0] == "mlflow_es_mcp"]:
        del sys.modules[_name]

pytest.importorskip("mlflow_es_mcp")

ACCEPT = "application/json, text/event-stream"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "flow.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")
    monkeypatch.setenv("PYCARET_MCP_ENABLED", "true")
    monkeypatch.setenv("PYCARET_MCP_ALLOWED_HOSTS", "testserver")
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
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


def _iris_csv() -> str:
    from sklearn.datasets import load_iris

    iris = load_iris(as_frame=True)
    frame = iris.data.copy()
    frame.columns = ["sepal_length", "sepal_width", "petal_length", "petal_width"]
    frame["species"] = [iris.target_names[i] for i in iris.target]
    buf = io.StringIO()
    frame.to_csv(buf, index=False)
    return buf.getvalue()


def _session(client: TestClient) -> tuple[str, str]:
    boot = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert boot.status_code == 201, boot.text
    token = boot.json()["access_token"]
    return token, _mint(client, token, ["read", "write", "predict"])


def _mint(client: TestClient, token: str, scopes: list[str]) -> str:
    r = client.post(
        "/api/v1/auth/api-keys",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "editor", "scopes": scopes},
    )
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _tool(client: TestClient, key: str, name: str, **args) -> dict:
    r = client.post(
        "/mcp",
        headers={"Accept": ACCEPT, "Authorization": f"Bearer {key}"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _ok(client: TestClient, key: str, name: str, **args) -> dict:
    result = _tool(client, key, name, **args)
    assert result["isError"] is False, result
    return result["structuredContent"]


def test_csv_to_endpoint_to_prediction(client: TestClient):
    _token, key = _session(client)
    out = _ok(
        client,
        key,
        "quick_train",
        csv_text=_iris_csv(),
        target="species",
        time_budget_seconds=110,
    )
    assert out["task"] == "classification" and out["task_inferred_because"]
    run_id = out["run_id"]
    if out["status"] != "succeeded":  # slow machine: follow the run, as the tool tells the agent
        from pycaret_server.runs.orchestrator import get_orchestrator

        get_orchestrator().wait_for(run_id, timeout=scaled(120))
        status = _ok(client, key, "get_run_status", run_id=run_id)
        assert status["status"] == "succeeded", status
        out = {**out, **_ok(client, key, "explain_run", run_id=run_id)}
    board = out["leaderboard"]
    assert 1 <= len(board) <= 5 and board[0]["algorithm"] and board[0]["recipe"]
    assert out["main_metric"] and out["main_metric_meaning"]
    assert board[0][out["main_metric"]] is not None
    assert key not in json.dumps(out)

    # The summary comes from stored data and agrees with the leaderboard.
    why = _ok(client, key, "explain_run", run_id=run_id)
    assert why["status"] == "succeeded" and why["task"] == "classification"
    assert board[0]["algorithm"] in why["summary"]
    assert why["next"].startswith("deploy_best")

    dep = _ok(client, key, "deploy_best", run_id=run_id, auth_mode="api-key")
    assert dep["status"] == "deployed" and dep["auth_mode"] == "api-key"
    assert dep["model"]["algorithm"]["name"] and dep["model"]["run_id"] == run_id
    example = dep["example_request"]
    assert set(example["rows"][0]) == {
        "sepal_length",
        "sepal_width",
        "petal_length",
        "petal_width",
    }
    assert set(dep["snippets"]) == {"curl", "javascript", "python"}
    assert dep["endpoint_url"] in dep["snippets"]["curl"]
    assert key not in json.dumps(dep)

    # Call the endpoint the way the snippet does (the key goes in X-API-Key).
    path = urlparse(dep["endpoint_url"]).path
    assert path == f"/api/v1/deployments/{dep['endpoint_slug']}/predict"
    r = client.post(path, headers={"X-API-Key": key}, json=example)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["predictions"]) == 1
    assert body["model"]["algorithm"]["id"] == dep["model"]["algorithm"]["id"]
    # Without a key the endpoint refuses (it is never public from the MCP).
    assert client.post(path, json=example).status_code in (401, 403)


def test_unknown_target_is_a_coded_error_with_a_fix(client: TestClient):
    _token, key = _session(client)
    result = _tool(client, key, "quick_train", csv_text=_iris_csv(), target="nope")
    assert result["isError"] is True
    text = result["content"][0]["text"]
    assert "[code: target_column_not_found]" in text and "Fix:" in text
    assert "species" in text  # the real columns are listed


def test_api_refusals_carry_the_api_code_and_fix(client: TestClient):
    token, _key_unused = _session(client)
    # A read-only key: the REST API refuses the upload and the tool relays its message + fix.
    read_key = _mint(client, token, ["read"])
    result = _tool(client, read_key, "quick_train", csv_text=_iris_csv(), target="species")
    assert result["isError"] is True
    assert "Fix:" in result["content"][0]["text"]
