"""LLM traces: OTLP receiver (JSON + protobuf), explorer, caps, feedback, judges, export,
test sets from traces, the platform's own traces and the gateway's traceparent spans."""

from __future__ import annotations

import gzip
import json
import os
import struct
import time
from typing import Any

import httpx
import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from _timeouts import scaled
from test_llm_endpoints import Ctx, ctx, ctx_app, ok  # noqa: F401

API = "/api/v1"
OTLP = f"{API}/tracking/otlp/v1/traces"
T0 = 1_765_000_000_000_000_000  # ns


def tid() -> str:
    return os.urandom(16).hex()


def sid() -> str:
    return os.urandom(8).hex()


def ws_url(ctx: Ctx, tail: str) -> str:
    return f"{API}/workspaces/{ctx.w.ws}/genai/{tail}"


# ------------------------------------------------------------- OTLP builders


def _val(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    return {"stringValue": str(v)}


def jspan(
    trace: str, span: str, name: str, *, parent: str | None = None, start_ms: float = 0,
    dur_ms: float = 10, attrs: dict[str, Any] | None = None, error: str | None = None,
) -> dict[str, Any]:  # fmt: skip
    start = T0 + int(start_ms * 1e6)
    out: dict[str, Any] = {
        "traceId": trace,
        "spanId": span,
        "name": name,
        "startTimeUnixNano": str(start),
        "endTimeUnixNano": str(start + int(dur_ms * 1e6)),
        "attributes": [{"key": k, "value": _val(v)} for k, v in (attrs or {}).items()],
        "status": {"code": 2, "message": error} if error else {"code": 1},
    }
    if parent:
        out["parentSpanId"] = parent
    return out


def jbody(spans: list[dict[str, Any]], service: str = "shop-bot") -> dict[str, Any]:
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": service}}]
                },
                "scopeSpans": [{"scope": {"name": "test"}, "spans": spans}],
            }
        ]
    }


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _ld(field: int, payload: bytes) -> bytes:
    return _varint(field << 3 | 2) + _varint(len(payload)) + payload


def _kv(key: str, value: str) -> bytes:
    return _ld(1, key.encode()) + _ld(2, _ld(1, value.encode()))


def pbody(
    trace: str, spans: list[tuple[str, str | None, str, dict[str, str]]], service: str = "pb-app"
) -> bytes:
    """ExportTraceServiceRequest bytes, written by hand from the public OTLP .proto layout."""
    encoded = b""
    for i, (span, parent, name, attrs) in enumerate(spans):
        msg = _ld(1, bytes.fromhex(trace)) + _ld(2, bytes.fromhex(span))
        if parent:
            msg += _ld(4, bytes.fromhex(parent))
        msg += _ld(5, name.encode())
        msg += _varint(7 << 3 | 1) + struct.pack("<Q", T0 + i * 1_000_000)
        msg += _varint(8 << 3 | 1) + struct.pack("<Q", T0 + (i + 5) * 1_000_000)
        for k, v in attrs.items():
            msg += _ld(9, _kv(k, v))
        msg += _ld(15, _varint(3 << 3 | 0) + _varint(1))
        encoded += _ld(2, msg)
    resource = _ld(1, _kv("service.name", service))
    return _ld(1, _ld(1, resource) + _ld(2, encoded))


def send(ctx: Ctx, key: dict[str, str], body: dict[str, Any], **headers: str) -> httpx.Response:
    return ctx.c.post(
        OTLP,
        content=json.dumps(body).encode(),
        headers={**key, "Content-Type": "application/json", **headers},
    )


def traces(ctx: Ctx, who: str = "admin", **params) -> dict[str, Any]:
    r = ctx.c.get(ws_url(ctx, "traces"), params=params, headers=ctx.w.h(who))
    assert r.status_code == 200, r.text
    return r.json()


def rag_trace(
    ctx: Ctx, key: dict[str, str], question: str = "refund policy?", answer: str = "30 days"
) -> str:
    t, root, ret, llm = tid(), sid(), sid(), sid()
    body = jbody(
        [
            jspan(t, root, "answer question", dur_ms=50, attrs={
                "openinference.span.kind": "CHAIN", "input.value": question, "output.value": answer,
                "session.id": "s-1", "mymlflow.tag.env": "prod",
            }),
            jspan(t, ret, "search docs", parent=root, start_ms=2, dur_ms=8, attrs={
                "openinference.span.kind": "RETRIEVER", "retrieval.documents": "[1, 2]",
            }),
            jspan(t, llm, "chat gpt-4o-mini", parent=root, start_ms=12, dur_ms=30, attrs={
                "gen_ai.operation.name": "chat", "gen_ai.request.model": "gpt-4o-mini",
                "gen_ai.usage.input_tokens": 1000, "gen_ai.usage.output_tokens": 200,
                "mymlflow.prompt": "support-reply@1", "api_key": "sk-should-not-be-stored",
            }),
        ]
    )  # fmt: skip
    r = send(ctx, key, body)
    assert r.status_code == 200, r.text
    assert r.json() == {}
    return t


def make_prompt(ctx: Ctx) -> str:
    r = ctx.c.post(
        ws_url(ctx, "prompts"),
        json={"name": "support-reply", "template": "Answer: {{ q }}"},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ------------------------------------------------------------------ receiver


def test_otlp_json_ingest_tree_prompt_link_and_cost(ctx):
    pid = make_prompt(ctx)
    key = ctx.key(["track"])
    t = rag_trace(ctx, key)

    page = traces(ctx, "wsviewer")
    assert page["total"] == 1
    row = page["items"][0]
    assert row["trace_id"] == t and row["name"] == "answer question"
    assert row["status"] == "ok" and row["span_count"] == 3 and row["source"] == "otlp"
    assert (
        row["service"] == "shop-bot"
        and row["session_id"] == "s-1"
        and row["tags"] == {"env": "prod"}
    )
    assert row["tokens_in"] == 1000 and row["tokens_out"] == 200 and row["cost_usd"] > 0
    assert row["input_preview"] == "refund policy?" and row["output_preview"] == "30 days"
    assert row["duration_ms"] == pytest.approx(50, abs=0.01)

    d = ctx.c.get(f"{API}/genai/traces/{row['id']}", headers=ctx.w.h("wsviewer")).json()
    by_name = {s["name"]: s for s in d["spans"]}
    root = by_name["answer question"]
    assert root["parent_span_id"] is None and root["offset_ms"] == 0
    assert by_name["search docs"]["parent_span_id"] == root["span_id"]
    assert by_name["search docs"]["kind"] == "retrieval" and by_name["search docs"][
        "offset_ms"
    ] == pytest.approx(2)
    llm = by_name["chat gpt-4o-mini"]
    assert llm["kind"] == "llm" and llm["model"] == "gpt-4o-mini"
    assert llm["prompt"] == {"prompt_id": pid, "name": "support-reply", "version": 1}
    assert "api_key" not in llm["attributes"]

    # the prompt's lineage now names the app that used it
    lin = ctx.c.get(f"{API}/genai/prompts/{pid}/lineage", headers=ctx.w.h("admin")).json()["items"]
    assert ("app", "shop-bot") in {(x["kind"], x["ref"]) for x in lin}

    # filters
    assert traces(ctx, kind="retrieval")["total"] == 1
    assert traces(ctx, kind="tool")["total"] == 0
    assert traces(ctx, prompt_id=pid, prompt_version=1)["total"] == 1
    assert traces(ctx, q="refund")["total"] == 1 and traces(ctx, q="nothing-like-it")["total"] == 0
    assert traces(ctx, q=t)["total"] == 1
    assert traces(ctx, status="error")["total"] == 0
    assert traces(ctx, session="s-1")["total"] == 1
    assert traces(ctx, min_ms=60)["total"] == 0
    bad = ctx.c.get(ws_url(ctx, "traces"), params={"kind": "nope"}, headers=ctx.w.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "genai_filter_invalid"
    assert ctx.c.get(ws_url(ctx, "traces"), headers=ctx.w.h("outsider")).status_code == 403

    stats = ctx.c.get(
        ws_url(ctx, "traces-stats"), params={"days": 3}, headers=ctx.w.h("admin")
    ).json()
    assert len(stats["days"]) == 3
    cfg = ctx.c.get(ws_url(ctx, "config"), headers=ctx.w.h("wsviewer")).json()
    assert cfg["traces_today"] == 1 and cfg["otlp_path"] == OTLP


def test_spans_of_one_trace_in_two_batches_and_retries(ctx):
    key = ctx.key(["track"])
    t, root, child = tid(), sid(), sid()
    send(
        ctx,
        key,
        jbody(
            [
                jspan(
                    t,
                    child,
                    "tool call",
                    parent=root,
                    start_ms=5,
                    attrs={"mymlflow.span.kind": "tool"},
                )
            ]
        ),
    )
    send(ctx, key, jbody([jspan(t, root, "agent run", dur_ms=40, error="boom")]))
    again = send(ctx, key, jbody([jspan(t, root, "agent run", dur_ms=40, error="boom")]))
    assert again.status_code == 200 and again.json() == {}
    row = traces(ctx)["items"][0]
    assert row["span_count"] == 2 and row["name"] == "agent run" and row["status"] == "error"
    assert traces(ctx, status="error")["total"] == 1


def test_otlp_protobuf_gzip(ctx):
    key = ctx.key(["track"])
    t, a, b = tid(), sid(), sid()
    raw = pbody(
        t,
        [
            (a, None, "pb root", {"input.value": "hola"}),
            (b, a, "pb llm", {"gen_ai.request.model": "m1"}),
        ],
    )
    r = ctx.c.post(
        OTLP,
        content=gzip.compress(raw),
        headers={**key, "Content-Type": "application/x-protobuf", "Content-Encoding": "gzip"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-protobuf") and r.content == b""
    row = traces(ctx)["items"][0]
    assert row["trace_id"] == t and row["span_count"] == 2 and row["service"] == "pb-app"
    assert row["input_preview"] == "hola"


def test_receiver_auth_workspace_and_size_rules(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    body = jbody([jspan(tid(), sid(), "x")])
    # a read key lacks the track scope
    denied = send(ctx, ctx.key(["read"]), body)
    assert denied.status_code == 403
    # bearer form works
    token = ctx.key(["track"])["X-API-Key"]
    r = ctx.c.post(
        OTLP, content=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )  # fmt: skip
    assert r.status_code == 200, r.text
    # an unbound key needs the workspace header; a bound key refuses another one
    unbound = ctx.key(["track"], workspace=False)
    need = send(ctx, unbound, jbody([jspan(tid(), sid(), "y")]))
    assert need.status_code == 400 and need.json()["code"] == "genai_workspace_required"
    assert (
        send(
            ctx, unbound, jbody([jspan(tid(), sid(), "y")]), **{"X-Workspace-Id": ctx.w.ws}
        ).status_code
        == 200
    )
    other = send(ctx, ctx.key(["track"]), body, **{"X-Workspace-Id": "someone-else"})
    assert other.status_code == 403 and other.json()["code"] == "genai_workspace_mismatch"
    # media type, bad payload, size cap
    plain = ctx.c.post(OTLP, content=b"x", headers={**unbound, "Content-Type": "text/plain"})
    assert plain.status_code == 415 and plain.json()["code"] == "genai_otlp_unsupported_media"
    broken = ctx.c.post(
        OTLP,
        content=b"{not json",
        headers={**ctx.key(["track"]), "Content-Type": "application/json"},
    )
    assert broken.status_code == 400 and broken.json()["code"] == "genai_otlp_invalid"
    monkeypatch.setenv("PYCARET_GENAI_MAX_REQUEST_BYTES", "200")
    get_settings.cache_clear()
    big = send(ctx, ctx.key(["track"]), jbody([jspan(tid(), sid(), "z" * 300)]))
    assert big.status_code == 413 and big.json()["code"] == "genai_otlp_too_large"
    monkeypatch.setenv("PYCARET_GENAI_MAX_REQUEST_BYTES", "5000000")
    monkeypatch.setenv("PYCARET_GENAI_MAX_SPANS_PER_REQUEST", "1")
    get_settings.cache_clear()
    many = send(
        ctx, ctx.key(["track"]), jbody([jspan(tid(), sid(), "a"), jspan(tid(), sid(), "b")])
    )
    assert many.status_code == 413 and many.json()["code"] == "genai_otlp_too_many_spans"


def test_daily_cap_and_span_cap_are_partial_successes(ctx, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.genai import service

    monkeypatch.setattr(service, "daily_cap", lambda db, ws: 1)
    key = ctx.key(["track"])
    first, second = tid(), tid()
    assert send(ctx, key, jbody([jspan(first, sid(), "a")])).json() == {}
    r = send(ctx, key, jbody([jspan(second, sid(), "b"), jspan(first, sid(), "a2")]))
    assert r.status_code == 200
    assert r.json()["partialSuccess"] == {"rejectedSpans": "1", "errorMessage": "daily_trace_cap"}
    assert traces(ctx)["total"] == 1 and traces(ctx)["items"][0]["span_count"] == 2

    monkeypatch.setenv("PYCARET_GENAI_MAX_SPANS_PER_TRACE", "2")
    get_settings.cache_clear()
    r = send(ctx, key, jbody([jspan(first, sid(), "a3")]))
    assert r.json()["partialSuccess"]["errorMessage"] == "trace_span_cap"


# ------------------------------------------------------------------ feedback


def test_feedback_thumbs_export_and_test_set(ctx):
    key = ctx.key(["track"])
    rag_trace(ctx, key)
    rag_trace(ctx, key, question="opening hours?", answer="9 to 5")
    items = traces(ctx)["items"]
    first = next(t for t in items if t["input_preview"] == "refund policy?")
    fb = f"{API}/genai/traces/{first['id']}/feedback"

    assert ctx.c.post(fb, json={"thumb": 1}, headers=ctx.w.h("wsviewer")).status_code == 403
    empty = ctx.c.post(fb, json={}, headers=ctx.w.h("admin"))
    assert empty.status_code == 422 and empty.json()["code"] == "genai_feedback_invalid"
    assert ctx.c.post(fb, json={"thumb": 5}, headers=ctx.w.h("admin")).status_code == 422
    nospan = ctx.c.post(
        fb, json={"thumb": 1, "span_id": "0123456789abcdef"}, headers=ctx.w.h("admin")
    )
    assert nospan.status_code == 404 and nospan.json()["code"] == "genai_span_not_found"

    assert ctx.c.post(fb, json={"thumb": 1}, headers=ctx.w.h("admin")).status_code == 201
    down = ctx.c.post(
        fb, json={"thumb": -1, "label": "wrong", "comment": "too vague", "expected": "Refunds within 30 days of purchase."},
        headers=ctx.w.h("admin"),
    )  # fmt: skip
    assert down.status_code == 201, down.text
    row = traces(ctx, feedback="down")["items"]
    assert (
        [r["id"] for r in row] == [first["id"]]
        and row[0]["thumbs_up"] == 0
        and row[0]["thumbs_down"] == 1
    )
    assert traces(ctx, feedback="none")["total"] == 1

    # export: JSONL and CSV carry the corrected answer
    r = ctx.c.get(
        ws_url(ctx, "traces-export"), params={"format": "jsonl"}, headers=ctx.w.h("wsviewer")
    )
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    lines = [json.loads(x) for x in r.text.splitlines()]
    assert len(lines) == 2
    got = next(x for x in lines if x["input"] == "refund policy?")
    assert got["expected"] == "Refunds within 30 days of purchase." and got["labels"] == ["wrong"]
    csv_r = ctx.c.get(
        ws_url(ctx, "traces-export"),
        params={"format": "csv", "feedback": "down"},
        headers=ctx.w.h("admin"),
    )
    assert csv_r.status_code == 200 and csv_r.text.splitlines()[0].startswith("trace_id,")
    assert len(csv_r.text.strip().splitlines()) == 2

    # LLM evaluation test set from traces
    ids = [t["id"] for t in items]
    both = ctx.c.post(
        ws_url(ctx, "traces-to-eval-set"),
        json={"trace_ids": ids, "name": "x", "set_id": "y"},
        headers=ctx.w.h("admin"),
    )
    assert both.status_code == 422 and both.json()["code"] == "genai_eval_set_target"
    r = ctx.c.post(
        ws_url(ctx, "traces-to-eval-set"),
        json={"trace_ids": ids, "name": "from traces", "expected": "feedback"},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 2 and r.json()["skipped"] == 0
    rows = ctx.c.get(
        f"{API}/llm-eval/sets/{r.json()['set_id']}/rows", headers=ctx.w.h("admin")
    ).json()
    by_input = {x["input"]: x["expected"] for x in rows}
    assert by_input == {
        "refund policy?": "Refunds within 30 days of purchase.",
        "opening hours?": None,
    }
    again = ctx.c.post(
        ws_url(ctx, "traces-to-eval-set"),
        json={"trace_ids": ids[:1], "set_id": r.json()["set_id"], "expected": "output"},
        headers=ctx.w.h("admin"),
    )
    assert again.status_code == 200 and again.json()["added"] == 1

    # delete feedback and the trace
    detail = ctx.c.get(f"{API}/genai/traces/{first['id']}", headers=ctx.w.h("admin")).json()
    fid = detail["feedback"][0]["id"]
    assert ctx.c.delete(f"{API}/genai/feedback/{fid}", headers=ctx.w.h("admin")).status_code == 204
    assert (
        ctx.c.get(f"{API}/genai/traces/{first['id']}", headers=ctx.w.h("admin")).json()[
            "thumbs_down"
        ]
        == 0
    )
    assert (
        ctx.c.delete(f"{API}/genai/traces/{first['id']}", headers=ctx.w.h("wsviewer")).status_code
        == 403
    )
    assert (
        ctx.c.delete(f"{API}/genai/traces/{first['id']}", headers=ctx.w.h("admin")).status_code
        == 204
    )
    gone = ctx.c.get(f"{API}/genai/traces/{first['id']}", headers=ctx.w.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "genai_trace_not_found"


# ------------------------------------------------------------------- judges


def _judge_upstream(req: httpx.Request) -> httpx.Response:
    body = json.loads(req.content)
    user = body["messages"][-1]["content"]
    if "<rubric>" in user:
        return ok(
            json.dumps({"score": 0.9 if "30 days" in user else 0.1, "reason": "checked"}), 30, 8
        )
    return ok("hi")


def _wait_job(ctx: Ctx, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + scaled(30)
    while time.monotonic() < end:
        j = ctx.c.get(f"{API}/genai/judge-jobs/{job_id}", headers=ctx.w.h("admin")).json()
        if j["status"] not in ("queued", "running"):
            return j
        time.sleep(0.2)
    pytest.fail("judge run never finished")


def test_llm_judge_on_selected_traces(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    p = ctx.provider()
    ctx.endpoint(p["id"], "judge")
    ctx.fake.default = _judge_upstream
    key = ctx.key(["track"])
    rag_trace(ctx, key)
    rag_trace(ctx, key, question="opening hours?", answer="never")
    ids = [t["id"] for t in traces(ctx)["items"]]

    body = {
        "trace_ids": ids,
        "endpoint": "judge",
        "rubric": "Is the answer correct and specific?",
        "name": "correct",
    }
    assert (
        ctx.c.post(ws_url(ctx, "judge-jobs"), json=body, headers=ctx.w.h("wsviewer")).status_code
        == 403
    )
    pricey = ctx.c.post(
        ws_url(ctx, "judge-jobs"), json={**body, "budget_usd": 999}, headers=ctx.w.h("admin")
    )
    assert pricey.status_code == 422 and pricey.json()["code"] == "genai_judge_budget_invalid"
    r = ctx.c.post(ws_url(ctx, "judge-jobs"), json=body, headers=ctx.w.h("admin"))
    assert r.status_code == 202, r.text
    job = _wait_job(ctx, r.json()["id"])
    assert job["status"] == "succeeded" and job["done"] == 2 and job["spent_usd"] > 0

    scored = {t["input_preview"]: t["judge_score"] for t in traces(ctx, feedback="judged")["items"]}
    assert scored == {"refund policy?": 0.9, "opening hours?": 0.1}
    d = ctx.c.get(f"{API}/genai/traces/{ids[0]}", headers=ctx.w.h("admin")).json()
    verdict = next(f for f in d["feedback"] if f["source"] == "judge")
    assert verdict["judge_name"] == "correct" and verdict["reason"] == "checked"
    listed = ctx.c.get(ws_url(ctx, "judge-jobs"), headers=ctx.w.h("wsviewer")).json()
    assert [j["id"] for j in listed] == [job["id"]]

    monkeypatch.setenv("PYCARET_GENAI_JUDGE_MAX_TRACES", "1")
    get_settings.cache_clear()
    many = ctx.c.post(ws_url(ctx, "judge-jobs"), json=body, headers=ctx.w.h("admin"))
    assert many.status_code == 422 and many.json()["code"] == "genai_judge_too_many_traces"


# ----------------------------------------------------- platform and gateway


def test_platform_traces_nest_and_keep_no_text_when_redacted(ctx):
    from pycaret_server.genai.tracer import platform_trace, record_llm_call, span

    with platform_trace(ctx.w.ws, "Ask your documents") as tr:
        assert tr is not None
        tr.set("mymlflow.redacted", True)
        with span("Retrieve passages", "retrieval") as sp:
            sp.set_output([{"document": "a.pdf", "page": 1, "score": 0.8}])
        now = time.time_ns()
        record_llm_call(
            ctx.w.ws, name="Answer", provider="openai", model="gpt-4o-mini", started_ns=now,
            ended_ns=now + 1_000_000, error=None, prompt="secret question", answer="secret answer",
            tokens=(10, 5), redact=True,
        )  # fmt: skip
    page = traces(ctx, source="platform")
    assert page["total"] == 1
    d = ctx.c.get(f"{API}/genai/traces/{page['items'][0]['id']}", headers=ctx.w.h("admin")).json()
    names = {s["name"]: s for s in d["spans"]}
    assert set(names) == {"Ask your documents", "Retrieve passages", "Answer"}
    root_id = names["Ask your documents"]["span_id"]
    assert names["Retrieve passages"]["parent_span_id"] == root_id
    assert names["Retrieve passages"]["parent_span_id"] == names["Answer"]["parent_span_id"]
    assert names["Answer"]["input"] is None and names["Answer"]["output"] is None
    assert names["Answer"]["tokens_in"] == 10 and d["service"] == "mymlflow"

    # a call outside any open trace becomes a one-span trace
    record_llm_call(
        ctx.w.ws, name="AI advisor", provider="anthropic", model="m", started_ns=now, ended_ns=now,
        error="timeout", prompt=None, answer=None, tokens=None, redact=False,
    )  # fmt: skip
    assert traces(ctx, source="platform", status="error")["total"] == 1


def test_platform_tracing_can_be_switched_off(ctx, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.genai.tracer import platform_trace

    monkeypatch.setenv("PYCARET_GENAI_TRACE_PLATFORM", "false")
    get_settings.cache_clear()
    with platform_trace(ctx.w.ws, "nothing") as tr:
        assert tr is None
    assert traces(ctx)["total"] == 0


def test_gateway_call_joins_the_callers_trace(ctx):
    from pycaret_server.llm_endpoints.gateway import parse_traceparent

    assert parse_traceparent("00-" + "0" * 32 + "-" + "1" * 16 + "-01") is None
    assert parse_traceparent("garbage") is None
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    ctx.fake.default = lambda req: ok("hello back", 12, 3)
    t, parent = tid(), sid()
    r = ctx.chat({**ctx.key(["llm"]), "traceparent": f"00-{t}-{parent}-01"})
    assert r.status_code == 200, r.text
    end = time.monotonic() + scaled(10)
    page: dict[str, Any] = {"total": 0}
    while time.monotonic() < end and not page["total"]:
        page = traces(ctx, q=t)
        time.sleep(0.1)
    assert page["total"] == 1 and page["items"][0]["source"] == "gateway"
    d = ctx.c.get(f"{API}/genai/traces/{page['items'][0]['id']}", headers=ctx.w.h("admin")).json()
    (gw,) = d["spans"]
    assert gw["parent_span_id"] == parent and gw["kind"] == "llm"
    assert gw["attributes"]["mymlflow.gateway.endpoint"] == "support"
    assert gw["tokens_in"] == 12 and gw["tokens_out"] == 3
    assert gw["input"] is None and gw["output"] is None

    # the app's own spans for that trace arrive later: same trace, source becomes otlp
    send(ctx, ctx.key(["track"]), jbody([jspan(t, parent, "app step", dur_ms=5)]))
    row = traces(ctx, q=t)["items"][0]
    assert row["span_count"] == 2 and row["source"] == "otlp"

    # no header: nothing is traced
    before = traces(ctx)["total"]
    assert ctx.chat(ctx.key(["llm"])).status_code == 200
    assert traces(ctx)["total"] == before


# ---------------------------------------------------------------- retention


def test_expired_traces_are_purged(ctx):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select, update

    from pycaret_server.genai import service
    from pycaret_server.genai.models import GenaiSpan, GenaiTrace
    from pycaret_server.llm_endpoints.core import session_factory

    key = ctx.key(["track"])
    rag_trace(ctx, key)
    keep = rag_trace(ctx, key, question="keep me")
    with session_factory()() as db:
        db.execute(
            update(GenaiTrace)
            .where(GenaiTrace.trace_id != keep)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()
    assert service.purge_expired() == 1
    assert [t["trace_id"] for t in traces(ctx)["items"]] == [keep]
    with session_factory()() as db:
        assert len(list(db.scalars(select(GenaiSpan)))) == 3
