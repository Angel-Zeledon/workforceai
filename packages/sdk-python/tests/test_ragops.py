"""RAG pipelines, guardrails and agent evaluation (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client, WaitTimeoutError

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c._http.sleep = lambda s: None
    return c


def body(route) -> dict:
    return json.loads(route.calls[0].request.content)


@respx.mock
def test_pipeline_documents_query(client):
    create = respx.post(f"{API}/workspaces/w1/ragops/pipelines").mock(
        return_value=httpx.Response(201, json={"id": "p1", "name": "handbook"})
    )
    p = client.ragops.create_pipeline("w1", "handbook", config={"chunking": {"strategy": "fixed"}})
    assert p["id"] == "p1"
    assert body(create) == {
        "name": "handbook",
        "description": None,
        "config": {"chunking": {"strategy": "fixed"}},
    }

    add = respx.post(f"{API}/ragops/pipelines/p1/documents/text").mock(
        return_value=httpx.Response(201, json={"id": "d1"})
    )
    client.ragops.add_text("p1", "refunds", "Refunds take 14 days.")
    assert body(add) == {"name": "refunds", "text": "Refunds take 14 days."}

    up = respx.post(f"{API}/ragops/pipelines/p1/documents").mock(
        return_value=httpx.Response(201, json={"id": "d2"})
    )
    client.ragops.add_file("p1", b"hello world", filename="a.txt")
    assert b'filename="a.txt"' in up.calls[0].request.content

    q = respx.post(f"{API}/ragops/pipelines/p1/query").mock(
        return_value=httpx.Response(200, json={"passages": [], "backend": "exact", "mode": "hybrid"})
    )
    out = client.ragops.query("p1", "refund time", top_k=3)
    assert out["backend"] == "exact"
    assert body(q) == {"query": "refund time", "top_k": 3, "mode": None}

    kb = respx.post(f"{API}/ragops/pipelines/p1/documents/from-knowledge").mock(
        return_value=httpx.Response(201, json=[{"id": "d3"}])
    )
    assert client.ragops.from_knowledge("p1") == [{"id": "d3"}]
    assert body(kb) == {"document_ids": None}

    gone = respx.delete(f"{API}/ragops/pipelines/p1").mock(return_value=httpx.Response(204))
    assert client.ragops.delete_pipeline("p1") is None
    assert gone.called


@respx.mock
def test_ask_deploy(client):
    ask = respx.post(f"{API}/ragops/pipelines/p1/ask").mock(
        return_value=httpx.Response(200, json={"answer": "14 days [1]", "sources": []})
    )
    client.ragops.ask("p1", "when?", history=[{"role": "user", "content": "hi"}], session_id="s1")
    assert body(ask)["session_id"] == "s1"
    dep = respx.post(f"{API}/ragops/pipelines/p1/deploy").mock(
        return_value=httpx.Response(200, json={"id": "p1", "deployed": True})
    )
    client.ragops.deploy("p1", "support-rag")
    assert body(dep) == {"serve_name": "support-rag"}
    respx.delete(f"{API}/ragops/pipelines/p1/deploy").mock(
        return_value=httpx.Response(200, json={"id": "p1", "deployed": False})
    )
    assert client.ragops.undeploy("p1")["deployed"] is False


@respx.mock
def test_evaluate_waits_for_the_run(client):
    ev = respx.post(f"{API}/ragops/pipelines/p1/evaluate").mock(
        return_value=httpx.Response(202, json={"id": "r1", "status": "queued"})
    )
    replies = iter(
        [
            {"id": "r1", "status": "running"},
            {"id": "r1", "status": "succeeded", "result": {"metrics": {"mrr": 1}}},
        ]
    )
    respx.get(f"{API}/ragops/runs/r1").mock(
        side_effect=lambda req: httpx.Response(200, json=next(replies))
    )
    run = client.ragops.evaluate(
        "p1", "es1", judges=["groundedness"], judge_endpoint="judge", wait=True
    )
    assert run["status"] == "succeeded" and run["result"]["metrics"]["mrr"] == 1
    sent = body(ev)
    assert sent["judges"] == ["groundedness"] and sent["k_values"] == [1, 3, 5]


@respx.mock
def test_wait_run_times_out(client):
    respx.get(f"{API}/ragops/runs/r2").mock(
        return_value=httpx.Response(200, json={"id": "r2", "status": "running"})
    )
    with pytest.raises(WaitTimeoutError):
        client.ragops.wait_run("r2", timeout=0.0)


@respx.mock
def test_failed_run_is_returned_not_raised(client):
    respx.get(f"{API}/ragops/runs/r3").mock(
        return_value=httpx.Response(
            200, json={"id": "r3", "status": "failed", "error_code": "ragops_run_crashed"}
        )
    )
    assert client.ragops.wait_run("r3")["error_code"] == "ragops_run_crashed"


@respx.mock
def test_eval_sets_and_runs(client):
    c = respx.post(f"{API}/workspaces/w1/ragops/eval-sets").mock(
        return_value=httpx.Response(201, json={"id": "es1"})
    )
    client.ragops.create_eval_set(
        "w1", "faq", [{"question": "q", "expected": [{"contains": "14 days"}]}]
    )
    assert body(c)["items"][0]["question"] == "q"
    lr = respx.get(f"{API}/workspaces/w1/ragops/runs").mock(return_value=httpx.Response(200, json=[]))
    client.ragops.list_runs("w1", kind="simulation")
    assert lr.calls[0].request.url.params["kind"] == "simulation"


@respx.mock
def test_guardrails(client):
    respx.get(f"{API}/llm-endpoints/e1/guardrails").mock(
        return_value=httpx.Response(200, json={"configured": False})
    )
    assert client.guardrails.get("e1")["configured"] is False
    put = respx.put(f"{API}/llm-endpoints/e1/guardrails").mock(
        return_value=httpx.Response(200, json={"configured": True})
    )
    client.guardrails.set("e1", {"input": {"pii": {"action": "mask"}}})
    assert body(put) == {"enabled": True, "config": {"input": {"pii": {"action": "mask"}}}}
    t = respx.post(f"{API}/workspaces/w1/ragops/guardrails/test").mock(
        return_value=httpx.Response(200, json={"blocked": False})
    )
    client.guardrails.test("w1", {}, "hello", direction="output")
    assert body(t)["direction"] == "output"
    ev = respx.get(f"{API}/workspaces/w1/ragops/guardrails/events").mock(
        return_value=httpx.Response(200, json={"total": 0, "by_rule": {}, "items": []})
    )
    client.guardrails.events("w1", rule="pii", days=3)
    params = ev.calls[0].request.url.params
    assert params["rule"] == "pii" and params["days"] == "3" and "endpoint_id" not in params
    respx.delete(f"{API}/llm-endpoints/e1/guardrails").mock(return_value=httpx.Response(204))
    assert client.guardrails.delete("e1") is None


@respx.mock
def test_agent_eval(client):
    respx.get(f"{API}/workspaces/w1/ragops/sessions").mock(
        return_value=httpx.Response(200, json={"items": [], "total": 0})
    )
    assert client.agent_eval.list_sessions("w1", q="refund")["total"] == 0
    j = respx.post(f"{API}/workspaces/w1/ragops/session-judge-runs").mock(
        return_value=httpx.Response(202, json={"id": "r9", "status": "queued"})
    )
    respx.get(f"{API}/ragops/runs/r9").mock(
        return_value=httpx.Response(200, json={"id": "r9", "status": "succeeded"})
    )
    run = client.agent_eval.judge_sessions("w1", ["s1"], endpoint="judge", wait=True)
    assert run["status"] == "succeeded" and body(j)["rubrics"] == ["resolution", "coherence"]

    tc = respx.post(f"{API}/ragops/traces/t1/tool-check").mock(
        return_value=httpx.Response(200, json={"precision": 1.0})
    )
    client.agent_eval.tool_check("t1", [{"name": "search"}])
    assert body(tc) == {"expected": [{"name": "search"}]}

    sim = respx.post(f"{API}/workspaces/w1/ragops/simulations").mock(
        return_value=httpx.Response(202, json={"id": "r10", "status": "queued"})
    )
    client.agent_eval.simulate(
        "w1",
        target={"kind": "pipeline", "name": "handbook"},
        simulator_endpoint="sim",
        scenarios=[{"goal": "get a refund"}],
        max_turns=3,
    )
    sent = body(sim)
    assert sent["target"]["kind"] == "pipeline" and sent["max_turns"] == 3 and sent["judge"] is None

    rt = respx.post(f"{API}/workspaces/w1/ragops/red-team-runs").mock(
        return_value=httpx.Response(202, json={"id": "r11", "status": "queued"})
    )
    client.agent_eval.red_team(
        "w1", target={"kind": "endpoint", "name": "bot"}, categories=["jailbreak"], fail_threshold=0.1, wait=False
    )
    assert body(rt) == {"target": {"kind": "endpoint", "name": "bot"}, "fail_threshold": 0.1, "categories": ["jailbreak"]}
    respx.get(f"{API}/ragops/red-team/attacks").mock(return_value=httpx.Response(200, json={"attacks": []}))
    assert client.agent_eval.red_team_attacks() == {"attacks": []}

    pg = respx.post(f"{API}/workspaces/w1/ragops/playground").mock(
        return_value=httpx.Response(200, json={"trace_id": "t2", "results": []})
    )
    client.agent_eval.playground("w1", [{"endpoint": "e1", "prompt": "support:production"}], input="hi")
    assert body(pg)["candidates"][0]["prompt"] == "support:production"
    respx.get(f"{API}/ragops/playground/from-trace/t2").mock(
        return_value=httpx.Response(200, json={"input": "hi"})
    )
    assert client.agent_eval.playground_from_trace("t2")["input"] == "hi"
    respx.get(f"{API}/workspaces/w1/ragops/tool-metrics").mock(
        return_value=httpx.Response(200, json={"tools": []})
    )
    assert client.agent_eval.tool_metrics("w1", days=3) == {"tools": []}
