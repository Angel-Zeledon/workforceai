"""GenAI ops settings: retention, app visibility, masking rules, online evaluation."""

from __future__ import annotations

import json
from typing import Any

import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from test_genai_traces import (  # noqa: F401
    API,
    Ctx,
    _judge_upstream,
    jbody,
    jspan,
    rag_trace,
    send,
    sid,
    tid,
    traces,
    ws_url,
)
from test_llm_endpoints import ctx, ctx_app  # noqa: F401


def put(ctx: Ctx, tail: str, body: dict[str, Any], who: str = "admin"):
    return ctx.c.put(ws_url(ctx, tail), json=body, headers=ctx.w.h(who))


def post(ctx: Ctx, tail: str, body: dict[str, Any], who: str = "admin"):
    return ctx.c.post(ws_url(ctx, tail), json=body, headers=ctx.w.h(who))


def simple_trace(ctx: Ctx, key: dict[str, str], question: str, answer: str, service: str = "shop-bot") -> str:
    t, root = tid(), sid()
    body = jbody(
        [jspan(t, root, "answer", dur_ms=20, attrs={
            "openinference.span.kind": "CHAIN", "input.value": question, "output.value": answer,
        })],
        service=service,
    )  # fmt: skip
    assert send(ctx, key, body).status_code == 200
    return t


# ------------------------------------------------------------------ retention


def test_retention_setting_roles_and_limits(ctx):
    s = ctx.c.get(ws_url(ctx, "settings"), headers=ctx.w.h("wsviewer"))
    assert s.status_code == 200
    assert s.json()["can_manage"] is False and s.json()["retention_days"] is None
    assert s.json()["effective_retention_days"] == 30

    denied = put(ctx, "settings", {"retention_days": 7}, "wsviewer")
    assert denied.status_code == 403 and denied.json()["code"] == "genai_admin_required"
    too_long = put(ctx, "settings", {"retention_days": 100_000})
    assert too_long.status_code == 422 and too_long.json()["code"] == "genai_retention_invalid"
    assert put(ctx, "settings", {"retention_days": 0}).status_code == 422

    ok = put(ctx, "settings", {"retention_days": 7})
    assert ok.status_code == 200 and ok.json()["effective_retention_days"] == 7
    assert ok.json()["can_manage"] is True
    key = ctx.key(["track"])
    rag_trace(ctx, key)
    assert traces(ctx)["items"][0]["expires_at"] is not None
    back = put(ctx, "settings", {"retention_days": None})
    assert back.json()["retention_days"] is None and back.json()["effective_retention_days"] == 30


def test_lowering_retention_purges_older_traces(ctx):
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import session as sess_mod
    from pycaret_server.genai.models import GenaiTrace
    from pycaret_server.genai.service import purge_expired

    key = ctx.key(["track"])
    rag_trace(ctx, key)
    with sess_mod.session_factory() as db:
        t = db.query(GenaiTrace).one()
        t.created_at = datetime.now(UTC) - timedelta(days=10)
        db.commit()
    assert purge_expired() == 0  # 30 days by default
    assert put(ctx, "settings", {"retention_days": 5}).status_code == 200
    assert purge_expired() == 1
    assert traces(ctx)["total"] == 0


# ------------------------------------------------------------ project visibility


def test_app_mapped_to_a_project_hides_its_traces_from_non_members(ctx):
    key = ctx.key(["track"])
    simple_trace(ctx, key, "q1", "a1", service="secret-app")
    simple_trace(ctx, key, "q2", "a2", service="open-app")
    assert traces(ctx, "editor")["total"] == 2
    names = ctx.c.get(ws_url(ctx, "services"), headers=ctx.w.h("editor")).json()["services"]
    assert names == ["open-app", "secret-app"]

    bad = put(ctx, "app-projects", {"service": "secret-app", "project_id": "nope"})
    assert bad.status_code == 404 and bad.json()["code"] == "genai_project_not_found"
    assert put(ctx, "app-projects", {"service": "secret-app", "project_id": ctx.w.project}, "editor").status_code == 403
    mapped = put(ctx, "app-projects", {"service": "secret-app", "project_id": ctx.w.project})
    assert mapped.status_code == 200
    assert mapped.json()["app_projects"][0]["service"] == "secret-app"

    secret_id = next(t["id"] for t in traces(ctx)["items"] if t["service"] == "secret-app")
    assert traces(ctx, "editor")["total"] == 1
    gone = ctx.c.get(f"{API}/genai/traces/{secret_id}", headers=ctx.w.h("editor"))
    assert gone.status_code == 404 and gone.json()["code"] == "genai_trace_not_found"
    assert ctx.c.get(f"{API}/genai/traces/{secret_id}", headers=ctx.w.h("owner")).status_code == 200
    assert ctx.c.get(f"{API}/genai/traces/{secret_id}", headers=ctx.w.h("admin")).status_code == 200
    assert traces(ctx, "owner")["total"] == 2
    editor_names = ctx.c.get(ws_url(ctx, "services"), headers=ctx.w.h("editor")).json()["services"]
    assert "open-app" in editor_names

    # new traces are stamped, and removing the mapping opens them again
    simple_trace(ctx, key, "q3", "a3", service="secret-app")
    assert traces(ctx, "editor")["total"] == 1
    cleared = put(ctx, "app-projects", {"service": "secret-app", "project_id": None})
    assert cleared.json()["app_projects"] == []
    assert traces(ctx, "editor")["total"] == 3


# ------------------------------------------------------------------ masking


def test_masking_rules_crud_validation_and_test_box(ctx):
    base = {"name": "mail", "detector": "email"}
    assert post(ctx, "masking-rules", base, "wsviewer").status_code == 403
    r = post(ctx, "masking-rules", base)
    assert r.status_code == 201, r.text
    rule = r.json()
    assert rule["replacement"] == "[EMAIL]" and rule["enabled"] is True

    for body, reason in (
        ({"name": "x", "detector": "regex"}, "pattern_required"),
        ({"name": "x", "detector": "regex", "pattern": "(a+)+"}, "pattern_too_complex"),
        ({"name": "x", "detector": "regex", "pattern": "("}, "pattern_syntax"),
        ({"name": "x", "detector": "regex", "pattern": "a*"}, "pattern_matches_empty"),
        ({"name": "x", "detector": "nope"}, "detector"),
    ):
        bad = post(ctx, "masking-rules", body)
        assert bad.status_code == 422, body
        assert bad.json()["code"] == "genai_mask_rule_invalid" and bad.json()["params"]["reason"] == reason

    listed = ctx.c.get(ws_url(ctx, "masking-rules"), headers=ctx.w.h("wsviewer")).json()
    assert [x["name"] for x in listed] == ["mail"]

    # any member can try rules; the stored rules apply by default, a draft replaces them
    sample = "write to ana@example.com or call card 4111 1111 1111 1111"
    t = post(ctx, "masking-rules/test", {"text": sample}, "wsviewer").json()
    assert t["masked"] == "write to [EMAIL] or call card 4111 1111 1111 1111" and t["total"] == 1
    draft = post(
        ctx, "masking-rules/test",
        {"text": sample, "rules": [{"name": "cards", "detector": "card", "replacement": "<card>"}]},
        "wsviewer",
    ).json()  # fmt: skip
    assert "<card>" in draft["masked"] and "ana@example.com" in draft["masked"]
    assert draft["matches"] == [{"name": "cards", "detector": "card", "count": 1}]

    up = ctx.c.patch(
        f"{API}/genai/masking-rules/{rule['id']}", json={"enabled": False}, headers=ctx.w.h("admin")
    )
    assert up.status_code == 200 and up.json()["enabled"] is False
    off = post(ctx, "masking-rules/test", {"text": sample}).json()
    assert off["total"] == 0
    assert (
        ctx.c.patch(
            f"{API}/genai/masking-rules/{rule['id']}", json={"name": "m2"}, headers=ctx.w.h("wsviewer")
        ).status_code
        == 403
    )
    assert ctx.c.delete(f"{API}/genai/masking-rules/{rule['id']}", headers=ctx.w.h("admin")).status_code == 204
    gone = ctx.c.delete(f"{API}/genai/masking-rules/{rule['id']}", headers=ctx.w.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "genai_mask_rule_not_found"


def test_masking_rule_cap(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_GENAI_MAX_MASK_RULES", "1")
    get_settings.cache_clear()
    assert post(ctx, "masking-rules", {"name": "a", "detector": "email"}).status_code == 201
    r = post(ctx, "masking-rules", {"name": "b", "detector": "phone"})
    assert r.status_code == 409 and r.json()["code"] == "genai_too_many_mask_rules"


def test_masking_applies_when_traces_are_stored(ctx):
    assert post(ctx, "masking-rules", {"name": "mail", "detector": "email"}).status_code == 201
    assert post(
        ctx, "masking-rules", {"name": "order", "detector": "regex", "pattern": r"ORD-\d{4}", "service": "shop-bot"}
    ).status_code == 201  # fmt: skip
    key = ctx.key(["track"])
    simple_trace(ctx, key, "mail ana@example.com about ORD-1234", "sent to bob@example.com")
    simple_trace(ctx, key, "ORD-9999 stays", "ok", service="other-app")
    items = {t["service"]: t for t in traces(ctx)["items"]}
    assert items["shop-bot"]["input_preview"] == "mail [EMAIL] about [MASKED]"
    assert items["shop-bot"]["output_preview"] == "sent to [EMAIL]"
    assert items["other-app"]["input_preview"] == "ORD-9999 stays"
    detail = ctx.c.get(f"{API}/genai/traces/{items['shop-bot']['id']}", headers=ctx.w.h("admin")).json()
    assert detail["spans"][0]["attributes"]["mymlflow.masked"] == 3


# ------------------------------------------------------------------ online: units


def test_sampling_is_stable_and_proportional():
    from pycaret_server.genai.online import sampled

    assert sampled("r", "t", 1.0) and not sampled("r", "t", 0.0)
    ids = [f"{i:032x}" for i in range(4000)]
    picked = [i for i in ids if sampled("rule-1", i, 0.25)]
    assert 0.2 < len(picked) / len(ids) < 0.3
    assert picked == [i for i in ids if sampled("rule-1", i, 0.25)]
    assert picked != [i for i in ids if sampled("rule-2", i, 0.25)]


def test_heuristics_and_their_validation():
    from pycaret_server.genai.online import TraceFacts, check_heuristic, validate_heuristic

    f = TraceFacts(status="ok", duration_ms=120, cost_usd=0.002, output="Refunds take 30 days")
    assert check_heuristic("answer_present", None, f)[0] == 1.0
    assert check_heuristic("answer_present", None, TraceFacts("ok", 1, 0, "  "))[0] == 0.0
    assert check_heuristic("no_error", None, TraceFacts("error", 1, 0, "x"))[0] == 0.0
    assert check_heuristic("latency_under_ms", "200", f)[0] == 1.0
    assert check_heuristic("latency_under_ms", "100", f)[0] == 0.0
    assert check_heuristic("cost_under_usd", "0.001", f)[0] == 0.0
    assert check_heuristic("contains", "30 DAYS", f)[0] == 1.0
    assert check_heuristic("not_contains", "sorry", f)[0] == 1.0
    assert check_heuristic("matches", r"\d+ days", f)[0] == 1.0
    assert validate_heuristic("answer_present", None) is None
    assert validate_heuristic("nope", None) == "heuristic"
    assert validate_heuristic("contains", "") == "param_required"
    assert validate_heuristic("latency_under_ms", "fast") == "param_number"
    assert validate_heuristic("latency_under_ms", "-1") == "param_number"
    assert validate_heuristic("matches", "(a+)+") == "pattern_too_complex"
    assert validate_heuristic("matches", "(") == "pattern_syntax"


# ------------------------------------------------------------------ online: rules


@pytest.fixture
def instant(monkeypatch):
    """Traces count as settled at once."""
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_GENAI_ONLINE_SETTLE_SECONDS", "0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


HEUR = {"name": "has-days", "kind": "heuristic", "heuristic": "contains", "heuristic_param": "30 days", "sample_rate": 1.0}


def test_online_rule_validation_roles_and_caps(ctx, monkeypatch):
    from pycaret_server.config import get_settings

    assert post(ctx, "online-rules", HEUR, "wsviewer").status_code == 403
    bad = post(ctx, "online-rules", {**HEUR, "heuristic_param": ""})
    assert bad.status_code == 422 and bad.json()["code"] == "genai_online_rule_invalid"
    assert bad.json()["params"]["reason"] == "param_required"
    assert post(ctx, "online-rules", {**HEUR, "sample_rate": 0}).status_code == 422
    llm_no_rubric = post(ctx, "online-rules", {"name": "q", "sample_rate": 0.5, "endpoint": "judge"})
    assert llm_no_rubric.status_code == 422
    llm_missing_ep = post(ctx, "online-rules", {"name": "q", "sample_rate": 0.5, "endpoint": "ghost", "rubric": "ok?"})
    assert llm_missing_ep.status_code == 404 and llm_missing_ep.json()["code"] == "llm_endpoint_not_found"

    r = post(ctx, "online-rules", HEUR)
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "heuristic" and r.json()["endpoint"] is None
    dup = post(ctx, "online-rules", HEUR)
    assert dup.status_code == 409 and dup.json()["code"] == "genai_online_rule_name_taken"

    monkeypatch.setenv("PYCARET_GENAI_MAX_ONLINE_RULES", "1")
    get_settings.cache_clear()
    many = post(ctx, "online-rules", {**HEUR, "name": "second"})
    assert many.status_code == 409 and many.json()["code"] == "genai_too_many_online_rules"

    rid = r.json()["id"]
    up = ctx.c.patch(f"{API}/genai/online-rules/{rid}", json={"sample_rate": 0.5, "enabled": False}, headers=ctx.w.h("admin"))
    assert up.status_code == 200 and up.json()["sample_rate"] == 0.5 and up.json()["enabled"] is False
    assert ctx.c.patch(f"{API}/genai/online-rules/{rid}", json={"heuristic_param": ""}, headers=ctx.w.h("admin")).status_code == 422
    assert ctx.c.delete(f"{API}/genai/online-rules/{rid}", headers=ctx.w.h("wsviewer")).status_code == 403
    assert ctx.c.delete(f"{API}/genai/online-rules/{rid}", headers=ctx.w.h("admin")).status_code == 204
    gone = ctx.c.get(f"{API}/genai/online-rules/{rid}/series", headers=ctx.w.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "genai_online_rule_not_found"


def test_heuristic_rule_scores_new_traces_series_and_alert(ctx, ctx_app, instant):
    from pycaret_server.genai import online

    key = ctx.key(["track"])
    simple_trace(ctx, key, "before", "30 days")  # arrived before the rule: never scored
    body = {**HEUR, "service": "shop-bot", "alert_below": 0.6, "alert_min_samples": 4, "pass_score": 0.5}
    rid = post(ctx, "online-rules", body).json()["id"]
    simple_trace(ctx, key, "other app", "nothing", service="other-app")  # filtered out by app
    for i, ans in enumerate(["30 days", "nope", "nope", "never"]):
        simple_trace(ctx, key, f"q{i}", ans)

    assert online.run_tick(ctx_app) == 4
    assert online.run_tick(ctx_app) == 0  # the cursor moved on

    rule = ctx.c.get(ws_url(ctx, "online-rules"), headers=ctx.w.h("wsviewer")).json()[0]
    assert rule["stats_24h"] == {"samples": 4, "mean_score": 0.25, "pass_rate": 0.25}
    assert rule["last_error"] is None and rule["last_run_at"] is not None
    assert rule["open_alert"] is not None and rule["open_alert"]["mean_score"] == 0.25

    by_input = {t["input_preview"]: t for t in traces(ctx)["items"]}
    assert by_input["q0"]["judge_score"] == 1.0 and by_input["q1"]["judge_score"] == 0.0
    assert by_input["before"]["judge_score"] is None and by_input["other app"]["judge_score"] is None
    detail = ctx.c.get(f"{API}/genai/traces/{by_input['q1']['id']}", headers=ctx.w.h("admin")).json()
    v = next(f for f in detail["feedback"] if f["source"] == "judge")
    assert v["judge_name"] == "has-days" and v["online_rule_id"] == rid and v["score"] == 0.0

    s = ctx.c.get(f"{API}/genai/online-rules/{rid}/series", params={"bucket": "day"}, headers=ctx.w.h("wsviewer")).json()
    assert s["bucket"] == "day" and s["pass_score"] == 0.5
    assert len(s["points"]) == 1 and s["points"][0]["samples"] == 4 and s["points"][0]["pass_rate"] == 0.25
    hourly = ctx.c.get(f"{API}/genai/online-rules/{rid}/series", params={"bucket": "hour"}, headers=ctx.w.h("wsviewer")).json()
    assert sum(p["samples"] for p in hourly["points"]) == 4

    alerts = ctx.c.get(ws_url(ctx, "online-alerts"), headers=ctx.w.h("wsviewer")).json()
    assert len(alerts) == 1 and alerts[0]["status"] == "open" and alerts[0]["rule_name"] == "has-days"
    assert ctx.c.post(f"{API}/genai/online-alerts/{alerts[0]['id']}/resolve", headers=ctx.w.h("wsviewer")).status_code == 403

    # the mean recovers: the alert closes by itself
    for i in range(6):
        simple_trace(ctx, key, f"good{i}", "30 days")
    online.run_tick(ctx_app)
    assert ctx.c.get(ws_url(ctx, "online-alerts"), headers=ctx.w.h("admin")).json() == []
    resolved = ctx.c.get(ws_url(ctx, "online-alerts"), params={"status": "resolved"}, headers=ctx.w.h("admin")).json()
    assert len(resolved) == 1 and resolved[0]["resolved_at"] is not None


def test_manual_resolve_and_disabled_rules_are_skipped(ctx, ctx_app, instant):
    from pycaret_server.genai import online

    key = ctx.key(["track"])
    rid = post(ctx, "online-rules", {**HEUR, "alert_below": 0.9, "alert_min_samples": 1}).json()["id"]
    simple_trace(ctx, key, "q", "wrong")
    assert online.run_tick(ctx_app) == 1
    alert = ctx.c.get(ws_url(ctx, "online-alerts"), headers=ctx.w.h("admin")).json()[0]
    done = ctx.c.post(f"{API}/genai/online-alerts/{alert['id']}/resolve", headers=ctx.w.h("admin"))
    assert done.status_code == 200 and done.json()["status"] == "resolved"
    missing = ctx.c.post(f"{API}/genai/online-alerts/nope/resolve", headers=ctx.w.h("admin"))
    assert missing.status_code == 404 and missing.json()["code"] == "genai_online_alert_not_found"

    ctx.c.patch(f"{API}/genai/online-rules/{rid}", json={"enabled": False}, headers=ctx.w.h("admin"))
    simple_trace(ctx, key, "q2", "wrong")
    assert online.run_tick(ctx_app) == 0
    # switching it on again does not score what arrived while it was off
    ctx.c.patch(f"{API}/genai/online-rules/{rid}", json={"enabled": True}, headers=ctx.w.h("admin"))
    assert online.run_tick(ctx_app) == 0


def test_settle_delay_and_per_tick_cap(ctx, ctx_app, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.genai import online

    key = ctx.key(["track"])
    post(ctx, "online-rules", HEUR)
    simple_trace(ctx, key, "q", "30 days")
    assert online.run_tick(ctx_app) == 0  # still inside the default 60 s settle window

    monkeypatch.setenv("PYCARET_GENAI_ONLINE_SETTLE_SECONDS", "0")
    monkeypatch.setenv("PYCARET_GENAI_ONLINE_MAX_PER_TICK", "2")
    get_settings.cache_clear()
    for i in range(4):
        simple_trace(ctx, key, f"q{i}", "30 days")
    assert online.run_tick(ctx_app) == 2
    assert online.run_tick(ctx_app) == 2
    assert online.run_tick(ctx_app) == 1
    get_settings.cache_clear()


def test_online_kill_switch(ctx, ctx_app, instant, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.genai import online

    post(ctx, "online-rules", HEUR)
    simple_trace(ctx, ctx.key(["track"]), "q", "30 days")
    monkeypatch.setenv("PYCARET_GENAI_ONLINE_ENABLED", "false")
    get_settings.cache_clear()
    assert online.run_tick(ctx_app) == 0


def _llm_rule(ctx: Ctx, **kw: Any) -> dict[str, Any]:
    body = {"name": "quality", "endpoint": "judge", "rubric": "Is the answer correct and specific?", "sample_rate": 1.0, "daily_budget_usd": 1.0, **kw}
    r = post(ctx, "online-rules", body)
    assert r.status_code == 201, r.text
    return r.json()


def test_llm_judge_scores_with_the_endpoint_and_stops_at_the_budget(ctx, ctx_app, instant):
    from pycaret_server.genai import online

    ctx.endpoint(ctx.provider()["id"], "judge")
    ctx.fake.default = _judge_upstream
    key = ctx.key(["track"])
    rule = _llm_rule(ctx)
    assert rule["kind"] == "llm" and rule["endpoint"] == "judge"
    simple_trace(ctx, key, "refund policy?", "30 days")
    simple_trace(ctx, key, "opening hours?", "never")
    assert online.run_tick(ctx_app) == 2
    scored = {t["input_preview"]: t["judge_score"] for t in traces(ctx)["items"]}
    assert scored == {"refund policy?": 0.9, "opening hours?": 0.1}
    after = ctx.c.get(ws_url(ctx, "online-rules"), headers=ctx.w.h("admin")).json()[0]
    assert after["spent_today_usd"] > 0 and after["stats_24h"]["samples"] == 2

    # a budget of one micro-dollar allows one call, then the rule pauses
    ctx.c.delete(f"{API}/genai/online-rules/{rule['id']}", headers=ctx.w.h("admin"))
    tiny = _llm_rule(ctx, name="tiny", daily_budget_usd=0.000001)
    for i in range(3):
        simple_trace(ctx, key, f"refund {i}?", "30 days")
    assert online.run_tick(ctx_app) == 1
    paused = next(r for r in ctx.c.get(ws_url(ctx, "online-rules"), headers=ctx.w.h("admin")).json() if r["id"] == tiny["id"])
    assert paused["last_error"] == "genai_online_budget_reached"
    simple_trace(ctx, key, "later?", "30 days")
    assert online.run_tick(ctx_app) == 0  # paused until tomorrow


def test_llm_judge_failures_are_stored_not_raised(ctx, ctx_app, instant):
    import httpx

    from pycaret_server.genai import online

    ctx.endpoint(ctx.provider()["id"], "judge")
    ctx.fake.default = lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})
    _llm_rule(ctx)
    simple_trace(ctx, ctx.key(["track"]), "q", "a")
    assert online.run_tick(ctx_app) == 0
    rule = ctx.c.get(ws_url(ctx, "online-rules"), headers=ctx.w.h("admin")).json()[0]
    assert rule["stats_24h"]["samples"] == 0


def test_evaluation_account_caps_model_judged_verdicts(ctx, ctx_app, instant, monkeypatch):
    from pycaret_server.config import PlanLimits
    from pycaret_server.genai import online

    ctx.endpoint(ctx.provider()["id"], "judge")
    ctx.fake.default = _judge_upstream
    rule = _llm_rule(ctx)
    for i in range(3):
        simple_trace(ctx, ctx.key(["track"]), f"refund {i}?", "30 days")
    monkeypatch.setattr(online, "daily_eval_cap", lambda db, ws: 2)
    assert online.run_tick(ctx_app) == 2
    row = next(r for r in ctx.c.get(ws_url(ctx, "online-rules"), headers=ctx.w.h("admin")).json() if r["id"] == rule["id"])
    assert row["last_error"] == "genai_online_cap_reached"
    assert PlanLimits().max_online_evals_per_day is None


def test_evaluation_defaults_carry_the_online_caps():
    from pycaret_server.config import DEFAULT_PLAN_LIMITS

    ev = DEFAULT_PLAN_LIMITS["evaluation"]
    assert ev["max_online_evals_per_day"] == 200 and ev["max_online_rules"] == 3


def test_genai_alert_is_a_webhook_event():
    from pycaret_server.api.webhooks import VALID_EVENT_TYPES

    assert "genai.alert" in VALID_EVENT_TYPES


def test_openapi_lists_the_new_routes_under_the_genai_tag(ctx):
    spec = ctx.c.get("/openapi.json").json()
    for path in (
        "/api/v1/workspaces/{workspace_id}/genai/settings",
        "/api/v1/workspaces/{workspace_id}/genai/masking-rules",
        "/api/v1/workspaces/{workspace_id}/genai/online-rules",
        "/api/v1/genai/online-rules/{rule_id}/series",
    ):
        assert path in spec["paths"]
        for op in spec["paths"][path].values():
            assert op["tags"] == ["genai"] and op.get("summary")
    assert any(t["name"] == "genai" and t["description"] for t in spec["tags"])


def test_online_migration_adds_the_judge_kind(tmp_path, monkeypatch):
    from pathlib import Path

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server
    from pycaret_server.db import Base
    from pycaret_server.genai import models  # noqa: F401

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(pycaret_server.__file__).parent / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1 and script.get_revision("669f2c9722ec").down_revision == "a4d9e2c7f1b8"
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    engine = sa.create_engine(url)
    mine = {n for n in Base.metadata.tables if n.startswith("genai_")}
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items() if n not in mine])
    command.stamp(cfg, script.get_revision("a4d9e2c7f1b8").down_revision)
    command.upgrade(cfg, "a4d9e2c7f1b8")
    old = {c["name"] for c in sa.inspect(engine).get_columns("genai_online_rules")}
    assert "kind" not in old
    command.upgrade(cfg, "669f2c9722ec")
    new = {c["name"] for c in sa.inspect(engine).get_columns("genai_online_rules")}
    assert {"kind", "heuristic", "heuristic_param"} <= new
    command.downgrade(cfg, "a4d9e2c7f1b8")
    assert "kind" not in {c["name"] for c in sa.inspect(engine).get_columns("genai_online_rules")}
    engine.dispose()
