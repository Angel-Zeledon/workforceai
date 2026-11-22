"""MCP tool surface over the in-memory transport, platform API mocked with respx."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
import respx
from mcp.client import Client as MCPClient

from mlflow_es_mcp import ServerConfig, build_server
from mlflow_es_mcp.safe_fetch import UnsafeURLError, check_url

BASE = "https://api.test"
API = f"{BASE}/api/v1"
CFG = ServerConfig(base_url=BASE, api_key="pck_stdio", extra_client_kwargs={"max_retries": 0})

READ_ONLY = {
    "list_projects",
    "list_datasets",
    "describe_dataset",
    "get_run_status",
    "get_leaderboard",
    "get_drift_report",
}
REQUIRES_CONFIRM = {"start_training_run", "register_model", "deploy_model"}


def call(server, name: str, args: dict[str, Any] | None = None):
    async def go():
        async with MCPClient(server) as c:
            return await c.call_tool(name, args or {})

    return asyncio.run(go())


def payload(result) -> dict[str, Any]:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


def test_tool_catalogue_and_annotations():
    async def go():
        async with MCPClient(build_server(CFG)) as c:
            return (await c.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == READ_ONLY | REQUIRES_CONFIRM | {"upload_dataset", "predict"}
    for name, tool in tools.items():
        assert tool.description and tool.input_schema["type"] == "object"
        assert "ctx" not in tool.input_schema["properties"]
        assert tool.annotations.read_only_hint is (name in READ_ONLY), name
    for name in REQUIRES_CONFIRM:
        assert "confirm" in tools[name].input_schema["properties"]
        assert tools[name].annotations.idempotent_hint is False
    assert tools["start_training_run"].meta["mlflow.es/costly"] is True
    scopes = {name: t.meta["mlflow.es/scope"] for name, t in tools.items()}
    assert {n for n, sc in scopes.items() if sc == "read"} == READ_ONLY
    assert scopes["predict"] == "predict"
    assert {n for n, sc in scopes.items() if sc == "write"} == REQUIRES_CONFIRM | {"upload_dataset"}


@respx.mock
def test_list_projects_uses_stdio_key():
    ws = respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(200, json=[{"id": "w1", "name": "Default"}])
    )
    respx.get(f"{API}/workspaces/w1/projects").mock(
        return_value=httpx.Response(200, json=[{"id": "p1", "name": "Churn", "my_role": "owner"}])
    )
    out = payload(call(build_server(CFG), "list_projects"))
    assert out["workspaces"][0]["projects"] == [
        {"project_id": "p1", "name": "Churn", "role": "owner"}
    ]
    assert ws.calls.last.request.headers["x-api-key"] == "pck_stdio"


@respx.mock
def test_costly_tools_preview_without_confirm():
    server = build_server(CFG)
    out = payload(
        call(
            server,
            "start_training_run",
            {"project_id": "p1", "dataset_id": "d1", "target": "y", "fold_strategy": "kfold"},
        )
    )
    assert out["status"] == "preview" and out["would_start"]["fold_strategy"] == "kfold"
    assert respx.calls.call_count == 0  # training preview reaches nothing


@respx.mock
def test_deploy_preview_reads_pipeline_and_slug_but_writes_nothing():
    respx.get(f"{API}/pipelines/pi").mock(
        return_value=httpx.Response(
            200, json={"id": "pi", "workspace_id": "w1", "name": "churn", "version": 3}
        )
    )
    respx.get(f"{API}/workspaces/w1/deployments").mock(
        return_value=httpx.Response(200, json=[{"id": "d0", "endpoint_slug": "taken-v1"}])
    )
    server = build_server(CFG)
    out = payload(
        call(
            server,
            "deploy_model",
            {"pipeline_id": "pi", "endpoint_slug": "x-v1", "auth_mode": "public"},
        )
    )
    assert out["status"] == "preview" and "unauthenticated" in out["warning"]
    assert out["would_deploy"]["model"] == {"name": "churn", "version": 3}
    assert out["would_deploy"]["slug_available"] is True
    taken = payload(
        call(server, "deploy_model", {"pipeline_id": "pi", "endpoint_slug": "taken-v1"})
    )
    assert taken["would_deploy"]["slug_available"] is False
    assert all(c.request.method == "GET" for c in respx.calls)


@respx.mock
def test_deploy_preview_unknown_pipeline_is_an_error():
    respx.get(f"{API}/pipelines/nope").mock(
        return_value=httpx.Response(404, json={"detail": "pipeline not found"})
    )
    result = call(
        build_server(CFG), "deploy_model", {"pipeline_id": "nope", "endpoint_slug": "x-v1"}
    )
    assert result.is_error and "pipeline not found" in result.content[0].text


@respx.mock
def test_server_errors_are_not_echoed_to_the_model():
    respx.get(f"{API}/workspaces").mock(
        return_value=httpx.Response(500, text="Traceback (most recent call last): secret path")
    )
    result = call(build_server(CFG), "list_projects")
    assert result.is_error
    text = result.content[0].text
    assert "Traceback" not in text and "secret" not in text and "500" in text


@respx.mock
def test_start_training_run_with_confirm():
    exp = respx.post(f"{API}/projects/p1/experiments").mock(
        return_value=httpx.Response(201, json={"id": "e1"})
    )
    respx.post(f"{API}/experiments/e1/runs").mock(
        return_value=httpx.Response(
            202, json={"id": "r1", "experiment_id": "e1", "status": "queued"}
        )
    )
    out = payload(
        call(
            build_server(CFG),
            "start_training_run",
            {
                "project_id": "p1",
                "dataset_id": "d1",
                "target": "y",
                "task": "regression",
                "fold": 4,
                "setup_options": {"train_size": 0.8},
                "confirm": True,
            },
        )
    )
    assert out == {
        "status": "queued",
        "run_id": "r1",
        "experiment_id": "e1",
        "next": out["next"],
    }
    body = json.loads(exp.calls.last.request.content)
    assert body["task"] == "regression"
    assert body["setup_params"] == {"fold": 4, "train_size": 0.8}


@respx.mock
def test_register_defaults_to_best_trial_and_status_leaderboard():
    trials = {
        "items": [
            {"id": "t1", "model_id": "lr", "rank": 1, "status": "succeeded", "is_best": True},
            {"id": "t2", "model_id": "rf", "rank": 2, "status": "succeeded"},
            {"id": "t3", "model_id": "svm", "status": "running"},
        ]
    }
    respx.get(f"{API}/runs/r1/trials").mock(return_value=httpx.Response(200, json=trials))
    respx.get(f"{API}/runs/r1").mock(
        return_value=httpx.Response(200, json={"id": "r1", "status": "running"})
    )
    promote = respx.post(f"{API}/runs/r1/trials/t1/promote").mock(
        return_value=httpx.Response(201, json={"id": "pipe1", "name": "m", "version": 2})
    )
    server = build_server(CFG)
    status = payload(call(server, "get_run_status", {"run_id": "r1"}))
    assert status["trials_by_status"] == {"succeeded": 2, "running": 1}
    assert status["is_finished"] is False
    board = payload(call(server, "get_leaderboard", {"run_id": "r1"}))
    assert board["best_trial_id"] == "t1" and [t["trial_id"] for t in board["trials"]] == [
        "t1",
        "t2",
    ]
    out = payload(call(server, "register_model", {"run_id": "r1", "name": "m", "confirm": True}))
    assert out["pipeline_id"] == "pipe1" and out["version"] == 2
    assert promote.called


@respx.mock
def test_api_errors_become_tool_errors():
    respx.post(f"{API}/deployments/nope/predict").mock(
        return_value=httpx.Response(404, json={"detail": "deployment not found"})
    )
    result = call(build_server(CFG), "predict", {"endpoint_slug": "nope", "rows": [{"x": 1}]})
    assert result.is_error
    assert "deployment not found" in result.content[0].text


@respx.mock
def test_predict_and_drift():
    respx.post(f"{API}/deployments/m-v1/predict").mock(
        return_value=httpx.Response(200, json={"predictions": [0, 1], "latency_ms": 2})
    )
    respx.get(f"{API}/deployments/dep1/drift-reports").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "dr2",
                    "drift_score": 0.31,
                    "drift_status": "high",
                    "feature_drift_json": {},
                },
                {"id": "dr1", "drift_score": 0.05, "drift_status": "none"},
            ],
        )
    )
    server = build_server(CFG)
    out = payload(call(server, "predict", {"endpoint_slug": "m-v1", "rows": [{"a": 1}, {"a": 2}]}))
    assert out["predictions"] == [0, 1]
    drift = payload(call(server, "get_drift_report", {"deployment_id": "dep1"}))
    assert drift["latest"]["report_id"] == "dr2" and len(drift["history"]) == 2


@respx.mock
def test_upload_inline_csv_and_source_validation():
    route = respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
        return_value=httpx.Response(
            201, json={"id": "d9", "name": "t", "kind": "csv_upload", "config": {"rows": 1}}
        )
    )
    server = build_server(CFG)
    out = payload(
        call(server, "upload_dataset", {"workspace_id": "w1", "name": "t", "csv_text": "a\n1\n"})
    )
    assert out["dataset_id"] == "d9" and b'filename="t.csv"' in route.calls.last.request.content
    both = call(
        server,
        "upload_dataset",
        {"workspace_id": "w1", "name": "t", "csv_text": "a", "url": "https://x/y.csv"},
    )
    assert both.is_error and "exactly one" in both.content[0].text


def test_url_upload_uses_injected_fetcher():
    seen = []

    def fetch(url, max_bytes, timeout):
        seen.append(url)
        return b"a\n1\n", "y.csv"

    with respx.mock:
        respx.post(f"{API}/workspaces/w1/data-sources/upload").mock(
            return_value=httpx.Response(201, json={"id": "d1", "name": "y"})
        )
        out = payload(
            call(
                build_server(CFG, fetch=fetch),
                "upload_dataset",
                {"workspace_id": "w1", "name": "y", "url": "https://example.com/y.csv"},
            )
        )
    assert out["dataset_id"] == "d1" and seen == ["https://example.com/y.csv"]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x.csv",
        "http://169.254.169.254/latest",
        "http://[::1]/a",
        "file:///etc/passwd",
    ],
)
def test_safe_fetch_refuses_private_targets(url):
    with pytest.raises(UnsafeURLError):
        check_url(url)


def test_url_upload_refuses_loopback_by_default():
    result = call(
        build_server(CFG),
        "upload_dataset",
        {"workspace_id": "w1", "name": "y", "url": "http://localhost:8020/api/v1/admin"},
    )
    assert result.is_error and "non-public" in result.content[0].text


def test_stdio_without_key_is_a_clear_error():
    server = build_server(ServerConfig(base_url=BASE, api_key=None))
    result = call(server, "list_projects")
    assert result.is_error and "MLFLOW_ES_API_KEY" in result.content[0].text
