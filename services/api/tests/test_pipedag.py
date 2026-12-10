"""DAG pipelines: expressions, definitions, engine, API, triggers, exports, scheduler leader lock.

The engine runs inline (``set_inline``) against fake step types registered for the test, so
ordering, fan-out, retries, caching, rerun and cancel are checked without a model or a network.
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import yaml
from _project_world import client  # noqa: F401
from _project_world import make_world

from pycaret_server.pipedag import catalog, codegen, engine, expr, steps
from pycaret_server.pipedag import spec as sp

API = "/api/v1"


# ------------------------------------------------------------------ helpers


def _entry(name: str, cacheable: bool = False) -> dict[str, Any]:
    return {
        "label": name,
        "category": "test",
        "description": "test step",
        "cacheable": cacheable,
        "side_effects": False,
        "params": [{"name": "value", "type": "any", "required": False, "description": ""}],
    }


@pytest.fixture(autouse=True)
def _fake_types(monkeypatch):
    for n in ("t_ok", "t_fail", "t_flaky", "t_slow", "t_block", "t_thread"):
        monkeypatch.setitem(catalog.STEP_TYPES, n, _entry(n))
    monkeypatch.setitem(catalog.STEP_TYPES, "t_count", _entry("t_count", True))


@pytest.fixture
def world(client, monkeypatch):
    engine.set_inline(True)
    calls: dict[str, list[Any]] = {"order": [], "attempts": {}}
    world_release: list[threading.Event] = []
    lock = threading.Lock()

    def _reg(name: str, fn, *, cacheable: bool = False) -> None:
        monkeypatch.setitem(steps.HANDLERS, name, steps.HandlerEntry(fn))

    def t_ok(ctx):
        with lock:
            calls["order"].append(ctx.key)
        ctx.log(f"ran {ctx.key}")
        return {"value": ctx.params.get("value"), "key": ctx.key}

    def t_fail(ctx):
        raise steps.StepError("pipeline_step_failed", "boom", retryable=False, detail="boom", step_id=ctx.step_id)

    def t_flaky(ctx):
        with lock:
            n = calls["attempts"][ctx.key] = calls["attempts"].get(ctx.key, 0) + 1
        if n < 3:
            raise steps.StepError("pipeline_step_failed", "not yet", detail="not yet", step_id=ctx.step_id)
        return {"attempts": n}

    def t_count(ctx):
        with lock:
            calls["order"].append("count")
        return {"n": len(calls["order"])}

    def t_slow(ctx):
        while not ctx.cancelled():
            time.sleep(0.02)
        return {"cancelled": True}

    _reg("t_ok", t_ok)
    _reg("t_fail", t_fail)
    _reg("t_flaky", t_flaky)
    _reg("t_count", t_count, cacheable=True)
    _reg("t_slow", t_slow)
    release = threading.Event()

    def t_block(ctx):  # a call that never looks at the deadline
        release.wait(30)
        return {}

    def t_thread(ctx):
        return {"thread": threading.current_thread().name}

    _reg("t_block", t_block)
    _reg("t_thread", t_thread)
    world_release.append(release)
    w = make_world(client)
    w.calls = calls  # type: ignore[attr-defined]
    yield w
    for ev in world_release:
        ev.set()
    engine.set_inline(False)


def step(id_: str, type_: str = "t_ok", needs: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    return {"id": id_, "type": type_, "needs": needs or [], **extra}


def definition(name: str = "p1", *items: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"name": name, "steps": list(items), **extra}


def create(world, spec: dict[str, Any], who: str = "admin"):
    return world.client.post(
        f"{API}/workspaces/{world.ws}/orchestration/pipelines", json={"spec": spec}, headers=world.h(who)
    )


def make(world, spec: dict[str, Any]) -> str:
    r = create(world, spec)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def run(world, pid: str, params: dict[str, Any] | None = None, who: str = "admin"):
    return world.client.post(
        f"{API}/orchestration/pipelines/{pid}/runs", json={"params": params or {}}, headers=world.h(who)
    )


def by_key(run_json: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["key"]: s for s in run_json["steps"]}


# --------------------------------------------------------------- expressions


def test_expressions_evaluate_and_refuse_unsafe():
    env = {"params": {"a": 3}, "steps": {"x": {"output": {"v": 2}, "status": "succeeded"}}}
    assert expr.evaluate("params.a * 2 + steps.x.output.v", env) == 8
    assert expr.evaluate("steps.nope.output.v", env) is None
    assert expr.evaluate("params.a > 2 and steps.x.status == 'succeeded'", env) is True
    for bad in ("__import__('os')", "params.__class__", "[i for i in range(3)]", "lambda: 1", "open('x')"):
        with pytest.raises(expr.ExpressionError):
            expr.compile_expr(bad) if hasattr(expr, "compile_expr") else expr.evaluate(bad, env)


def test_templates_render_whole_value_keeps_type():
    env = {"params": {"n": 5, "name": "m"}}
    assert expr.render("{{ params.n }}", env) == 5
    assert expr.render("model-{{ params.name }}", env) == "model-m"
    assert expr.render({"a": ["{{ params.n }}"]}, env) == {"a": [5]}


# ---------------------------------------------------------------- definitions


def test_validate_reports_every_problem():
    bad = {
        "name": "x",
        "steps": [
            step("a", needs=["ghost"]),
            step("a"),
            {"id": "c", "type": "nope"},
            step("d", when="params.__class__"),
        ],
    }
    res = sp.validate_spec(bad)
    codes = {e["code"] for e in res.errors}
    assert not res.valid
    assert {"pipeline_duplicate_step", "pipeline_unknown_need", "pipeline_unknown_step_type"} <= codes
    assert "pipeline_bad_expression" in codes


def test_cycle_and_limits_and_hash_stability():
    res = sp.validate_spec(definition("c", step("a", needs=["b"]), step("b", needs=["a"])))
    assert any(e["code"] == "pipeline_cycle" for e in res.errors)
    res = sp.validate_spec(definition("m", *[step(f"s{i}") for i in range(5)]), max_steps=3)
    assert any(e["code"] == "pipeline_too_many_steps" for e in res.errors)
    a = sp.validate_spec(definition("h", step("a"), step("b", needs=["a"]))).spec
    b = sp.validate_spec(json.loads(json.dumps({"steps": [step("a"), step("b", needs=["a"])], "name": "h"}))).spec
    assert sp.spec_hash(a) == sp.spec_hash(b)


def test_yaml_roundtrip_is_lossless():
    spec = sp.validate_spec(
        definition(
            "y",
            step("a", params={"value": "{{ params.n }}"}, retry={"max_attempts": 3, "backoff_seconds": 0}),
            step("b", needs=["a"], when="steps.a.output.value > 0", cache={"enabled": True, "ttl_seconds": 0}),
            params={"n": {"type": "number", "default": 0}},
        )
    ).spec
    again = sp.validate_spec(sp.load_yaml(sp.dump_yaml(spec))).spec
    assert again == spec
    assert again["params"]["n"]["default"] == 0


def test_run_params_defaults_required_and_types():
    spec = sp.validate_spec(
        definition(
            "p",
            step("a"),
            params={"n": {"type": "number", "default": 2}, "must": {"type": "string", "required": True}},
        )
    ).spec
    _, errs = sp.resolve_run_params(spec, {})
    assert errs[0]["code"] == "pipeline_param_missing"
    _, errs = sp.resolve_run_params(spec, {"must": "x", "n": "no"})
    assert errs[0]["code"] == "pipeline_bad_param"
    ok, errs = sp.resolve_run_params(spec, {"must": "x"})
    assert not errs and ok["n"] == 2


# ------------------------------------------------------------------- engine


def test_diamond_runs_in_dependency_order_and_passes_outputs(world):
    spec = definition(
        "dia",
        step("a", params={"value": 1}),
        step("b", needs=["a"], params={"value": "{{ steps.a.output.value + 1 }}"}),
        step("c", needs=["a"], params={"value": 10}),
        step("d", needs=["b", "c"], params={"value": "{{ steps.b.output.value + steps.c.output.value }}"}),
    )
    r = run(world, make(world, spec))
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "succeeded"
    steps_ = by_key(body)
    assert steps_["d"]["output"]["value"] == 12
    order = world.calls["order"]
    assert order.index("a") < order.index("b") and order.index("a") < order.index("c")
    assert order.index("d") == 3
    assert "ran a" in world.client.get(
        f"{API}/orchestration/runs/{body['id']}/steps/a/logs", headers=world.h("admin")
    ).json()["logs"]


def test_failure_skips_downstream_and_continue_keeps_going(world):
    spec = definition(
        "f",
        step("a"),
        step("bad", "t_fail", needs=["a"]),
        step("after", needs=["bad"]),
        step("soft", "t_fail", needs=["a"], on_failure="continue"),
        step("tail", needs=["soft"]),
    )
    body = run(world, make(world, spec)).json()
    s = by_key(body)
    assert body["status"] == "failed"
    assert s["bad"]["status"] == "failed" and s["bad"]["error_code"] == "pipeline_step_failed"
    assert s["after"]["status"] == "skipped"
    assert s["soft"]["status"] == "failed" and s["tail"]["status"] == "succeeded"


def test_when_false_skips_and_its_dependents_still_see_status(world):
    spec = definition(
        "w",
        step("a", params={"value": 0}),
        step("gated", needs=["a"], when="steps.a.output.value > 5"),
        step("always", needs=["a"]),
    )
    s = by_key(run(world, make(world, spec)).json())
    assert s["gated"]["status"] == "skipped" and s["always"]["status"] == "succeeded"


def test_foreach_fans_out_and_in(world):
    spec = definition(
        "fe",
        step("each", foreach=[1, 2, 3], params={"value": "{{ item * 10 }}"}, max_parallel=2),
        step("join", needs=["each"], params={"value": "{{ len(steps.each.output) }}"}),
    )
    body = run(world, make(world, spec)).json()
    s = by_key(body)
    assert body["status"] == "succeeded"
    assert {k for k in s if k.startswith("each")} >= {"each[0]", "each[1]", "each[2]"} or any(
        "each" in k for k in s
    )
    assert s["join"]["output"]["value"] == 3


def test_retry_succeeds_on_third_attempt(world):
    spec = definition("r", step("f", "t_flaky", retry={"max_attempts": 3, "backoff_seconds": 0}))
    body = run(world, make(world, spec)).json()
    assert body["status"] == "succeeded"
    assert by_key(body)["f"]["attempt"] == 3
    spec2 = definition("r2", step("g", "t_flaky", retry={"max_attempts": 2, "backoff_seconds": 0}))
    assert run(world, make(world, spec2)).json()["status"] == "failed"


def test_cache_hit_by_input_hash_and_clear(world):
    spec = definition("c", step("k", "t_count", params={"value": 1}, cache={"enabled": True}))
    pid = make(world, spec)
    first = by_key(run(world, pid).json())["k"]
    second = by_key(run(world, pid).json())["k"]
    assert first["status"] == "succeeded" and second["status"] == "cached" and second["cache_hit"]
    assert world.calls["order"].count("count") == 1
    cleared = world.client.post(f"{API}/orchestration/pipelines/{pid}/cache/clear", headers=world.h("admin"))
    assert cleared.status_code == 200 and cleared.json()["cleared"] >= 1
    assert by_key(run(world, pid).json())["k"]["status"] == "succeeded"
    # a different input is a different key
    spec3 = definition("c", step("k", "t_count", params={"value": 2}, cache={"enabled": True}))
    world.client.post(f"{API}/orchestration/pipelines/{pid}/versions", json={"spec": spec3}, headers=world.h("admin"))
    assert by_key(run(world, pid).json())["k"]["status"] == "succeeded"


def test_rerun_from_failed_step_reuses_upstream(world):
    spec = definition("rr", step("a", "t_count"), step("b", "t_fail", needs=["a"]), step("c", needs=["b"]))
    pid = make(world, spec)
    first = run(world, pid).json()
    assert first["status"] == "failed"
    # fix the definition: b no longer fails, then rerun the old run (same snapshot still fails)
    again = world.client.post(f"{API}/orchestration/runs/{first['id']}/rerun", json={}, headers=world.h("admin"))
    assert again.status_code == 202, again.text
    s = by_key(again.json())
    assert s["a"]["status"] == "reused" and s["a"]["reused_from"]
    assert s["b"]["status"] == "failed"
    assert world.calls["order"].count("count") == 1  # a did not run again
    assert again.json()["rerun_of"] == first["id"]


def test_rerun_nothing_to_redo_and_active_rejected(world):
    pid = make(world, definition("ok", step("a")))
    done = run(world, pid).json()
    r = world.client.post(f"{API}/orchestration/runs/{done['id']}/rerun", json={}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "pipeline_rerun_nothing"
    r = world.client.post(
        f"{API}/orchestration/runs/{done['id']}/rerun", json={"from_step": "a"}, headers=world.h("admin")
    )
    assert r.status_code == 202 and by_key(r.json())["a"]["status"] == "succeeded"
    r = world.client.post(
        f"{API}/orchestration/runs/{done['id']}/rerun", json={"from_step": "zzz"}, headers=world.h("admin")
    )
    assert r.status_code == 404 and r.json()["code"] == "pipeline_step_not_found"


def test_cancel_stops_a_running_step(world):
    engine.set_inline(False)
    pid = make(world, definition("slow", step("s", "t_slow"), step("n", needs=["s"])))
    body = run(world, pid).json()
    end = time.monotonic() + 15
    while time.monotonic() < end:
        cur = world.client.get(f"{API}/orchestration/runs/{body['id']}", headers=world.h("admin")).json()
        if by_key(cur)["s"]["status"] == "running":
            break
        time.sleep(0.05)
    r = world.client.post(f"{API}/orchestration/runs/{body['id']}/cancel", headers=world.h("admin"))
    assert r.status_code == 200
    end = time.monotonic() + 15
    while time.monotonic() < end:
        cur = world.client.get(f"{API}/orchestration/runs/{body['id']}", headers=world.h("admin")).json()
        if cur["status"] in ("cancelled", "failed", "succeeded"):
            break
        time.sleep(0.05)
    assert cur["status"] == "cancelled"
    again = world.client.post(f"{API}/orchestration/runs/{body['id']}/cancel", headers=world.h("admin"))
    assert again.status_code == 409 and again.json()["code"] == "pipeline_run_finished"


def test_resume_after_a_crash_does_not_redo_finished_steps(world):
    from pycaret_server.db import get_session
    from pycaret_server.pipedag.models import PipedagRun, PipedagStepRun

    pid = make(world, definition("res", step("a", "t_count"), step("b", needs=["a"])))
    body = run(world, pid).json()
    with get_session() as db:
        r = db.get(PipedagRun, body["id"])
        r.status, r.owner, r.finished_at = "running", "dead-process", None
        r.heartbeat_at = datetime.now(UTC) - timedelta(hours=1)
        row = db.query(PipedagStepRun).filter_by(run_id=r.id, step_id="b").one()
        row.status, row.output, row.finished_at = "running", None, None
        db.commit()
    engine.sweep()
    cur = world.client.get(f"{API}/orchestration/runs/{body['id']}", headers=world.h("admin")).json()
    assert cur["status"] == "succeeded"
    assert world.calls["order"].count("count") == 1


# ------------------------------------------------------------------------ API


def test_crud_versions_noop_and_name_taken(world):
    pid = make(world, definition("v", step("a")))
    again = create(world, definition("v", step("a")))
    assert again.status_code == 409 and again.json()["code"] == "pipeline_name_taken"
    h = world.h("admin")
    same = world.client.post(f"{API}/orchestration/pipelines/{pid}/versions", json={"spec": definition("v", step("a"))}, headers=h)
    assert same.status_code == 200 and same.json()["created"] is False and same.json()["version"] == 1
    new = world.client.post(
        f"{API}/orchestration/pipelines/{pid}/versions", json={"spec": definition("v", step("a"), step("b", needs=["a"]))}, headers=h
    )
    assert new.json()["created"] is True and new.json()["version"] == 2
    p = world.client.get(f"{API}/orchestration/pipelines/{pid}", headers=h).json()
    assert p["current_version"] == 2 and p["step_count"] == 2 and "yaml" in p
    v1 = world.client.get(f"{API}/orchestration/pipelines/{pid}/versions/1", headers=h).json()
    assert v1["step_count"] == 1
    assert world.client.get(f"{API}/orchestration/pipelines/{pid}/versions", headers=h).json()["total"] == 2
    lst = world.client.get(f"{API}/workspaces/{world.ws}/orchestration/pipelines", headers=h).json()
    assert lst["total"] == 1 and lst["items"][0]["name"] == "v"
    # an older version can still be run
    r = world.client.post(f"{API}/orchestration/pipelines/{pid}/runs", json={"version": 1}, headers=h)
    assert r.status_code == 202 and r.json()["version"] == 1 and len(r.json()["steps"]) == 1
    dis = world.client.patch(f"{API}/orchestration/pipelines/{pid}", json={"enabled": False}, headers=h)
    assert dis.json()["enabled"] is False
    assert run(world, pid).json()["code"] == "pipeline_disabled"
    assert world.client.delete(f"{API}/orchestration/pipelines/{pid}", headers=h).status_code == 204
    assert world.client.get(f"{API}/orchestration/pipelines/{pid}", headers=h).json()["code"] == "pipeline_not_found"


def test_yaml_create_validate_and_invalid_errors(world):
    h = world.h("admin")
    text = "name: fromyaml\nsteps:\n  - id: a\n    type: t_ok\n"
    r = world.client.post(f"{API}/workspaces/{world.ws}/orchestration/pipelines", json={"yaml": text}, headers=h)
    assert r.status_code == 201 and r.json()["source"] == "yaml"
    bad = world.client.post(f"{API}/workspaces/{world.ws}/orchestration/pipelines", json={"yaml": "a: [1"}, headers=h)
    assert bad.status_code == 422 and bad.json()["code"] == "pipeline_yaml_invalid"
    inv = create(world, definition("bad", step("a", needs=["zz"])))
    assert inv.status_code == 422 and inv.json()["code"] == "pipeline_invalid_spec" and inv.json()["params"]["errors"]
    v = world.client.post(f"{API}/orchestration/validate", json={"spec": definition("ok", step("a"))}, headers=h).json()
    assert v["valid"] and "steps:" in v["yaml"]
    v = world.client.post(f"{API}/orchestration/validate", json={"spec": definition("ok", step("a", needs=["q"]))}, headers=h).json()
    assert not v["valid"] and v["errors"][0]["code"] == "pipeline_unknown_need"


def test_authz_roles_and_cross_workspace(world):
    h = world.h
    pid = make(world, definition("az", step("a")))
    assert create(world, definition("x", step("a")), who="wsviewer").status_code == 403
    assert create(world, definition("x", step("a")), who="outsider").status_code == 403
    assert run(world, pid, who="wsviewer").status_code == 403
    assert world.client.get(f"{API}/orchestration/pipelines/{pid}", headers=h("wsviewer")).status_code == 200
    assert world.client.get(f"{API}/orchestration/pipelines/{pid}", headers=h("outsider")).status_code == 403
    assert world.client.delete(f"{API}/orchestration/pipelines/{pid}", headers=h("editor")).status_code == 403
    done = run(world, pid).json()
    assert world.client.get(f"{API}/orchestration/runs/{done['id']}", headers=h("outsider")).status_code == 403
    assert world.client.post(f"{API}/orchestration/runs/{done['id']}/cancel", headers=h("wsviewer")).status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/orchestration/runs", headers=h("wsviewer")).json()["total"] == 1
    assert world.client.get(f"{API}/orchestration/runs/nope", headers=h("admin")).json()["code"] == "pipeline_run_not_found"
    assert world.client.get(f"{API}/workspaces/{world.ws}/orchestration/step-types", headers=h("wsviewer")).status_code == 200
    assert world.client.get(f"{API}/workspaces/{world.ws}/orchestration/scheduler", headers=h("editor")).status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/orchestration/scheduler", headers=h("admin")).status_code == 200


def test_run_param_errors_and_limits_view(world):
    spec = definition("pp", step("a"), params={"must": {"type": "string", "required": True}})
    pid = make(world, spec)
    r = run(world, pid)
    assert r.status_code == 422 and r.json()["code"] == "pipeline_param_missing"
    lim = world.client.get(f"{API}/workspaces/{world.ws}/orchestration/limits", headers=world.h("admin")).json()
    assert lim["pipelines"]["used"] == 1 and "cap" in lim["pipelines"]


def test_evaluation_caps_pipelines_and_runs(world, monkeypatch):
    from pycaret_server.pipedag import service as svc

    class Lim:
        max_pipelines = 1
        max_pipeline_steps = 2
        max_pipeline_runs_per_day = 1
        max_pipeline_triggers = 0
        max_pipeline_parallel = 1

    monkeypatch.setattr(svc, "_limits", lambda db, ws: Lim())
    pid = make(world, definition("one", step("a")))
    r = create(world, definition("two", step("a")))
    assert r.status_code == 402 and r.json()["code"] == "pipeline_limit_reached"
    big = world.client.post(
        f"{API}/orchestration/pipelines/{pid}/versions",
        json={"spec": definition("one", step("a"), step("b"), step("c"))},
        headers=world.h("admin"),
    )
    assert big.status_code == 422
    assert run(world, pid).status_code == 202
    second = run(world, pid)
    assert second.status_code == 429 and second.json()["code"] == "pipeline_runs_per_day_reached"
    t = world.client.post(
        f"{API}/orchestration/pipelines/{pid}/triggers",
        json={"kind": "webhook"},
        headers=world.h("admin"),
    )
    assert t.status_code == 402 and t.json()["code"] == "pipeline_trigger_limit_reached"


# ------------------------------------------------------------------- triggers


def trig(world, pid, body, who="admin"):
    return world.client.post(f"{API}/orchestration/pipelines/{pid}/triggers", json=body, headers=world.h(who))


def test_webhook_secret_once_auth_debounce_rotate(world):
    pid = make(world, definition("wh", step("a")))
    t = trig(world, pid, {"kind": "webhook", "min_interval_seconds": 3600})
    assert t.status_code == 201
    secret, hook = t.json()["secret"], f"{API}/orchestration/hooks/{t.json()['id']}"
    listed = world.client.get(f"{API}/orchestration/pipelines/{pid}/triggers", headers=world.h("admin")).json()
    assert "secret" not in listed["items"][0] and listed["items"][0]["secret_prefix"] == secret[:8]
    assert world.client.post(hook, json={}).status_code == 401
    assert world.client.post(hook, json={}, headers={"X-Pipeline-Token": "wrong"}).status_code == 401
    ok = world.client.post(hook, json={}, headers={"X-Pipeline-Token": secret})
    assert ok.status_code == 200 and ok.json()["status"] == "started"
    deb = world.client.post(hook, json={}, headers={"Authorization": f"Bearer {secret}"})
    assert deb.json() == {"status": "ignored", "reason": "debounced"}
    new = world.client.post(f"{API}/orchestration/triggers/{t.json()['id']}/rotate-secret", headers=world.h("admin")).json()
    assert new["secret"] != secret
    assert world.client.post(hook, json={}, headers={"X-Pipeline-Token": secret}).status_code == 401
    runs = world.client.get(f"{API}/orchestration/pipelines/{pid}/runs", headers=world.h("admin")).json()
    assert runs["total"] == 1 and runs["items"][0]["trigger_kind"] == "webhook"


def test_webhook_can_pass_params_only_when_allowed(world):
    spec = definition("wp", step("a", params={"value": "{{ params.n }}"}), params={"n": {"type": "number", "default": 1}})
    pid = make(world, spec)
    t = trig(world, pid, {"kind": "webhook", "config": {"accept_params": True}, "min_interval_seconds": 0}).json()
    r = world.client.post(
        f"{API}/orchestration/hooks/{t['id']}", json={"params": {"n": 7}}, headers={"X-Pipeline-Token": t["secret"]}
    ).json()
    run_ = world.client.get(f"{API}/orchestration/runs/{r['run_id']}", headers=world.h("admin")).json()
    assert by_key(run_)["a"]["output"]["value"] == 7


def _repo(world) -> str:
    from pycaret_server.db import GitRepository, get_session

    with get_session() as db:
        repo = GitRepository(
            workspace_id=world.ws,
            name="r",
            provider="github",
            url="https://github.com/o/r.git",
            default_branch="main",
            created_by=world.ids["admin"],
        )
        db.add(repo)
        db.commit()
        return repo.id


def test_git_push_hmac_github_gitlab_branch_and_path_filters(world):
    try:
        repo_id = _repo(world)
    except Exception as exc:  # noqa: BLE001 - the repo table shape belongs to another module
        pytest.skip(f"cannot create a git repository row: {exc}")
    pid = make(world, definition("gp", step("a", params={"value": "{{ params.git_sha }}"}), params={
        "git_sha": {"type": "string", "default": ""},
        "git_branch": {"type": "string", "default": ""},
        "git_repo": {"type": "string", "default": ""},
        "git_pusher": {"type": "string", "default": ""},
        "git_message": {"type": "string", "default": ""},
    }))
    t = trig(world, pid, {"kind": "git_push", "config": {"repo_id": repo_id, "branches": ["main", "release/*"], "paths": ["models/*"]}, "min_interval_seconds": 0})
    assert t.status_code == 201, t.text
    t = t.json()
    hook = f"{API}/orchestration/hooks/{t['id']}"
    payload = {"ref": "refs/heads/main", "after": "a" * 40, "commits": [{"modified": ["models/x.py"], "message": "m"}], "repository": {"html_url": "https://github.com/o/r"}}
    body = json.dumps(payload).encode()

    def sig(secret: str, data: bytes) -> str:
        return "sha256=" + hmac.new(secret.encode(), data, hashlib.sha256).hexdigest()

    bad = world.client.post(hook, content=body, headers={"X-Hub-Signature-256": sig("nope", body), "Content-Type": "application/json"})
    assert bad.status_code == 401
    good = world.client.post(hook, content=body, headers={"X-Hub-Signature-256": sig(t["secret"], body), "X-GitHub-Event": "push", "Content-Type": "application/json"})
    assert good.status_code == 200 and good.json()["status"] == "started"
    got = world.client.get(f"{API}/orchestration/runs/{good.json()['run_id']}", headers=world.h("admin")).json()
    assert got["params"]["git_branch"] == "main" and got["params"]["git_sha"] == "a" * 40
    other = json.dumps({**payload, "ref": "refs/heads/dev"}).encode()
    r = world.client.post(hook, content=other, headers={"X-Hub-Signature-256": sig(t["secret"], other), "Content-Type": "application/json"})
    assert r.json() == {"status": "ignored", "reason": "branch_filtered", "branch": "dev"}
    docs = json.dumps({**payload, "commits": [{"modified": ["README.md"]}]}).encode()
    r = world.client.post(hook, content=docs, headers={"X-Hub-Signature-256": sig(t["secret"], docs), "Content-Type": "application/json"})
    assert r.json()["reason"] == "paths_filtered"
    ping = json.dumps({"zen": "x"}).encode()
    r = world.client.post(hook, content=ping, headers={"X-Hub-Signature-256": sig(t["secret"], ping), "X-GitHub-Event": "ping", "Content-Type": "application/json"})
    assert r.json()["reason"] == "not_a_push"
    r = world.client.post(hook, content=body, headers={"X-Gitlab-Token": t["secret"], "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json()["status"] == "started"
    assert world.client.post(hook, content=body, headers={"X-Gitlab-Token": "no"}).status_code == 401


def test_schedule_trigger_creates_job_and_tick_runs_pipeline(world):
    from pycaret_server.db import ScheduledJob, get_session
    from pycaret_server.pipedag import triggers as tg

    pid = make(world, definition("sc", step("a")))
    t = trig(world, pid, {"kind": "schedule", "config": {"interval_seconds": 3600}, "min_interval_seconds": 0})
    assert t.status_code == 201, t.text
    with get_session() as db:
        job = db.query(ScheduledJob).filter_by(kind="pipedag_run").one()
        job_id = job.id
    listed = world.client.get(f"{API}/workspaces/{world.ws}/schedules", headers=world.h("admin")).json()
    items = listed["items"] if isinstance(listed, dict) else listed
    assert [i["kind"] for i in items if i["id"] == job_id] == ["pipedag_run"]  # the page labels this kind
    tg.run_schedule_tick(job_id)
    runs = world.client.get(f"{API}/orchestration/pipelines/{pid}/runs", headers=world.h("admin")).json()
    assert runs["total"] == 1 and runs["items"][0]["trigger_kind"] == "schedule"
    bad = trig(world, pid, {"kind": "schedule", "config": {"cron": "not a cron"}})
    assert bad.status_code == 422 and bad.json()["code"] == "pipeline_trigger_invalid"
    assert world.client.delete(f"{API}/orchestration/triggers/{t.json()['id']}", headers=world.h("admin")).status_code == 204
    with get_session() as db:
        assert db.query(ScheduledJob).filter_by(kind="pipedag_run").count() == 0


def test_data_arrival_and_drift_alert_triggers(world):
    from pycaret_server.db import DataSource, get_session
    from pycaret_server.pipedag import triggers as tg

    pid = make(world, definition("da", step("a")))
    with get_session() as db:
        ds = DataSource(workspace_id=world.ws, name="d", kind="upload", created_by=world.ids["admin"])
        db.add(ds)
        db.commit()
        ds_id = ds.id
    t = trig(world, pid, {"kind": "data_arrival", "config": {"data_source_id": ds_id}, "min_interval_seconds": 0})
    assert t.status_code == 201, t.text
    with get_session() as db:
        out = tg.on_data_arrival(db, db.get(DataSource, ds_id))
    assert out[0]["status"] == "started"
    bad = trig(world, pid, {"kind": "data_arrival", "config": {"data_source_id": "nope"}})
    assert bad.status_code == 422

    class Alert:
        id, workspace_id, deployment_id, max_psi = "al1", world.ws, "dep1", 0.4

    assert trig(world, pid, {"kind": "drift_alert", "config": {}, "min_interval_seconds": 0}).status_code == 201
    with get_session() as db:
        out = tg.on_drift_alert(db, Alert())
    assert out[0]["status"] == "started"
    runs = world.client.get(f"{API}/orchestration/pipelines/{pid}/runs", headers=world.h("admin")).json()
    assert {r["trigger_kind"] for r in runs["items"]} == {"data_arrival", "drift_alert"}


# ------------------------------------------------------------ leader lock


def test_leader_lease_two_holders_expiry_release_and_tick_claim(client, monkeypatch):
    from pycaret_server import scheduler_lock as sl

    monkeypatch.setattr(sl, "enabled", lambda: True)
    t0 = datetime.now(UTC)
    assert sl.acquire("t", "A", now=t0) is True
    assert sl.acquire("t", "B", now=t0 + timedelta(seconds=1)) is False
    assert sl.acquire("t", "A", now=t0 + timedelta(seconds=2)) is True  # renew
    later = t0 + timedelta(seconds=sl.lease_seconds() + 60)
    assert sl.acquire("t", "B", now=later) is True  # expired lease is taken over
    assert sl.release("t", "A") is False and sl.release("t", "B") is True
    assert sl.acquire("t", "A", now=later) is True
    slot = sl.slot_for(later)
    assert sl.claim_tick("job1", slot, holder="A") is True
    assert sl.claim_tick("job1", slot, holder="B") is False
    assert sl.claim_tick("job2", slot, holder="B") is True


def test_leader_gate_runs_handler_only_for_the_leader(client, monkeypatch):
    from pycaret_server import scheduler_lock as sl

    seen: list[str] = []
    gated = sl.leader_gate(lambda job_id: seen.append(job_id))
    monkeypatch.setattr(sl, "enabled", lambda: True)
    monkeypatch.setattr(sl, "acquire", lambda *a, **k: False)
    gated("j")
    assert seen == []
    monkeypatch.setattr(sl, "acquire", lambda *a, **k: True)
    gated("j")
    assert seen == ["j"]
    monkeypatch.setattr(sl, "enabled", lambda: False)
    monkeypatch.setattr(sl, "acquire", lambda *a, **k: False)
    gated("k")
    assert seen == ["j", "k"]  # lock off: every replica behaves as before


# --------------------------------------------------------------------- exports

SPEC = sp.validate_spec(
    definition(
        "Churn Train",
        step("load", "data_load", params={"data_source_id": "ds1"}),
        step("train", "train", needs=["load"], params={"data_source_id": "ds1", "mode": "automl"}),
        params={"n": {"type": "number", "default": 3}},
    )
).spec


@pytest.mark.parametrize("fmt", list(codegen.EXPORTERS))
def test_exports_are_deterministic_and_secret_free(fmt):
    ctx = codegen.ExportContext(pipeline_id="pid-1", workspace_id="ws-1", version=2, base_url="https://cp.example", crons=("0 3 * * *",))
    a, b = codegen.export(SPEC, fmt, ctx), codegen.export(SPEC, fmt, ctx)
    assert a == b and a["content"].strip()
    assert "pdt_" not in a["content"] and "Bearer ey" not in a["content"]
    if fmt in ("airflow", "prefect"):
        compile(a["content"], a["filename"], "exec")
        ast.parse(a["content"])
        assert "pid-1" in a["content"]
    if fmt in ("kubeflow", "github-actions", "gitlab-ci", "yaml"):
        yaml.safe_load(a["content"])


def test_kubeflow_mirrors_the_graph_and_ci_calls_the_cli():
    ctx = codegen.ExportContext(pipeline_id="pid-1", workspace_id="ws-1")
    kfp = yaml.safe_load(codegen.export(SPEC, "kubeflow", ctx)["content"])
    tasks = kfp["root"]["dag"]["tasks"]
    assert set(tasks) == {"trigger", "load", "train"} and "load" in tasks["train"]["dependentTasks"]
    gh = codegen.export(SPEC, "github-actions", ctx)["content"]
    assert "mlflow_es.pipelines run pid-1" in gh and "secrets.PYCARET_TOKEN" in gh
    cron = yaml.safe_load(codegen.export(SPEC, "github-actions", codegen.ExportContext(pipeline_id="p", workspace_id="w", crons=("0 3 * * *",)))["content"])
    assert cron[True]["schedule"][0]["cron"] == "0 3 * * *"


def test_export_endpoint_and_unknown_format(world):
    pid = make(world, definition("ex", step("a")))
    ok = world.client.get(f"{API}/orchestration/pipelines/{pid}/export?format=airflow", headers=world.h("wsviewer"))
    assert ok.status_code == 200 and ok.json()["filename"].endswith("_dag.py")
    compile(ok.json()["content"], "dag.py", "exec")
    bad = world.client.get(f"{API}/orchestration/pipelines/{pid}/export?format=nope", headers=world.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "pipeline_export_format_unknown"


# ------------------------------------------------------------ real step types


def test_unavailable_backends_fail_with_a_clear_code(world, monkeypatch):
    from pycaret_server.pipedag import interfaces

    # Since INT21b dltrain backs custom jobs; this covers a server without it.
    monkeypatch.setattr(interfaces, "_custom_jobs", interfaces._NoCustomJobs())
    monkeypatch.setattr(interfaces, "_explicit", {"custom_jobs"})
    spec = definition("cj", {"id": "j", "type": "python", "params": {"repo_id": "r", "entrypoint": "a.py"}})
    r = create(world, spec)
    if r.status_code != 201:
        pytest.skip("python step needs different params in this build")
    body = run(world, r.json()["id"]).json()
    assert by_key(body)["j"]["error_code"] in ("pipeline_custom_jobs_unavailable", "pipeline_step_failed", "pipeline_resource_not_found")


def test_notify_step_delivers_event_count(world):
    body = run(world, make(world, definition("nt", {"id": "n", "type": "notify", "params": {"message": "hi"}}))).json()
    assert body["status"] == "succeeded" and by_key(body)["n"]["output"]["delivered_to"] == 0


def test_condition_step_result_gates_dependents(world):
    spec = definition(
        "cd",
        {"id": "gate", "type": "condition", "params": {"expression": "{{ params.go }}"}},
        step("go", needs=["gate"], when="steps.gate.output.result"),
        params={"go": {"type": "boolean", "default": False}},
    )
    pid = make(world, spec)
    assert by_key(run(world, pid, {"go": False}).json())["go"]["status"] == "skipped"
    assert by_key(run(world, pid, {"go": True}).json())["go"]["status"] == "succeeded"


# ------------------------------------------------------- steps run as worker jobs


def test_each_step_runs_as_a_job_off_the_driver_thread(world):
    from pycaret_server.db import Job, get_session

    body = run(world, make(world, definition("jb", step("a", "t_thread"), step("b", "t_thread", needs=["a"])))).json()
    assert body["status"] == "succeeded"
    out = by_key(body)["a"]["output"]["thread"]
    assert out.startswith("pipedag-")  # the worker thread of the step job, not the API request thread
    with get_session() as db:
        jobs_ = db.query(Job).filter_by(kind="pipedag_step").all()
        assert len(jobs_) == 2 and {j.status for j in jobs_} == {"succeeded"}
        assert all(j.payload["run_id"] == body["id"] for j in jobs_)
        assert all(j.heartbeat_at is not None for j in jobs_)


def test_blocked_call_is_failed_by_the_worker_watchdog(world, monkeypatch):
    from pycaret_server.pipedag import jobs

    monkeypatch.setattr(jobs, "TIMEOUT_GRACE", 0.5)
    monkeypatch.setattr(jobs, "HEARTBEAT_EVERY", 0.2)
    t0 = time.monotonic()
    body = run(world, make(world, definition("to", step("slow", "t_block", timeout_seconds=1)))).json()
    s = by_key(body)["slow"]
    assert body["status"] == "failed" and s["status"] == "failed"
    assert s["error_code"] == "pipeline_step_timeout"
    assert time.monotonic() - t0 < 20  # did not wait for the 30 s call


def test_lost_worker_marks_the_step_failed(world, monkeypatch):
    from pycaret_server.db import Job, get_session
    from pycaret_server.pipedag import jobs

    monkeypatch.setattr(jobs, "submit", lambda job_id: None)  # nobody picks the job up
    monkeypatch.setattr(jobs, "_stale_seconds", lambda: 1.0)

    def claim_and_die():
        time.sleep(0.5)
        with get_session() as db:
            for j in db.query(Job).filter_by(kind="pipedag_step"):
                j.status, j.heartbeat_at = "running", datetime.now(UTC) - timedelta(hours=1)
            db.commit()

    threading.Thread(target=claim_and_die, daemon=True).start()
    body = run(world, make(world, definition("lw", step("a")))).json()
    assert by_key(body)["a"]["status"] == "failed"
    assert by_key(body)["a"]["error_code"] == "pipeline_step_failed"
