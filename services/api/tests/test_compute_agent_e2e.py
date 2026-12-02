"""End to end: a real agent loop, in process, trains a small model through the API.

The agent talks to the app through the Starlette ``TestClient`` (an ``httpx``
client), so every byte goes through the real routes, signed URLs and auth. The
server never trains: it only dispatches, stores and ranks.
"""

from __future__ import annotations

import io
import threading
import time

import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled

API = "/api/v1"
CSV = "x1,x2,y\n" + "\n".join(f"{(i * 7) % 11},{(i * 3) % 5},{1 if (i * 7) % 11 > 5 else 0}" for i in range(80)) + "\n"


@pytest.fixture(autouse=True)
def _fresh_onnx_pool():
    yield
    from pycaret_server.agents import service

    service.reset_onnx_pool()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _agent(w: World) -> dict:
    return w.client.post(
        f"{API}/workspaces/{w.ws}/compute-agents", json={"name": "laptop"}, headers=w.h("admin")
    ).json()


def _dataset(w: World) -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        data={"name": "d"},
        files={"file": ("d.csv", io.BytesIO(CSV.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _run(w: World, agent: dict, ds: str, **body) -> dict:
    r = w.client.post(
        f"{API}/experiments/{w.experiment}/runs",
        json={"data_source_id": ds, "target": "y", "compute_agent_id": agent["id"], **body},
        headers=w.h("admin"),
    )
    assert r.status_code == 202, r.text
    return r.json()


def _drain(w: World, agent: dict, jobs: int) -> None:
    from pycaret_server.agents.client import run_agent

    for _ in range(jobs):
        code = run_agent(
            "http://testserver", agent["token"], http=w.client, once=True, wait_seconds=0,
            heartbeat_interval=60,
        )
        assert code == 0


def test_a_real_agent_trains_a_run_that_looks_like_a_hosted_one(world: World) -> None:
    a = _agent(world)
    # the agent says hello (hardware), so the run may target it
    from pycaret_server.agents.client import collect_info

    assert world.client.post(f"{API}/agent/hello", json=collect_info(), headers={"Authorization": f"Bearer {a['token']}"}).status_code == 200
    ds = _dataset(world)
    run = _run(world, a, ds, plan="compare", plan_params={"include_models": ["lr", "dt"], "fold": 2})
    n_jobs = len(world.client.get(f"{API}/runs/{run['id']}/trials", headers=world.h("admin")).json()["items"])
    assert n_jobs >= 2
    assert world.client.get(f"{API}/runs/{run['id']}", headers=world.h("admin")).json()["status"] in ("queued", "running")

    _drain(world, a, n_jobs)

    deadline = time.time() + scaled(30)
    while time.time() < deadline:
        r = world.client.get(f"{API}/runs/{run['id']}", headers=world.h("admin")).json()
        if r["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.3)
    assert r["status"] == "succeeded", r
    trials = world.client.get(f"{API}/runs/{run['id']}/trials", headers=world.h("admin")).json()["items"]
    ok = [t for t in trials if t["status"] == "succeeded"]
    assert len(ok) == n_jobs
    ranked = [t for t in ok if not t.get("is_baseline")]
    assert ranked and all(t["metrics"] for t in ranked)
    assert any(t.get("rank") for t in ranked) and r["leaderboard"]
    # trained on the agent; the server holds no model it could load
    from pycaret_server.db import AgentArtifact, Event, Job, Trial

    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        rows = db.query(Trial).filter(Trial.run_id == run["id"]).all()
        assert {t.origin for t in rows} == {"agent"} and all(t.stored_path is None for t in rows)
        assert all(t.params["_agent"]["name"] == "laptop" for t in rows)
        assert {j.status for j in db.query(Job).filter(Job.run_id == run["id"]).all()} == {"succeeded"}
        models = db.query(AgentArtifact).filter(AgentArtifact.kind == "model").all()
        assert len(models) == n_jobs and {m.status for m in models} == {"quarantined"}
        assert db.query(Event).filter(Event.run_id == run["id"]).count() > 0
    # and the server refuses to open them
    best = ranked[0]["id"]
    r = world.client.post(
        f"{API}/runs/{run['id']}/trials/{best}/predict", json={"rows": [{"x1": 1, "x2": 2}]}, headers=world.h("admin")
    )
    assert r.status_code == 409 and r.json()["code"] == "agent_model_not_loadable"
    # the explanation the agent computed is on the trial, like a hosted one
    detail = world.client.get(f"{API}/runs/{run['id']}/trials/{best}", headers=world.h("admin")).json()
    assert detail["metrics"] and detail["status"] == "succeeded"


def test_a_failing_training_comes_back_as_a_failed_trial(world: World, monkeypatch) -> None:
    def boom(*a, **k):
        raise RuntimeError("the GPU caught fire")

    monkeypatch.setattr("pycaret_server.agents.runner.train_job", boom)
    a = _agent(world)
    from pycaret_server.agents.client import collect_info

    world.client.post(f"{API}/agent/hello", json=collect_info(), headers={"Authorization": f"Bearer {a['token']}"})
    ds = _dataset(world)
    run = _run(world, a, ds, plan="create", model_id="lr")
    _drain(world, a, 1)
    r = world.client.get(f"{API}/runs/{run['id']}", headers=world.h("admin")).json()
    assert r["status"] == "failed"
    # the run shows a fixed sentence; the agent's own words stay on the trial page only
    assert "caught fire" not in (r["error"] or "")
    trials = world.client.get(f"{API}/runs/{run['id']}/trials", headers=world.h("admin")).json()["items"]
    assert trials[0]["status"] == "failed"


def test_the_agent_stops_when_its_token_is_revoked(world: World) -> None:
    from pycaret_server.agents.client import run_agent

    a = _agent(world)
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin"))
    assert run_agent("http://testserver", a["token"], http=world.client, once=True) == 2


def test_the_agent_loop_survives_a_flaky_network_and_stops_on_request() -> None:
    from pycaret_server.agents.client import run_agent

    class Down:
        def request(self, *a, **k):
            raise ConnectionError("no route")

    stop = threading.Event()
    slept: list[float] = []

    def sleeper(s: float) -> None:
        slept.append(s)
        if len(slept) >= 3:
            stop.set()

    assert run_agent("http://x", "mlfa_t", http=Down(), stop=stop, sleep=sleeper) == 0
    assert slept == [1.0, 2.0, 4.0]  # backs off, then stops when asked
