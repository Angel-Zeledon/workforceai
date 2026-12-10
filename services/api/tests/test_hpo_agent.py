"""Compute agents as optimization workers: claim, ask / report / tell, settle, lost workers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"
SPACE = [{"name": "C", "type": "float", "low": 0.01, "high": 10, "log": True}]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Run, w.run).snapshot = {"task": "classification", "target": "y"}
        db.get(Trial, w.trial).stored_path = "x.pkl"
        db.commit()
    return w


@pytest.fixture(autouse=True)
def _action(monkeypatch):
    from pycaret_server.api import runs as runs_api

    def fake(run, trial, *, action, action_params, db):
        return SimpleNamespace(
            task=SimpleNamespace(value="classification"), target="y", setup_params={}, sklearn_dataset=None,
            data_source_path=None, experiment_id=run.experiment_id,
        )

    monkeypatch.setattr(runs_api, "_build_action_spec_from_trial", fake)


def _agent(w: World) -> tuple[str, str]:
    r = w.client.post(f"{API}/workspaces/{w.ws}/compute-agents", json={"name": "box"}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    h = w.client.post(f"{API}/agent/hello", json={"cpu_count": 4}, headers=_bearer(token))
    assert h.status_code == 200, h.text
    return r.json()["id"], token


def _study(w: World, agent_id: str, **budget) -> dict:
    spec = {
        "space": SPACE,
        "objectives": [{"metric": "Accuracy", "direction": "maximize"}],
        "sampler": {"name": "random", "seed": 1},
        "budget": {"max_trials": 3, "parallelism": 1, **budget},
    }
    r = w.client.post(
        f"{API}/projects/{w.project}/optimization-studies",
        json={"source_trial_id": w.trial, "spec": spec, "agent_id": agent_id},
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    return r.json()


def _claim(w: World, token: str) -> dict:
    r = w.client.post(f"{API}/agent/claim?wait=0", headers=_bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def test_study_on_an_agent_creates_worker_jobs_and_claims_them(world: World) -> None:
    aid, token = _agent(world)
    s = _study(world, aid, parallelism=2)
    assert s["status"] == "running" and s["agent_id"] == aid and "agent_id" not in s["spec"]
    job = _claim(world, token)
    assert job["kind"] == "hpo_worker" and job["study"]["id"] == s["id"] and job["model_id"] == "lr"
    assert job["study"]["spec"]["space"][0]["name"] == "C"
    assert job["payload"]["task"] == "classification" and job["data"] is None
    assert _claim(world, token)["kind"] == "hpo_worker"  # the second slot
    assert world.client.post(f"{API}/agent/claim?wait=0", headers=_bearer(token)).status_code == 204


def test_worker_loop_runs_the_budget_and_the_last_finish_settles(world: World) -> None:
    aid, token = _agent(world)
    s = _study(world, aid)
    job = _claim(world, token)
    base = f"{API}/agent/jobs/{job['job_id']}/hpo"
    h = _bearer(token)
    for i in range(3):
        t = world.client.post(f"{base}/ask", headers=h).json()["trial"]
        assert t["number"] == i and t["worker"].startswith("agent:")
        rep = world.client.post(f"{base}/trials/{t['id']}/report", json={"step": 1, "value": 0.5}, headers=h)
        assert rep.json() == {"should_prune": False}
        done = world.client.post(f"{base}/trials/{t['id']}/tell", json={"values": 0.5 + i / 10}, headers=h)
        assert done.status_code == 200 and done.json()["state"] == "complete"
    end = world.client.post(f"{base}/ask", headers=h).json()
    assert end["trial"] is None and end["stop_reason"] == "max_trials"
    assert world.client.post(f"{base}/finish", json={"reason": end["stop_reason"]}, headers=h).status_code == 200
    got = world.client.get(f"{API}/optimization-studies/{s['id']}", headers=world.h("admin")).json()
    assert got["status"] == "completed" and got["best"]["value"] == pytest.approx(0.7)


def test_a_worker_cannot_touch_another_study_or_agent(world: World) -> None:
    aid, token = _agent(world)
    s1, s2 = _study(world, aid), _study(world, aid)
    j1 = _claim(world, token)
    j2 = _claim(world, token)
    h = _bearer(token)
    t = world.client.post(f"{API}/agent/jobs/{j1['job_id']}/hpo/ask", headers=h).json()["trial"]
    assert j1["study"]["id"] != j2["study"]["id"] and {s1["id"], s2["id"]} == {j1["study"]["id"], j2["study"]["id"]}
    cross = world.client.post(
        f"{API}/agent/jobs/{j2['job_id']}/hpo/trials/{t['id']}/tell", json={"values": 1.0}, headers=h
    )
    assert cross.status_code == 404
    other = world.client.post(f"{API}/workspaces/{world.ws}/compute-agents", json={"name": "b"}, headers=world.h("admin")).json()
    world.client.post(f"{API}/agent/hello", json={"cpu_count": 1}, headers=_bearer(other["token"]))
    assert world.client.post(
        f"{API}/agent/jobs/{j1['job_id']}/hpo/ask", headers=_bearer(other["token"])
    ).status_code == 404


def test_cancel_reaches_the_worker_through_the_heartbeat(world: World) -> None:
    aid, token = _agent(world)
    s = _study(world, aid)
    job = _claim(world, token)
    h = _bearer(token)
    beat = world.client.post(f"{API}/agent/jobs/{job['job_id']}/heartbeat", json={}, headers=h).json()
    assert beat["cancel"] is False
    world.client.post(f"{API}/optimization-studies/{s['id']}/cancel", headers=world.h("admin"))
    beat = world.client.post(f"{API}/agent/jobs/{job['job_id']}/heartbeat", json={}, headers=h).json()
    assert beat["cancel"] is True
    assert world.client.post(f"{API}/agent/jobs/{job['job_id']}/hpo/ask", headers=h).json()["trial"] is None


def test_lost_agent_fails_the_study(world: World) -> None:
    from pycaret_server.agents import hpo_service
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod

    aid, token = _agent(world)
    s = _study(world, aid)
    job = _claim(world, token)
    with sess_mod.session_factory() as db:
        j = db.get(Job, job["job_id"])
        j.heartbeat_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        assert hpo_service.sweep(db) == 1
    got = world.client.get(f"{API}/optimization-studies/{s['id']}", headers=world.h("admin")).json()
    assert got["status"] == "failed" and got["error_code"] == "hpo_worker_lost"


def test_agent_study_needs_a_model_and_a_usable_agent(world: World) -> None:
    aid, _token = _agent(world)
    r = world.client.post(
        f"{API}/projects/{world.project}/optimization-studies",
        json={"spec": {"space": SPACE, "objectives": [{"metric": "m"}]}, "agent_id": aid},
        headers=world.h("admin"),
    )
    assert r.json()["detail"]["code"] == "hpo_agent_needs_model"
    r = world.client.post(
        f"{API}/projects/{world.project}/optimization-studies",
        json={"source_trial_id": world.trial, "spec": {"space": SPACE}, "agent_id": "nope"},
        headers=world.h("admin"),
    )
    assert r.status_code == 404


def test_process_hpo_job_drives_the_loop_with_prune_and_failure(world: World, monkeypatch) -> None:
    from pycaret.core.hpo.tabular import TrialPruned

    from pycaret_server.agents import hpo_worker

    aid, token = _agent(world)
    s = _study(world, aid, max_trials=4)
    job = _claim(world, token)

    class Out:
        def __init__(self, v):
            self.values, self.metrics = [v], {}

    def objective(params, report):
        n = objective.n = getattr(objective, "n", 0) + 1
        if n == 2:
            raise TrialPruned
        if n == 3:
            raise ValueError("boom")
        return Out(0.6)

    monkeypatch.setattr(hpo_worker, "build_objective", lambda j, f: objective)

    class Proxy:
        def call(self, method, path, **kw):
            return world.client.request(method, path, headers=_bearer(token), **kw)

    assert hpo_worker.process_hpo_job(Proxy(), job, heartbeat_interval=60) == "succeeded"
    got = world.client.get(f"{API}/optimization-studies/{s['id']}", headers=world.h("admin")).json()
    assert got["status"] == "completed"
    assert (got["counts"]["complete"], got["counts"]["pruned"], got["counts"]["fail"]) == (2, 1, 1)
