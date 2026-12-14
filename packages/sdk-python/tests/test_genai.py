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


# ------------------------------------------------------------------ framework handlers (no framework installed)


def _sent(client):
    sent: list[dict] = []
    tracer = client.tracer("w1", service="app")
    tracer._send = lambda spans: sent.append(tracer.otlp_payload(spans))  # type: ignore[method-assign]
    return tracer, sent


def _spans(sent):
    return [s for p in sent for rs in p["resourceSpans"] for ss in rs["scopeSpans"] for s in ss["spans"]]


def test_langchain_callback_builds_one_trace_with_children(client):
    from types import SimpleNamespace as NS

    from mlflow_es.instrument import LangChainCallback

    tracer, sent = _sent(client)
    cb = LangChainCallback(tracer, session="s1")
    cb.on_chain_start({"name": "graph"}, {"q": "hi"}, run_id="a")
    cb.on_chat_model_start({"name": "chat"}, [[NS(type="human", content="hi")]], run_id="b", parent_run_id="a")
    resp = NS(generations=[[NS(text="hello")]], llm_output={"model_name": "m1", "token_usage": {"prompt_tokens": 3, "completion_tokens": 2}})
    cb.on_llm_end(resp, run_id="b")
    cb.on_tool_start({"name": "search"}, "x", run_id="c", parent_run_id="a")
    cb.on_tool_error(ValueError("boom"), run_id="c")
    assert not sent  # the root has not ended
    cb.on_chain_end({"a": 1}, run_id="a")
    spans = _spans(sent)
    assert len(sent) == 1 and len(spans) == 3
    assert len({s["traceId"] for s in spans}) == 1
    by = {s["name"]: s for s in spans}
    assert by["chat"]["parentSpanId"] == by["graph"]["spanId"] and "parentSpanId" not in by["graph"]
    assert by["search"]["status"]["code"] == 2
    keys = {a["key"] for a in by["chat"]["attributes"]}
    assert {"gen_ai.usage.input_tokens", "gen_ai.request.model", "session.id"} <= keys


def test_agents_processor_groups_spans_by_trace(client):
    from types import SimpleNamespace as NS

    from mlflow_es.instrument import AgentsTraceProcessor

    tracer, sent = _sent(client)
    p = AgentsTraceProcessor(tracer)
    p.on_trace_start(NS(trace_id="t1", name="workflow"))
    p.on_span_start(NS(span_id="s1", trace_id="t1", parent_id=None, span_data=NS(type="agent", name="triage")))
    p.on_span_start(NS(span_id="s2", trace_id="t1", parent_id="s1", span_data=NS(type="generation", model="m", input=[{"role": "user", "content": "hi"}], output=["ok"], usage={"input_tokens": 4, "output_tokens": 1})))
    p.on_span_end(NS(span_id="s2", trace_id="t1", span_data=NS(type="generation", model="m", output=["ok"], usage={"input_tokens": 4, "output_tokens": 1}), error=None))
    p.on_span_end(NS(span_id="s1", trace_id="t1", span_data=NS(type="agent", name="triage"), error=None))
    p.on_trace_end(NS(trace_id="t1"))
    spans = _spans(sent)
    assert len(sent) == 1 and len(spans) == 3
    assert len({s["traceId"] for s in spans}) == 1
    assert sorted(s["name"] for s in spans) == ["generation", "triage", "workflow"]


def test_llamaindex_callback_nests_events(client):
    from types import SimpleNamespace as NS

    from mlflow_es.instrument import LlamaIndexCallback

    tracer, sent = _sent(client)
    cb = LlamaIndexCallback(tracer)
    cb.on_event_start(NS(value="query"), {"query_str": "what?"}, event_id="e1", parent_id="root")
    cb.on_event_start(NS(value="retrieve"), {"query_str": "what?"}, event_id="e2", parent_id="e1")
    cb.on_event_end(NS(value="retrieve"), {"nodes": [NS(text="doc")]}, event_id="e2")
    cb.on_event_end(NS(value="query"), {"response": NS(response="answer")}, event_id="e1")
    spans = _spans(sent)
    assert len(spans) == 2 and {s["name"] for s in spans} == {"query", "retrieve"}


def test_otlp_env_points_a_stock_exporter_at_the_server():
    from mlflow_es.instrument import otlp_env

    env = otlp_env("https://x.test/", "pck_1", experiment_id="7")
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "https://x.test"
    assert "x-mlflow-experiment-id=7" in env["OTEL_EXPORTER_OTLP_HEADERS"]
