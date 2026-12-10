"""Client, hook, operator and sensor against httpx.MockTransport (Airflow not required)."""

from __future__ import annotations

import json

import httpx
import pytest

from airflow_provider_mymlflow import get_provider_info
from airflow_provider_mymlflow.client import PyCaretApi, PyCaretRunFailed, PyCaretTimeout
from airflow_provider_mymlflow.hooks import PyCaretHook
from airflow_provider_mymlflow.operators import PyCaretRunPipelineOperator
from airflow_provider_mymlflow.sensors import PyCaretRunSensor


class Fake:
    """A tiny control plane: scripted run statuses."""

    def __init__(self, statuses, steps=None):
        self.statuses = list(statuses)
        self.steps = steps or []
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        self.calls.append((req.method, req.url.path, body))
        assert req.headers["authorization"] == "Bearer tok"
        path = req.url.path
        if req.method == "POST" and path.endswith("/runs"):
            return httpx.Response(202, json={"id": "r1", "status": "queued"})
        if req.method == "POST" and path.endswith("/cancel"):
            return httpx.Response(200, json={"status": "cancelled"})
        if path.endswith("/orchestration/pipelines"):
            return httpx.Response(200, json={"items": [{"id": "p9", "name": "churn"}]})
        if path == "/api/v1/orchestration/runs/r1":
            status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return httpx.Response(200, json={"id": "r1", "status": status, "steps": self.steps})
        return httpx.Response(404, json={"detail": "nope"})


def api(fake) -> PyCaretApi:
    return PyCaretApi("https://pc.test", "tok", transport=httpx.MockTransport(fake))


def hook(fake) -> PyCaretHook:
    return PyCaretHook(base_url="https://pc.test", token="tok", transport=httpx.MockTransport(fake))


def test_provider_info():
    info = get_provider_info()
    assert info["package-name"] == "airflow-provider-mymlflow"
    assert info["connection-types"][0]["connection-type"] == "pycaret"


def test_wait_polls_through_waiting_until_success():
    fake = Fake(["queued", "running", "waiting", "succeeded"])
    sleeps: list[float] = []
    run = api(fake).wait("r1", poll_interval=5, sleep=sleeps.append)
    assert run["status"] == "succeeded" and sleeps == [5, 5, 5]


def test_wait_failure_names_the_failed_step():
    fake = Fake(["failed"], steps=[{"key": "load", "status": "succeeded"}, {"key": "train", "status": "failed"}])
    with pytest.raises(PyCaretRunFailed) as ei:
        api(fake).wait("r1", sleep=lambda s: None)
    assert ei.value.failed_steps == ["train"] and "train" in str(ei.value)


def test_wait_timeout():
    fake = Fake(["running"])
    t = iter([0.0, 1.0, 100.0, 200.0])
    with pytest.raises(PyCaretTimeout):
        api(fake).wait("r1", timeout=10, sleep=lambda s: None, monotonic=lambda: next(t))


def test_operator_triggers_by_id_and_waits():
    fake = Fake(["running", "succeeded"])
    op = PyCaretRunPipelineOperator(
        task_id="t", pipeline_id="p1", pipeline_params={"a": 1}, version=2, poll_interval=0
    )
    op.hook = hook(fake)
    assert op.execute({}) == "r1"
    method, path, body = fake.calls[0]
    assert (method, path) == ("POST", "/api/v1/orchestration/pipelines/p1/runs")
    assert body == {"params": {"a": 1}, "version": 2}


def test_operator_resolves_name_and_can_skip_waiting():
    fake = Fake(["running"])
    op = PyCaretRunPipelineOperator(
        task_id="t", workspace_id="w1", pipeline_name="churn", wait_for_completion=False
    )
    op.hook = hook(fake)
    assert op.execute({}) == "r1"
    assert fake.calls[1][1] == "/api/v1/orchestration/pipelines/p9/runs"
    assert not any(c[1].endswith("/runs/r1") for c in fake.calls)  # no polling


def test_operator_failure_and_kill():
    fake = Fake(["failed"], steps=[{"key": "gate", "status": "failed"}])
    op = PyCaretRunPipelineOperator(task_id="t", pipeline_id="p1", poll_interval=0)
    op.hook = hook(fake)
    with pytest.raises(Exception, match="gate"):
        op.execute({})
    op.on_kill()
    assert fake.calls[-1][1] == "/api/v1/orchestration/runs/r1/cancel"


def test_operator_needs_a_target():
    with pytest.raises(ValueError):
        PyCaretRunPipelineOperator(task_id="t")


def test_sensor():
    s = PyCaretRunSensor(task_id="s", run_id="r1")
    s.hook = hook(Fake(["running"]))
    assert s.poke({}) is False
    s.hook = hook(Fake(["succeeded"]))
    assert s.poke({}) is True
    s.hook = hook(Fake(["cancelled"]))
    with pytest.raises(Exception):
        s.poke({})


def test_hook_needs_credentials_without_airflow():
    h = PyCaretHook()
    with pytest.raises(Exception):
        h.get_conn()
