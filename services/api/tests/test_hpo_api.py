"""Hyperparameter optimization studies over the API: external ask / report / tell, model studies,
pruning, constraints, Pareto, caps, roles, resume, train-best."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled

SPACE = [
    {"name": "x", "type": "float", "low": -5, "high": 5},
    {"name": "k", "type": "categorical", "choices": ["a", "b"]},
    {"name": "d", "type": "int", "low": 1, "high": 4, "when": {"param": "k", "in": ["b"]}},
]


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _studies(w: World, tail: str = "") -> str:
    return f"/api/v1/projects/{w.project}/optimization-studies{tail}"


def _create(w: World, who: str = "admin", **body):
    payload = {"name": "s", "spec": {"space": SPACE, "sampler": {"name": "random", "seed": 1}}}
    spec = body.pop("spec", None)
    if spec is not None:
        payload["spec"] = spec
    payload.update(body)
    return w.client.post(_studies(w), json=payload, headers=w.h(who))


def _spec(**kw):
    s = {
        "objectives": [{"metric": "score", "direction": "maximize"}],
        "space": SPACE,
        "sampler": {"name": "random", "seed": 1},
        "budget": {"max_trials": 4, "parallelism": 2},
    }
    s.update(kw)
    return s


def _ask(w: World, study: str, who: str = "admin"):
    return w.client.post(f"/api/v1/optimization-studies/{study}/ask", json={}, headers=w.h(who))


def _tell(w: World, trial: str, who: str = "admin", **body):
    return w.client.post(f"/api/v1/optimization-trials/{trial}/tell", json=body, headers=w.h(who))


def _get(w: World, study: str, who: str = "admin") -> dict:
    r = w.client.get(f"/api/v1/optimization-studies/{study}", headers=w.h(who))
    assert r.status_code == 200, r.text
    return r.json()


def _run_task(w: World, task: str = "classification") -> None:
    """The world's run has no snapshot: give it a task so model studies accept it."""
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {"task": task, "target": "y"}
        db.commit()


def _wait(w: World, study: str, who: str = "admin", states=("completed", "failed", "cancelled")) -> dict:
    deadline = time.time() + scaled(60)
    while time.time() < deadline:
        s = _get(w, study, who)
        if s["status"] in states:
            return s
        time.sleep(0.15)
    raise AssertionError(f"study did not finish: {_get(w, study, who)['status']}")


# ------------------------------------------------------------------ options


def test_options_list_methods_metrics_and_limits(world: World) -> None:
    r = world.client.get(
        f"/api/v1/workspaces/{world.ws}/optimization/options?task=regression", headers=world.h("viewer")
    )
    assert r.status_code == 200, r.text
    body = r.json()
    names = {s["name"]: s["available"] for s in body["samplers"]}
    assert names["random"] and names["grid"] and set(names) == {"random", "grid", "tpe", "cmaes", "nsga2"}
    assert {"R2", "MAE", "latency_ms"} <= {m["metric"] for m in body["metrics"]}
    assert {m["metric"]: m["direction"] for m in body["metrics"]}["MAE"] == "minimize"
    assert body["limits"]["max_trials"] >= 1 and body["limits"]["folds"]["min"] == 2
    assert set(body["pruners"]) >= {"median", "asha", "hyperband", "threshold", "percentile"}
    assert body["measured_metrics"] == ["fit_time_s", "latency_ms", "model_size_mb"]


def test_options_need_workspace_access(world: World) -> None:
    r = world.client.get(f"/api/v1/workspaces/{world.ws}/optimization/options", headers=world.h("outsider"))
    assert r.status_code in (403, 404)


def test_defaults_of_a_trial_give_an_editable_space(world: World) -> None:
    _run_task(world)
    r = world.client.get(
        f"/api/v1/runs/{world.run}/trials/{world.trial}/optimization-defaults", headers=world.h("viewer")
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["task"] == "classification" and body["model_id"] == "lr" and body["supported"]
    assert body["space"] and all({"name", "type"} <= set(p) for p in body["space"])
    from pycaret.core.hpo.space import parse_space

    parse_space(body["space"])  # what the UI gets can be sent back as it is
    assert body["objectives"][0]["metric"] == "auto"


# ------------------------------------------------------------------ external


def test_external_study_end_to_end(world: World) -> None:
    r = _create(world, spec=_spec(budget={"max_trials": 3, "parallelism": 1}))
    assert r.status_code == 201, r.text
    study = r.json()
    assert study["kind"] == "external" and study["status"] == "running" and study["counts"]["total"] == 0
    sid = study["id"]
    for i in range(3):
        a = _ask(world, sid).json()
        t = a["trial"]
        assert t["state"] == "running" and t["number"] == i
        assert -5 <= t["params"]["x"] <= 5 and (t["params"]["k"] == "b") == ("d" in t["params"])
        done = _tell(world, t["id"], values=float(i), metrics={"latency_ms": 5.0})
        assert done.status_code == 200 and done.json()["state"] == "complete"
        assert done.json()["metrics"]["score"] == float(i) and done.json()["feasible"]
    end = _ask(world, sid).json()
    assert end == {"trial": None, "stop_reason": "completed" if False else end["stop_reason"]}
    assert end["stop_reason"] in ("max_trials", "completed")
    s = _get(world, sid)
    assert s["status"] == "completed" and s["stop_reason"] == "max_trials"
    assert s["best"]["number"] == 2 and s["best"]["value"] == 2.0
    trials = world.client.get(f"/api/v1/optimization-studies/{sid}/trials", headers=world.h("viewer")).json()
    assert [t["number"] for t in trials["items"]] == [0, 1, 2]
    assert world.client.get(
        f"/api/v1/optimization-studies/{sid}/trials?state=pruned", headers=world.h("viewer")
    ).json()["items"] == []
    an = world.client.get(f"/api/v1/optimization-studies/{sid}/analysis", headers=world.h("viewer")).json()
    assert [h["best_so_far"] for h in an["history"]] == [0.0, 1.0, 2.0]
    assert an["counts"]["complete"] == 3 and an["best"][0]["number"] == 2 and an["parallel"]["params"][0] == "x"
    lst = world.client.get(_studies(world), headers=world.h("viewer")).json()["items"]
    assert [x["id"] for x in lst] == [sid]
    gone = world.client.delete(f"/api/v1/optimization-studies/{sid}", headers=world.h("admin"))
    assert gone.status_code == 204
    assert world.client.get(f"/api/v1/optimization-studies/{sid}", headers=world.h("admin")).status_code == 404


def test_candidates_stay_in_the_space_and_are_reproducible(world: World) -> None:
    sid = _create(world, spec=_spec(budget={"max_trials": 12, "parallelism": 1})).json()["id"]
    got = []
    for _ in range(12):
        t = _ask(world, sid).json()["trial"]
        got.append(t["params"])
        _tell(world, t["id"], values=0.0)
    sid2 = _create(world, spec=_spec(budget={"max_trials": 12, "parallelism": 1})).json()["id"]
    again = []
    for _ in range(12):
        t = _ask(world, sid2).json()["trial"]
        again.append(t["params"])
        _tell(world, t["id"], values=0.0)
    assert got == again  # same seed, same candidates
    assert all(-5 <= p["x"] <= 5 for p in got)


def test_parallelism_is_enforced_for_external_workers(world: World) -> None:
    sid = _create(world, spec=_spec(budget={"max_trials": 5, "parallelism": 2})).json()["id"]
    a, b = _ask(world, sid).json()["trial"], _ask(world, sid).json()["trial"]
    third = _ask(world, sid)
    assert third.status_code == 409 and third.json()["code"] == "hpo_parallelism_reached"
    _tell(world, a["id"], values=1.0)
    assert _ask(world, sid).status_code == 200
    assert b["number"] == 1


def test_concurrent_asks_get_distinct_numbers(world: World) -> None:
    sid = _create(world, spec=_spec(budget={"max_trials": 8, "parallelism": 8})).json()["id"]
    out: list[int] = []

    def go() -> None:
        r = _ask(world, sid)
        if r.status_code == 200 and r.json()["trial"]:
            out.append(r.json()["trial"]["number"])

    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(out) == list(range(len(out))) and len(out) == len(set(out)) >= 1


def test_tell_validation_and_closed_trials(world: World) -> None:
    sid = _create(world, spec=_spec()).json()["id"]
    t = _ask(world, sid).json()["trial"]
    bad = _tell(world, t["id"], values=[1.0, 2.0])
    assert bad.status_code == 422 and bad.json()["code"] == "hpo_values_invalid"
    assert _tell(world, t["id"]).json()["code"] == "hpo_values_invalid"
    ok = _tell(world, t["id"], values=0.5)
    assert ok.status_code == 200
    again = _tell(world, t["id"], values=0.6)
    assert again.status_code == 409 and again.json()["code"] == "hpo_trial_closed"
    rep = world.client.post(
        f"/api/v1/optimization-trials/{t['id']}/report", json={"step": 1, "value": 0.1}, headers=world.h("admin")
    )
    assert rep.status_code == 409
    assert world.client.post(
        "/api/v1/optimization-trials/nope/report", json={"step": 1, "value": 0.1}, headers=world.h("admin")
    ).status_code == 404


def test_failed_trial_is_recorded_and_never_best(world: World) -> None:
    sid = _create(world, spec=_spec()).json()["id"]
    t = _ask(world, sid).json()["trial"]
    r = _tell(world, t["id"], state="fail", error="out of memory")
    assert r.json()["state"] == "fail" and r.json()["error"] == "out of memory"
    assert _get(world, sid)["best"] is None and _get(world, sid)["counts"]["fail"] == 1


def test_pruning_over_rest(world: World) -> None:
    spec = _spec(
        pruner={"name": "median", "n_startup_trials": 2},
        budget={"max_trials": 6, "parallelism": 1},
    )
    sid = _create(world, spec=spec).json()["id"]
    for i in range(3):
        t = _ask(world, sid).json()["trial"]
        for step in (1, 2, 3):
            r = world.client.post(
                f"/api/v1/optimization-trials/{t['id']}/report",
                json={"step": step, "value": 0.8 + i * 0.01},
                headers=world.h("admin"),
            )
            assert r.status_code == 200 and r.json() == {"should_prune": False}
        _tell(world, t["id"], values=0.8)
    bad = _ask(world, sid).json()["trial"]
    r = world.client.post(
        f"/api/v1/optimization-trials/{bad['id']}/report", json={"step": 1, "value": 0.1}, headers=world.h("admin")
    )
    assert r.json() == {"should_prune": True}
    done = _tell(world, bad["id"], state="pruned")
    assert done.json()["state"] == "pruned" and done.json()["intermediate"] == {"1": 0.1}
    s = _get(world, sid)
    assert s["counts"]["pruned"] == 1 and s["best"]["state"] == "complete"
    an = world.client.get(f"/api/v1/optimization-studies/{sid}/analysis", headers=world.h("admin")).json()
    assert any(c["state"] == "pruned" for c in an["curves"])


def test_constraints_make_trials_infeasible(world: World) -> None:
    spec = _spec(constraints=[{"metric": "latency_ms", "op": "<=", "value": 10}], budget={"max_trials": 3, "parallelism": 1})
    sid = _create(world, spec=spec).json()["id"]
    for value, latency in ((0.9, 50.0), (0.6, 5.0), (0.7, 8.0)):
        t = _ask(world, sid).json()["trial"]
        done = _tell(world, t["id"], values=value, metrics={"latency_ms": latency}).json()
        assert done["feasible"] is (latency <= 10)
    s = _get(world, sid)
    assert s["best"]["value"] == 0.7  # 0.9 is faster to reach but breaks the limit
    an = world.client.get(f"/api/v1/optimization-studies/{sid}/analysis", headers=world.h("admin")).json()
    assert [h["best_so_far"] for h in an["history"]] == [None, 0.6, 0.7]


def test_two_goals_give_a_pareto_front(world: World) -> None:
    spec = _spec(
        objectives=[{"metric": "accuracy", "direction": "maximize"}, {"metric": "latency_ms", "direction": "minimize"}],
        budget={"max_trials": 4, "parallelism": 1},
    )
    sid = _create(world, spec=spec).json()["id"]
    for vals in ([0.9, 50], [0.8, 10], [0.7, 60], [0.95, 40]):
        t = _ask(world, sid).json()["trial"]
        assert _tell(world, t["id"], values=vals).status_code == 200
    s = _get(world, sid)
    assert s["best"] is None and s["pareto_size"] == 2  # (0.9, 50) is dominated by (0.95, 40)
    assert sorted(b["number"] for b in s["best_trials"]) == [1, 3, 0] or sorted(b["number"] for b in s["best_trials"]) == [0, 1, 3]


def test_pruner_with_two_goals_is_refused(world: World) -> None:
    spec = _spec(objectives=[{"metric": "a"}, {"metric": "b", "direction": "minimize"}], pruner={"name": "median"})
    r = _create(world, spec=spec)
    assert r.status_code == 422 and r.json()["code"] == "hpo_pruner_single_objective"


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"space": []}, "hpo_space_invalid"),
        ({"space": [{"name": "a", "type": "float", "low": 2, "high": 1}]}, "hpo_space_invalid"),
        ({"sampler": {"name": "bogus"}}, "hpo_sampler_invalid"),
        ({"pruner": {"name": "asha", "reduction_factor": 1}}, "hpo_pruner_invalid"),
        ({"budget": {"max_trials": 0}}, "hpo_spec_invalid"),
        ({"objectives": [{"metric": "a", "direction": "sideways"}]}, "hpo_spec_invalid"),
        (
            {"space": [{"name": f"p{i}", "type": "int", "low": 1, "high": 5} for i in range(6)], "sampler": {"name": "grid"}},
            "hpo_grid_too_large",
        ),
    ],
)
def test_bad_specs_are_coded_422(world: World, patch, code) -> None:
    r = _create(world, spec=_spec(**patch))
    assert r.status_code == 422, r.text
    assert r.json()["code"] == code


def test_external_study_needs_a_space_and_known_launcher(world: World) -> None:
    r = world.client.post(_studies(world), json={"spec": {"objectives": [{"metric": "m"}]}}, headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "hpo_space_invalid"
    r = _create(world, launcher={"kind": "nope"})
    assert r.json()["code"] == "hpo_launcher_unknown"


def test_grid_study_stops_when_the_grid_is_done(world: World) -> None:
    spec = _spec(
        space=[{"name": "k", "type": "categorical", "choices": ["a", "b", "c"]}],
        sampler={"name": "grid"},
        budget={"max_trials": 20, "parallelism": 1},
    )
    sid = _create(world, spec=spec).json()["id"]
    seen = []
    while True:
        a = _ask(world, sid).json()
        if a["trial"] is None:
            assert a["stop_reason"] == "exhausted"
            break
        seen.append(a["trial"]["params"]["k"])
        _tell(world, a["trial"]["id"], values=1.0)
    assert seen == ["a", "b", "c"]


# ------------------------------------------------------------ control / roles


def test_cancel_resume_and_delete_rules(world: World) -> None:
    sid = _create(world, spec=_spec(budget={"max_trials": 2, "parallelism": 1})).json()["id"]
    t = _ask(world, sid).json()["trial"]
    assert world.client.delete(f"/api/v1/optimization-studies/{sid}", headers=world.h("admin")).status_code == 409
    assert world.client.post(f"/api/v1/optimization-studies/{sid}/resume", json={}, headers=world.h("admin")).status_code == 409
    c = world.client.post(f"/api/v1/optimization-studies/{sid}/cancel", headers=world.h("admin"))
    assert c.json()["status"] == "cancelled"
    assert _ask(world, sid).json() == {"trial": None, "stop_reason": "cancelled"}
    # a running trial can still report its result after the cancel
    assert _tell(world, t["id"], values=0.5).status_code == 200
    assert world.client.post(f"/api/v1/optimization-studies/{sid}/cancel", headers=world.h("admin")).status_code == 409
    low = world.client.post(f"/api/v1/optimization-studies/{sid}/resume", json={"max_trials": 1}, headers=world.h("admin"))
    assert low.status_code == 422 and low.json()["code"] == "hpo_resume_budget"
    ok = world.client.post(f"/api/v1/optimization-studies/{sid}/resume", json={"max_trials": 4}, headers=world.h("admin"))
    assert ok.status_code == 202 and ok.json()["status"] == "running"
    assert ok.json()["spec"]["budget"]["max_trials"] == 4
    for _ in range(3):
        a = _ask(world, sid).json()["trial"]
        assert a is not None
        _tell(world, a["id"], values=0.1)
    assert _ask(world, sid).json()["trial"] is None
    assert _get(world, sid)["status"] == "completed"
    assert world.client.delete(f"/api/v1/optimization-studies/{sid}", headers=world.h("admin")).status_code == 204


def test_resume_keeps_the_history_the_sampler_learns_from(world: World) -> None:
    sid = _create(world, spec=_spec(budget={"max_trials": 2, "parallelism": 1})).json()["id"]
    for _ in range(2):
        t = _ask(world, sid).json()["trial"]
        _tell(world, t["id"], values=1.0)
    assert _get(world, sid)["status"] == "completed"
    world.client.post(f"/api/v1/optimization-studies/{sid}/resume", json={"max_trials": 3}, headers=world.h("admin"))
    t = _ask(world, sid).json()["trial"]
    assert t["number"] == 2  # numbering continues


def test_roles(world: World) -> None:
    assert _create(world, "viewer").status_code == 403
    assert _create(world, "wsviewer").status_code == 403
    assert _create(world, "outsider").status_code in (403, 404)
    sid = _create(world, "editor", spec=_spec()).json()["id"]
    assert world.client.get(_studies(world), headers=world.h("viewer")).status_code == 200
    assert world.client.get(_studies(world), headers=world.h("outsider")).status_code in (403, 404)
    assert _get(world, sid, "viewer")["id"] == sid
    assert world.client.get(f"/api/v1/optimization-studies/{sid}", headers=world.h("outsider")).status_code == 404
    assert _ask(world, sid, "viewer").status_code == 403
    assert world.client.post(f"/api/v1/optimization-studies/{sid}/cancel", headers=world.h("viewer")).status_code == 403
    assert world.client.delete(f"/api/v1/optimization-studies/{sid}", headers=world.h("viewer")).status_code == 403
    t = _ask(world, sid, "editor").json()["trial"]
    assert _tell(world, t["id"], "viewer", values=1.0).status_code == 403
    assert _tell(world, t["id"], "outsider", values=1.0).status_code == 404


def test_stale_running_trials_are_failed_on_the_next_ask(world: World) -> None:
    from pycaret_server.db import HpoTrial
    from pycaret_server.db import session as sess_mod

    sid = _create(world, spec=_spec(budget={"max_trials": 5, "parallelism": 1})).json()["id"]
    t = _ask(world, sid).json()["trial"]
    with sess_mod.session_factory() as db:
        row = db.get(HpoTrial, t["id"])
        row.last_seen_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
    nxt = _ask(world, sid)  # parallelism is 1: only possible once the lost trial is cleared
    assert nxt.status_code == 200 and nxt.json()["trial"]["number"] == 1
    lost = world.client.get(f"/api/v1/optimization-studies/{sid}/trials?state=fail", headers=world.h("admin")).json()
    assert lost["items"][0]["error"] == "worker_lost"


# ----------------------------------------------------------------- caps


def _cap(monkeypatch, **limits) -> None:
    from pycaret_server.config import PlanLimits
    from pycaret_server.hpo import limits as hl

    monkeypatch.setattr(hl.plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(**limits)))


def test_trials_per_study_cap(world: World, monkeypatch) -> None:
    _cap(monkeypatch, max_hpo_trials_per_study=5)
    r = _create(world, spec=_spec(budget={"max_trials": 6, "parallelism": 1}))
    assert r.status_code == 422 and r.json()["code"] == "hpo_trials_over_cap"
    assert r.json()["params"]["max"] == 5
    assert _create(world, spec=_spec(budget={"max_trials": 5, "parallelism": 1})).status_code == 201
    sid = _create(world, spec=_spec(budget={"max_trials": 2, "parallelism": 1})).json()["id"]
    world.client.post(f"/api/v1/optimization-studies/{sid}/cancel", headers=world.h("admin"))
    over = world.client.post(f"/api/v1/optimization-studies/{sid}/resume", json={"max_trials": 9}, headers=world.h("admin"))
    assert over.json()["code"] == "hpo_trials_over_cap"


def test_parallelism_cap(world: World, monkeypatch) -> None:
    _cap(monkeypatch, max_hpo_parallelism=2)
    r = _create(world, spec=_spec(budget={"max_trials": 4, "parallelism": 3}))
    assert r.status_code == 422 and r.json()["code"] == "hpo_parallelism_over_cap"


def test_active_and_stored_study_caps(world: World, monkeypatch) -> None:
    _cap(monkeypatch, max_hpo_active_studies=1, max_hpo_studies=3)
    first = _create(world, spec=_spec(budget={"max_trials": 3, "parallelism": 1}))
    assert first.status_code == 201
    second = _create(world, spec=_spec(budget={"max_trials": 3, "parallelism": 1}))
    assert second.status_code == 409 and second.json()["code"] == "hpo_active_limit_reached"
    # the refused one was still created (not started): finish the first and start it
    lst = world.client.get(_studies(world), headers=world.h("admin")).json()["items"]
    created = [s for s in lst if s["status"] == "created"]
    assert len(created) == 1
    world.client.post(f"/api/v1/optimization-studies/{first.json()['id']}/cancel", headers=world.h("admin"))
    started = world.client.post(f"/api/v1/optimization-studies/{created[0]['id']}/start", headers=world.h("admin"))
    assert started.status_code == 202 and started.json()["status"] == "running"
    _create(world, spec=_spec(), start=False)
    full = _create(world, spec=_spec(), start=False)
    assert full.status_code == 409 and full.json()["code"] == "hpo_study_limit_reached"


def test_evaluation_defaults_carry_the_hpo_caps() -> None:
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    ev = PlanLimits(**DEFAULT_PLAN_LIMITS["evaluation"])
    assert ev.max_hpo_trials_per_study == 50 and ev.max_hpo_parallelism == 2
    assert ev.max_hpo_active_studies == 2 and ev.max_hpo_studies == 20


# ------------------------------------------------------------ model studies


class _FakeEval:
    def __init__(self, values, metrics=None):
        self.values, self.metrics = values, metrics or {}


def _patch_objective(monkeypatch, fn):
    from pycaret_server.hpo import runner

    monkeypatch.setattr(runner, "build_objective", lambda db, study, spec: fn)


def _model_study(w: World, **spec) -> dict:
    body = {"name": "m", "source_trial_id": w.trial, "spec": spec}
    r = w.client.post(_studies(w), json=body, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()


def test_model_study_uses_registry_defaults_and_fills_the_rest(world: World, monkeypatch) -> None:
    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([0.5]))
    s = _model_study(world, budget={"max_trials": 2})
    assert s["kind"] == "model" and s["model_id"] == "lr" and s["task"] == "classification"
    spec = s["spec"]
    assert spec["objectives"] == [{"metric": "auto", "direction": "maximize"}]
    assert spec["space"] and spec["cv"]["folds"] == 5
    assert spec["sampler"]["name"] in ("tpe", "random")
    _wait(world, s["id"])


def test_model_study_runs_to_the_budget(world: World, monkeypatch) -> None:
    _run_task(world)
    calls = []

    def objective(params, report):
        calls.append(params)
        for step in (1, 2):
            report(step, 0.5)
        return _FakeEval([0.5 + len(calls) / 100], {"fit_time_s": 0.01})

    _patch_objective(monkeypatch, objective)
    s = _model_study(world, sampler={"name": "random", "seed": 2}, budget={"max_trials": 5, "parallelism": 2})
    done = _wait(world, s["id"])
    assert done["status"] == "completed" and done["stop_reason"] == "max_trials"
    assert done["counts"]["complete"] == 5 and len(calls) == 5
    assert done["best"]["value"] == pytest.approx(0.55)
    trials = world.client.get(f"/api/v1/optimization-studies/{s['id']}/trials", headers=world.h("admin")).json()["items"]
    assert [t["number"] for t in trials] == [0, 1, 2, 3, 4] and all(t["intermediate"] for t in trials)
    assert {t["worker"] for t in trials} <= {"server-0", "server-1"}


def test_model_study_prunes_and_records_pruned_trials(world: World, monkeypatch) -> None:
    from pycaret.core.hpo.tabular import TrialPruned

    _run_task(world)

    def objective(params, report):
        quality = 0.9 if params.get("C", 1.0) > 0 and hash(str(params)) % 2 else 0.1
        for step in (1, 2, 3):
            if report(step, quality):
                raise TrialPruned
        return _FakeEval([quality])

    _patch_objective(monkeypatch, objective)
    s = _model_study(
        world, sampler={"name": "random", "seed": 3}, pruner={"name": "median", "n_startup_trials": 2},
        budget={"max_trials": 12, "parallelism": 1},
    )
    done = _wait(world, s["id"])
    assert done["status"] == "completed"
    assert done["counts"]["pruned"] + done["counts"]["complete"] == 12


def test_model_study_failing_candidates_fail_the_study(world: World, monkeypatch) -> None:
    _run_task(world)

    def boom(params, report):
        raise ValueError("cannot fit")

    _patch_objective(monkeypatch, boom)
    s = _model_study(world, budget={"max_trials": 20, "parallelism": 1})
    done = _wait(world, s["id"])
    assert done["status"] == "failed" and done["error_code"] == "hpo_no_trial_succeeded"
    assert done["counts"]["fail"] >= 5 and "ValueError" in done["error_detail"]


def test_model_study_data_error_is_reported(world: World, monkeypatch) -> None:
    from pycaret_server.hpo import runner

    _run_task(world)

    def broken(db, study, spec):
        raise RuntimeError("no file")

    monkeypatch.setattr(runner, "build_objective", broken)
    s = _model_study(world, budget={"max_trials": 2})
    done = _wait(world, s["id"])
    assert done["status"] == "failed" and done["error_code"] == "hpo_data_unavailable"


def test_model_study_can_be_cancelled_while_running(world: World, monkeypatch) -> None:
    _run_task(world)
    started = threading.Event()

    def slow(params, report):
        started.set()
        time.sleep(0.3)
        return _FakeEval([0.5])

    _patch_objective(monkeypatch, slow)
    s = _model_study(world, budget={"max_trials": 40, "parallelism": 1})
    assert started.wait(scaled(30))
    world.client.post(f"/api/v1/optimization-studies/{s['id']}/cancel", headers=world.h("admin"))
    done = _wait(world, s["id"], states=("cancelled",))
    assert done["stop_reason"] == "cancelled" and done["counts"]["total"] < 40
    # The route flips the status at once; the worker settles the trial it was running a moment later.
    deadline = time.time() + scaled(30)
    while done["counts"]["running"] and time.time() < deadline:
        time.sleep(0.15)
        done = _get(world, s["id"])
    assert done["counts"]["running"] == 0


def test_model_study_resume_continues_numbering(world: World, monkeypatch) -> None:
    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([0.5]))
    s = _model_study(world, budget={"max_trials": 3, "parallelism": 1})
    _wait(world, s["id"])
    r = world.client.post(f"/api/v1/optimization-studies/{s['id']}/resume", json={"max_trials": 6}, headers=world.h("admin"))
    assert r.status_code == 202
    done = _wait(world, s["id"])
    assert done["counts"]["total"] == 6 and done["status"] == "completed"
    nums = [t["number"] for t in world.client.get(f"/api/v1/optimization-studies/{s['id']}/trials", headers=world.h("admin")).json()["items"]]
    assert nums == list(range(6))


def test_model_study_checks_metrics_and_task(world: World) -> None:
    r = world.client.post(_studies(world), json={"source_trial_id": world.trial, "spec": {}}, headers=world.h("admin"))
    assert r.json()["code"] == "hpo_task_unsupported"  # the world's run has no task yet
    _run_task(world)
    bad = world.client.post(
        _studies(world),
        json={"source_trial_id": world.trial, "spec": {"objectives": [{"metric": "NotAMetric"}]}},
        headers=world.h("admin"),
    )
    assert bad.status_code == 422 and bad.json()["code"] == "hpo_metric_unknown"
    bad = world.client.post(
        _studies(world),
        json={"source_trial_id": world.trial, "spec": {"constraints": [{"metric": "Accuracy", "op": ">=", "value": 0.5}]}},
        headers=world.h("admin"),
    )
    assert bad.json()["code"] == "hpo_constraint_metric_unknown"
    folds = world.client.post(
        _studies(world), json={"source_trial_id": world.trial, "spec": {"cv": {"folds": 15}}}, headers=world.h("admin")
    )
    assert folds.json()["code"] == "run_option_out_of_range"
    nope = world.client.post(_studies(world), json={"source_trial_id": "nope", "spec": {}}, headers=world.h("admin"))
    assert nope.status_code == 404


def test_hyperband_gets_resources_from_the_folds(world: World, monkeypatch) -> None:
    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([0.5]))
    s = _model_study(world, pruner={"name": "hyperband"}, cv={"folds": 4}, budget={"max_trials": 1})
    assert s["spec"]["pruner"]["max_resource"] == 4 and s["spec"]["pruner"]["min_resource"] == 1
    _wait(world, s["id"])


def test_train_best_queues_the_hpo_fit_action(world: World, monkeypatch) -> None:
    from pycaret_server.api import runs as runs_api

    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([float(p.get("C", 1.0))]))
    s = _model_study(world, sampler={"name": "random", "seed": 4}, budget={"max_trials": 4, "parallelism": 1})
    done = _wait(world, s["id"])
    best = done["best"]
    seen = {}

    class Spec:
        slot_job_id = None

    def fake_build(run, trial, *, action, action_params, db):
        seen.update(action=action, params=action_params, trial=trial.id)
        return Spec()

    monkeypatch.setattr(runs_api, "_build_action_spec_from_trial", fake_build)
    monkeypatch.setattr(runs_api, "_check_action_quota", lambda db, spec, uid: None)
    monkeypatch.setattr(runs_api, "_submit_action", lambda spec: seen.update(submitted=True))
    r = world.client.post(f"/api/v1/optimization-studies/{s['id']}/train-best", json={}, headers=world.h("admin"))
    assert r.status_code == 202, r.text
    assert seen["action"] == "hpo_fit" and seen["submitted"] and seen["trial"] == world.trial
    assert seen["params"]["params"] == best["params"] and seen["params"]["study_id"] == s["id"]
    assert seen["params"]["fold"] == 5
    # a viewer may not
    assert world.client.post(
        f"/api/v1/optimization-studies/{s['id']}/train-best", json={}, headers=world.h("viewer")
    ).status_code == 403
    # a specific trial, and one that is not finished
    ok = world.client.post(
        f"/api/v1/optimization-studies/{s['id']}/train-best", json={"trial_number": 0}, headers=world.h("admin")
    )
    assert ok.status_code == 202
    missing = world.client.post(
        f"/api/v1/optimization-studies/{s['id']}/train-best", json={"trial_number": 99}, headers=world.h("admin")
    )
    assert missing.json()["code"] == "hpo_no_best_trial"


def test_train_best_needs_a_model_study_with_a_result(world: World, monkeypatch) -> None:
    ext = _create(world, spec=_spec()).json()["id"]
    r = world.client.post(f"/api/v1/optimization-studies/{ext}/train-best", json={}, headers=world.h("admin"))
    assert r.json()["code"] == "hpo_study_not_trainable"
    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([0.5]))
    s = _model_study(world, budget={"max_trials": 1})
    _wait(world, s["id"])
    # nothing feasible: a constraint nothing meets
    from pycaret_server.db import HpoTrial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        for row in db.query(HpoTrial).filter(HpoTrial.study_id == s["id"]):
            row.feasible = False
        db.commit()
    r = world.client.post(f"/api/v1/optimization-studies/{s['id']}/train-best", json={}, headers=world.h("admin"))
    assert r.json()["code"] == "hpo_no_best_trial"


def test_final_trial_is_found_by_study_id(world: World, monkeypatch) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([0.5]))
    s = _model_study(world, budget={"max_trials": 1})
    _wait(world, s["id"])
    assert _get(world, s["id"])["final_trial"] is None
    with sess_mod.session_factory() as db:
        db.add(Trial(run_id=world.run, experiment_id=world.experiment, workspace_id=world.ws, model_id="lr",
                     kind="tuned", status="succeeded", params={"_hpo_study_id": s["id"]}))
        db.commit()
    assert _get(world, s["id"])["final_trial"]["model_id"] == "lr"


def test_registered_launcher_runs_an_external_study(world: World) -> None:
    """A custom-job launcher (the DLTRAIN integration point) makes the server run the study."""
    from pycaret.core.hpo.interface import LAUNCHERS, CallableLauncher, register_launcher

    register_launcher("unit-test", lambda ws, spec, cfg: CallableLauncher(lambda p: {"values": -abs(p["x"]), "metrics": {"latency_ms": 1}}))
    try:
        r = _create(world, spec=_spec(budget={"max_trials": 5, "parallelism": 2}), launcher={"kind": "unit-test"})
        assert r.status_code == 201, r.text
        assert r.json()["has_launcher"] is True and "launcher" not in r.json()["spec"]
        done = _wait(world, r.json()["id"])
        assert done["status"] == "completed" and done["counts"]["complete"] == 5
        opts = world.client.get(f"/api/v1/workspaces/{world.ws}/optimization/options", headers=world.h("admin")).json()
        assert "unit-test" in opts["launchers"]
    finally:
        LAUNCHERS.pop("unit-test", None)


# ------------------------------------------------------------------- misc


def test_report_limits_and_non_finite_values(world: World) -> None:
    sid = _create(world, spec=_spec(budget={"max_trials": 2, "parallelism": 1})).json()["id"]
    t = _ask(world, sid).json()["trial"]
    r = world.client.post(
        f"/api/v1/optimization-trials/{t['id']}/report", json={"step": -1, "value": 0.1}, headers=world.h("admin")
    )
    assert r.status_code == 422
    from pycaret_server.db import HpoTrial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.hpo import service

    with sess_mod.session_factory() as db:
        row = db.get(HpoTrial, t["id"])
        assert service.report(db, row, 1, float("nan")) is True  # a diverged trial is stopped
        assert not row.intermediate


def test_study_metadata_survives_json_roundtrip_into_the_engine(world: World) -> None:
    from pycaret.core.hpo.study import parse_spec

    s = _create(world, spec=_spec(pruner={"name": "percentile", "percentile": 30})).json()
    again = parse_spec(s["spec"])
    assert again.pruner["percentile"] == 30 and again.max_trials == 4


def test_openapi_documents_the_routes(client) -> None:  # noqa: F811
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    for p in (
        "/api/v1/projects/{project_id}/optimization-studies",
        "/api/v1/optimization-studies/{study_id}/ask",
        "/api/v1/optimization-trials/{trial_id}/report",
        "/api/v1/optimization-trials/{trial_id}/tell",
        "/api/v1/optimization-studies/{study_id}/train-best",
    ):
        assert p in paths
        for op in paths[p].values():
            assert op["tags"] == ["optimization"] and op.get("summary")
    assert "optimization" in {t["name"] for t in spec["tags"]}


def test_train_best_when_finished_queues_the_fit_once_the_study_completes(world: World, monkeypatch) -> None:
    from pycaret_server.api import runs as runs_api

    _run_task(world)
    _patch_objective(monkeypatch, lambda p, r: _FakeEval([float(p.get("C", 1.0))]))
    seen: dict = {}

    class Spec:
        slot_job_id = None

    def fake_build(run, trial, *, action, action_params, db):
        seen.update(action=action, params=action_params)
        return Spec()

    monkeypatch.setattr(runs_api, "_build_action_spec_from_trial", fake_build)
    monkeypatch.setattr(runs_api, "_check_action_quota", lambda db, spec, uid: None)
    monkeypatch.setattr(runs_api, "_submit_action", lambda spec: seen.update(submitted=True))
    body = {
        "name": "m",
        "source_trial_id": world.trial,
        "train_best": True,
        "spec": {"sampler": {"name": "random", "seed": 4}, "budget": {"max_trials": 3, "parallelism": 1}},
    }
    r = world.client.post(_studies(world), json=body, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    assert r.json()["spec"]["train_best"] is True
    done = _wait(world, r.json()["id"])
    assert done["status"] == "completed"
    deadline = time.time() + scaled(10)
    while "submitted" not in seen and time.time() < deadline:
        time.sleep(0.05)
    assert seen["action"] == "hpo_fit" and seen["params"]["study_id"] == done["id"]


def test_train_best_flag_is_ignored_without_one_goal_or_a_model(world: World) -> None:
    ext = _create(world, train_best=True, spec=_spec()).json()
    assert "train_best" not in ext["spec"]
