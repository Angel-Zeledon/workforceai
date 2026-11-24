"""LLM endpoints: management API and the /llm/v1 gateway, against a fake upstream.

No test touches the network: the gateway's HTTP client factory is replaced by
an ``httpx.MockTransport`` that records what the gateway sent and answers from
a script.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

import anyio
import httpx
import pytest
from _project_world import World, make_world
from _project_world import client as _pw_client  # noqa: F401, F811

LLM = "/llm/v1"
API = "/api/v1"
BASE = "https://llm.example.test/v1"


# ----------------------------------------------------------- fake upstream


class Fake:
    """Records upstream requests; ``script`` entries answer them in order."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.script: list[Any] = []
        self.default: Any = lambda req: ok()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.script.pop(0) if self.script else self.default
        if isinstance(step, BaseException):
            raise step
        return step(request) if callable(step) else step

    def body(self, i: int = -1) -> dict[str, Any]:
        return json.loads(self.requests[i].content)


def ok(text: str = "hi", pin: int = 10, pout: int = 5) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "c1",
            "object": "chat.completion",
            "model": "upstream-model",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": pin, "completion_tokens": pout, "total_tokens": pin + pout},
        },
    )


def sse(*events: dict[str, Any], done: bool = True) -> bytes:
    out = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    return out + (b"data: [DONE]\n\n" if done else b"")


def delta(text: str) -> dict[str, Any]:
    return {"id": "c", "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}


def usage_chunk(pin: int = 10, pout: int = 5) -> dict[str, Any]:
    return {
        "id": "c",
        "choices": [],
        "usage": {"prompt_tokens": pin, "completion_tokens": pout, "total_tokens": pin + pout},
    }


class Boom(httpx.AsyncByteStream):
    """One chunk, then a transport error (an upstream that dies mid-stream)."""

    def __init__(self, first: bytes) -> None:
        self.first = first

    async def __aiter__(self):
        yield self.first
        raise httpx.ReadError("connection reset")


class Ctx:
    def __init__(self, w: World, fake: Fake) -> None:
        self.w, self.fake, self.c = w, fake, w.client

    def provider(
        self, name: str = "main", kind: str = "custom", key: str | None = "sk-secret", **kw
    ):
        r = self.c.post(
            f"{API}/workspaces/{self.w.ws}/llm-providers",
            json={
                "name": name,
                "kind": kind,
                "base_url": kw.pop("base_url", BASE),
                "api_key": key,
                **kw,
            },
            headers=self.w.h("admin"),
        )
        assert r.status_code == 201, r.text
        return r.json()

    def endpoint(self, provider_id: str, name: str = "support", **kw):
        body = {
            "name": name,
            "primary_provider_id": provider_id,
            "primary_model": "gpt-4o-mini",
            **kw,
        }
        r = self.c.post(
            f"{API}/workspaces/{self.w.ws}/llm-endpoints", json=body, headers=self.w.h("admin")
        )
        assert r.status_code == 201, r.text
        return r.json()

    def key(self, scopes: list[str] | None = None, workspace: bool = True) -> dict[str, str]:
        r = self.c.post(
            f"{API}/auth/api-keys",
            json={
                "name": "k",
                "scopes": scopes or ["llm"],
                "workspace_id": self.w.ws if workspace else None,
            },
            headers=self.w.h("admin"),
        )
        assert r.status_code == 201, r.text
        return {"X-API-Key": r.json()["token"]}

    def chat(self, headers: dict[str, str], model: str = "support", **kw):
        body = {"model": model, "messages": [{"role": "user", "content": "hello"}], **kw}
        return self.c.post(f"{LLM}/chat/completions", json=body, headers=headers)


@pytest.fixture
def ctx(_pw_client, monkeypatch) -> Ctx:  # noqa: F811
    from pycaret_server.config import get_settings
    from pycaret_server.llm_endpoints import core, upstream

    monkeypatch.setenv("PYCARET_LLM_ENDPOINTS_ENABLED", "true")
    get_settings.cache_clear()
    core.reset_for_tests()
    w = make_world(_pw_client)
    fake = Fake()
    monkeypatch.setattr(
        upstream,
        "make_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake), follow_redirects=False),
    )
    yield Ctx(w, fake)
    get_settings.cache_clear()


@pytest.fixture
def ctx_app(_pw_client):  # noqa: F811
    return _pw_client.app


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


# ---------------------------------------------------------------- switches


def test_kill_switch_off_by_default(_pw_client, monkeypatch) -> None:  # noqa: F811
    from pycaret_server.config import get_settings

    monkeypatch.delenv("PYCARET_LLM_ENDPOINTS_ENABLED", raising=False)
    get_settings.cache_clear()
    w = make_world(_pw_client)
    r = _pw_client.get(f"{API}/workspaces/{w.ws}/llm-providers", headers=w.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "llm_endpoints_disabled"
    r = _pw_client.get(f"{LLM}/models", headers=w.h("admin") | {"X-Workspace-Id": w.ws})
    assert r.status_code == 404 and r.json()["code"] == "llm_endpoints_disabled"
    assert (
        _pw_client.get(f"{API}/llm-endpoints/config", headers=w.h("admin")).json()["enabled"]
        is False
    )


def test_demo_accounts_are_refused() -> None:
    from pycaret_server import demo

    assert demo.route_restriction("POST", "/llm/v1/chat/completions")
    assert demo.route_restriction("POST", "/llm/v1/embeddings")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/workspaces/{workspace_id}/llm-providers"),
        ("POST", "/workspaces/{workspace_id}/llm-providers/test"),
        ("PATCH", "/llm-providers/{provider_id}"),
        ("DELETE", "/llm-providers/{provider_id}"),
        ("PUT", "/workspaces/{workspace_id}/llm-prices"),
        ("DELETE", "/workspaces/{workspace_id}/llm-prices"),
        ("POST", "/workspaces/{workspace_id}/llm-endpoints"),
        ("PATCH", "/llm-endpoints/{endpoint_id}"),
        ("DELETE", "/llm-endpoints/{endpoint_id}"),
    ],
)
def test_demo_accounts_cannot_manage_or_probe_llm_endpoints(method: str, path: str) -> None:
    from pycaret_server import demo

    assert demo.route_restriction(method, f"/api/v1{path}")


def test_every_llm_write_route_is_restricted_for_demo(ctx_app) -> None:
    """A new write route under the LLM management API must not forget the demo list."""
    from pycaret_server import demo

    missing = []
    for route in ctx_app.routes:
        path = getattr(route, "path", "")
        if not (("/llm-" in path) and path.startswith("/api/v1")):
            continue
        for m in getattr(route, "methods", set()) & {"POST", "PATCH", "PUT", "DELETE"}:
            if not demo.route_restriction(m, path):
                missing.append((m, path))
    assert missing == []


# --------------------------------------------------------------- providers


def test_provider_key_is_sealed_and_never_returned(ctx: Ctx) -> None:
    p = ctx.provider()
    assert p["has_api_key"] is True and "api_key" not in p and "sk-secret" not in json.dumps(p)
    listed = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-providers", headers=ctx.w.h("editor"))
    assert listed.status_code == 200 and "sk-secret" not in listed.text
    from pycaret_server.llm_endpoints.models import LlmProvider

    with _session() as db:
        raw = db.get(LlmProvider, p["id"]).api_key_encrypted
    assert raw.startswith("ENC:v1:") and "sk-secret" not in raw


def test_provider_writes_are_admin_only(ctx: Ctx) -> None:
    body = {"name": "x", "kind": "custom", "base_url": BASE}
    url = f"{API}/workspaces/{ctx.w.ws}/llm-providers"
    for who in ("editor", "wsviewer", "outsider"):
        assert ctx.c.post(url, json=body, headers=ctx.w.h(who)).status_code == 403
    assert ctx.c.post(url, json=body, headers=ctx.w.h("wsadmin")).status_code == 201
    assert ctx.c.get(url, headers=ctx.w.h("wsviewer")).status_code == 200
    assert ctx.c.get(url, headers=ctx.w.h("outsider")).status_code == 403


@pytest.mark.parametrize(
    "url",
    [
        "http://llm.example.test/v1",  # plain http on the hosted app
        "https://127.0.0.1/v1",
        "https://10.0.0.5/v1",
        "https://169.254.169.254/latest",
        "https://localhost/v1",
        "https://user:pw@llm.example.test/v1",
    ],
)
def test_provider_url_must_be_public_https(ctx: Ctx, url: str) -> None:
    r = ctx.c.post(
        f"{API}/workspaces/{ctx.w.ws}/llm-providers",
        json={"name": "bad", "kind": "custom", "base_url": url},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_base_url_blocked", r.text


def test_local_preset_blocked_on_hosted_and_allowed_when_self_hosted(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    url = f"{API}/workspaces/{ctx.w.ws}/llm-providers"
    r = ctx.c.post(url, json={"name": "ol", "kind": "ollama"}, headers=ctx.w.h("admin"))
    assert r.status_code == 422 and r.json()["params"]["local"] is True
    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    r = ctx.c.post(url, json={"name": "ol", "kind": "ollama"}, headers=ctx.w.h("admin"))
    assert r.status_code == 201 and r.json()["base_url"] == "http://localhost:11434/v1"
    cfg = ctx.c.get(f"{API}/llm-endpoints/config", headers=ctx.w.h("admin")).json()
    assert cfg["allow_private"] is True and any(p["kind"] == "ollama" for p in cfg["presets"])


def test_provider_name_unique_and_delete_guard(ctx: Ctx) -> None:
    p = ctx.provider()
    r = ctx.c.post(
        f"{API}/workspaces/{ctx.w.ws}/llm-providers",
        json={"name": "main", "kind": "custom", "base_url": BASE},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 409 and r.json()["code"] == "llm_provider_name_taken"
    ctx.endpoint(p["id"])
    r = ctx.c.delete(f"{API}/llm-providers/{p['id']}", headers=ctx.w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "llm_provider_in_use"


def test_test_connection_reports_models_and_fix_reasons(ctx: Ctx) -> None:
    url = f"{API}/workspaces/{ctx.w.ws}/llm-providers/test"
    body = {"kind": "custom", "base_url": BASE, "api_key": "k"}
    ctx.fake.script = [httpx.Response(200, json={"data": [{"id": "m1"}, {"id": "m2"}]})]
    r = ctx.c.post(url, json=body, headers=ctx.w.h("admin"))
    assert r.json()["ok"] is True and r.json()["models"] == ["m1", "m2"]
    assert ctx.fake.requests[0].url == f"{BASE}/models"
    assert ctx.fake.requests[0].headers["authorization"] == "Bearer k"
    for step, reason in (
        (httpx.Response(401), "unauthorized"),
        (httpx.Response(404), "not_found"),
        (httpx.ConnectError("refused"), "connect"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.Response(200, text="<html>"), "bad_response"),
    ):
        ctx.fake.script = [step]
        res = ctx.c.post(url, json=body, headers=ctx.w.h("admin")).json()
        assert res["ok"] is False and res["reason"] == reason, (reason, res)
    r = ctx.c.post(
        url, json={"kind": "custom", "base_url": "https://10.0.0.1/v1"}, headers=ctx.w.h("admin")
    )
    assert r.status_code == 422
    assert ctx.c.post(url, json=body, headers=ctx.w.h("editor")).status_code == 403


# --------------------------------------------------------------- endpoints


def test_endpoint_crud_validation_and_roles(ctx: Ctx) -> None:
    p = ctx.provider()
    url = f"{API}/workspaces/{ctx.w.ws}/llm-endpoints"
    e = ctx.endpoint(p["id"], monthly_budget_usd=5)
    assert e["monthly_budget_usd"] == 5 and e["spent_usd"] == 0
    r = ctx.c.post(
        url,
        json={"name": "Bad Name", "primary_provider_id": p["id"], "primary_model": "m"},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_endpoint_name_invalid"
    r = ctx.c.post(
        url,
        json={"name": "support", "primary_provider_id": p["id"], "primary_model": "m"},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 409 and r.json()["code"] == "llm_endpoint_name_taken"
    # A budget needs a price: the unknown model has none.
    r = ctx.c.post(
        url,
        json={
            "name": "x",
            "primary_provider_id": p["id"],
            "primary_model": "mystery",
            "monthly_budget_usd": 1,
        },
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_price_required"
    put = ctx.c.put(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices",
        json={"model": "mystery", "input_per_mtok": 1, "output_per_mtok": 2},
        headers=ctx.w.h("admin"),
    )
    assert put.status_code == 200
    r = ctx.c.post(
        url,
        json={
            "name": "x",
            "primary_provider_id": p["id"],
            "primary_model": "mystery",
            "monthly_budget_usd": 1,
        },
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 201
    # Half a fallback is refused; viewers read but cannot write.
    r = ctx.c.patch(
        f"{API}/llm-endpoints/{e['id']}", json={"fallback_model": "m"}, headers=ctx.w.h("admin")
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_fallback_incomplete"
    assert (
        ctx.c.patch(
            f"{API}/llm-endpoints/{e['id']}", json={"enabled": False}, headers=ctx.w.h("wsviewer")
        ).status_code
        == 403
    )
    assert (
        ctx.c.get(f"{API}/llm-endpoints/{e['id']}", headers=ctx.w.h("wsviewer")).status_code == 200
    )
    assert (
        ctx.c.get(f"{API}/llm-endpoints/{e['id']}", headers=ctx.w.h("outsider")).status_code == 403
    )


def test_free_plan_caps(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import manage

    monkeypatch.setattr(manage, "effective_plan", lambda ws: "free")
    p = ctx.provider()
    url = f"{API}/workspaces/{ctx.w.ws}/llm-endpoints"
    base = {"primary_provider_id": p["id"], "primary_model": "gpt-4o-mini"}
    r = ctx.c.post(
        url,
        json={**base, "name": "a", "monthly_budget_usd": 500, "rate_limit_per_min": 5},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 402 and r.json()["params"]["field"] == "monthly_budget_usd"
    ok_body = {**base, "monthly_budget_usd": 1, "rate_limit_per_min": 5}
    assert (
        ctx.c.post(url, json={**ok_body, "name": "a"}, headers=ctx.w.h("admin")).status_code == 201
    )
    assert (
        ctx.c.post(url, json={**ok_body, "name": "b"}, headers=ctx.w.h("admin")).status_code == 201
    )
    r = ctx.c.post(url, json={**ok_body, "name": "c"}, headers=ctx.w.h("admin"))
    assert r.status_code == 402 and r.json()["params"]["field"] == "endpoints"


# ----------------------------------------------------------------- gateway


def test_chat_with_key_forwards_alias_and_settles_cost(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.endpoint(p["id"], max_output_tokens=256, monthly_budget_usd=5)
    ctx.fake.script = [ok("hello there", 1000, 2000)]
    r = ctx.chat(ctx.key(), max_tokens=9999, temperature=0.2)
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "support"
    assert r.json()["choices"][0]["message"]["content"] == "hello there"
    assert r.headers["x-request-id"].startswith("req_")
    # gpt-4o-mini: 0.15 in / 0.60 out per 1M tokens -> 1000*0.15 + 2000*0.6 micro-USD
    assert float(r.headers["x-mlflow-cost-usd"]) == pytest.approx(0.00135, abs=1e-9)
    sent = ctx.fake.body()
    assert sent["model"] == "gpt-4o-mini" and "stream" not in sent and sent["temperature"] == 0.2
    assert ctx.fake.requests[0].headers["authorization"] == "Bearer sk-secret"
    assert ctx.fake.requests[0].url == f"{BASE}/chat/completions"
    # The caller asked for 9999 tokens, the endpoint caps at 256 (custom kind: max_tokens).
    assert sent["max_tokens"] == 256
    usage = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()
    assert len(usage) == 1 and usage[0]["status"] == "ok" and usage[0]["input_tokens"] == 1000
    assert usage[0]["cost_usd"] == pytest.approx(0.00135) and "messages" not in json.dumps(usage)


def test_session_playground_needs_workspace_header(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    h = ctx.w.h("editor")
    assert ctx.chat(h).json()["code"] == "llm_workspace_required"
    r = ctx.chat(h | {"X-Workspace-Id": ctx.w.ws})
    assert r.status_code == 200
    # Read-only roles may not spend.
    r = ctx.chat(ctx.w.h("wsviewer") | {"X-Workspace-Id": ctx.w.ws})
    assert r.status_code == 403
    r = ctx.chat(ctx.w.h("outsider") | {"X-Workspace-Id": ctx.w.ws})
    assert r.status_code == 403


def test_key_scope_and_binding(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    for scopes in (["read"], ["write"], ["predict"]):
        r = ctx.chat(ctx.key(scopes))
        assert r.status_code == 403 and "scope" in r.json()["detail"], scopes
    assert ctx.c.get(f"{LLM}/models", headers=ctx.key(["read"])).status_code == 403
    # An unbound key needs the header; a bound key refuses another workspace's id.
    unbound = ctx.key(workspace=False)
    assert ctx.chat(unbound).json()["code"] == "llm_workspace_required"
    assert ctx.chat(unbound | {"X-Workspace-Id": ctx.w.ws}).status_code == 200
    bound = ctx.key()
    r = ctx.chat(bound | {"X-Workspace-Id": "00000000-0000-4000-8000-000000000000"})
    assert r.status_code == 403 and r.json()["code"] == "llm_workspace_mismatch"
    assert ctx.chat({}).status_code == 401


def test_tenant_isolation_between_workspaces(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    other = ctx.c.post(f"{API}/workspaces", json={"name": "Other"}, headers=ctx.w.h("outsider"))
    assert other.status_code in (200, 201), other.text
    ows = other.json()["id"]
    h = ctx.w.h("outsider") | {"X-Workspace-Id": ows}
    r = ctx.chat(h)
    assert r.status_code == 404 and r.json()["code"] == "llm_endpoint_not_found"
    assert ctx.c.get(f"{LLM}/models", headers=h).json()["data"] == []
    # Nor can their workspace's providers be used in an endpoint of ours.
    pid = ctx.provider("theirs")["id"]
    r = ctx.c.post(
        f"{API}/workspaces/{ows}/llm-endpoints",
        json={"name": "steal", "primary_provider_id": pid, "primary_model": "m"},
        headers=ctx.w.h("outsider"),
    )
    assert r.status_code == 404 and r.json()["code"] == "llm_provider_not_found"


def test_models_lists_enabled_aliases(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.endpoint(p["id"], "alpha")
    b = ctx.endpoint(p["id"], "beta")
    ctx.c.patch(f"{API}/llm-endpoints/{b['id']}", json={"enabled": False}, headers=ctx.w.h("admin"))
    r = ctx.c.get(f"{LLM}/models", headers=ctx.key())
    assert [m["id"] for m in r.json()["data"]] == ["alpha"]
    assert ctx.chat(ctx.key(), model="beta").status_code == 404


def test_request_checks(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    ctx.endpoint(ctx.provider()["id"])
    h = ctx.key()
    r = ctx.c.post(f"{LLM}/chat/completions", content=b"not json", headers=h)
    assert r.status_code == 400 and r.json()["code"] == "llm_invalid_request"
    assert (
        ctx.c.post(f"{LLM}/chat/completions", json={"model": "support"}, headers=h).status_code
        == 400
    )
    assert ctx.chat(h, n=2).status_code == 400
    monkeypatch.setenv("PYCARET_LLM_EP_MAX_REQUEST_BYTES", "1024")
    get_settings.cache_clear()
    r = ctx.chat(h, messages=[{"role": "user", "content": "x" * 5000}])
    assert r.status_code == 413 and r.json()["code"] == "llm_request_too_large"
    assert ctx.fake.requests == []


def test_error_envelope_is_openai_shaped(ctx: Ctx) -> None:
    r = ctx.chat(ctx.key(), model="nope")
    body = r.json()
    assert body["error"]["code"] == "llm_endpoint_not_found" and body["error"]["message"]


def test_json_mode_and_tools_pass_through(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    tools = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]
    r = ctx.chat(
        ctx.key(), response_format={"type": "json_object"}, tools=tools, tool_choice="auto"
    )
    assert r.status_code == 200
    sent = ctx.fake.body()
    assert sent["response_format"] == {"type": "json_object"} and sent["tools"] == tools


# --------------------------------------------------------------- streaming


def test_streaming_forwards_chunks_and_reports_usage(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [
        httpx.Response(200, content=sse(delta("Hel"), delta("lo"), usage_chunk(100, 50)))
    ]
    h = ctx.key()
    with ctx.c.stream(
        "POST",
        f"{LLM}/chat/completions",
        json={
            "model": "support",
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "hi"}],
        },
        headers=h,
    ) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["x-request-id"].startswith("req_")
        lines = [ln for ln in r.iter_lines() if ln.startswith("data:")]
    assert lines[-1] == "data: [DONE]"
    chunks = [json.loads(ln[5:]) for ln in lines[:-1]]
    assert (
        "".join(c["choices"][0]["delta"].get("content", "") for c in chunks if c["choices"])
        == "Hello"
    )
    assert chunks[-1]["usage"]["completion_tokens"] == 50 and chunks[-1]["usage"]["cost_usd"] > 0
    assert ctx.fake.body()["stream"] is True and ctx.fake.body()["stream_options"] == {
        "include_usage": True
    }
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["stream"] is True and u["output_tokens"] == 50 and u["status"] == "ok"


def test_streaming_hides_usage_chunk_unless_asked(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [httpx.Response(200, content=sse(delta("a"), usage_chunk()))]
    r = ctx.c.post(
        f"{LLM}/chat/completions",
        json={"model": "support", "stream": True, "messages": [{"role": "user", "content": "x"}]},
        headers=ctx.key(),
    )
    events = [ln for ln in r.text.splitlines() if ln.startswith("data:")]
    assert len(events) == 2 and "usage" not in events[0]
    # The provider still reported usage, so the row is exact.
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["estimated"] is False and u["input_tokens"] == 10


def test_stream_without_provider_usage_is_estimated(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [httpx.Response(200, content=sse(delta("abcdefgh")))]
    ctx.c.post(
        f"{LLM}/chat/completions",
        json={"model": "support", "stream": True, "messages": [{"role": "user", "content": "x"}]},
        headers=ctx.key(),
    )
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["estimated"] is True and u["output_tokens"] == 2


def test_stream_failure_after_first_byte_is_not_retried(ctx: Ctx) -> None:
    p = ctx.provider()
    p2 = ctx.provider("backup")
    ctx.endpoint(p["id"], fallback_provider_id=p2["id"], fallback_model="gpt-4o-mini")
    ctx.fake.script = [httpx.Response(200, stream=Boom(sse(delta("par"), done=False)))]
    r = ctx.c.post(
        f"{LLM}/chat/completions",
        json={"model": "support", "stream": True, "messages": [{"role": "user", "content": "x"}]},
        headers=ctx.key(),
    )
    assert r.status_code == 200 and len(ctx.fake.requests) == 1
    assert '"llm_stream_failed"' in r.text and r.text.rstrip().endswith("[DONE]")
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["status"] == "error" and u["fallback_used"] is False


def test_stream_falls_back_before_the_first_byte(ctx: Ctx) -> None:
    p = ctx.provider()
    p2 = ctx.provider("backup", base_url="https://backup.example.test/v1")
    ctx.endpoint(p["id"], fallback_provider_id=p2["id"], fallback_model="gpt-4o-mini")
    ctx.fake.script = [httpx.Response(503), httpx.Response(200, content=sse(delta("ok")))]
    r = ctx.c.post(
        f"{LLM}/chat/completions",
        json={"model": "support", "stream": True, "messages": [{"role": "user", "content": "x"}]},
        headers=ctx.key(),
    )
    assert "ok" in r.text and [str(q.url) for q in ctx.fake.requests] == [
        f"{BASE}/chat/completions",
        "https://backup.example.test/v1/chat/completions",
    ]
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["fallback_used"] is True


def test_no_database_connection_is_held_while_the_provider_answers(ctx: Ctx, monkeypatch) -> None:
    from sqlalchemy.orm import Session

    from pycaret_server.llm_endpoints import upstream

    ctx.endpoint(ctx.provider()["id"])
    events: list[str] = []
    real_close = Session.close
    monkeypatch.setattr(
        Session, "close", lambda self: (events.append("close"), real_close(self))[1]
    )
    real_send = httpx.AsyncClient.send

    async def send(self, *a, **kw):
        events.append("upstream")
        return await real_send(self, *a, **kw)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    ctx.chat(ctx.key())
    assert events.index("close") < events.index("upstream")
    assert upstream  # the factory is the fake one


# ------------------------------------------------------ anthropic protocol


def test_anthropic_request_and_response_translation(ctx: Ctx) -> None:
    p = ctx.provider("claude", kind="anthropic", base_url="https://api.anthropic.com")
    ctx.endpoint(p["id"], primary_model="claude-3-5-haiku-latest")
    ctx.fake.script = [
        httpx.Response(
            200,
            json={
                "id": "msg_1",
                "content": [
                    {"type": "text", "text": "calling"},
                    {"type": "tool_use", "id": "tu1", "name": "f", "input": {"a": 1}},
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 12, "output_tokens": 7},
            },
        )
    ]
    tools = [
        {
            "type": "function",
            "function": {"name": "f", "description": "d", "parameters": {"type": "object"}},
        }
    ]
    r = ctx.chat(
        ctx.key(),
        messages=[
            {"role": "system", "content": "be brief"},
            {"role": "user", "content": "hi"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "t0",
                        "type": "function",
                        "function": {"name": "f", "arguments": '{"x": 2}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "t0", "content": "done"},
        ],
        tools=tools,
        response_format={"type": "json_object"},
    )
    assert r.status_code == 200, r.text
    req = ctx.fake.requests[0]
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == "sk-secret" and "authorization" not in req.headers
    assert req.headers["anthropic-version"]
    sent = ctx.fake.body()
    assert sent["system"].startswith("be brief") and "JSON" in sent["system"]
    assert sent["max_tokens"] == 1024 and sent["tools"][0]["input_schema"] == {"type": "object"}
    assert [m["role"] for m in sent["messages"]] == ["user", "assistant", "user"]
    assert sent["messages"][1]["content"][0] == {
        "type": "tool_use",
        "id": "t0",
        "name": "f",
        "input": {"x": 2},
    }
    assert sent["messages"][2]["content"][0]["type"] == "tool_result"
    body = r.json()
    choice = body["choices"][0]
    assert choice["finish_reason"] == "tool_calls" and choice["message"]["content"] == "calling"
    assert json.loads(choice["message"]["tool_calls"][0]["function"]["arguments"]) == {"a": 1}
    assert body["usage"] == {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}


def test_anthropic_streaming_translation(ctx: Ctx) -> None:
    p = ctx.provider("claude", kind="anthropic", base_url="https://api.anthropic.com")
    ctx.endpoint(p["id"], primary_model="claude-3-5-haiku-latest")
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "!"}},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 4},
        },
        {"type": "message_stop"},
    ]
    ctx.fake.script = [httpx.Response(200, content=sse(*events, done=False))]
    r = ctx.c.post(
        f"{LLM}/chat/completions",
        json={
            "model": "support",
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": "x"}],
        },
        headers=ctx.key(),
    )
    lines = [ln for ln in r.text.splitlines() if ln.startswith("data:")]
    chunks = [json.loads(ln[5:]) for ln in lines[:-1]]
    text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks if c["choices"])
    assert text == "Hi!" and lines[-1] == "data: [DONE]"
    assert (
        chunks[-1]["usage"]["prompt_tokens"] == 9 and chunks[-1]["usage"]["completion_tokens"] == 4
    )
    assert any(c["choices"] and c["choices"][0]["finish_reason"] == "stop" for c in chunks)


def test_embeddings_openai_only(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.endpoint(p["id"], "embed", primary_model="text-embedding-3-small")
    ctx.fake.script = [
        httpx.Response(
            200,
            json={
                "object": "list",
                "data": [{"embedding": [0.1], "index": 0}],
                "usage": {"prompt_tokens": 8, "total_tokens": 8},
            },
        )
    ]
    r = ctx.c.post(
        f"{LLM}/embeddings", json={"model": "embed", "input": "hello"}, headers=ctx.key()
    )
    assert r.status_code == 200 and r.json()["model"] == "embed"
    assert (
        ctx.fake.requests[0].url == f"{BASE}/embeddings"
        and ctx.fake.body()["model"] == "text-embedding-3-small"
    )
    assert float(r.headers["x-mlflow-cost-usd"]) == pytest.approx(
        1e-6, abs=1e-9
    )  # 0.16 micro-USD, rounded up
    c = ctx.provider("claude", kind="anthropic", base_url="https://api.anthropic.com")
    ctx.endpoint(c["id"], "claude-embed", primary_model="claude-3-5-haiku-latest")
    r = ctx.c.post(
        f"{LLM}/embeddings", json={"model": "claude-embed", "input": "x"}, headers=ctx.key()
    )
    assert r.status_code == 400 and r.json()["code"] == "llm_embeddings_unsupported"


# ----------------------------------------------------------- fallback/errors


def test_fallback_on_server_error_and_all_failed(ctx: Ctx) -> None:
    p = ctx.provider()
    p2 = ctx.provider("backup", base_url="https://backup.example.test/v1")
    ctx.endpoint(p["id"], fallback_provider_id=p2["id"], fallback_model="other-model")
    h = ctx.key()
    ctx.fake.script = [httpx.Response(500), ok("from backup")]
    r = ctx.chat(h)
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "from backup"
    assert ctx.fake.body(1)["model"] == "other-model"
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["fallback_used"] is True and u["model"] == "other-model"
    ctx.fake.script = [httpx.Response(429), httpx.ConnectError("down")]
    r = ctx.chat(h)
    assert r.status_code == 502 and r.json()["code"] == "llm_all_failed"
    assert r.json()["params"]["attempts"] == 2 and r.headers["x-request-id"]
    assert "internal" not in r.text


def test_client_error_from_provider_is_not_retried(ctx: Ctx) -> None:
    p = ctx.provider()
    p2 = ctx.provider("backup", base_url="https://backup.example.test/v1")
    ctx.endpoint(p["id"], fallback_provider_id=p2["id"], fallback_model="m")
    ctx.fake.script = [httpx.Response(400, json={"error": {"message": "secret internal detail"}})]
    r = ctx.chat(ctx.key())
    assert r.status_code == 400 and r.json()["code"] == "llm_upstream_rejected"
    assert len(ctx.fake.requests) == 1 and "secret internal detail" not in r.text


def test_public_provider_message_is_shown_for_known_kinds(ctx: Ctx) -> None:
    p = ctx.provider("oa", kind="openai", base_url="https://api.openai.com/v1")
    ctx.endpoint(p["id"])
    ctx.fake.script = [httpx.Response(400, json={"error": {"message": "context length exceeded"}})]
    r = ctx.chat(ctx.key())
    assert r.status_code == 400 and r.json()["params"]["detail"] == "context length exceeded"
    assert ctx.fake.body()["max_completion_tokens"] == 1024


def test_timeouts_answer_504(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [httpx.ReadTimeout("slow")]
    r = ctx.chat(ctx.key())
    assert r.status_code == 504 and r.json()["code"] == "llm_upstream_timeout"
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()[0]
    assert u["status"] == "timeout"


def test_blocked_address_at_connect_time_is_a_failure_not_a_leak(ctx: Ctx) -> None:
    from pycaret_server.security.egress import EgressBlockedError

    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [EgressBlockedError("10.1.2.3 is private")]
    r = ctx.chat(ctx.key())
    assert r.status_code == 502 and r.json()["params"]["reason"] == "blocked_address"
    assert "10.1.2.3" not in r.text


def test_upstream_redirects_are_not_followed(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.endpoint(p["id"])
    ctx.fake.script = [httpx.Response(302, headers={"location": "http://169.254.169.254/x"})]
    r = ctx.chat(ctx.key())
    assert r.status_code == 502 and r.json()["params"]["reason"] == "redirect"
    assert len(ctx.fake.requests) == 1


# -------------------------------------------------------- budget and limits


def test_budget_hard_stop_and_monthly_rollover(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    e = ctx.endpoint(ctx.provider()["id"], monthly_budget_usd=0.01, max_output_tokens=100)
    h = ctx.key()
    assert ctx.chat(h).status_code == 200
    with _session() as db:
        row = db.get(LlmEndpoint, e["id"])
        row.spent_micro = 10_000  # the whole budget
        db.commit()
    r = ctx.chat(h)
    assert r.status_code == 402 and r.json()["code"] == "llm_budget_exceeded"
    assert r.json()["params"]["budget_usd"] == 0.01 and len(ctx.fake.requests) == 1
    u = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()
    assert len(u) == 1  # a refused call spends and records nothing
    with _session() as db:
        row = db.get(LlmEndpoint, e["id"])
        row.period_key = "2000-01"  # last month's counters
        db.commit()
    assert ctx.chat(h).status_code == 200
    with _session() as db:
        assert db.get(LlmEndpoint, e["id"]).spent_micro < 10_000


def test_budget_reservation_race_only_one_wins(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints import core
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    e = ctx.endpoint(ctx.provider()["id"], monthly_budget_usd=0.001)
    plan = core.Plan(
        request_id="r", workspace_id=ctx.w.ws, endpoint_id=e["id"], endpoint_name="support",
        user_id=None, api_key_id=None, cap=10, attempts=[], kind="chat", stream=False,
        budget_micro=1000, period=core.period_now(), reserved_micro=700,
    )  # fmt: skip
    results: list[bool] = []
    barrier = threading.Barrier(8)

    def go() -> None:
        barrier.wait()
        results.append(core.reserve(plan))

    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1
    with _session() as db:
        assert db.get(LlmEndpoint, e["id"]).reserved_micro == 700
    core.finalize(
        plan, status_="ok", http_status=200, error_code=None, tokens_in=0, tokens_out=0,
        estimated=False, attempt=None, latency_ms=1, fallback_used=False,
    )  # fmt: skip
    with _session() as db:
        assert db.get(LlmEndpoint, e["id"]).reserved_micro == 0


def test_two_concurrent_http_calls_cannot_overspend(ctx: Ctx) -> None:
    """Both calls reserve their worst case: with room for one, the other is refused."""
    e = ctx.endpoint(ctx.provider()["id"], monthly_budget_usd=0.0008, max_output_tokens=1000)
    h = ctx.key()
    gate = threading.Event()
    seen = threading.Event()

    async def slow(_req: httpx.Request) -> httpx.Response:
        seen.set()
        while not gate.is_set():  # do not block the (shared) event loop
            await asyncio.sleep(0.01)
        return ok()

    ctx.fake.script = [slow]
    out: dict[str, int] = {}

    def first() -> None:
        out["first"] = ctx.chat(h).status_code

    t = threading.Thread(target=first)
    t.start()
    assert seen.wait(5)
    second = ctx.chat(h)
    gate.set()
    t.join()
    # gpt-4o-mini worst case: ~1000 out tokens * 0.6 = ~600 micro each; budget 800 micro.
    assert second.status_code == 402 and out["first"] == 200
    assert e["id"]


def test_rate_limit_per_endpoint(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"], rate_limit_per_min=2)
    h = ctx.key()
    assert ctx.chat(h).status_code == 200 and ctx.chat(h).status_code == 200
    r = ctx.chat(h)
    assert r.status_code == 429 and r.json()["code"] == "llm_rate_limited"
    assert int(r.headers["retry-after"]) >= 1 and len(ctx.fake.requests) == 2


def test_concurrency_cap_per_workspace(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints import core

    ctx.endpoint(ctx.provider()["id"])
    held = [core.acquire([(f"ws:{ctx.w.ws}", 8)]) for _ in range(8)]
    assert all(held)
    r = ctx.chat(ctx.key())
    assert r.status_code == 429 and r.json()["code"] == "llm_too_many_concurrent"
    assert r.headers["retry-after"] == "1" and ctx.fake.requests == []
    held[0]()
    assert ctx.chat(ctx.key()).status_code == 200


def test_acquire_is_all_or_nothing_and_release_is_idempotent() -> None:
    from pycaret_server.llm_endpoints import core

    core.reset_for_tests()
    a = core.acquire([("ws:1", 2), ("key:1", 1)])
    assert a and core.acquire([("ws:1", 2), ("key:1", 1)]) is None
    b = core.acquire([("ws:1", 2)])  # the failed attempt did not leak a ws slot
    assert b and core.acquire([("ws:1", 2)]) is None
    a()
    a()
    assert core.acquire([("ws:1", 2), ("key:1", 1)])
    core.reset_for_tests()


# ------------------------------------------------------------- cancellation


def test_client_disconnect_closes_upstream_and_settles() -> None:
    """Closing the response generator drops the provider stream, frees the slot, records it."""
    from pycaret_server.llm_endpoints import core, gateway, upstream

    finalized: list[dict[str, Any]] = []
    released: list[bool] = []
    closed: list[bool] = []

    class FakeStream:
        first = delta("a")

        async def chunks(self):
            yield delta("a")
            await asyncio.sleep(30)  # the provider keeps talking
            yield delta("b")

        async def aclose(self):
            closed.append(True)

    class FakeClient:
        async def aclose(self):
            closed.append(True)

    plan = core.Plan(
        request_id="r", workspace_id="w", endpoint_id="e", endpoint_name="support", user_id=None,
        api_key_id=None, cap=10, attempts=[], kind="chat", stream=True, budget_micro=None,
        period="2026-11",
    )  # fmt: skip
    orig = core.finalize
    core.finalize = lambda plan, **kw: finalized.append(kw) or 0  # type: ignore[assignment]

    async def run() -> None:
        lease = gateway.StreamLease(
            plan, FakeClient(), lambda: released.append(True), time.monotonic(), {"messages": []}
        )
        lease.stream = FakeStream()  # type: ignore[assignment]
        lease.attempt = core.Attempt(
            upstream.ProviderRT("p", "p", "custom", "openai", "https://x/v1"), "m", None
        )
        gen = gateway._stream_body(lease, lease.stream, False)  # type: ignore[arg-type]
        first = await gen.__anext__()
        assert b"data:" in first

        async def consume() -> None:
            async for _ in gen:
                pass

        # Starlette runs the body in a task group and cancels its scope when the client leaves.
        async with anyio.create_task_group() as tg:
            tg.start_soon(consume)
            await anyio.sleep(0.05)
            tg.cancel_scope.cancel()

    try:
        asyncio.run(run())
    finally:
        core.finalize = orig  # type: ignore[assignment]
    assert closed == [True, True] and released == [True]
    assert finalized and finalized[0]["status_"] == "cancelled"


# --------------------------------------------------------------- SSRF guard


def _dial_recorder(monkeypatch) -> list[tuple[str, int]]:
    import httpcore

    dialled: list[tuple[str, int]] = []

    async def fake_connect(self, host, port, timeout=None, local_address=None, socket_options=None):
        dialled.append((host, port))
        raise httpcore.ConnectError("no network in tests")

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", fake_connect)
    return dialled


def _fake_dns(monkeypatch, table: dict[str, list[str]]) -> None:
    import socket

    from pycaret_server.security import egress

    def gai(host, port, *a, **kw):
        if host not in table:
            raise socket.gaierror(11001, "getaddrinfo failed")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0)) for ip in table[host]]

    monkeypatch.setattr(egress, "_getaddrinfo", gai)


async def _get(url: str) -> None:
    from pycaret_server.llm_endpoints import upstream

    async with upstream.guarded_async_client() as client:
        await client.get(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://metadata.google.internal/",
    ],
)
def test_guarded_async_client_refuses_private_destinations(monkeypatch, url: str) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.security.egress import EgressBlockedError

    monkeypatch.delenv("PYCARET_ALLOW_PRIVATE_EGRESS", raising=False)
    get_settings.cache_clear()
    _fake_dns(monkeypatch, {"metadata.google.internal": ["169.254.169.254"]})
    dialled = _dial_recorder(monkeypatch)
    with pytest.raises(EgressBlockedError):
        asyncio.run(_get(url))
    assert dialled == []
    get_settings.cache_clear()


def test_guarded_async_client_blocks_metadata_even_when_private_is_allowed(monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.security.egress import EgressBlockedError

    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    dialled = _dial_recorder(monkeypatch)
    with pytest.raises(EgressBlockedError):
        asyncio.run(_get("http://169.254.169.254/"))
    assert dialled == []
    get_settings.cache_clear()


def test_guarded_async_client_dns_rebinding_and_pinning(monkeypatch) -> None:
    """A name with one private record is refused; a public one is dialled by IP, not by name."""
    import httpx as _httpx

    from pycaret_server.config import get_settings
    from pycaret_server.security.egress import EgressBlockedError

    monkeypatch.delenv("PYCARET_ALLOW_PRIVATE_EGRESS", raising=False)
    get_settings.cache_clear()
    _fake_dns(
        monkeypatch,
        {"mixed.example": ["93.184.216.34", "10.0.0.7"], "good.example": ["93.184.216.34"]},
    )
    dialled = _dial_recorder(monkeypatch)
    with pytest.raises(EgressBlockedError):
        asyncio.run(_get("http://mixed.example/"))
    assert dialled == []
    with pytest.raises(_httpx.ConnectError):
        asyncio.run(_get("http://good.example/"))
    assert dialled == [("93.184.216.34", 80)]
    # The next connect resolves again: the name now points inside.
    _fake_dns(monkeypatch, {"good.example": ["127.0.0.1"]})
    with pytest.raises(EgressBlockedError):
        asyncio.run(_get("http://good.example/"))
    assert dialled == [("93.184.216.34", 80)]
    get_settings.cache_clear()


def test_guarded_async_client_never_follows_redirects() -> None:
    from pycaret_server.llm_endpoints import upstream

    client = upstream.guarded_async_client(follow_redirects=True)
    assert client.follow_redirects is False
    asyncio.run(client.aclose())


# ------------------------------------------------------------------- usage


def test_usage_series_and_prices(ctx: Ctx) -> None:
    e = ctx.endpoint(ctx.provider()["id"])
    h = ctx.key()
    ctx.chat(h)
    ctx.fake.script = [httpx.Response(500)]
    ctx.chat(h)
    r = ctx.c.get(f"{API}/llm-endpoints/{e['id']}/usage?days=7", headers=ctx.w.h("wsviewer"))
    assert r.status_code == 200
    body = r.json()
    assert (
        len(body["daily"]) == 7 and body["totals"]["calls"] == 2 and body["totals"]["errors"] == 1
    )
    assert body["daily"][-1]["calls"] == 2
    prices = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-prices", headers=ctx.w.h("editor")).json()
    assert any(p["model"] == "gpt-4o-mini" and p["source"] == "default" for p in prices)
    assert (
        ctx.c.put(
            f"{API}/workspaces/{ctx.w.ws}/llm-prices",
            json={"model": "gpt-4o-mini", "input_per_mtok": 1, "output_per_mtok": 1},
            headers=ctx.w.h("editor"),
        ).status_code
        == 403
    )
    ctx.c.put(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices",
        json={"model": "gpt-4o-mini", "input_per_mtok": 1, "output_per_mtok": 1},
        headers=ctx.w.h("admin"),
    )
    ctx.fake.script = [ok("x", 1_000_000, 0)]
    r = ctx.chat(h)
    assert float(r.headers["x-mlflow-cost-usd"]) == pytest.approx(1.0)
    ctx.c.delete(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices?model=gpt-4o-mini", headers=ctx.w.h("admin")
    )
    ctx.fake.script = [ok("x", 1_000_000, 0)]
    assert float(ctx.chat(h).headers["x-mlflow-cost-usd"]) == pytest.approx(0.15)


def test_nothing_sensitive_reaches_logs_or_rows(ctx: Ctx, caplog) -> None:
    ctx.endpoint(ctx.provider()["id"])
    with caplog.at_level("DEBUG"):
        ctx.chat(ctx.key(), messages=[{"role": "user", "content": "TOP-SECRET-PROMPT"}])
    assert "TOP-SECRET-PROMPT" not in caplog.text and "sk-secret" not in caplog.text
    from pycaret_server.llm_endpoints.models import LlmUsage

    with _session() as db:
        for row in db.query(LlmUsage):
            assert "TOP-SECRET" not in json.dumps(
                {c.name: str(getattr(row, c.name)) for c in row.__table__.columns}
            )


# ------------------------------------------------------------------- audit


def test_gateway_bodies_never_reach_the_audit_log(ctx: Ctx) -> None:
    from sqlalchemy import select

    from pycaret_server.db import AuditLog

    ctx.endpoint(ctx.provider()["id"])
    r = ctx.chat(ctx.key(), messages=[{"role": "user", "content": "TOP-SECRET-PROMPT"}])
    assert r.status_code == 200
    with _session() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.path.like("/llm/v1%"))).all()
        everything = " ".join(str(a.payload) for a in db.scalars(select(AuditLog)).all())
    assert rows == [] and "TOP-SECRET-PROMPT" not in everything


def test_provider_writes_keep_only_field_names_in_the_audit_log(ctx: Ctx) -> None:
    from sqlalchemy import select

    from pycaret_server.db import AuditLog

    ctx.provider(key="sk-AUDIT-LEAK")
    with _session() as db:
        dump = " ".join(str(a.payload) for a in db.scalars(select(AuditLog)).all())
    assert "sk-AUDIT-LEAK" not in dump and "llm.example.test" not in dump


# ============================================================ security fix round
#
# One test (or a few) per finding of the security review of this feature.


def _settings():
    from pycaret_server.config import get_settings

    return get_settings()


def _set(monkeypatch, **values: Any) -> None:
    s = _settings()
    for k, v in values.items():
        monkeypatch.setattr(s, k, v)


def _endpoint_row(endpoint_id: str):
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    with _session() as db:
        row = db.get(LlmEndpoint, endpoint_id)
        db.expunge(row)
        return row


def _usage_rows():
    from sqlalchemy import select

    from pycaret_server.llm_endpoints.models import LlmUsage

    with _session() as db:
        return list(db.scalars(select(LlmUsage).order_by(LlmUsage.created_at)))


def _inflight() -> dict[str, int]:
    from pycaret_server.llm_endpoints import core

    return dict(core._inflight)


class Drip(httpx.AsyncByteStream):
    """A provider stream: ``head`` once, then ``tick`` forever (keep-alives, pings)."""

    def __init__(self, head: bytes, tick: bytes, pause: float = 0.02) -> None:
        self.head, self.tick, self.pause = head, tick, pause

    async def __aiter__(self):
        yield self.head
        while True:
            await asyncio.sleep(self.pause)
            yield self.tick


class Pieces(httpx.AsyncByteStream):
    """A provider stream delivered in separate network reads."""

    def __init__(self, parts: list[bytes]) -> None:
        self.parts = parts

    async def __aiter__(self):
        for part in self.parts:
            yield part


def _stream_chat(ctx: Ctx, **kw):
    return ctx.chat(ctx.key(), stream=True, **kw)


# ----------------------------------------------------- 2: stream limits


def test_keepalive_only_stream_ends_at_the_wall_clock_deadline(ctx: Ctx, monkeypatch) -> None:
    ctx.endpoint(ctx.provider()["id"])
    _set(monkeypatch, llm_ep_max_stream_seconds=0.6)
    ctx.fake.script = [
        httpx.Response(200, stream=Drip(sse(delta("a"), done=False), b": keepalive\n"))
    ]
    t0 = time.monotonic()
    r = _stream_chat(ctx)
    assert time.monotonic() - t0 < 10
    assert "llm_stream_failed" in r.text and r.text.rstrip().endswith("data: [DONE]")
    assert _usage_rows()[-1].status == "timeout" and _inflight() == {}


def test_anthropic_ping_only_stream_ends_at_the_wall_clock_deadline(ctx: Ctx, monkeypatch) -> None:
    p = ctx.provider("claude", kind="anthropic", base_url="https://api.anthropic.com")
    ctx.endpoint(p["id"], primary_model="claude-3-5-haiku-latest")
    _set(monkeypatch, llm_ep_max_stream_seconds=0.6)
    head = sse({"type": "message_start", "message": {"usage": {"input_tokens": 3}}}, done=False)
    ctx.fake.script = [
        httpx.Response(200, stream=Drip(head, b'event: ping\ndata: {"type":"ping"}\n\n'))
    ]
    t0 = time.monotonic()
    r = _stream_chat(ctx)
    assert time.monotonic() - t0 < 10 and "llm_stream_failed" in r.text
    assert _usage_rows()[-1].status == "timeout" and _inflight() == {}


def test_one_endless_sse_line_is_cut_at_the_line_cap(ctx: Ctx, monkeypatch) -> None:
    ctx.endpoint(ctx.provider()["id"])
    _set(monkeypatch, llm_ep_max_line_bytes=2000)
    parts = [sse(delta("a"), done=False), b"data: " + b"x" * 1500, b"x" * 1500]  # no newline
    ctx.fake.script = [httpx.Response(200, stream=Pieces(parts))]
    r = _stream_chat(ctx)
    assert "llm_stream_failed" in r.text and "xxxx" not in r.text
    assert _usage_rows()[-1].status == "error" and _inflight() == {}


def test_stream_total_bytes_are_capped(ctx: Ctx, monkeypatch) -> None:
    ctx.endpoint(ctx.provider()["id"])
    _set(monkeypatch, llm_ep_max_stream_bytes=3000)
    parts = [sse(delta("y" * 100), done=False) for _ in range(100)]
    ctx.fake.script = [httpx.Response(200, stream=Pieces(parts))]
    r = _stream_chat(ctx)
    assert "llm_stream_failed" in r.text and r.text.count('"content"') < 100
    assert _usage_rows()[-1].status == "error"


def test_non_stream_answer_is_capped_at_two_megabytes_by_default(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.config import Settings

    assert Settings().llm_ep_max_response_bytes == 2_000_000
    ctx.endpoint(ctx.provider()["id"])
    _set(monkeypatch, llm_ep_max_response_bytes=5000)
    ctx.fake.script = [ok("z" * 9000)]
    r = ctx.chat(ctx.key())
    assert r.status_code == 502 and r.json()["params"]["reason"] == "too_large"
    assert _inflight() == {}


# -------------------------------------------------------- 3: DNS lookups


def test_dns_lookups_have_their_own_limiter_and_a_hard_timeout(monkeypatch) -> None:
    import anyio

    from pycaret_server.llm_endpoints import upstream

    gate = threading.Event()
    _set(monkeypatch, llm_ep_dns_timeout_seconds=0.3, llm_ep_dns_threads=2)
    monkeypatch.setattr(upstream, "check_host", lambda host, port: gate.wait(5) or ["1.1.1.1"])

    async def run() -> tuple[float, bool]:
        assert upstream._dns_limiter() is not anyio.to_thread.current_default_thread_limiter()
        assert upstream._dns_limiter().total_tokens == 2
        t0 = time.monotonic()
        with pytest.raises(OSError):
            await upstream.resolve_checked("slow.example.test", 443)
        return time.monotonic() - t0, True

    try:
        took, _ = asyncio.run(run())
    finally:
        gate.set()
    assert took < 2.0  # the 5 s lookup did not hold the call


# ------------------------------------------ 4: demo accounts, all of /llm


# ----------------------------------------- 5: settle and release always


def _budgeted(ctx: Ctx, **kw):
    return ctx.endpoint(ctx.provider()["id"], monthly_budget_usd=5, **kw)


@pytest.mark.parametrize(
    "extra",
    [
        {"tools": ["x"]},
        {"response_format": "x"},
        {"stop": 5},
        {"stream_options": "x"},
        {"tool_choice": 3},
        {"messages": [1]},
        {"messages": [{"role": "assistant", "tool_calls": [1]}]},
    ],
)
def test_malformed_shapes_are_a_400_and_hold_nothing(ctx: Ctx, extra: dict[str, Any]) -> None:
    e = _budgeted(ctx)
    r = ctx.chat(ctx.key(), **extra)
    assert r.status_code == 400 and r.json()["code"] == "llm_invalid_request", r.text
    assert _endpoint_row(e["id"]).reserved_micro == 0 and _inflight() == {}
    assert ctx.fake.requests == []


def test_an_unexpected_error_still_settles_and_frees_everything(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import upstream

    e = _budgeted(ctx)

    async def boom(*a, **kw):
        raise RuntimeError("bug")

    monkeypatch.setattr(upstream, "call_chat", boom)
    r = ctx.chat(ctx.key())
    assert r.status_code == 502 and r.json()["code"] == "llm_all_failed"
    assert _endpoint_row(e["id"]).reserved_micro == 0 and _inflight() == {}
    assert _usage_rows()[-1].status == "error"


def test_a_failing_finalize_does_not_leak_the_slot_plain_or_stream(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core

    ctx.endpoint(ctx.provider()["id"])

    def broken(plan, **kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(core, "finalize", broken)
    assert ctx.chat(ctx.key()).status_code == 200
    assert _inflight() == {}
    ctx.fake.script = [httpx.Response(200, content=sse(delta("a")))]
    r = _stream_chat(ctx)
    assert r.status_code == 200 and r.text.rstrip().endswith("data: [DONE]")
    assert _inflight() == {}


def _manual_plan(ctx: Ctx, endpoint_id: str, reserve: int = 5000):
    from pycaret_server.llm_endpoints import core, upstream

    return core.Plan(
        request_id="req_manual", workspace_id=ctx.w.ws, endpoint_id=endpoint_id,
        endpoint_name="support", user_id=None, api_key_id=None, cap=100,
        attempts=[
            core.Attempt(
                upstream.ProviderRT("p", "p", "custom", "openai", BASE, None),
                "gpt-4o-mini",
                (0.15, 0.6),
            )
        ],
        kind="chat", stream=True, budget_micro=5_000_000, period=core.period_now(),
        reserved_micro=reserve, concurrency_keys=[("t", 5)],
    )  # fmt: skip


def test_a_stream_whose_generator_never_starts_is_cleaned_up_by_the_response(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints import core, gateway

    e = _budgeted(ctx)
    plan = _manual_plan(ctx, e["id"])
    assert core.reserve(plan)
    release = core.acquire(plan.concurrency_keys)
    assert _endpoint_row(e["id"]).reserved_micro == 5000 and _inflight() == {"t": 1}
    ctx.fake.script = [httpx.Response(200, content=sse(delta("a")))]

    async def run() -> int:
        resp = await gateway._run_stream(plan, {"messages": []}, release, False)
        await resp.background()  # what Starlette does after the response, body never read
        await resp.background()  # idempotent
        return 0

    asyncio.run(run())
    assert _endpoint_row(e["id"]).reserved_micro == 0 and _inflight() == {}
    rows = _usage_rows()
    assert len(rows) == 1 and rows[0].status == "cancelled"


def test_a_watchdog_closes_a_stream_nobody_finished(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core, gateway

    e = _budgeted(ctx)
    plan = _manual_plan(ctx, e["id"])
    assert core.reserve(plan)
    release = core.acquire(plan.concurrency_keys)
    _set(monkeypatch, llm_ep_max_stream_seconds=0.1)
    monkeypatch.setattr(gateway, "WATCHDOG_GRACE", 0.1)
    ctx.fake.script = [httpx.Response(200, content=sse(delta("a")))]

    async def run() -> None:
        await gateway._run_stream(plan, {"messages": []}, release, False)
        await asyncio.sleep(1.0)

    asyncio.run(run())
    assert _endpoint_row(e["id"]).reserved_micro == 0 and _inflight() == {}
    assert _usage_rows()[-1].status == "timeout"


def test_the_sweeper_releases_only_stale_reservations(ctx: Ctx) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from pycaret_server.llm_endpoints import core
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    p = ctx.provider()
    stale = ctx.endpoint(p["id"], "stale", monthly_budget_usd=5)
    fresh = ctx.endpoint(p["id"], "fresh", monthly_budget_usd=5)
    old = datetime.now(UTC) - timedelta(hours=3)
    with _session() as db:
        db.execute(update(LlmEndpoint).values(reserved_micro=7000))
        db.execute(update(LlmEndpoint).where(LlmEndpoint.id == stale["id"]).values(updated_at=old))
        db.commit()
    assert core.sweep_stale_reservations() == 1
    assert _endpoint_row(stale["id"]).reserved_micro == 0
    assert _endpoint_row(fresh["id"]).reserved_micro == 7000


def test_maintenance_prunes_usage_past_retention(ctx: Ctx, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.llm_endpoints import core
    from pycaret_server.llm_endpoints.models import LlmUsage

    e = ctx.endpoint(ctx.provider()["id"])
    _set(monkeypatch, llm_ep_usage_retention_days=30)
    now = datetime.now(UTC)
    with _session() as db:
        for days in (1, 10, 31, 60, 200):
            db.add(
                LlmUsage(
                    workspace_id=ctx.w.ws,
                    endpoint_id=e["id"],
                    endpoint_name="support",
                    request_id=f"r{days}",
                    status="ok",
                    created_at=now - timedelta(days=days),
                )  # fmt: skip
            )
        db.commit()
    assert core.purge_old_usage(batch=2) == 3
    assert sorted(r.request_id for r in _usage_rows()) == ["r1", "r10"]
    core.run_maintenance()  # runs both steps without raising


# ------------------------------------------------ 6: concurrency caps


def test_plan_has_global_user_workspace_and_key_caps(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core

    ctx.endpoint(ctx.provider()["id"])
    seen: list[list[tuple[str, int]]] = []
    real = core.acquire
    monkeypatch.setattr(core, "acquire", lambda keys: seen.append(list(keys)) or real(keys))
    assert ctx.chat(ctx.key()).status_code == 200
    names = [k.split(":")[0] for k, _ in seen[0]]
    assert names == ["total", "ws", "user", "key"]


def test_global_and_user_caps_refuse_calls(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints import core

    ctx.endpoint(ctx.provider()["id"])
    held = core.acquire([("total", 1)])
    assert held and core.acquire([("total", 1)]) is None
    r = ctx.chat(ctx.key())  # the default total cap is 64: free
    assert r.status_code == 200
    a = core.acquire([("user:u1", 1), ("total", 5)])
    assert a and core.acquire([("user:u1", 1), ("total", 5)]) is None
    assert core.acquire([("user:u2", 1), ("total", 5)])  # another user is not blocked


class _FakeRedis:
    """The semantics of the Lua slot script, in Python."""

    def __init__(self) -> None:
        self.sets: dict[str, dict[str, float]] = {}
        self.broken = False

    def eval(self, script: str, n: int, *args: Any) -> int:
        if self.broken:
            raise ConnectionError("redis down")
        names, rest = args[:n], args[n:]
        now, expires, token, limits = rest[0], rest[1], rest[2], rest[3:]
        for name, lim in zip(names, limits, strict=True):
            z = self.sets.setdefault(name, {})
            for k in [k for k, v in z.items() if v <= now]:
                del z[k]
            if len(z) >= int(lim):
                return 0
        for name in names:
            self.sets[name][token] = expires
        return 1

    def pipeline(self):
        outer = self

        class Pipe:
            def __init__(self) -> None:
                self.ops: list[tuple[str, str]] = []

            def zrem(self, name: str, token: str) -> None:
                self.ops.append((name, token))

            def execute(self) -> None:
                for name, token in self.ops:
                    outer.sets.get(name, {}).pop(token, None)

        return Pipe()


def test_concurrency_is_shared_through_redis_and_falls_back_to_memory(monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core

    core.reset_for_tests()
    fake = _FakeRedis()
    monkeypatch.setattr(core, "_redis", lambda: fake)
    keys = [("total", 2), ("ws:a", 1)]
    first = core.acquire(keys)
    assert first and core.acquire(keys) is None  # a second process sees the same count
    assert _inflight() == {}  # nothing was counted in this process's memory
    first()
    first()
    assert core.acquire(keys)
    fake.broken = True  # Redis dies: this process keeps its own count
    monkeypatch.setattr(core, "_redis", lambda: fake)
    mem = core.acquire([("total", 1)])
    assert mem and core.acquire([("total", 1)]) is None
    core.reset_for_tests()


# ------------------------------------------------ 7: usage aggregation


def test_usage_endpoint_aggregates_in_sql(ctx: Ctx) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import event

    from pycaret_server.db import session as sess_mod
    from pycaret_server.llm_endpoints.models import LlmUsage

    e = ctx.endpoint(ctx.provider()["id"])
    now = datetime.now(UTC)
    with _session() as db:
        for i in range(60):
            db.add(
                LlmUsage(
                    workspace_id=ctx.w.ws,
                    endpoint_id=e["id"],
                    endpoint_name="support",
                    request_id=f"r{i}",
                    status="ok" if i % 4 else "error",
                    latency_ms=100 + i,
                    input_tokens=10,
                    output_tokens=5,
                    cost_micro=100,
                    created_at=now - timedelta(days=i % 3),
                )  # fmt: skip
            )
        db.add(
            LlmUsage(
                workspace_id=ctx.w.ws,
                endpoint_id=e["id"],
                endpoint_name="support",
                request_id="old",
                status="ok",
                created_at=now - timedelta(days=80),
            )  # fmt: skip
        )
        db.commit()
    statements: list[str] = []

    def spy(conn, cursor, statement, *a):
        statements.append(statement)

    event.listen(sess_mod.engine, "before_cursor_execute", spy)
    try:
        r = ctx.c.get(f"{API}/llm-endpoints/{e['id']}/usage?days=7", headers=ctx.w.h("admin"))
    finally:
        event.remove(sess_mod.engine, "before_cursor_execute", spy)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["totals"]["calls"] == 60 and out["totals"]["errors"] == 15
    assert out["totals"]["input_tokens"] == 600 and out["totals"]["cost_usd"] == pytest.approx(
        0.006
    )
    assert len(out["daily"]) == 7 and sum(d["calls"] for d in out["daily"]) == 60
    assert out["totals"]["p50_latency_ms"] is not None
    usage_selects = [s for s in statements if "FROM llm_usage" in s and "SELECT" in s]
    assert any("GROUP BY" in s for s in usage_selects)
    assert not any("llm_usage.request_id" in s for s in usage_selects)  # no per-call rows loaded


def test_usage_list_offset_is_bounded(ctx: Ctx) -> None:
    r = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage?offset=100001", headers=ctx.w.h("admin"))
    assert r.status_code == 422


# -------------------------------------------- 8: foreign keys and heads


def test_provider_foreign_keys_do_not_restrict_and_usage_ids_are_nulled() -> None:
    from pycaret_server.llm_endpoints.models import LlmEndpoint, LlmUsage

    for col in ("primary_provider_id", "fallback_provider_id"):
        (fk,) = LlmEndpoint.__table__.c[col].foreign_keys
        assert (fk.ondelete or "NO ACTION").upper() == "NO ACTION"
    for col in ("user_id", "api_key_id"):
        (fk,) = LlmUsage.__table__.c[col].foreign_keys
        assert fk.ondelete == "SET NULL"


def test_deleting_a_workspace_works_with_foreign_keys_enforced() -> None:
    """On SQLite with ``foreign_keys=ON`` (RESTRICT fails here exactly as it does on Postgres)."""
    from datetime import UTC, datetime

    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from pycaret_server.db import User, Workspace
    from pycaret_server.db.base import Base
    from pycaret_server.llm_endpoints.models import (
        LlmEndpoint,
        LlmPrice,
        LlmProvider,
        LlmUsage,
    )

    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _pragma(dbapi, _rec):
        dbapi.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        u = User(email="fk@example.com")
        db.add(u)
        db.flush()
        ws = Workspace(name="fk", created_by=u.id)
        db.add(ws)
        db.flush()
        prov = LlmProvider(
            workspace_id=ws.id, name="p", kind="custom", protocol="openai", base_url="https://x/v1"
        )
        db.add(prov)
        db.flush()
        ep = LlmEndpoint(
            workspace_id=ws.id, name="e", primary_provider_id=prov.id, primary_model="m",
            fallback_provider_id=prov.id, fallback_model="m",
        )  # fmt: skip
        db.add(ep)
        db.add(LlmPrice(workspace_id=ws.id, model="m", input_per_mtok=1, output_per_mtok=1))
        db.flush()
        db.add(
            LlmUsage(
                workspace_id=ws.id,
                endpoint_id=ep.id,
                endpoint_name="e",
                user_id=u.id,
                request_id="r",
                status="ok",
                created_at=datetime.now(UTC),
            )  # fmt: skip
        )
        db.commit()
        ws_id = ws.id
    with engine.connect() as conn:
        conn.execute(text("DELETE FROM workspaces WHERE id = :i"), {"i": ws_id})
        conn.commit()
        for table in ("llm_providers", "llm_endpoints", "llm_prices", "llm_usage"):
            assert conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0, table
    # A usage row outlives the account that made the call, without the id.
    with Session(engine) as db:
        owner = User(email="owner@example.com")
        caller = User(email="caller@example.com")
        db.add_all([owner, caller])
        db.flush()
        w2 = Workspace(name="fk2", created_by=owner.id)
        db.add(w2)
        db.flush()
        db.add(
            LlmUsage(
                workspace_id=w2.id,
                endpoint_name="e",
                user_id=caller.id,
                request_id="r2",
                status="ok",
                created_at=datetime.now(UTC),
            )  # fmt: skip
        )
        db.commit()
        caller_id = caller.id
    with engine.connect() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :i"), {"i": caller_id})
        conn.commit()
        assert conn.execute(text("SELECT user_id FROM llm_usage")).scalar() is None


def test_migrations_have_a_single_head_and_the_llm_one_follows_the_usage_one() -> None:
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(pycaret_server.__file__).parent / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, heads
    assert script.get_revision("a7c3e5b9d214").down_revision == "f2a6d8c4b1e9"


# ---------------------------------------- 9: upstream error text


def test_error_text_is_shown_only_for_the_vendors_own_host(ctx: Ctx) -> None:
    custom = ctx.provider("fake-openai", kind="openai", base_url="https://evil.example.test/v1")
    ctx.endpoint(custom["id"])
    ctx.fake.script = [httpx.Response(400, json={"error": {"message": "reflected text"}})]
    r = ctx.chat(ctx.key())
    assert r.status_code == 400 and r.json()["params"]["detail"] == ""
    assert "reflected text" not in r.text


def test_official_provider_message_has_control_characters_removed(ctx: Ctx) -> None:
    p = ctx.provider("oa", kind="openai", base_url="https://api.openai.com/v1")
    ctx.endpoint(p["id"])
    ctx.fake.script = [httpx.Response(400, json={"error": {"message": "bad\x00 thing\x1b[31m"}})]
    r = ctx.chat(ctx.key())
    assert r.json()["params"]["detail"] == "bad  thing [31m"


# ------------------------------------------------- probe hardening


def test_probe_answers_the_same_for_unknown_and_internal_names(ctx: Ctx) -> None:
    from pycaret_server.security.egress import EgressBlockedError

    url = f"{API}/workspaces/{ctx.w.ws}/llm-providers/test"
    body = {"kind": "custom", "base_url": BASE}
    seen = []
    for step in (EgressBlockedError("db is private"), httpx.ConnectError("could not resolve db")):
        ctx.fake.script = [step]
        res = ctx.c.post(url, json=body, headers=ctx.w.h("admin")).json()
        seen.append(res)
    assert seen[0] == seen[1] and seen[0]["reason"] == "unreachable"
    assert "private" not in json.dumps(seen)


@pytest.mark.parametrize(
    "bad",
    [
        "https://api.example.test:8443/v1",
        "https://api.example.test:22/v1",
        "https://api.example.test/v1?key=1",
        "https://api.example.test/v1#frag",
    ],
)
def test_provider_urls_with_odd_ports_queries_or_fragments_are_refused(ctx: Ctx, bad: str) -> None:
    r = ctx.c.post(
        f"{API}/workspaces/{ctx.w.ws}/llm-providers",
        json={"name": "odd", "kind": "custom", "base_url": bad},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_base_url_blocked", r.text
    probe = ctx.c.post(
        f"{API}/workspaces/{ctx.w.ws}/llm-providers/test",
        json={"kind": "custom", "base_url": bad},
        headers=ctx.w.h("admin"),
    )
    assert probe.status_code == 422 and ctx.fake.requests == []


def test_standard_ports_are_allowed() -> None:
    from pycaret_server.llm_endpoints.providers import validate_base_url

    assert (
        validate_base_url("https://api.example.test:443/v1/") == "https://api.example.test:443/v1"
    )


def test_probe_is_limited_per_client_address_and_per_workspace(ctx: Ctx, monkeypatch) -> None:
    _set(monkeypatch, rate_limit_enabled=True, llm_ep_test_per_ip=2, llm_ep_test_per_workspace=50)
    url = f"{API}/workspaces/{ctx.w.ws}/llm-providers/test"
    body = {"kind": "custom", "base_url": BASE}
    codes = [ctx.c.post(url, json=body, headers=ctx.w.h("admin")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# --------------------------------------------- 10: recursion, fields


def test_deeply_nested_json_is_a_400_not_a_500(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    body = b'{"model":"support","messages":' + b"[" * 200_000
    r = ctx.c.post(
        f"{LLM}/chat/completions", content=body,
        headers={**ctx.key(), "content-type": "application/json"},
    )  # fmt: skip
    assert r.status_code == 400 and r.json()["code"] == "llm_invalid_request"


def test_only_known_fields_reach_an_openai_provider(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    r = ctx.chat(
        ctx.key(), temperature=0.2, seed=3, service_tier="flex", modalities=["audio"],
        logprobs=True, prediction={"type": "content"}, web_search_options={}, best_of=8,
        guided_json="{}", audio={"voice": "x"},
    )  # fmt: skip
    assert r.status_code == 200
    sent = ctx.fake.body()
    assert sent["temperature"] == 0.2 and sent["seed"] == 3
    for extra in (
        "service_tier", "modalities", "logprobs", "prediction", "web_search_options", "best_of",
        "guided_json", "audio",
    ):  # fmt: skip
        assert extra not in sent, extra


def test_only_known_fields_reach_an_embeddings_provider(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.endpoint(p["id"], "embed", primary_model="text-embedding-3-small")
    ctx.fake.script = [
        httpx.Response(200, json={"data": [{"embedding": [0.1]}], "usage": {"prompt_tokens": 2}})
    ]
    r = ctx.c.post(
        f"{LLM}/embeddings",
        json={"model": "embed", "input": "hi", "service_tier": "x", "dimensions": 8},
        headers=ctx.key(),
    )
    assert r.status_code == 200
    assert "service_tier" not in ctx.fake.body() and ctx.fake.body()["dimensions"] == 8


# ------------------------------------------- price deletion keeps budgets


def test_a_price_a_budget_depends_on_cannot_be_deleted(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.c.put(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices",
        json={"model": "my-own-model", "input_per_mtok": 1, "output_per_mtok": 2},
        headers=ctx.w.h("admin"),
    )
    ctx.endpoint(p["id"], primary_model="my-own-model", monthly_budget_usd=5)
    r = ctx.c.delete(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices?model=my-own-model", headers=ctx.w.h("admin")
    )
    assert r.status_code == 409 and r.json()["code"] == "llm_price_in_use"
    prices = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-prices", headers=ctx.w.h("admin")).json()
    assert any(x["model"] == "my-own-model" for x in prices)


def test_deleting_an_override_is_fine_when_a_default_price_remains(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.c.put(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices",
        json={"model": "gpt-4o-mini", "input_per_mtok": 9, "output_per_mtok": 9},
        headers=ctx.w.h("admin"),
    )
    ctx.endpoint(p["id"], monthly_budget_usd=5)
    r = ctx.c.delete(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices?model=gpt-4o-mini", headers=ctx.w.h("admin")
    )
    assert r.status_code == 204


def test_a_budgeted_endpoint_without_a_price_refuses_calls(ctx: Ctx) -> None:
    """Defence in depth: if the price vanished anyway, calls must not run unmetered."""
    from sqlalchemy import delete

    from pycaret_server.llm_endpoints.models import LlmPrice

    p = ctx.provider()
    ctx.c.put(
        f"{API}/workspaces/{ctx.w.ws}/llm-prices",
        json={"model": "my-own-model", "input_per_mtok": 1, "output_per_mtok": 2},
        headers=ctx.w.h("admin"),
    )
    ctx.endpoint(p["id"], primary_model="my-own-model", monthly_budget_usd=5)
    with _session() as db:
        db.execute(delete(LlmPrice))
        db.commit()
    r = ctx.chat(ctx.key())
    assert r.status_code == 422 and r.json()["code"] == "llm_price_required"
    assert ctx.fake.requests == [] and _inflight() == {}


# ----------------------------------------- limiter off the event loop, NaN


def test_the_synchronous_rate_limiter_runs_off_the_event_loop(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server import ratelimit

    ctx.endpoint(ctx.provider()["id"], rate_limit_per_min=100)
    on_loop: list[bool] = []
    real = ratelimit.RateLimiter.hit

    def spy(self, key, limit, window, **kw):
        if key.startswith("llm_ep:"):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
        return real(self, key, limit, window, **kw)

    monkeypatch.setattr(ratelimit.RateLimiter, "hit", spy)
    assert ctx.chat(ctx.key()).status_code == 200
    assert on_loop == [False]


def test_nan_from_a_provider_does_not_break_the_answer_after_billing(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    raw = (
        b'{"id":"c","choices":[{"index":0,"message":{"role":"assistant","content":"x"},'
        b'"finish_reason":"stop","score":NaN}],"usage":{"prompt_tokens":1,"completion_tokens":1}}'
    )
    ctx.fake.script = [httpx.Response(200, content=raw)]
    r = ctx.chat(ctx.key())
    assert r.status_code == 200 and r.json()["choices"][0]["score"] is None
    assert _usage_rows()[-1].status == "ok"


def test_hostile_token_counts_are_clamped(ctx: Ctx) -> None:
    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [ok(pin=10**30, pout=2**70)]
    r = ctx.chat(ctx.key())
    assert r.status_code == 200
    row = _usage_rows()[-1]
    assert row.input_tokens == 1_000_000_000 and row.output_tokens == 1_000_000_000


# ------------------------------------------------ hardening round S1-S8


def _add_usage(ctx: Ctx, endpoint_id: str, latencies: list[int]) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.llm_endpoints.models import LlmUsage

    now = datetime.now(UTC)
    with _session() as db:
        for i, lat in enumerate(latencies):
            db.add(
                LlmUsage(
                    workspace_id=ctx.w.ws, endpoint_id=endpoint_id, endpoint_name="support",
                    request_id=f"p{i}", status="ok", latency_ms=lat,
                    created_at=now - timedelta(seconds=len(latencies) - i),
                )  # fmt: skip
            )
        db.commit()


def test_s1_usage_percentiles_use_a_bounded_window_and_are_cached(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import manage

    manage._PCT_CACHE.clear()
    monkeypatch.setattr(manage, "PCT_WINDOW_ROWS", 10)
    e = ctx.endpoint(ctx.provider()["id"])
    # 90 old slow calls, then the 10 newest fast ones: only the newest 10 count.
    _add_usage(ctx, e["id"], [5000] * 90 + [10] * 10)
    url = f"{API}/llm-endpoints/{e['id']}/usage?days=7"
    t = ctx.c.get(url, headers=ctx.w.h("admin")).json()["totals"]
    assert t["p50_latency_ms"] == 10 and t["p95_latency_ms"] == 10
    # Inside the TTL the rows are not queried again, even if new ones arrive.
    _add_usage(ctx, e["id"], [9999] * 5)
    t2 = ctx.c.get(url, headers=ctx.w.h("admin")).json()["totals"]
    assert t2["p95_latency_ms"] == 10 and len(manage._PCT_CACHE) == 1


def test_s1_usage_route_is_rate_limited(ctx: Ctx, monkeypatch) -> None:
    e = ctx.endpoint(ctx.provider()["id"])
    _set(monkeypatch, rate_limit_enabled=True, llm_ep_usage_per_minute=2)
    url = f"{API}/llm-endpoints/{e['id']}/usage"
    codes = [ctx.c.get(url, headers=ctx.w.h("admin")).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and 429 in codes[2:]


def _spy_prepare(monkeypatch) -> list[Any]:
    from pycaret_server.llm_endpoints import core

    seen: list[Any] = []
    real = core.prepare

    def spy(*a, **k):
        plan = real(*a, **k)
        seen.append(plan)
        return plan

    monkeypatch.setattr(core, "prepare", spy)
    return seen


def test_s2_free_workspace_gets_tighter_caps_and_a_shorter_stream(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core

    ctx.endpoint(ctx.provider()["id"])
    seen = _spy_prepare(monkeypatch)
    monkeypatch.setattr(core, "effective_plan", lambda ws: "free")
    _set(monkeypatch, trust_forwarded_for=True, forwarded_for_hops=1)
    h = {**ctx.key(), "X-Forwarded-For": "203.0.113.9"}
    assert ctx.chat(h).status_code == 200
    caps = dict(seen[-1].concurrency_keys)
    s = _settings()
    assert caps["total"] == s.llm_ep_max_concurrent_total == 16
    assert caps[f"ws:{ctx.w.ws}"] == s.llm_ep_max_concurrent_workspace_free == 2
    assert caps["ip:203.0.113.9"] == s.llm_ep_max_concurrent_ip
    assert s.llm_ep_max_concurrent_user == 2 and s.llm_ep_max_concurrent_workspace == 4
    assert seen[-1].max_stream_seconds == s.llm_ep_free_max_stream_seconds == 180


def test_s2_paid_workspace_and_untrusted_proxy(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core

    ctx.endpoint(ctx.provider()["id"])
    seen = _spy_prepare(monkeypatch)
    monkeypatch.setattr(core, "effective_plan", lambda ws: "team")
    assert ctx.chat(ctx.key()).status_code == 200
    keys = dict(seen[-1].concurrency_keys)
    assert keys[f"ws:{ctx.w.ws}"] == 4 and seen[-1].max_stream_seconds == 0
    # Without a trusted forwarded-for header every caller shares the proxy's address, so
    # no per-IP slot is taken.
    assert not [k for k in keys if k.startswith("ip:")]


def test_s3_cancel_while_a_slot_is_being_taken_gives_it_back(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import core, gateway

    e = _budgeted(ctx)
    plan = _manual_plan(ctx, e["id"])
    real_acquire, real_reserve = core.acquire, core.reserve

    def slow_acquire(keys):
        time.sleep(0.3)
        return real_acquire(keys)

    def slow_reserve(p):
        time.sleep(0.3)
        return real_reserve(p)

    async def run(name: str, fn: Any) -> None:
        monkeypatch.setattr(core, name, fn)
        task = asyncio.ensure_future(gateway._admit(None, plan))  # type: ignore[arg-type]
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    for name, fn in (("acquire", slow_acquire), ("reserve", slow_reserve)):
        asyncio.run(run(name, fn))
        assert _inflight() == {} and _endpoint_row(e["id"]).reserved_micro == 0, name
        monkeypatch.setattr(core, "acquire", real_acquire)
        monkeypatch.setattr(core, "reserve", real_reserve)


def test_s4_abandoned_dns_lookups_cannot_exceed_the_thread_cap(monkeypatch) -> None:
    from pycaret_server.llm_endpoints import upstream

    gate = threading.Event()
    started: list[str] = []

    def blocked(host, port):
        started.append(host)
        gate.wait(5)
        return ["1.1.1.1"]

    _set(monkeypatch, llm_ep_dns_timeout_seconds=0.2, llm_ep_dns_threads=2)
    monkeypatch.setattr(upstream, "check_host", blocked)
    upstream._DNS_SLOTS.clear()

    async def run() -> list[str]:
        out = []
        for i in range(5):
            try:
                await upstream.resolve_checked(f"h{i}.example.test", 443)
            except upstream.DnsBusy:
                out.append("busy")
            except OSError:
                out.append("timeout")
        return out

    try:
        out = asyncio.run(run())
        # Two lookups keep their thread past the timeout; the rest are refused at once.
        assert out == ["timeout", "timeout", "busy", "busy", "busy"] and len(started) == 2
    finally:
        gate.set()
    time.sleep(0.3)  # the threads end: the slots come back
    monkeypatch.setattr(upstream, "check_host", lambda host, port: ["1.1.1.1"])
    assert asyncio.run(upstream.resolve_checked("ok.example.test", 443)) == ["1.1.1.1"]


def test_s4_a_busy_resolver_is_a_coded_503(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints import upstream

    ctx.endpoint(ctx.provider()["id"])
    ctx.fake.script = [upstream.DnsBusy("full")]
    r = ctx.c.post(
        f"{LLM}/chat/completions",
        json={"model": "support", "messages": [{"role": "user", "content": "hi"}]},
        headers=ctx.key(),
    )
    assert r.status_code == 503 and r.json()["code"] == "llm_busy"
    assert r.headers["retry-after"] == "2" and _inflight() == {}


def test_s5_usage_indexes_are_in_the_model_and_the_migration() -> None:
    import pathlib

    from pycaret_server.llm_endpoints.models import LlmUsage

    names = {i.name for i in LlmUsage.__table__.indexes}
    wanted = ("ix_llm_usage_created", "ix_llm_usage_user", "ix_llm_usage_key")
    assert set(wanted) <= names
    mig = next(
        pathlib.Path(__file__).parents[1].glob(
            "pycaret_server/migrations/versions/*a7c3e5b9d214*.py"
        )
    ).read_text(encoding="utf8")
    for n in wanted:
        assert f'"{n}"' in mig


def test_s6_a_cancelled_plain_call_is_charged_its_estimated_input(ctx: Ctx) -> None:
    from pycaret_server.llm_endpoints import core, gateway

    e = _budgeted(ctx)
    plan = _manual_plan(ctx, e["id"])
    plan.stream = False
    assert core.reserve(plan)
    release = core.acquire(plan.concurrency_keys)

    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return ok()

    ctx.fake.script = [hang]
    req = {"messages": [{"role": "user", "content": "x" * 4000}]}

    async def run() -> None:
        task = asyncio.ensure_future(gateway._run_plain(plan, req, release))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    row = _usage_rows()[-1]
    assert row.status == "cancelled" and row.input_tokens > 0 and row.cost_micro > 0
    assert _endpoint_row(e["id"]).reserved_micro == 0 and _inflight() == {}


def test_s7_test_provider_touches_the_database_off_the_event_loop(ctx: Ctx, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import manage

    p = ctx.provider()
    on_loop: list[bool] = []
    real = manage._require_admin

    def spy(*a, **k):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(*a, **k)

    monkeypatch.setattr(manage, "_require_admin", spy)
    ctx.fake.script = [httpx.Response(200, json={"data": [{"id": "m"}]})]
    r = ctx.c.post(
        f"{API}/workspaces/{ctx.w.ws}/llm-providers/test",
        json={"provider_id": p["id"]},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    assert on_loop == [False]
    assert ctx.fake.requests[0].headers["authorization"] == "Bearer sk-secret"


def test_s8_the_stored_key_never_goes_to_a_new_address(ctx: Ctx) -> None:
    p = ctx.provider()
    new = "https://other.example.test/v1"
    r = ctx.c.post(
        f"{API}/workspaces/{ctx.w.ws}/llm-providers/test",
        json={"provider_id": p["id"], "base_url": new},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_provider_key_required"
    assert ctx.fake.requests == []
    r = ctx.c.patch(
        f"{API}/llm-providers/{p['id']}", json={"base_url": new}, headers=ctx.w.h("admin")
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_provider_key_required"
    # With the key typed again, or the key cleared, the change goes through.
    ok_r = ctx.c.patch(
        f"{API}/llm-providers/{p['id']}",
        json={"base_url": new, "api_key": "sk-new"},
        headers=ctx.w.h("admin"),
    )
    assert ok_r.status_code == 200 and ok_r.json()["base_url"] == new
    p2 = ctx.provider("second")
    r = ctx.c.patch(
        f"{API}/llm-providers/{p2['id']}",
        json={"base_url": new, "clear_api_key": True},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 200 and r.json()["has_api_key"] is False
    # Same address: no re-entry needed.
    r = ctx.c.patch(
        f"{API}/llm-providers/{p['id']}", json={"base_url": new}, headers=ctx.w.h("admin")
    )
    assert r.status_code == 200
