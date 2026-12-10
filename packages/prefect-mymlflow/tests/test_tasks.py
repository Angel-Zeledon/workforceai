"""Tasks and flow against httpx.MockTransport (Prefect not required)."""

from __future__ import annotations

import json

import httpx
import pytest

from prefect_mymlflow import PyCaretCredentials, PyCaretRunFailed
from prefect_mymlflow import tasks


def make(statuses, steps=None):
    calls: list[tuple[str, str, dict]] = []
    seq = list(statuses)

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path, json.loads(req.content) if req.content else {}))
        assert req.headers["authorization"] == "Bearer tok"
        if req.method == "POST":
            return httpx.Response(202, json={"id": "r1", "status": "queued"})
        if req.url.path.endswith("/orchestration/pipelines"):
            return httpx.Response(200, json=[{"id": "p9", "name": "churn"}])
        status = seq.pop(0) if len(seq) > 1 else seq[0]
        return httpx.Response(200, json={"id": "r1", "status": status, "steps": steps or []})

    creds = PyCaretCredentials("https://pc.test", "tok", transport=httpx.MockTransport(handler))
    return creds, calls


def test_trigger_by_id_and_by_name():
    creds, calls = make(["queued"])
    assert tasks._trigger("p1", {"a": 1}, credentials=creds) == "r1"
    assert calls[0] == ("POST", "/api/v1/orchestration/pipelines/p1/runs", {"params": {"a": 1}})
    assert tasks._trigger(workspace_id="w", pipeline_name="churn", version=3, credentials=creds) == "r1"
    assert calls[-1][1] == "/api/v1/orchestration/pipelines/p9/runs" and calls[-1][2]["version"] == 3


def test_trigger_needs_a_target():
    with pytest.raises(ValueError):
        tasks._trigger(credentials=PyCaretCredentials("https://x", "t"))


def test_wait_success_and_failure(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    creds, _ = make(["running", "waiting", "succeeded"])
    assert tasks._wait("r1", poll_interval=0, credentials=creds)["status"] == "succeeded"
    creds, _ = make(["failed"], steps=[{"key": "train", "status": "failed"}])
    with pytest.raises(PyCaretRunFailed, match="train"):
        tasks._wait("r1", poll_interval=0, credentials=creds)


def test_flow_function_runs_trigger_then_wait(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    creds, calls = make(["succeeded"])
    out = tasks._run("p1", {"x": 1}, poll_interval=0, credentials=creds)
    assert out["status"] == "succeeded"
    assert [c[0] for c in calls] == ["POST", "GET"]


def test_credentials_from_env(monkeypatch):
    monkeypatch.setenv("PYCARET_URL", "https://env.test")
    monkeypatch.setenv("PYCARET_TOKEN", "t")
    api = PyCaretCredentials().api()
    assert str(api._http.base_url).startswith("https://env.test/api/v1")
    monkeypatch.delenv("PYCARET_TOKEN")
    with pytest.raises(ValueError):
        PyCaretCredentials().api()


def test_public_names_exist():
    assert callable(tasks.trigger_pipeline) and callable(tasks.wait_for_run) and callable(tasks.run_pipeline)
