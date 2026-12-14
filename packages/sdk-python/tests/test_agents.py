"""AI agents (agents-ship): runs, publishing, triggers, memory, evaluation (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c._http.sleep = lambda s: None
    return c


def body(route, i: int = 0) -> dict:
    return json.loads(route.calls[i].request.content)


@respx.mock
def test_run_waits_until_it_stops(client):
    start = respx.post(f"{API}/workspaces/w1/agents/a1/runs").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    seq = iter([{"id": "r1", "status": "running"}, {"id": "r1", "status": "waiting_approval"}])
    respx.get(f"{API}/workspaces/w1/agent-runs/r1").mock(
        side_effect=lambda req: httpx.Response(200, json=next(seq))
    )
    run = client.agents.run("w1", "a1", "go", thread="t1", wait=True, sleep=lambda s: None)
    assert run["status"] == "waiting_approval"
    assert body(start) == {"input": "go", "thread": "t1"}


@respx.mock
def test_publish_ask_and_move(client):
    pub = respx.post(f"{API}/workspaces/w1/agents/a1/publications").mock(
        return_value=httpx.Response(201, json={"id": "p1", "alias": "triage"})
    )
    ask = respx.post(f"{API}/workspaces/w1/agent-chat/triage").mock(
        return_value=httpx.Response(200, json={"status": "succeeded", "content": "ok"})
    )
    move = respx.patch(f"{API}/workspaces/w1/agent-publications/p1").mock(
        return_value=httpx.Response(200, json={"id": "p1", "version": 2})
    )
    client.agents.publish("w1", "a1", "triage", mcp=True)
    assert body(pub) == {"alias": "triage", "mcp": True}
    assert client.agents.ask("w1", "triage", "hi")["content"] == "ok"
    assert body(ask) == {"message": "hi"}
    assert client.agents.move("w1", "p1", 2)["version"] == 2
    assert body(move) == {"version": 2}


@respx.mock
def test_triggers_memory_eval_costs(client):
    trig = respx.post(f"{API}/workspaces/w1/agents/a1/triggers").mock(
        return_value=httpx.Response(201, json={"id": "t1", "secret": "agt_x"})
    )
    mem = respx.post(f"{API}/workspaces/w1/agents/a1/memories").mock(
        return_value=httpx.Response(201, json={"id": "m1"})
    )
    es = respx.post(f"{API}/workspaces/w1/agents/a1/eval-sets").mock(
        return_value=httpx.Response(201, json={"id": "s1"})
    )
    ev = respx.post(f"{API}/workspaces/w1/agent-eval-sets/s1/runs").mock(
        return_value=httpx.Response(202, json={"id": "e1", "status": "running"})
    )
    respx.get(f"{API}/workspaces/w1/agent-eval-runs/e1").mock(
        return_value=httpx.Response(200, json={"id": "e1", "status": "passed", "score": 1.0})
    )
    costs = respx.get(f"{API}/workspaces/w1/agent-costs").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    assert client.agents.add_trigger("w1", "a1", "webhook")["secret"] == "agt_x"
    assert body(trig)["kind"] == "webhook"
    client.agents.remember("w1", "a1", "the team meets on Mondays")
    assert body(mem) == {"text": "the team meets on Mondays"}
    client.agents.create_eval_set("w1", "a1", "smoke", [{"input": "x", "expected": "y"}])
    assert body(es)["cases"] == [{"input": "x", "expected": "y"}]
    assert (
        client.agents.evaluate("w1", "s1", version=2, wait=True, sleep=lambda s: None)["status"]
        == "passed"
    )
    assert body(ev) == {"version": 2}
    client.agents.costs("w1", days=7)
    assert costs.calls[0].request.url.params["days"] == "7"
