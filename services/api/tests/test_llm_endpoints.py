"""LLM endpoints: management API and the /llm/v1 gateway, against a fake upstream.

No test touches the network: the gateway's HTTP client factory is replaced by
an ``httpx.MockTransport`` that records what the gateway sent and answers from
a script.
"""

from __future__ import annotations

import asyncio
import json
import threading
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
        gen = gateway._stream_body(
            plan, FakeStream(), core.Attempt(upstream.ProviderRT("p", "p", "custom", "openai", "https://x/v1"), "m", None),
            False, False, __import__("time").monotonic(), FakeClient(), lambda: released.append(True), {"messages": []},
        )  # fmt: skip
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
    with _session()() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.path.like("/llm/v1%"))).all()
        everything = " ".join(str(a.payload) for a in db.scalars(select(AuditLog)).all())
    assert rows == [] and "TOP-SECRET-PROMPT" not in everything


def test_provider_writes_keep_only_field_names_in_the_audit_log(ctx: Ctx) -> None:
    from sqlalchemy import select

    from pycaret_server.db import AuditLog

    ctx.provider(key="sk-AUDIT-LEAK")
    with _session()() as db:
        dump = " ".join(str(a.payload) for a in db.scalars(select(AuditLog)).all())
    assert "sk-AUDIT-LEAK" not in dump and "llm.example.test" not in dump
