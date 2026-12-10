"""Prompts, traces and the tracer (mocked HTTP)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import respx

from mlflow_es import Client, PromptVersion

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test", max_retries=0)
    c._http.sleep = lambda s: None
    return c


VERSION = {
    "id": "v1",
    "prompt_name": "support-reply",
    "version": 3,
    "uri": "support-reply@3",
    "kind": "text",
    "template": "Hi {{ name }}, about {{topic}}.",
    "variables": ["name", "topic"],
}


@respx.mock
def test_load_render_and_alias(client):
    route = respx.get(f"{API}/workspaces/w1/genai/prompts/by-name/support-reply").mock(
        return_value=httpx.Response(200, json=VERSION)
    )
    p = client.prompts.load("w1", "support-reply", alias="production", app="shop-bot")
    params = route.calls[0].request.url.params
    assert (
        params["alias"] == "production" and params["app"] == "shop-bot" and "version" not in params
    )
    assert (
        isinstance(p, PromptVersion)
        and p.uri == "support-reply@3"
        and p.variables == ["name", "topic"]
    )
    assert p.render(name="Ana", topic="refunds") == "Hi Ana, about refunds."
    with pytest.raises(KeyError):
        p.render(name="Ana")

    chat = PromptVersion(
        {"kind": "chat", "messages": [{"role": "system", "content": "Team {{t}}"}]}
    )
    assert chat.render(t="cx") == [{"role": "system", "content": "Team cx"}]

    put = respx.put(f"{API}/genai/prompts/p1/aliases/production").mock(
        return_value=httpx.Response(200, json={"aliases": {"production": 3}})
    )
    assert client.prompts.set_alias("p1", "production", 3) == {"production": 3}
    assert json.loads(put.calls[0].request.content) == {"version": 3}


@respx.mock
def test_create_needs_template_or_messages(client):
    route = respx.post(f"{API}/workspaces/w1/genai/prompts").mock(
        return_value=httpx.Response(201, json={"id": "p1"})
    )
    client.prompts.create("w1", "triage", messages=[{"role": "user", "content": "{{ ticket }}"}])
    body = json.loads(route.calls[0].request.content)
    assert (
        body["name"] == "triage"
        and body["template"] is None
        and body["messages"][0]["role"] == "user"
    )
    with pytest.raises(ValueError):
        client.prompts.create("w1", "x")
    with pytest.raises(ValueError):
        client.prompts.create("w1", "x", template="a", messages=[])


@respx.mock
def test_tracer_sends_one_nested_trace_per_root(client):
    route = respx.post(f"{API}/tracking/otlp/v1/traces").mock(
        return_value=httpx.Response(200, json={})
    )
    tracer = client.tracer("w1", service="shop-bot")

    @tracer.trace(kind="chain")
    def answer(question: str) -> str:
        with tracer.span("search", kind="retrieval") as s:
            s.set_output(["doc-1"])
        with tracer.span("chat", kind="llm", prompt="support-reply@3") as s:
            s.set_usage(model="gpt-4o-mini", input_tokens=10, output_tokens=4)
            header = tracer.traceparent()
            assert header is not None and header.endswith(f"-{s.span_id}-01")
        return "fine"

    assert answer("refunds?") == "fine"
    assert tracer.traceparent() is None
    assert route.call_count == 1
    req = route.calls[0].request
    assert req.headers["X-Workspace-Id"] == "w1"
    payload = json.loads(req.content)
    rs = payload["resourceSpans"][0]
    res = {a["key"]: a["value"]["stringValue"] for a in rs["resource"]["attributes"]}
    assert res == {"service.name": "shop-bot", "telemetry.sdk.name": "mymlflow"}
    spans = rs["scopeSpans"][0]["spans"]
    assert spans[0]["name"].endswith(".answer") and [s["name"] for s in spans[1:]] == [
        "search",
        "chat",
    ]
    root, search, chat = spans
    assert (
        "parentSpanId" not in root
        and search["parentSpanId"] == root["spanId"] == chat["parentSpanId"]
    )
    assert len({s["traceId"] for s in spans}) == 1 and len(root["traceId"]) == 32
    attrs = {a["key"]: a["value"] for a in chat["attributes"]}
    assert attrs["mymlflow.prompt"] == {"stringValue": "support-reply@3"}
    assert attrs["gen_ai.usage.input_tokens"] == {"intValue": "10"}
    root_attrs = {a["key"]: a["value"] for a in root["attributes"]}
    assert json.loads(root_attrs["mymlflow.input"]["stringValue"]) == {"question": "refunds?"}
    assert root_attrs["mymlflow.output"] == {"stringValue": "fine"}


@respx.mock
def test_tracer_records_errors_and_never_raises_on_export(client):
    respx.post(f"{API}/tracking/otlp/v1/traces").mock(
        return_value=httpx.Response(500, json={"detail": "x"})
    )
    tracer = client.tracer()
    with pytest.raises(RuntimeError), tracer.span("boom", kind="tool"):
        raise RuntimeError("bad")
    assert tracer.dropped == 1
    with pytest.raises(ValueError):
        with tracer.span("x", kind="nonsense"):
            pass


@respx.mock
def test_async_functions_are_traced(client):
    route = respx.post(f"{API}/tracking/otlp/v1/traces").mock(
        return_value=httpx.Response(200, json={})
    )
    tracer = client.tracer("w1")

    @tracer.trace("agent", kind="agent", capture=False)
    async def run() -> int:
        await asyncio.sleep(0)
        return 1

    assert asyncio.run(run()) == 1
    span = json.loads(route.calls[0].request.content)["resourceSpans"][0]["scopeSpans"][0]["spans"][
        0
    ]
    assert span["name"] == "agent"
    assert not any(a["key"] == "mymlflow.input" for a in span["attributes"])


@respx.mock
def test_traces_resource(client):
    lst = respx.get(f"{API}/workspaces/w1/genai/traces").mock(
        return_value=httpx.Response(200, json={"items": [], "total": 0})
    )
    client.traces.list("w1", status="error", from_="2026-12-01", limit=10)
    params = lst.calls[0].request.url.params
    assert (
        params["status"] == "error" and params["from"] == "2026-12-01" and params["limit"] == "10"
    )
    fb = respx.post(f"{API}/genai/traces/t1/feedback").mock(
        return_value=httpx.Response(201, json={"id": "f"})
    )
    client.traces.feedback("t1", thumb=-1, expected="the right answer")
    assert json.loads(fb.calls[0].request.content)["expected"] == "the right answer"
    respx.get(f"{API}/workspaces/w1/genai/traces-export").mock(
        return_value=httpx.Response(200, text='{"a": 1}\n')
    )
    assert client.traces.export("w1") == '{"a": 1}\n'


@respx.mock
def test_online_evaluation_reads(client):
    rules = respx.get(f"{API}/workspaces/w1/genai/online-rules").mock(
        return_value=httpx.Response(200, json=[{"id": "r1", "name": "quality"}])
    )
    assert client.traces.online_rules("w1")[0]["name"] == "quality" and rules.called
    series = respx.get(f"{API}/genai/online-rules/r1/series").mock(
        return_value=httpx.Response(200, json={"bucket": "hour", "points": []})
    )
    client.traces.online_series("r1", bucket="hour", days=2)
    assert series.calls[0].request.url.params["bucket"] == "hour"
    assert series.calls[0].request.url.params["days"] == "2"
    alerts = respx.get(f"{API}/workspaces/w1/genai/online-alerts").mock(
        return_value=httpx.Response(200, json=[])
    )
    assert client.traces.online_alerts("w1", status="all") == []
    assert alerts.calls[0].request.url.params["status"] == "all"
