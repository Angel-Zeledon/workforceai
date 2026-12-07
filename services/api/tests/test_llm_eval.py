"""LLM evaluation and monitoring through the API, against a fake provider (no network)."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from _timeouts import scaled
from test_llm_endpoints import Ctx, ctx, ctx_app, ok  # noqa: F401

API = "/api/v1"


def url(ctx: Ctx, tail: str) -> str:
    return f"{API}/workspaces/{ctx.w.ws}/{tail}"


def make_set(ctx: Ctx, rows: list[dict], name: str = "qa", who: str = "admin") -> dict:
    r = ctx.c.post(url(ctx, "llm-eval/sets"), json={"name": name}, headers=ctx.w.h(who))
    assert r.status_code == 201, r.text
    s = r.json()
    r = ctx.c.put(f"{API}/llm-eval/sets/{s['id']}/rows", json={"rows": rows}, headers=ctx.w.h(who))
    assert r.status_code == 200, r.text
    return r.json()


def wait_run(ctx: Ctx, run_id: str) -> dict:
    end = time.monotonic() + scaled(40)
    while time.monotonic() < end:
        r = ctx.c.get(f"{API}/llm-eval/runs/{run_id}", headers=ctx.w.h("admin"))
        assert r.status_code == 200, r.text
        if r.json()["status"] not in ("queued", "running"):
            return r.json()
        time.sleep(0.3)
    pytest.fail("evaluation never finished")


def answer_by_input(req: httpx.Request) -> httpx.Response:
    body = json.loads(req.content)
    user = body["messages"][-1]["content"]
    system = body["messages"][0]["content"] if body["messages"][0]["role"] == "system" else ""
    if "<rubric>" in user:  # the judge
        return ok(json.dumps({"score": 0.9 if "Paris" in user else 0.2, "reason": "fine"}), 30, 8)
    if "BOOM" in user:
        return httpx.Response(500, json={"error": "boom"})
    if system == "shout":
        return ok(user.upper(), 20, 5)
    return ok({"2+2": "4", "capital of France": "Paris"}.get(user, "unknown"), 20, 5)


ROWS = [
    {"input": "2+2", "expected": "4"},
    {"input": "capital of France", "expected": "Paris"},
    {"input": "capital of Spain", "expected": "Madrid"},
]


def start(ctx: Ctx, set_id: str, **body):
    payload = {
        "candidates": [{"endpoint": "support"}],
        "checks": [{"type": "exact"}],
        **body,
    }
    return ctx.c.post(f"{API}/llm-eval/sets/{set_id}/runs", json=payload, headers=ctx.w.h("admin"))


def setup(ctx: Ctx, names=("support",)):
    p = ctx.provider()
    for n in names:
        ctx.endpoint(p["id"], n)
    ctx.fake.default = answer_by_input


# ----------------------------------------------------------------- sets


def test_set_crud_csv_caps_and_authz(ctx):
    s = make_set(ctx, ROWS)
    assert s["row_count"] == 3
    dup = ctx.c.post(url(ctx, "llm-eval/sets"), json={"name": "qa"}, headers=ctx.w.h("admin"))
    assert dup.status_code == 409 and dup.json()["code"] == "llm_eval_set_name_taken"
    r = ctx.c.put(
        f"{API}/llm-eval/sets/{s['id']}/rows",
        json={"csv": "prompt,expected\nhello,hi\nbye,\n"},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 200 and r.json()["row_count"] == 2
    rows = ctx.c.get(f"{API}/llm-eval/sets/{s['id']}/rows", headers=ctx.w.h("wsviewer")).json()
    assert [x["input"] for x in rows] == ["hello", "bye"] and rows[1]["expected"] is None
    bad = ctx.c.put(f"{API}/llm-eval/sets/{s['id']}/rows", json={"csv": "a,b\n1,2"}, headers=ctx.w.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "llm_eval_csv_invalid"
    empty = ctx.c.put(
        f"{API}/llm-eval/sets/{s['id']}/rows", json={"rows": [{"input": "  "}]}, headers=ctx.w.h("admin")
    )
    assert empty.json()["code"] == "llm_eval_row_invalid"
    # viewer reads, cannot write; outsider sees nothing
    assert ctx.c.get(url(ctx, "llm-eval/sets"), headers=ctx.w.h("wsviewer")).status_code == 200
    assert ctx.c.post(url(ctx, "llm-eval/sets"), json={"name": "z"}, headers=ctx.w.h("wsviewer")).status_code == 403
    assert ctx.c.get(f"{API}/llm-eval/sets/{s['id']}", headers=ctx.w.h("outsider")).status_code == 403
    assert ctx.c.delete(f"{API}/llm-eval/sets/{s['id']}", headers=ctx.w.h("admin")).status_code == 204


def test_row_cap(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_LLM_EVAL_MAX_ROWS", "2")
    get_settings.cache_clear()
    s = ctx.c.post(url(ctx, "llm-eval/sets"), json={"name": "big"}, headers=ctx.w.h("admin")).json()
    r = ctx.c.put(
        f"{API}/llm-eval/sets/{s['id']}/rows",
        json={"rows": [{"input": str(i)} for i in range(3)]},
        headers=ctx.w.h("admin"),
    )
    assert r.status_code == 422 and r.json()["code"] == "llm_eval_too_many_rows"
    assert r.json()["params"]["max"] == 2


# ----------------------------------------------------------------- runs


def test_run_scores_compares_and_counts_cost(ctx):
    setup(ctx, ("support", "loud"))
    s = make_set(ctx, ROWS)
    r = start(
        ctx,
        s["id"],
        candidates=[
            {"endpoint": "support", "label": "plain"},
            {"endpoint": "loud", "label": "shouting", "system_prompt": "shout"},
        ],
    )
    assert r.status_code == 202, r.text
    run = wait_run(ctx, r.json()["id"])
    assert run["status"] == "succeeded"
    plain, loud = run["candidates"]
    assert plain["summary"]["pass_rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert plain["summary"]["passed"] == 2 and plain["summary"]["answered"] == 3
    assert plain["summary"]["latency_ms"]["p95"] >= 0 and plain["summary"]["tokens_in"] == 60
    assert plain["summary"]["cost_usd"] > 0 and run["spent_usd"] > 0
    assert loud["summary"]["pass_rate"] == pytest.approx(0.0)  # upper case never equals "4"/"paris" ... Paris vs CAPITAL
    res = ctx.c.get(
        f"{API}/llm-eval/runs/{run['id']}/results?candidate_id={plain['id']}&only_failed=true",
        headers=ctx.w.h("wsviewer"),
    ).json()
    assert res["total"] == 1 and res["results"][0]["answer"] == "unknown"
    cmp_ = ctx.c.get(f"{API}/llm-eval/runs/{run['id']}/compare", headers=ctx.w.h("wsviewer")).json()
    assert cmp_["total"] == 3 and set(cmp_["rows"][0]["results"]) == {plain["id"], loud["id"]}
    diff = ctx.c.get(f"{API}/llm-eval/runs/{run['id']}/compare?only_differences=true", headers=ctx.w.h("admin")).json()
    assert diff["total"] == 2
    # eval calls are internal traffic: invisible to monitoring
    mon = ctx.c.get(f"{API}/llm-endpoints/{_ep_id(ctx, 'support')}/monitor", headers=ctx.w.h("admin")).json()
    assert mon["totals"]["calls"] == 0


def _ep_id(ctx: Ctx, name: str) -> str:
    eps = ctx.c.get(url(ctx, "llm-endpoints"), headers=ctx.w.h("admin")).json()
    return next(e["id"] for e in eps if e["name"] == name)


def test_errors_are_per_row_and_runs_are_gated(ctx):
    setup(ctx)
    s = make_set(ctx, [{"input": "2+2", "expected": "4"}, {"input": "BOOM", "expected": "x"}])
    run = wait_run(ctx, start(ctx, s["id"]).json()["id"])
    c = run["candidates"][0]
    assert run["status"] == "succeeded" and c["summary"]["errors"] == 1 and c["summary"]["passed"] == 1
    # unknown endpoint, no checks, duplicate candidates, bad regex, viewer
    assert start(ctx, s["id"], candidates=[{"endpoint": "nope"}]).json()["code"] == "llm_endpoint_not_found"
    assert start(ctx, s["id"], checks=[]).json()["code"] == "llm_eval_check_invalid"
    assert start(ctx, s["id"], checks=[{"type": "regex", "pattern": "(a+)+"}]).json()["code"] == "llm_eval_check_invalid"
    dup = start(ctx, s["id"], candidates=[{"endpoint": "support"}, {"endpoint": "support"}])
    assert dup.json()["code"] == "llm_eval_candidates_invalid"
    assert start(ctx, s["id"], budget_usd=999).json()["code"] == "llm_eval_budget_invalid"
    v = ctx.c.post(
        f"{API}/llm-eval/sets/{s['id']}/runs",
        json={"candidates": [{"endpoint": "support"}], "checks": [{"type": "exact"}]},
        headers=ctx.w.h("wsviewer"),
    )
    assert v.status_code == 403


def test_runs_per_day_and_one_active_run(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_LLM_EVAL_MAX_RUNS_PER_DAY", "2")
    get_settings.cache_clear()
    setup(ctx)
    s = make_set(ctx, ROWS[:1])
    for _ in range(2):
        wait_run(ctx, start(ctx, s["id"]).json()["id"])
    r = start(ctx, s["id"])
    assert r.status_code == 429 and r.json()["code"] == "llm_eval_runs_per_day"


def test_run_budget_cap_stops_early(ctx):
    setup(ctx)
    ctx.fake.default = lambda req: ok("4", 400_000, 100_000)  # ~0.12 USD per call at gpt-4o-mini prices
    s = make_set(ctx, [{"input": str(i), "expected": "4"} for i in range(6)])
    run = wait_run(ctx, start(ctx, s["id"], budget_usd=0.1).json()["id"])
    c = run["candidates"][0]
    assert run["status"] == "partial" and c["status"] == "partial"
    assert c["error_code"] == "llm_eval_budget_reached" and c["summary"]["not_run"] >= 1


def test_judge_is_advisory_strict_and_blind_to_secrets(ctx):
    setup(ctx, ("support", "judge"))
    s = make_set(ctx, [{"input": "capital of France secret sk-abcdefghijklmnop1234", "expected": "Paris"}] + ROWS[1:2])
    ctx.fake.default = lambda req: _judge_or_answer(req)
    run = wait_run(
        ctx,
        start(ctx, s["id"], judge={"endpoint": "judge", "rubric": "Correct capital?", "pass_score": 0.5}).json()["id"],
    )
    summ = run["candidates"][0]["summary"]
    assert summ["judge"]["judged"] == 2 and summ["judge"]["invalid"] == 0
    assert summ["judge"]["mean_score"] == pytest.approx(0.9)
    sent = [json.loads(r.content)["messages"][-1]["content"] for r in ctx.fake.requests]
    assert not any("sk-abcdefghijklmnop1234" in m for m in sent if "<rubric>" in m)


def _judge_or_answer(req):
    body = json.loads(req.content)
    user = body["messages"][-1]["content"]
    if "<rubric>" in user:
        return ok(json.dumps({"score": 0.9, "reason": "ok"}), 30, 8)
    return ok("Paris", 20, 5)


def test_invalid_judge_output_is_reported_not_guessed(ctx):
    setup(ctx, ("support", "judge"))
    s = make_set(ctx, ROWS[:1])
    ctx.fake.default = lambda req: ok("Sure, I'd say 8/10" if "<rubric>" in json.loads(req.content)["messages"][-1]["content"] else "4")
    run = wait_run(ctx, start(ctx, s["id"], judge={"endpoint": "judge", "rubric": "r"}).json()["id"])
    j = run["candidates"][0]["summary"]
    assert j["judge"] is None and j["answered"] == 1
    res = ctx.c.get(f"{API}/llm-eval/runs/{run['id']}/results", headers=ctx.w.h("admin")).json()["results"][0]
    assert res["judge_error"] == "judge_invalid" and res["judge_score"] is None and res["passed"] is True


def test_cancel_and_delete(ctx):
    setup(ctx)
    s = make_set(ctx, ROWS)
    run = wait_run(ctx, start(ctx, s["id"]).json()["id"])
    assert ctx.c.post(f"{API}/llm-eval/runs/{run['id']}/cancel", headers=ctx.w.h("admin")).json()["status"] == "succeeded"
    assert ctx.c.delete(f"{API}/llm-eval/runs/{run['id']}", headers=ctx.w.h("admin")).status_code == 204
    assert ctx.c.get(f"{API}/llm-eval/runs/{run['id']}", headers=ctx.w.h("admin")).json()["code"] == "llm_eval_run_not_found"


def test_demo_blocks_every_write_route(ctx_app):
    from pycaret_server import demo

    missing = []
    for route in ctx_app.routes:
        path = getattr(route, "path", "")
        if not (path.startswith("/api/v1") and ("/llm-eval/" in path or "/monitor" in path or "/llm-alerts" in path)):
            continue
        for m in getattr(route, "methods", set()) & {"POST", "PATCH", "PUT", "DELETE"}:
            if not demo.route_restriction(m, path):
                missing.append((m, path))
    assert missing == []


# ----------------------------------------------------------- monitoring


def call(ctx: Ctx, key: dict, **kw):
    return ctx.chat(key, **kw)


def test_monitor_daily_aggregates_and_quality_rates(ctx):
    p = ctx.provider()
    ep = ctx.endpoint(p["id"], "support")
    key = ctx.key()
    answers = ["fine answer", "I'm sorry, but I can't help with that.", "", '{"a": 1}']
    for a in answers:
        ctx.fake.script.append(ok(a, 10, 5))
        assert call(ctx, key).status_code == 200
    ctx.fake.script.append(httpx.Response(401, json={"error": "bad key"}))
    call(ctx, key)
    m = ctx.c.get(f"{API}/llm-endpoints/{ep['id']}/monitor?days=3", headers=ctx.w.h("wsviewer"))
    assert m.status_code == 200, m.text
    t = m.json()
    assert t["totals"]["calls"] == 5 and t["totals"]["errors"] == 1
    assert t["totals"]["empty_rate"] == 25.0 and t["totals"]["refusal_rate"] == 25.0
    assert t["totals"]["schema_fail_rate"] is None and t["totals"]["inspected_calls"] == 4
    today = t["daily"][-1]
    assert today["calls"] == 5 and today["p95_latency_ms"] is not None and today["input_tokens"] == 40
    assert len(t["daily"]) == 3 and t["settings"]["sample_rate"] == 0.0


def test_samples_are_off_by_default_and_admin_only_when_on(ctx):
    p = ctx.provider()
    ep = ctx.endpoint(p["id"], "support")
    key = ctx.key()
    sid = ep["id"]
    ctx.fake.default = lambda req: ok("answer for bob@example.com", 10, 5)
    assert call(ctx, key).status_code == 200
    assert ctx.c.get(f"{API}/llm-endpoints/{sid}/monitor/samples", headers=ctx.w.h("admin")).json() == []
    # writers cannot turn it on; admins can, with a rate ceiling
    body = {"sample_rate": 1.0, "sample_retention_days": 2}
    assert ctx.c.put(f"{API}/llm-endpoints/{sid}/monitor/settings", json=body, headers=ctx.w.h("editor")).status_code == 403
    too = ctx.c.put(f"{API}/llm-endpoints/{sid}/monitor/settings", json=body, headers=ctx.w.h("admin"))
    assert too.json()["code"] == "llm_monitor_settings_invalid"
    body["sample_rate"] = 0.2
    assert ctx.c.put(f"{API}/llm-endpoints/{sid}/monitor/settings", json=body, headers=ctx.w.h("admin")).status_code == 200
    from pycaret_server.llm_eval import monitor

    monitor.random.random = lambda: 0.0  # always sample (restored by the fixture-less module state below)
    try:
        assert call(ctx, key).status_code == 200
    finally:
        import random

        monitor.random.random = random.random
    samples = ctx.c.get(f"{API}/llm-endpoints/{sid}/monitor/samples", headers=ctx.w.h("admin")).json()
    assert len(samples) == 1 and "bob@example.com" not in samples[0]["answer"] and "hello" in samples[0]["prompt"]
    assert ctx.c.get(f"{API}/llm-endpoints/{sid}/monitor/samples", headers=ctx.w.h("wsviewer")).status_code == 403
    # turning sampling off wipes what was kept
    ctx.c.put(f"{API}/llm-endpoints/{sid}/monitor/settings", json={"sample_rate": 0}, headers=ctx.w.h("admin"))
    assert ctx.c.get(f"{API}/llm-endpoints/{sid}/monitor/samples", headers=ctx.w.h("admin")).json() == []


def test_expired_samples_are_purged(ctx):
    from datetime import UTC, datetime, timedelta

    from pycaret_server.llm_endpoints.core import session_factory
    from pycaret_server.llm_eval import alerts
    from pycaret_server.llm_eval.models import LlmCallSample

    p = ctx.provider()
    ep = ctx.endpoint(p["id"], "support")
    now = datetime.now(UTC)
    with session_factory()() as db:
        for gone in (True, False):
            db.add(
                LlmCallSample(
                    workspace_id=ctx.w.ws, endpoint_id=ep["id"], request_id="r", prompt="p", answer="a",
                    created_at=now, expires_at=now + timedelta(days=-1 if gone else 1),
                )
            )
        db.commit()
    assert alerts.purge_expired_samples() == 1


def test_schema_failure_rate_and_alert_with_webhook(ctx, monkeypatch):
    p = ctx.provider()
    ep = ctx.endpoint(p["id"], "support")
    key = ctx.key()
    sid = ep["id"]
    schema = {"type": "object", "required": ["a"]}
    s = {"json_schema": schema, "schema_fail_pct": 20, "error_pct": 90, "min_calls": 3}
    assert ctx.c.put(f"{API}/llm-endpoints/{sid}/monitor/settings", json=s, headers=ctx.w.h("admin")).status_code == 200
    bad_schema = ctx.c.put(
        f"{API}/llm-endpoints/{sid}/monitor/settings", json={"json_schema": {"$ref": "x"}}, headers=ctx.w.h("admin")
    )
    assert bad_schema.json()["code"] == "llm_monitor_settings_invalid"
    for a in ('{"a": 1}', "nope", "also nope"):
        ctx.fake.script.append(ok(a, 10, 5))
        call(ctx, key)
    fired = []
    import pycaret_server.webhooks as wh

    monkeypatch.setattr(wh, "fire_event_async", lambda ev, payload: fired.append((ev, payload)))
    from pycaret_server.llm_eval import alerts

    assert alerts.evaluate_all() == 1
    assert alerts.evaluate_all() == 0  # one alert per endpoint, kind and day
    assert fired[0][0] == "llm.alert" and fired[0][1]["kind"] == "schema_fail_rate"
    listed = ctx.c.get(url(ctx, "llm-alerts"), headers=ctx.w.h("wsviewer")).json()
    assert len(listed) == 1 and listed[0]["status"] == "open" and listed[0]["value"] == pytest.approx(66.67)
    ack = ctx.c.post(f"{API}/llm-alerts/{listed[0]['id']}/acknowledge", headers=ctx.w.h("editor"))
    assert ack.json()["status"] == "acknowledged"
    assert ctx.c.post(f"{API}/llm-alerts/{listed[0]['id']}/acknowledge", headers=ctx.w.h("wsviewer")).status_code == 403


def test_llm_alert_is_a_valid_webhook_event():
    from pycaret_server.api.webhooks import VALID_EVENT_TYPES

    assert "llm.alert" in VALID_EVENT_TYPES
