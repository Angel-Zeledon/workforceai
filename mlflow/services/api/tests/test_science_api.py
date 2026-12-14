"""Science over HTTP: catalog, runs and history, tracking save, sweeps (local + agents), reports, roles, caps."""

from __future__ import annotations

import time

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_compute_agents import _bearer, _hello, _new_agent

API = "/api/v1"
SCI = API + "/workspaces/{ws}/science"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _tool():
    """A cheap tool with a runnable example and one numeric parameter (for sweeps)."""
    from pycaret_server.science import catalog

    for tid in ("cas.evaluate", "units.convert", "numeric.integrate_numeric", "stats.describe"):
        t = catalog.get(tid)
        if t is not None:
            return t
    return catalog.all_tools()[0]


def _numeric_param(tool) -> str:
    for p in tool.params:
        if p.kind in ("number", "integer") and isinstance(tool.example.get(p.name), (int, float)):
            return p.name
    raise AssertionError(f"{tool.id} has no numeric example parameter")


def _run(w: World, who="admin", **extra):
    t = _tool()
    return w.client.post(SCI.format(ws=w.ws) + "/run", json={"tool": t.id, "params": t.example, **extra}, headers=w.h(who))


def test_catalog_lists_every_area_with_bilingual_help(world):
    r = world.client.get(f"{API}/science/catalog", headers=world.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [a["id"] for a in body["areas"]] == ["stats", "cas", "numeric", "units", "doe", "chem", "signal", "fitting", "labio"]
    assert set(body["optional"]) == {"rdkit", "pint"}
    ids = [t["id"] for t in body["tools"]]
    assert len(ids) == len(set(ids)) and len(ids) >= 40
    for t in body["tools"]:
        assert t["title"]["en"] and t["title"]["es"] and t["summary"]["en"] and t["summary"]["es"]
        for p in t["params"]:
            assert p["label"]["es"] and 0 < len(p["help"]["en"]) <= 320 and 0 < len(p["help"]["es"]) <= 320


def test_run_is_stored_listed_renamed_and_deleted(world):
    r = _run(world, name="first")
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "succeeded" and run["result"]["blocks"] and run["name"] == "first"
    base = SCI.format(ws=world.ws) + "/runs"
    items = world.client.get(base, headers=world.h("viewer")).json()
    assert items["total"] == 1 and "result" not in items["items"][0]
    assert world.client.get(f"{base}/{run['id']}", headers=world.h("viewer")).json()["result"]["blocks"]
    assert world.client.get(base + "?tool=nope", headers=world.h("viewer")).json()["total"] == 0
    assert world.client.patch(f"{base}/{run['id']}", json={"name": "second"}, headers=world.h("admin")).json()["name"] == "second"
    assert world.client.delete(f"{base}/{run['id']}", headers=world.h("admin")).status_code == 204
    assert world.client.get(f"{base}/{run['id']}", headers=world.h("admin")).json()["code"] == "science_not_found"


def test_readers_cannot_run_but_can_read(world):
    assert _run(world, "wsviewer").status_code == 403
    assert world.client.get(f"{API}/science/catalog", headers=world.h("wsviewer")).status_code == 200
    assert world.client.get(SCI.format(ws=world.ws) + "/runs", headers=world.h("wsviewer")).status_code == 200


def test_errors_are_coded_and_bilingual(world):
    r = world.client.post(SCI.format(ws=world.ws) + "/run", json={"tool": "stats.nope", "params": {}}, headers=world.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "science_tool_not_found"
    t = _tool()
    r = world.client.post(SCI.format(ws=world.ws) + "/run", json={"tool": t.id, "params": {}}, headers=world.h("admin"))
    assert r.status_code in (404, 422)
    body = r.json()
    assert body["code"].startswith("science_") and body["params"]["detail"] and body["params"]["detail_es"]


def test_other_workspace_cannot_see_runs(world):
    run = _run(world).json()
    other = world.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=world.h("admin")).json()["id"]
    r = world.client.get(SCI.format(ws=other) + f"/runs/{run['id']}", headers=world.h("admin"))
    assert r.status_code == 404


def test_limits_and_track_to_project(world):
    lim = world.client.get(SCI.format(ws=world.ws) + "/limits", headers=world.h("viewer")).json()
    assert lim["seconds"] >= 1 and lim["sweep_points_ceiling"] >= lim["sweep_points"] and lim["saved_reports_used"] == 0
    run = _run(world).json()
    r = world.client.post(SCI.format(ws=world.ws) + f"/runs/{run['id']}/track", json={"project_id": world.project}, headers=world.h("admin"))
    assert r.status_code == 200, r.text
    tr = world.client.get(f"{API}/tracking/runs/{r.json()['tracking_run_id']}", headers=world.h("admin")).json()
    assert {f["name"] for f in tr["files"]} >= {"result.json", "result.tex"}
    assert tr["tags"]["science.tool"] == run["tool"]
    assert world.client.get(SCI.format(ws=world.ws) + f"/runs/{run['id']}", headers=world.h("admin")).json()["tracking_run_id"]


def test_reports_roundtrip_export_and_cap(world, monkeypatch):
    run = _run(world).json()
    base = SCI.format(ws=world.ws) + "/reports"
    blocks = [{"type": "heading", "text": "H"}, {"type": "text", "text": "x $a^2$"}, {"type": "equation", "latex": "E=mc^2"}, {"type": "run", "run_id": run["id"]}]
    r = world.client.post(base, json={"name": "Rep", "blocks": blocks}, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert world.client.get(base, headers=world.h("viewer")).json()["items"][0]["blocks_count"] == 4
    for fmt, needle in (("md", "# Rep"), ("tex", "\\begin{document}"), ("html", "<math")):
        e = world.client.get(f"{base}/{rid}/export?format={fmt}&lang=es", headers=world.h("viewer"))
        assert e.status_code == 200 and needle in e.text and "attachment" in e.headers["content-disposition"]
    assert world.client.get(f"{base}/{rid}/export?format=pdf", headers=world.h("viewer")).json()["code"] == "science_export_format"
    bad = world.client.post(base, json={"name": "x", "blocks": [{"type": "bogus"}]}, headers=world.h("admin"))
    assert bad.status_code == 422
    assert "<mfrac" in world.client.post(SCI.format(ws=world.ws) + "/latex", json={"latex": r"\frac{1}{2}"}, headers=world.h("admin")).json()["mathml"]
    monkeypatch.setenv("PYCARET_SCIENCE_REPORTS_CEILING", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    capped = world.client.post(base, json={"name": "Rep2", "blocks": []}, headers=world.h("admin"))
    assert capped.status_code == 422 and capped.json()["code"] == "science_cap_reached"
    assert world.client.delete(f"{base}/{rid}", headers=world.h("admin")).status_code == 204


def _sweep_body(backend="local"):
    t = _tool()
    name = _numeric_param(t)
    base = dict(t.example)
    v = float(base[name])
    return {"name": "s", "tool": t.id, "base_params": base, "backend": backend, "method": "grid",
            "axes": [{"param": name, "mode": "values", "values": [v, v * 2 if v else 1.0, v * 3 if v else 2.0]}]}


def _wait(w, sid, who="admin", timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        s = w.client.get(SCI.format(ws=w.ws) + f"/sweeps/{sid}", headers=w.h(who)).json()
        if s["status"] in ("succeeded", "failed", "cancelled"):
            return s
        time.sleep(0.5)
    raise AssertionError("sweep did not finish")


def test_local_sweep_runs_every_point(world):
    r = world.client.post(SCI.format(ws=world.ws) + "/sweeps", json=_sweep_body(), headers=world.h("admin"))
    assert r.status_code == 201, r.text
    s = _wait(world, r.json()["id"])
    assert s["total"] == 3 and s["done"] + s["failed"] == 3 and len(s["points"]) == 3
    assert s["status"] in ("succeeded", "failed")
    listing = world.client.get(SCI.format(ws=world.ws) + "/sweeps", headers=world.h("viewer")).json()
    assert listing["total"] == 1
    t = world.client.post(SCI.format(ws=world.ws) + f"/sweeps/{s['id']}/track", json={"project_id": world.project}, headers=world.h("admin"))
    assert t.status_code == 200, t.text
    assert world.client.delete(SCI.format(ws=world.ws) + f"/sweeps/{s['id']}", headers=world.h("admin")).status_code == 204


def test_sweep_cap_and_invalid_axes(world, monkeypatch):
    monkeypatch.setenv("PYCARET_SCIENCE_SWEEP_POINTS_CEILING", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = world.client.post(SCI.format(ws=world.ws) + "/sweeps", json=_sweep_body(), headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "science_cap_reached"
    body = _sweep_body()
    body["axes"] = [{"param": "no_such_param", "mode": "values", "values": [1]}]
    r2 = world.client.post(SCI.format(ws=world.ws) + "/sweeps", json=body, headers=world.h("admin"))
    assert r2.json()["code"] == "science_sweep_invalid"


def test_agent_sweep_is_leased_run_and_reported(world):
    agent = _new_agent(world, "sci")
    h = _bearer(agent["token"])
    _hello(world, agent["token"], cpu_count=4, frameworks={"science_v1": True})
    r = world.client.post(SCI.format(ws=world.ws) + "/sweeps", json=_sweep_body("agents"), headers=world.h("admin"))
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    from pycaret_server.science.runner import run_tool

    seen = 0
    while True:
        c = world.client.post(f"{API}/agent/science/claim", headers=h)
        if c.status_code == 204:
            break
        assert c.status_code == 200, c.text
        task = c.json()
        assert task["tool"] == _tool().id and task["params"]
        res = run_tool(task["tool"], task["params"], seconds=30)
        assert world.client.post(f"{API}/agent/science/tasks/{task['task_id']}/heartbeat", headers=h).json() == {"cancel": False}
        ok = world.client.post(f"{API}/agent/science/tasks/{task['task_id']}/result", json={"metrics": res["metrics"]}, headers=h)
        assert ok.status_code == 200, ok.text
        seen += 1
    assert seen == 3
    s = world.client.get(SCI.format(ws=world.ws) + f"/sweeps/{sid}", headers=world.h("admin")).json()
    assert s["status"] == "succeeded" and s["done"] == 3


def test_agent_without_science_capability_is_refused(world):
    agent = _new_agent(world, "old")
    _hello(world, agent["token"], cpu_count=2)
    r = world.client.post(f"{API}/agent/science/claim", headers=_bearer(agent["token"]))
    assert r.status_code == 409


def test_cancelled_sweep_stops_agents(world):
    agent = _new_agent(world, "sci2")
    h = _bearer(agent["token"])
    _hello(world, agent["token"], cpu_count=4, frameworks={"science_v1": True})
    sid = world.client.post(SCI.format(ws=world.ws) + "/sweeps", json=_sweep_body("agents"), headers=world.h("admin")).json()["id"]
    assert world.client.post(SCI.format(ws=world.ws) + f"/sweeps/{sid}/cancel", headers=world.h("admin")).json()["status"] == "cancelled"
    assert world.client.post(f"{API}/agent/science/claim", headers=h).status_code == 204
