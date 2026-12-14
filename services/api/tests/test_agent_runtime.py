"""Agent runtime: spec validation, policy, the run loop with a scripted model, approvals,
limits, cancel, traces, RBAC classification and the per-deployment tool manifest."""

from __future__ import annotations

import time
from typing import Any

import pytest
from _project_world import client as _pw_client  # noqa: F401, F811
from _project_world import make_world
from _timeouts import scaled

from pycaret_server.agent_runtime import jsonschema_lite, model_port
from pycaret_server.agent_runtime import spec as spec_mod
from pycaret_server.agent_runtime import tools as tools_mod
from pycaret_server.agent_runtime.errors import AgentError

API = "/api/v1"
FINAL = "succeeded", "failed", "cancelled", "waiting_approval"


@pytest.fixture(autouse=True)
def _reset_model_port():
    yield
    model_port.set_port_factory(None)


@pytest.fixture
def client(_pw_client):  # noqa: F811
    return _pw_client


@pytest.fixture
def w(client):
    return make_world(client)


def code(r) -> str | None:
    body = r.json()
    if isinstance(body.get("detail"), dict):
        return body["detail"].get("code")
    return body.get("code")


def script(*decisions: dict[str, Any]) -> model_port.ScriptedPort:
    port = model_port.ScriptedPort(list(decisions))
    model_port.set_port_factory(lambda _db, _ws: port)
    return port


def tool(name: str, **args: Any) -> dict[str, Any]:
    return {"action": "tool", "tool": name, "arguments": args, "thought": f"call {name}"}


def final(answer: Any = "done") -> dict[str, Any]:
    return {"action": "final", "answer": answer}


def mk_agent(w, who: str = "editor", name: str = "helper", **spec: Any) -> dict[str, Any]:
    body = {"name": name, "spec": {"instructions": "Help the team.", **spec}}
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents", json=body, headers=w.h(who))
    assert r.status_code == 201, r.text
    return r.json()


def start(w, agent_id: str, who: str = "editor", run_input: Any = "go") -> dict[str, Any]:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/agents/{agent_id}/runs",
        json={"input": run_input},
        headers=w.h(who),
    )
    assert r.status_code == 202, r.text
    return r.json()


def wait(w, run_id: str, states: tuple[str, ...] = FINAL) -> dict[str, Any]:
    deadline = time.monotonic() + scaled(30)
    while True:
        r = w.client.get(f"{API}/workspaces/{w.ws}/agent-runs/{run_id}", headers=w.h("admin"))
        assert r.status_code == 200, r.text
        if r.json()["status"] in states:
            return r.json()
        assert time.monotonic() < deadline, r.json()
        time.sleep(0.05)


def steps(w, run_id: str) -> list[dict[str, Any]]:
    r = w.client.get(f"{API}/workspaces/{w.ws}/agent-runs/{run_id}/steps", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ units


def test_jsonschema_lite_basics():
    schema = {
        "type": "object",
        "properties": {"n": {"type": "integer", "minimum": 1}, "s": {"enum": ["a", "b"]}},
        "required": ["n"],
        "additionalProperties": False,
    }
    assert jsonschema_lite.validate({"n": 2, "s": "a"}, schema) == []
    problems = jsonschema_lite.validate({"n": 0, "s": "c", "x": 1}, schema)
    assert any("minimum" in p for p in problems)
    assert any("one of" in p for p in problems)
    assert any("not allowed" in p for p in problems)
    assert jsonschema_lite.validate({}, schema) == ["$.n: required"]
    assert jsonschema_lite.validate(True, {"type": "integer"})  # bool is not an integer


def test_spec_normalize_defaults_and_hash(client):
    a = spec_mod.normalize(
        {"instructions": " x ", "tools": ["list_runs", "list_runs"]}, tools_mod.risks()
    )
    assert a["tools"] == ["list_runs"]
    assert a["limits"] == spec_mod.DEFAULT_LIMITS
    assert a["approval"] == {"write": "approve", "destructive": "approve", "overrides": {}}
    b = spec_mod.normalize(
        {"instructions": "x", "tools": ["list_runs"], "limits": {}}, tools_mod.risks()
    )
    assert spec_mod.spec_hash(a) == spec_mod.spec_hash(b)


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        ({}, "instructions"),
        ({"instructions": "x", "tools": ["nope"]}, "tools.nope"),
        ({"instructions": "x", "limits": {"max_steps": 0}}, "limits.max_steps"),
        ({"instructions": "x", "limits": {"bogus": 1}}, "limits"),
        ({"instructions": "x", "approval": {"destructive": "auto"}}, "approval.destructive"),
        (
            {
                "instructions": "x",
                "tools": ["rollback_deployment"],
                "approval": {"overrides": {"rollback_deployment": "auto"}},
            },
            "approval.overrides.rollback_deployment",
        ),  # fmt: skip
        ({"instructions": "x", "model": {"backend": "openai"}}, "model"),
        ({"instructions": "x", "extra": 1}, "spec"),
    ],
)
def test_spec_refusals(client, raw, field):
    with pytest.raises(AgentError) as e:
        spec_mod.normalize(raw, tools_mod.risks())
    assert e.value.code == "agent_spec_invalid"
    assert e.value.params["field"] == field


def test_policy_modes():
    spec = {
        "approval": {"write": "auto", "destructive": "approve", "overrides": {}},
        "deny": ["rollback_*"],
    }
    assert spec_mod.mode_for(spec, "list_runs", "read") == "auto"
    assert spec_mod.mode_for(spec, "comment_on_run", "write") == "auto"
    assert spec_mod.mode_for(spec, "rollback_deployment", "destructive") == "deny"
    spec["deny"] = []
    assert spec_mod.mode_for(spec, "rollback_deployment", "destructive") == "approve"
    spec["approval"]["overrides"] = {"rollback_deployment": "auto"}  # never honoured
    assert spec_mod.mode_for(spec, "rollback_deployment", "destructive") == "approve"


def test_decision_parse():
    assert model_port.parse('{"action": "final", "answer": 3}').answer == 3
    d = model_port.parse({"action": "tool", "tool": "get_run"})
    assert d.tool == "get_run" and d.arguments == {}
    for bad in (
        "nope",
        {"action": "run"},
        {"action": "tool"},
        {"action": "tool", "tool": "x", "arguments": 1},
    ):
        with pytest.raises(AgentError) as e:
            model_port.parse(bad)
        assert e.value.code == "agent_model_bad_decision"


def test_build_manifest_schema():
    from pycaret_server.api.agent_tools import build_manifest

    summary = {"slug": "churn", "deployment_id": "d1", "workspace_id": "w1", "title": "Churn",
               "task": "classification", "target": "left", "version": 3, "auth_mode": "workspace",
               "max_rows": 1000}  # fmt: skip
    cols = [
        {"name": "age", "type": "integer", "required": True},
        {"name": "plan", "type": "string", "required": True, "values": ["a", "b"]},
        {"name": "note", "type": "string", "required": False},
    ]
    m = build_manifest(summary, cols)
    assert m["name"] == "deployment:churn" and m["risk"] == "read"
    row = m["input_schema"]["properties"]["rows"]["items"]
    assert row["required"] == ["age", "plan"]
    ok = {"rows": [{"age": 30, "plan": "a"}]}
    assert jsonschema_lite.validate(ok, m["input_schema"]) == []
    assert jsonschema_lite.validate({"rows": [{"age": 30, "plan": "z"}]}, m["input_schema"])
    assert jsonschema_lite.validate({"rows": []}, m["input_schema"])
    assert m["invoke"]["path"] == "/api/v1/deployments/churn/predict"
    open_row = build_manifest(summary, None)["input_schema"]["properties"]["rows"]["items"]
    assert open_row == {"type": "object"}


# ------------------------------------------------------------------ routes


def test_rbac_map_covers_every_route(client):
    from pycaret_server.agent_runtime.permissions import ROUTE_ROLES
    from pycaret_server.api import agent_runtime as api_mod
    from pycaret_server.api.agent_tools import manifest_router

    seen = {
        (m, "/api/v1" + route.path)
        for route in [*api_mod.router.routes, *manifest_router.routes]
        for m in route.methods - {"HEAD", "OPTIONS"}
    }
    assert seen == set(ROUTE_ROLES), seen ^ set(ROUTE_ROLES)
    assert set(ROUTE_ROLES.values()) <= {"viewer", "member", "approver"}
    mounted = {getattr(r, "path", "") for r in client.app.routes}
    assert {p for _m, p in ROUTE_ROLES} <= mounted


def test_openapi_tag_registered(client):
    doc = client.get("/openapi.json").json()
    names = {t["name"] for t in doc.get("tags", [])}
    assert "agent-runtime" in names
    assert "/api/v1/deployments/{endpoint_slug}/tool-manifest" in doc["paths"]


def test_catalog_and_roles(w):
    r = w.client.get(f"{API}/workspaces/{w.ws}/agent-catalog", headers=w.h("wsviewer"))
    assert r.status_code == 200
    names = {t["name"]: t["risk"] for t in r.json()["tools"]}
    assert names["list_runs"] == "read" and names["comment_on_run"] == "write"
    assert names["rollback_deployment"] == "destructive"
    r = w.client.get(f"{API}/workspaces/{w.ws}/agent-catalog", headers=w.h("outsider"))
    assert r.status_code == 403
    body = {"name": "x", "spec": {"instructions": "hi"}}
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents", json=body, headers=w.h("wsviewer"))
    assert r.status_code == 403
    a = mk_agent(w)
    assert a["latest_version"] == 1 and a["spec"]["limits"]["max_steps"] == 8
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents", json={"name": "helper", "spec": {"instructions": "x"}},
                      headers=w.h("editor"))  # fmt: skip
    assert r.status_code == 409 and code(r) == "agent_name_taken"
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/agents/{a['id']}/runs", json={}, headers=w.h("wsviewer")
    )
    assert r.status_code == 403
    bad = {"name": "y", "spec": {"instructions": "x", "tools": ["nope"]}}
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents", json=bad, headers=w.h("editor"))
    assert r.status_code == 422 and code(r) == "agent_spec_invalid"


def test_versions_are_immutable_and_pinned(w):
    a = mk_agent(w, tools=["list_runs"])
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents/{a['id']}/versions",
                      json={"spec": {"instructions": "v2", "tools": []}, "note": "less"},
                      headers=w.h("editor"))  # fmt: skip
    assert r.status_code == 201 and r.json()["version"] == 2
    vs = w.client.get(
        f"{API}/workspaces/{w.ws}/agents/{a['id']}/versions", headers=w.h("wsviewer")
    ).json()
    assert [v["version"] for v in vs] == [2, 1]
    assert vs[1]["spec"]["tools"] == ["list_runs"]
    script(final("v1 answer"))
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents/{a['id']}/runs", json={"version": 1},
                      headers=w.h("editor"))  # fmt: skip
    assert r.status_code == 202 and r.json()["version"] == 1
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents/{a['id']}/runs", json={"version": 9},
                      headers=w.h("editor"))  # fmt: skip
    assert r.status_code == 404 and code(r) == "agent_version_not_found"


def test_read_only_run_succeeds_with_trace(w):
    a = mk_agent(w, tools=["list_runs", "get_run"])
    port = script(tool("list_runs", limit=5), tool("get_run", run_id=w.run), final({"ok": True}))
    run = start(w, a["id"])
    done = wait(w, run["id"])
    assert done["status"] == "succeeded", done
    assert done["output"] == {"answer": {"ok": True}}
    s = steps(w, run["id"])
    assert [x["kind"] for x in s] == ["llm", "tool", "llm", "tool", "llm"]
    assert s[1]["status"] == "ok" and s[1]["tool"] == "list_runs" and s[1]["risk"] == "read"
    assert s[3]["status"] == "ok", s[3]
    assert s[3]["output"]["id"] == w.run
    assert done["tool_calls"] == 2 and done["write_calls"] == 0 and done["steps"] == 3
    # the tool result reaches the model inside the data fence
    assert "untrusted_tool_output" in port.prompts[1]
    later = w.client.get(f"{API}/workspaces/{w.ws}/agent-runs/{run['id']}/steps?after_seq=3",
                         headers=w.h("admin")).json()  # fmt: skip
    assert [x["seq"] for x in later] == [4, 5]
    tr = w.client.get(
        f"{API}/workspaces/{w.ws}/agent-runs/{run['id']}/trace", headers=w.h("wsviewer")
    ).json()
    kinds = [sp["kind"] for sp in tr["spans"]]
    assert kinds[0] == "agent" and kinds.count("tool") == 2 and kinds.count("llm") == 3
    assert all(sp["trace_id"] == tr["trace_id"] for sp in tr["spans"])
    root = tr["spans"][0]["span_id"]
    assert all(sp["parent_span_id"] == root for sp in tr["spans"][1:])
    # also written to the GenAI traces (on by default)
    from pycaret_server.db import session as sess_mod
    from pycaret_server.genai.models import GenaiTrace

    with sess_mod.session_factory() as db:
        t = db.query(GenaiTrace).filter(GenaiTrace.trace_id == tr["trace_id"]).one_or_none()
        assert t is not None and t.source == "agent" and t.session_id == run["id"]


def test_write_tool_waits_for_approval_then_runs(w):
    a = mk_agent(w, tools=["comment_on_run"])
    script(tool("comment_on_run", run_id=w.run, body="Looks good"), final("posted"))
    run = start(w, a["id"])
    assert wait(w, run["id"])["status"] == "waiting_approval"
    inbox = w.client.get(f"{API}/workspaces/{w.ws}/agent-approvals", headers=w.h("admin")).json()
    assert len(inbox) == 1 and inbox[0]["tool"] == "comment_on_run" and inbox[0]["can_decide"]
    assert inbox[0]["agent_name"] == "helper" and inbox[0]["arguments"]["body"] == "Looks good"
    ap = inbox[0]["id"]
    mine = w.client.get(f"{API}/workspaces/{w.ws}/agent-approvals", headers=w.h("editor")).json()
    assert mine[0]["can_decide"] is False
    url = f"{API}/workspaces/{w.ws}/agent-approvals/{ap}/decision"
    r = w.client.post(url, json={"approve": True}, headers=w.h("editor"))
    assert r.status_code == 403 and code(r) == "agent_approval_forbidden"
    # nothing ran yet
    assert w.client.get(f"{API}/runs/{w.run}/comments", headers=w.h("admin")).json()["total"] == 0
    r = w.client.post(url, json={"approve": True, "reason": "fine"}, headers=w.h("admin"))
    assert r.status_code == 200 and r.json()["state"] == "approved"
    done = wait(w, run["id"], ("succeeded", "failed", "cancelled"))
    assert done["status"] == "succeeded", done
    assert done["write_calls"] == 1
    comments = w.client.get(f"{API}/runs/{w.run}/comments", headers=w.h("admin")).json()
    assert comments["total"] == 1 and comments["items"][0]["body"] == "Looks good"
    # idempotent: same decision again is a no-op, the opposite one is refused
    assert w.client.post(url, json={"approve": True}, headers=w.h("admin")).status_code == 200
    r = w.client.post(url, json={"approve": False}, headers=w.h("admin"))
    assert r.status_code == 409 and code(r) == "agent_approval_closed"
    assert w.client.get(f"{API}/runs/{w.run}/comments", headers=w.h("admin")).json()["total"] == 1


def test_rejected_call_is_shown_to_the_model(w):
    a = mk_agent(w, tools=["comment_on_run"])
    port = script(tool("comment_on_run", run_id=w.run, body="spam"), final("gave up"))
    run = start(w, a["id"])
    wait(w, run["id"])
    ap = w.client.get(f"{API}/workspaces/{w.ws}/agent-approvals", headers=w.h("admin")).json()[0][
        "id"
    ]
    r = w.client.post(f"{API}/workspaces/{w.ws}/agent-approvals/{ap}/decision",
                      json={"approve": False, "reason": "not now"}, headers=w.h("admin"))  # fmt: skip
    assert r.status_code == 200 and r.json()["state"] == "rejected"
    done = wait(w, run["id"], ("succeeded", "failed", "cancelled"))
    assert done["status"] == "succeeded" and done["output"] == {"answer": "gave up"}
    s = steps(w, run["id"])
    assert s[1]["status"] == "rejected" and s[1]["error_code"] == "agent_tool_rejected"
    assert "not now" in port.prompts[-1]
    assert w.client.get(f"{API}/runs/{w.run}/comments", headers=w.h("admin")).json()["total"] == 0


def test_nobody_approves_their_own_run_unless_alone(w):
    a = mk_agent(w, who="admin", tools=["comment_on_run"])
    script(tool("comment_on_run", run_id=w.run, body="x"), final())
    run = start(w, a["id"], who="admin")
    wait(w, run["id"])
    ap = w.client.get(f"{API}/workspaces/{w.ws}/agent-approvals", headers=w.h("admin")).json()[0]
    assert ap["can_decide"] is False
    url = f"{API}/workspaces/{w.ws}/agent-approvals/{ap['id']}/decision"
    r = w.client.post(url, json={"approve": True}, headers=w.h("admin"))
    assert r.status_code == 403 and code(r) == "agent_self_approval"
    r = w.client.post(url, json={"approve": True}, headers=w.h("wsadmin"))
    assert r.status_code == 200
    assert wait(w, run["id"], ("succeeded", "failed"))["status"] == "succeeded"


def test_auto_write_runs_without_approval_and_destructive_always_waits(w):
    a = mk_agent(w, tools=["comment_on_run", "rollback_deployment"], approval={"write": "auto"})
    script(tool("comment_on_run", run_id=w.run, body="auto"),
           tool("rollback_deployment", deployment_id="d", pipeline_id="p"), final())  # fmt: skip
    run = start(w, a["id"])
    assert wait(w, run["id"])["status"] == "waiting_approval"
    s = steps(w, run["id"])
    assert (
        s[1]["status"] == "ok"
        and s[3]["status"] == "awaiting_approval"
        and s[3]["risk"] == "destructive"
    )
    # cancel while waiting: the run ends now, the request is closed
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/agent-runs/{run['id']}/cancel", headers=w.h("editor")
    )
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert r.json()["error_code"] == "agent_cancelled"
    assert (
        w.client.get(f"{API}/workspaces/{w.ws}/agent-approvals", headers=w.h("admin")).json() == []
    )
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/agent-runs/{run['id']}/cancel", headers=w.h("editor")
    )
    assert r.status_code == 409 and code(r) == "agent_run_finished"


def test_policy_denials_reach_the_model(w):
    a = mk_agent(w, tools=["get_run", "list_runs"], deny=["list_*"])
    script(
        tool("get_run"),  # missing run_id
        tool("comment_on_run", run_id=w.run, body="x"),  # not one of its tools
        tool("list_runs"),  # denied by pattern
        final("ok"),
    )
    run = start(w, a["id"])
    done = wait(w, run["id"])
    assert done["status"] == "succeeded", done
    codes = [x["error_code"] for x in steps(w, run["id"]) if x["kind"] == "tool"]
    assert codes == ["agent_tool_args_invalid", "agent_tool_not_allowed", "agent_tool_denied"]
    assert done["tool_calls"] == 0


def test_step_limit_and_output_schema(w):
    a = mk_agent(w, tools=["list_runs"], limits={"max_steps": 2})
    script(tool("list_runs"), tool("list_runs"), tool("list_runs"))
    run = start(w, a["id"])
    done = wait(w, run["id"])
    assert done["status"] == "failed" and done["error_code"] == "agent_limit_steps"
    b = mk_agent(w, name="typed", output_schema={"type": "object", "required": ["score"]})
    script(final("plain text"), final({"score": 1}))
    run = start(w, b["id"])
    done = wait(w, run["id"])
    assert done["status"] == "succeeded" and done["output"] == {"answer": {"score": 1}}
    assert steps(w, run["id"])[0]["error_code"] == "agent_output_invalid"


def test_tool_call_cap(w):
    a = mk_agent(w, tools=["list_runs"], limits={"max_tool_calls": 1})
    script(tool("list_runs"), tool("list_runs"), final())
    run = start(w, a["id"])
    done = wait(w, run["id"])
    assert done["status"] == "failed" and done["error_code"] == "agent_limit_tool_calls"


def test_no_llm_provider_fails_with_a_code(w):
    model_port.set_port_factory(None)
    a = mk_agent(w)
    run = start(w, a["id"])
    done = wait(w, run["id"])
    assert done["status"] == "failed" and done["error_code"] == "agent_no_model"


def test_archived_agent_and_plan_caps(w, monkeypatch):
    a = mk_agent(w)
    r = w.client.patch(f"{API}/workspaces/{w.ws}/agents/{a['id']}", json={"status": "archived"},
                       headers=w.h("editor"))  # fmt: skip
    assert r.status_code == 200
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/agents/{a['id']}/runs", json={}, headers=w.h("editor")
    )
    assert r.status_code == 409 and code(r) == "agent_archived"
    from pycaret_server.agent_runtime import limits

    monkeypatch.setattr(limits, "plan_value", lambda _db, _ws, key: {"max_agents": 1}.get(key))
    r = w.client.post(f"{API}/workspaces/{w.ws}/agents", json={"name": "two", "spec": {"instructions": "x"}},
                      headers=w.h("editor"))  # fmt: skip
    assert r.status_code == 402 and code(r) == "plan_limit"
    monkeypatch.setattr(
        limits, "plan_value", lambda _db, _ws, key: {"max_agent_runs_per_day": 0}.get(key)
    )
    w.client.patch(
        f"{API}/workspaces/{w.ws}/agents/{a['id']}",
        json={"status": "active"},
        headers=w.h("editor"),
    )
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/agents/{a['id']}/runs", json={}, headers=w.h("editor")
    )
    assert r.status_code == 402 and code(r) == "plan_limit"


def test_tool_manifest_route(w):
    r = w.client.get(f"{API}/deployments/no-such-endpoint/tool-manifest", headers=w.h("admin"))
    assert r.status_code == 404 and code(r) == "deployment_not_found"
    a = mk_agent(w, tools=["deployment:no-such-endpoint"])
    assert a["spec"]["tools"] == ["deployment:no-such-endpoint"]
    script(tool("deployment:no-such-endpoint", rows=[{"a": 1}]), final())
    run = start(w, a["id"])
    done = wait(w, run["id"])
    assert done["status"] == "succeeded"
    assert steps(w, run["id"])[1]["error_code"] == "agent_tool_unavailable"
