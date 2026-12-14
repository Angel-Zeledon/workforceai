"""LLM vs classic through the gateway: failures, budget, preview, execute refusals (fake provider)."""

from __future__ import annotations

import json

import pytest
from _llmvs_kit import (
    LABELS,
    evaluate,
    execute,
    make_df,
    preview,
    smart_provider,
    spec_with_llm,
    usage_rows,
)
from _project_world import client as _pw_client  # noqa: F401, F811
from test_llm_endpoints import Ctx, ctx, ctx_app, ok  # noqa: F401

from pycaret_server.llm_vs import prompt
from pycaret_server.llm_vs.data import build_holdout

API = "/api/v1"

def test_every_call_goes_through_the_gateway_and_failures_are_counted(ctx, ctx_app):
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    df = make_df(
        200, seed=4, specials={}
    )
    h = build_holdout(df, "y", "body", {"session_id": 4}, 30)
    # Mark rows of the sample: 2 invalid, 1 provider error, 1 timeout.
    idx = list(h.sample.index)
    for i, mark in zip(idx[:4], ("BAD", "BAD", "BOOM", "SLOW"), strict=True):
        h.sample.loc[i, "__text"] += " " + mark
    ctx.fake.default = smart_provider
    t = evaluate(ctx, ctx_app, h)
    assert t.invalid == 2 and t.failed == 1 and t.timeouts == 1
    assert t.ok == 30 - 4
    assert t.not_run == 0 and all(p is not None for p in t.preds)
    # Wrong answers: accuracy cannot reach 100 % with 4 unusable rows.
    from pycaret_server.llm_vs.runner import summarize

    res = summarize(t, h)
    assert res["metrics"]["accuracy"] <= 26 / 30 + 1e-3
    assert res["counts"]["invalid"] == 2 and res["counts"]["timeouts"] == 1
    # Budgets and logs are the gateway's: one usage row per call, no prompt text in it.
    rows = usage_rows("support")
    assert len(rows) == 30
    assert {r.status for r in rows} >= {"ok", "error", "timeout"}
    assert all(not hasattr(r, "prompt") for r in rows)
    assert res["latency_ms"]["mean"] > 0
    assert res["cost"]["total_usd"] > 0 and res["cost"]["per_1k_usd"] > 0


def test_the_model_only_sees_prompts_built_from_the_template(ctx, ctx_app):
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    df = make_df(200, seed=6)
    h = build_holdout(df, "y", "body", {"session_id": 6}, 12)
    ctx.fake.default = smart_provider
    t = evaluate(ctx, ctx_app, h, "few_shot", 3)
    assert t.ok == 12
    train_texts = set(h.train["text"])
    scored = set(h.sample["__text"])
    assert len(ctx.fake.requests) == 12
    for req in ctx.fake.requests:
        body = json.loads(req.content)
        assert body["messages"][0]["content"] == prompt.SYSTEM_PROMPT
        assert body["temperature"] == 0
        user = body["messages"][1]["content"]
        shots = user.split("Classify this text:")[0]
        # Every example in the prompt is a training row; no other scored row appears.
        found = [s for s in scored if s in shots]
        assert not found
        assert sum(1 for s in train_texts if s in shots) == 3


def test_a_spent_budget_stops_the_candidate_and_says_so(ctx, ctx_app):
    p = ctx.provider()
    ctx.endpoint(p["id"], "support", monthly_budget_usd=0.0006)
    h = build_holdout(make_df(200, seed=7), "y", "body", {"session_id": 7}, 30)
    ctx.fake.default = lambda req: smart_provider(req, pin=1000, pout=100)
    t = evaluate(ctx, ctx_app, h)
    assert t.stopped_by_budget is True
    assert t.not_run > 0 and 1 <= t.ok < 30
    from pycaret_server.llm_vs.runner import summarize

    res = summarize(t, h)
    assert res["stopped_by_budget"] is True
    assert res["counts"]["not_run"] == t.not_run
    assert res["counts"]["attempted"] == 30 - t.not_run
    # The budget really held: what was spent stays within it (plus one call in flight).
    assert res["cost"]["total_usd"] <= 0.0006 + 0.00025


def test_an_endpoint_with_a_rate_limit_still_answers_every_row(ctx, ctx_app):
    p = ctx.provider()
    ctx.endpoint(p["id"], "support", rate_limit_per_min=600)
    h = build_holdout(make_df(120, seed=8), "y", "body", {"session_id": 8}, 6)
    ctx.fake.default = smart_provider
    t = evaluate(ctx, ctx_app, h)
    assert t.ok == 6 and t.failed == 0


# ------------------------------------------------------------ preview / run


def test_preview_is_hidden_with_a_reason_when_it_cannot_apply(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    df = make_df(120)
    spec = ctx.w.spec
    # No endpoint in the workspace yet.
    out = preview(ctx, spec, df)
    assert out["available"] is False and out["reason"] == "no_endpoint"
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    # Data without text.
    out = preview(ctx, spec, df.drop(columns=["body"]))
    assert out["reason"] == "no_text_column"
    # Fine: template, labels, text column, endpoints.
    out = preview(ctx, spec, df)
    assert out["available"] is True and out["text_column"] == "body"
    assert out["labels"] == LABELS and out["endpoints"][0]["alias"] == "support"
    assert out["template"]["system"] == prompt.SYSTEM_PROMPT
    assert out["max_rows"] == 1000 and out["default_rows"] == 200
    # Feature flag off.
    monkeypatch.setenv("PYCARET_LLM_ENDPOINTS_ENABLED", "false")
    get_settings.cache_clear()
    assert preview(ctx, spec, df)["reason"] == "flag_off"


def test_preview_is_hidden_for_demo_accounts_and_other_tasks(ctx):
    from pycaret_server.db import User
    from pycaret_server.llm_endpoints.core import session_factory
    from pycaret_server.llm_vs import service

    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    with session_factory()() as db:
        user = db.query(User).filter(User.email == "admin@example.com").one()
        df = make_df(60)
        assert service.unavailable_reason(db, user, ctx.w.ws, "classification", df, "y", {})[0] is None
        assert service.unavailable_reason(db, user, ctx.w.ws, "regression", df, "y", {})[0] == "not_classification"
        user.is_demo = True
        reason = service.unavailable_reason(db, user, ctx.w.ws, "classification", df, "y", {})[0]
        assert reason == "demo"
        db.rollback()


def test_preview_prices_every_candidate_for_confirmation(ctx):
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    spec = ctx.w.spec
    df = make_df(200)
    cands = [
        {"alias": "support", "mode": "zero_shot"},
        {"alias": "support", "mode": "few_shot", "k": 4},
    ]
    out = preview(ctx, spec, df, llm={"max_rows": 50, "candidates": cands})
    zero, few = out["estimates"]
    assert zero["rows"] == few["rows"] == 50
    assert few["cost_usd"] > zero["cost_usd"] > 0
    assert out["total_cost_usd"] == pytest.approx(zero["cost_usd"] + few["cost_usd"], abs=2e-6)
    assert out["holdout_rows"] == 60 and out["sample_rows"] == 50


def test_invalid_candidates_are_refused_when_the_pipeline_is_saved(ctx):
    r = ctx.c.patch(
        f"{API}/pipeline-specs/{ctx.w.spec}",
        json={"model_selection": {"mode": "single", "model_id": "lr", "llm": {
            "candidates": [{"alias": "x", "mode": "few_shot", "k": 99}]}}},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llmvs_invalid_candidate"
    r = ctx.c.patch(
        f"{API}/pipeline-specs/{ctx.w.spec}",
        json={"model_selection": {"mode": "single", "model_id": "lr", "llm": {
            "max_rows": 5000, "candidates": [{"alias": "x", "mode": "zero_shot"}]}}},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llmvs_invalid_candidate"
    r = ctx.c.patch(
        f"{API}/pipeline-specs/{ctx.w.spec}",
        json={"model_selection": {"mode": "single", "model_id": "lr", "llm": {
            "candidates": [{"alias": f"a{i}", "mode": "zero_shot"} for i in range(6)]}}},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llmvs_too_many_candidates"


def test_execute_needs_a_known_price_a_big_enough_budget_and_a_confirmed_cost(ctx):
    df = make_df(200)
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    spec = spec_with_llm(ctx, [{"alias": "support", "mode": "zero_shot"}], max_rows=50)
    # 1. Not confirmed: nothing is created, the estimate comes back.
    r = execute(ctx, spec, df)
    assert r.status_code == 409 and r.json()["code"] == "llmvs_confirm_required"
    estimate = r.json()["params"]["estimate_usd"]
    assert estimate > 0
    r = execute(ctx, spec, df, llm_confirm_usd=estimate / 10)
    assert r.status_code == 409
    from pycaret_server.db import Run
    from pycaret_server.llm_endpoints.core import session_factory

    with session_factory()() as db:
        assert db.query(Run).filter(Run.status != "succeeded").count() == 0
    # 2. A model without a price.
    ctx.endpoint(p["id"], "mystery", primary_model="mystery-model-1")
    spec2 = spec_with_llm(ctx, [{"alias": "mystery", "mode": "zero_shot"}], max_rows=50)
    r = execute(ctx, spec2, df, llm_confirm_usd=1)
    assert r.status_code == 422 and r.json()["code"] == "llmvs_price_unknown"
    # 3. A budget smaller than the run.
    ctx.endpoint(p["id"], "tiny", monthly_budget_usd=0.00001)
    spec3 = spec_with_llm(ctx, [{"alias": "tiny", "mode": "zero_shot"}], max_rows=50)
    r = execute(ctx, spec3, df, llm_confirm_usd=1)
    assert r.status_code == 402 and r.json()["code"] == "llmvs_budget_insufficient"
    # 4. Unknown endpoint.
    spec4 = spec_with_llm(ctx, [{"alias": "nope", "mode": "zero_shot"}])
    r = execute(ctx, spec4, df, llm_confirm_usd=1)
    assert r.status_code == 404 and r.json()["code"] == "llmvs_endpoint_not_found"


def test_execute_is_refused_when_the_feature_is_off(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    df = make_df(100)
    p = ctx.provider()
    ctx.endpoint(p["id"], "support")
    spec = spec_with_llm(ctx, [{"alias": "support", "mode": "zero_shot"}])
    monkeypatch.setenv("PYCARET_LLM_ENDPOINTS_ENABLED", "false")
    get_settings.cache_clear()
    r = execute(ctx, spec, df, llm_confirm_usd=1)
    assert r.status_code == 404 and r.json()["code"] == "llm_endpoints_disabled"



def test_cancel_stops_queued_candidates(ctx):
    from pycaret_server.db import Run
    from pycaret_server.llm_endpoints.core import session_factory
    from pycaret_server.llm_vs.models import LlmVsCandidate

    with session_factory()() as db:
        db.add(
            LlmVsCandidate(
                run_id=ctx.w.run, workspace_id=ctx.w.ws, alias="support", mode="zero_shot",
                k_shots=0, max_rows=10, text_column="body", status="queued",
            )
        )
        db.commit()
        assert db.get(Run, ctx.w.run) is not None
    r = ctx.c.post(f"{API}/runs/{ctx.w.run}/llm-vs/cancel", headers=ctx.w.h("admin"))
    assert r.status_code == 200 and r.json()["cancelled"] == 1
    out = ctx.c.get(f"{API}/runs/{ctx.w.run}/llm-vs", headers=ctx.w.h("admin")).json()
    assert out["rows"][0]["status"] == "cancelled"


def test_a_run_without_candidates_has_an_empty_comparison(ctx):
    out = ctx.c.get(f"{API}/runs/{ctx.w.run}/llm-vs", headers=ctx.w.h("admin")).json()
    assert out["has_candidates"] is False and out["rows"] == []


def test_stale_candidates_are_failed_not_left_running(ctx):
    from datetime import UTC, datetime, timedelta

    from pycaret_server.llm_endpoints.core import session_factory
    from pycaret_server.llm_vs.models import LlmVsCandidate
    from pycaret_server.llm_vs.service import reap_stale

    with session_factory()() as db:
        c = LlmVsCandidate(
            run_id=ctx.w.run, workspace_id=ctx.w.ws, alias="support", mode="zero_shot",
            k_shots=0, max_rows=10, text_column="body", status="running",
        )
        db.add(c)
        db.commit()
        c.updated_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        cid = c.id
    assert reap_stale() == 1
    with session_factory()() as db:
        row = db.get(LlmVsCandidate, cid)
        assert row.status == "failed" and row.error_code == "llmvs_interrupted"

