"""Gateway cost optimizer: answer cache (exact and semantic), cheap-first routing, cost dashboard."""

from __future__ import annotations

import json

import httpx
import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from test_llm_endpoints import Ctx, ctx, ok  # noqa: F401

API = "/api/v1"


def _put_cache(ctx: Ctx, ep: dict, who: str = "admin", **kw):
    return ctx.c.put(f"{API}/llm-endpoints/{ep['id']}/cache", json={"enabled": True, **kw}, headers=ctx.w.h(who))


def chat(ctx: Ctx, headers, text: str, model: str = "support", **kw):
    body = {"model": model, "messages": [{"role": "user", "content": text}], **kw}
    return ctx.c.post("/llm/v1/chat/completions", json=body, headers=headers)


def usage(ctx: Ctx):
    return ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm-usage", headers=ctx.w.h("admin")).json()


@pytest.fixture
def ep(ctx: Ctx):
    p = ctx.provider()
    ctx.p = p
    ctx.ep = ctx.endpoint(p["id"], "support")
    ctx.keyh = ctx.key()
    return ctx.ep


def test_cache_is_off_until_enabled(ctx: Ctx, ep) -> None:
    for _ in range(2):
        assert chat(ctx, ctx.keyh, "what is the refund policy").status_code == 200
    assert len(ctx.fake.requests) == 2
    s = ctx.c.get(f"{API}/llm-endpoints/{ep['id']}/optimizer", headers=ctx.w.h("admin")).json()
    assert s["cache"]["enabled"] is False and s["routing"] is None


def test_exact_cache_hit_costs_nothing_and_is_recorded(ctx: Ctx, ep) -> None:
    assert _put_cache(ctx, ep).status_code == 200
    ctx.fake.script = [ok("first answer", 1000, 2000)]
    a = chat(ctx, ctx.keyh, "What is the refund policy?")
    assert a.status_code == 200 and a.headers["x-mlflow-cache"] == "miss"
    b = chat(ctx, ctx.keyh, "what is the  refund policy?")  # case / spacing do not matter
    assert b.status_code == 200 and b.headers["x-mlflow-cache"] == "hit"
    assert b.json()["choices"][0]["message"]["content"] == "first answer"
    assert float(b.headers["x-mlflow-cost-usd"]) == 0
    assert len(ctx.fake.requests) == 1
    rows = usage(ctx)
    assert sorted(r["cost_usd"] > 0 for r in rows) == [False, True]
    costs = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm/costs?days=7", headers=ctx.w.h("viewer")).json()
    t = costs["totals"]
    assert t["cache_hits"] == 1 and t["calls"] == 2 and t["saved_micro"] > 0
    assert t["spend_without_optimizer_micro"] == t["cost_micro"] + t["saved_micro"]
    assert costs["by_endpoint"][0]["endpoint"] == "support" and len(costs["daily"]) == 7
    st = ctx.c.get(f"{API}/llm-endpoints/{ep['id']}/optimizer", headers=ctx.w.h("admin")).json()["stats"]
    assert st["entries"] == 1 and st["hits"] == 1


def test_different_options_or_instructions_never_share_an_answer(ctx: Ctx, ep) -> None:
    _put_cache(ctx, ep, mode="semantic", threshold=0.8)
    chat(ctx, ctx.keyh, "tell me about refunds")
    r = ctx.c.post("/llm/v1/chat/completions", headers=ctx.keyh, json={
        "model": "support", "messages": [{"role": "system", "content": "answer in French"}, {"role": "user", "content": "tell me about refunds"}]})
    assert r.headers["x-mlflow-cache"] == "miss"
    r = chat(ctx, ctx.keyh, "tell me about refunds", max_tokens=17)
    assert r.headers["x-mlflow-cache"] == "miss"
    assert len(ctx.fake.requests) == 3


def test_semantic_hit_needs_a_close_question(ctx: Ctx, ep) -> None:
    _put_cache(ctx, ep, mode="semantic", threshold=0.85)
    chat(ctx, ctx.keyh, "how long does shipping take for standard orders")
    near = chat(ctx, ctx.keyh, "How long does the shipping take for standard orders?")
    assert near.headers["x-mlflow-cache"].startswith("semantic;similarity=")
    far = chat(ctx, ctx.keyh, "what is the vacation policy for new employees")
    assert far.headers["x-mlflow-cache"] == "miss"
    assert len(ctx.fake.requests) == 2


def test_personal_data_tools_stream_and_hot_calls_bypass_the_cache(ctx: Ctx, ep) -> None:
    _put_cache(ctx, ep)
    for _ in range(2):
        r = chat(ctx, ctx.keyh, "my email is ana.lopez@example.com, what is my balance")
        assert "x-mlflow-cache" not in r.headers
    for _ in range(2):
        chat(ctx, ctx.keyh, "plain question", temperature=1.2)
    for _ in range(2):
        chat(ctx, ctx.keyh, "tool question", tools=[{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}])
    assert len(ctx.fake.requests) == 6
    st = ctx.c.get(f"{API}/llm-endpoints/{ep['id']}/optimizer", headers=ctx.w.h("admin")).json()["stats"]
    assert st["entries"] == 0


def test_user_scope_keeps_answers_private(ctx: Ctx, ep) -> None:
    _put_cache(ctx, ep, scope="user")
    other = ctx.key()
    chat(ctx, ctx.keyh, "shared question")
    # a key of the same user shares their scope; the cache is keyed by the user, never by the text alone
    assert chat(ctx, other, "shared question").headers["x-mlflow-cache"] == "hit"
    from pycaret_server.llm_endpoints.optimizer_models import LlmCacheEntry

    from test_llm_endpoints import _session

    with _session()() as db:
        scopes = {e.scope_key for e in db.query(LlmCacheEntry)}
    assert scopes and "-" not in scopes


def test_cache_settings_roles_validation_purge_and_disable(ctx: Ctx, ep) -> None:
    assert _put_cache(ctx, ep, who="wsviewer").status_code == 403
    assert _put_cache(ctx, ep, mode="fuzzy").status_code == 422
    assert ctx.c.put(f"{API}/llm-endpoints/{ep['id']}/cache", json={"ttl_seconds": 5}, headers=ctx.w.h("admin")).status_code == 422
    assert _put_cache(ctx, ep).status_code == 200
    chat(ctx, ctx.keyh, "something to keep")
    assert ctx.c.get(f"{API}/llm-endpoints/{ep['id']}/optimizer", headers=ctx.w.h("wsviewer")).status_code == 200
    r = ctx.c.post(f"{API}/llm-endpoints/{ep['id']}/cache/purge", headers=ctx.w.h("admin"))
    assert r.json() == {"removed": 1}
    chat(ctx, ctx.keyh, "something to keep")
    assert ctx.c.delete(f"{API}/llm-endpoints/{ep['id']}/cache", headers=ctx.w.h("admin")).status_code == 204
    assert chat(ctx, ctx.keyh, "something to keep").headers.get("x-mlflow-cache") is None


def test_expired_entries_are_never_served(ctx: Ctx, ep) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.llm_endpoints.optimizer_models import LlmCacheEntry

    from test_llm_endpoints import _session

    _put_cache(ctx, ep)
    chat(ctx, ctx.keyh, "short lived")
    with _session()() as db:
        for e in db.query(LlmCacheEntry):
            e.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert chat(ctx, ctx.keyh, "short lived").headers["x-mlflow-cache"] == "miss"
    assert len(ctx.fake.requests) == 2


def test_workspace_cap_limits_entries(ctx: Ctx, ep, monkeypatch) -> None:
    from pycaret_server.llm_endpoints import optimizer_limits

    monkeypatch.setattr(optimizer_limits, "cache_cap", lambda db, ws: 2)
    from pycaret_server.llm_endpoints import optimizer

    monkeypatch.setattr("pycaret_server.llm_endpoints.optimizer_limits.cache_cap", lambda db, ws: 2)
    _put_cache(ctx, ep)
    for i in range(4):
        chat(ctx, ctx.keyh, f"distinct question number {i}")
    st = ctx.c.get(f"{API}/llm-endpoints/{ep['id']}/optimizer", headers=ctx.w.h("admin")).json()["stats"]
    assert st["entries"] == 2
    assert optimizer.cacheable  # module imported


# ------------------------------------------------------------------ routing


def _put_route(ctx: Ctx, ep, **kw):
    body = {"cheap_provider_id": ctx.p["id"], "cheap_model": "tiny-model", **kw}
    return ctx.c.put(f"{API}/llm-endpoints/{ep['id']}/routing", json=body, headers=ctx.w.h("admin"))


def test_routing_validation(ctx: Ctx, ep) -> None:
    assert _put_route(ctx, ep, cheap_model="gpt-4o-mini").status_code == 422  # same as the endpoint's own model
    assert _put_route(ctx, ep, escalate_on=["maybe"]).status_code == 422
    assert _put_route(ctx, ep, cheap_provider_id="nope").status_code == 422
    r = ctx.c.put(f"{API}/llm-endpoints/{ep['id']}/routing", json={"cheap_provider_id": ctx.p["id"], "cheap_model": "tiny-model"}, headers=ctx.w.h("wsviewer"))
    assert r.status_code == 403
    assert _put_route(ctx, ep).status_code == 200


def test_easy_calls_go_cheap_and_hard_ones_stay(ctx: Ctx, ep) -> None:
    assert _put_route(ctx, ep, max_input_tokens=200).status_code == 200
    r = chat(ctx, ctx.keyh, "short")
    assert r.headers["x-mlflow-routed"] == "cheap" and ctx.fake.body()["model"] == "tiny-model"
    chat(ctx, ctx.keyh, "with tools", tools=[{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}])
    assert ctx.fake.body()["model"] == "gpt-4o-mini"
    chat(ctx, ctx.keyh, "long " * 400)
    assert ctx.fake.body()["model"] == "gpt-4o-mini"
    rows = usage(ctx)
    assert sum(1 for x in rows if x["model"] == "tiny-model") == 1


def test_empty_cheap_answer_escalates_and_bills_both(ctx: Ctx, ep) -> None:
    _put_route(ctx, ep)
    ctx.fake.script = [ok("", 100, 0), ok("real answer", 100, 50)]
    r = chat(ctx, ctx.keyh, "question")
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "real answer"
    assert [json.loads(q.content)["model"] for q in ctx.fake.requests] == ["tiny-model", "gpt-4o-mini"]
    row = usage(ctx)[0]
    assert row["model"] == "gpt-4o-mini" and row["fallback_used"] is True
    own = (100 * 0.15 + 50 * 0.60) / 1_000_000
    assert row["cost_usd"] >= own  # the cheap attempt's tokens are billed too when the model has a price


def test_cheap_model_error_falls_back_to_the_endpoint_model(ctx: Ctx, ep) -> None:
    _put_route(ctx, ep)
    ctx.fake.script = [httpx.Response(400, json={"error": {"message": "unknown model"}}), ok("fine")]
    r = chat(ctx, ctx.keyh, "question")
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "fine"
    assert ctx.fake.body()["model"] == "gpt-4o-mini"


def test_cheap_answer_saves_money_in_the_dashboard(ctx: Ctx, ep) -> None:
    ctx.c.put(f"{API}/workspaces/{ctx.w.ws}/llm-prices", json={"model": "tiny-model", "input_per_mtok": 0.01, "output_per_mtok": 0.02}, headers=ctx.w.h("admin"))
    _put_route(ctx, ep)
    ctx.fake.script = [ok("cheap enough", 1000, 1000)]
    assert chat(ctx, ctx.keyh, "short question").status_code == 200
    t = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm/costs", headers=ctx.w.h("viewer")).json()["totals"]
    assert t["routed"] == 1 and t["saved_micro"] > 0
    assert ctx.c.delete(f"{API}/llm-endpoints/{ep['id']}/routing", headers=ctx.w.h("admin")).status_code == 204
    assert chat(ctx, ctx.keyh, "short question").headers.get("x-mlflow-routed") is None


def test_costs_by_model_and_budgets(ctx: Ctx) -> None:
    p = ctx.provider()
    ctx.endpoint(p["id"], "budgeted", monthly_budget_usd=5)
    k = ctx.key()
    chat(ctx, k, "hello", model="budgeted")
    c = ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm/costs?days=3", headers=ctx.w.h("editor")).json()
    assert c["by_model"][0]["model"] == "gpt-4o-mini"
    assert c["budgets"][0]["endpoint"] == "budgeted" and c["budgets"][0]["budget_micro"] == 5_000_000
    assert ctx.c.get(f"{API}/workspaces/{ctx.w.ws}/llm/costs?days=0", headers=ctx.w.h("admin")).status_code == 422
