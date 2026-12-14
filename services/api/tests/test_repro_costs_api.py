"""Reproducibility and cost management through the real routes.

Runs are dispatched to a compute agent (a queued job nothing executes), so nothing trains:
the tests exercise what the platform records at dispatch, the reproduce flow, the cost
endpoints, budgets (including the 402 block of new runs), the evaluation caps and the API
key scopes. Run / trial results are written straight into the database where a finished
run is needed.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"
CSV = "x1,x2,y\n" + "\n".join(f"{i % 7},{(i * 3) % 5},{i % 2}" for i in range(60)) + "\n"
PKGS = ["numpy==2.1.0", "pandas==2.2.3", "scikit-learn==1.7.0"]
COMMIT = "a" * 40
SHA = "b" * 64


def _sess():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _agent(w: World) -> dict:
    r = w.client.post(f"{API}/workspaces/{w.ws}/compute-agents", json={"name": "box"}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    a = r.json()
    hello = w.client.post(
        f"{API}/agent/hello",
        json={"cpu_count": 4, "python": "3.13.1", "packages": PKGS},
        headers={"Authorization": f"Bearer {a['token']}"},
    )
    assert hello.status_code == 200, hello.text
    return a


def _upload(w: World) -> str:
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        data={"name": "data"},
        files={"file": ("data.csv", io.BytesIO(CSV.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _dispatch(w: World, ds: str, agent: str, who: str = "admin"):
    return w.client.post(
        f"{API}/experiments/{w.experiment}/runs",
        json={"plan": "create", "model_id": "lr", "data_source_id": ds, "target": "y", "compute_agent_id": agent},
        headers=w.h(who),
    )


@pytest.fixture
def stage(world: World):
    a = _agent(world)
    ds = _upload(world)
    r = _dispatch(world, ds, a["id"])
    assert r.status_code == 202, r.text
    return world, a, ds, r.json()["id"]


def _finish(run_id: str, metrics: dict | None = None, *, duration_ms: int | None = None) -> None:
    """Mark a run and its trials finished with ``metrics`` (what a worker would have written)."""
    from pycaret_server.db import Run, Trial

    with _sess() as db:
        run = db.get(Run, run_id)
        run.status = "succeeded"
        now = datetime.now(UTC)
        for t in db.query(Trial).filter(Trial.run_id == run_id):
            t.status = "succeeded"
            t.metrics = metrics or {"Accuracy": 0.9, "AUC": 0.95}
            t.rank = 1
            if duration_ms is not None:
                t.duration_ms = duration_ms
                t.finished_at = now
        db.commit()


# ---------------------------------------------------------------- provenance


def test_dispatch_records_the_run_fingerprint(stage) -> None:
    w, _a, _ds, run_id = stage
    r = w.client.get(f"{API}/runs/{run_id}/repro", headers=w.h("viewer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["recorded"] is True
    rec = body["run"]
    assert rec["scope"] == "run" and rec["origin"] == "server"
    assert len(rec["data_hash"]) == 64 and rec["data_hash_source"] in ("computed", "dataset_version")
    assert rec["environment"]["env_hash"] and rec["environment"]["python_version"]
    assert "git_commit" in rec and "seeds" in rec and "hardware" in rec
    assert isinstance(body["warnings"], list)


def test_same_data_gives_the_same_hash(world: World) -> None:
    a = _agent(world)
    ds = _upload(world)
    ids = [_dispatch(world, ds, a["id"]).json()["id"] for _ in range(2)]
    hashes = [
        world.client.get(f"{API}/runs/{i}/repro", headers=world.h("admin")).json()["run"]["data_hash"]
        for i in ids
    ]
    assert hashes[0] == hashes[1] and hashes[0]


def test_record_is_immutable(stage) -> None:
    from pycaret_server.db import ReproRecord

    _w, _a, _ds, run_id = stage
    with _sess() as db:
        rec = db.query(ReproRecord).filter(ReproRecord.run_id == run_id, ReproRecord.scope == "run").one()
        rec.git_commit = "c" * 40
        with pytest.raises(Exception):  # noqa: B017,PT011 - the ORM guard refuses updates
            db.commit()
        db.rollback()


def test_agent_claim_records_the_agents_environment(stage) -> None:
    w, a, _ds, run_id = stage
    r = w.client.post(f"{API}/agent/claim?wait=0", headers={"Authorization": f"Bearer {a['token']}"})
    assert r.status_code == 200, r.text
    body = w.client.get(f"{API}/runs/{run_id}/repro", headers=w.h("admin")).json()
    assert len(body["trials"]) == 1
    t = body["trials"][0]
    assert t["origin"] == "agent" and t["environment"]["python_version"] == "3.13.1"
    env = w.client.get(f"{API}/runs/{run_id}/environment?format=requirements", headers=w.h("admin"))
    assert env.status_code == 200
    for p in PKGS:
        assert p in env.text


def test_repro_visibility_follows_project_roles(stage) -> None:
    w, _a, _ds, run_id = stage
    assert w.client.get(f"{API}/runs/{run_id}/repro", headers=w.h("viewer")).status_code == 200
    assert w.client.get(f"{API}/runs/{run_id}/repro", headers=w.h("outsider")).status_code in (403, 404)
    assert w.client.get(f"{API}/runs/nope/repro", headers=w.h("admin")).status_code == 404


def test_client_logs_provenance_of_its_own_code_once(world: World) -> None:
    url = f"{API}/runs/{world.run}/repro"
    body = {
        "git_commit": COMMIT.upper(),
        "git_dirty": True,
        "git_repo": "https://user:secret@github.com/acme/model.git",
        "data_hash": SHA.upper(),
        "packages": PKGS + ["not-pinned"],
        "python_version": "3.12.4",
        "seeds": {"random_state": 7},
    }
    r = world.client.post(url, json=body, headers=world.h("editor"))
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["origin"] == "client" and rec["git_commit"] == COMMIT and rec["git_dirty"] is True
    assert rec["data_hash"] == SHA and "secret" not in (rec["git_repo"] or "")
    assert rec["environment"]["python_version"] == "3.12.4"
    assert world.client.post(url, json=body, headers=world.h("editor")).status_code == 409
    assert world.client.post(url, json=body, headers=world.h("editor")).json()["code"] == "repro_record_exists"


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"git_commit": "not-a-commit"}, "repro_git_commit_invalid"),
        ({"data_hash": "abc"}, "repro_data_hash_invalid"),
        ({"image_digest": "latest"}, "repro_image_digest_invalid"),
    ],
)
def test_client_provenance_is_validated(world: World, patch: dict, code: str) -> None:
    r = world.client.post(f"{API}/runs/{world.run}/repro", json=patch, headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == code


def test_a_viewer_cannot_log_provenance(world: World) -> None:
    r = world.client.post(f"{API}/runs/{world.run}/repro", json={"git_commit": COMMIT}, headers=world.h("viewer"))
    assert r.status_code == 403


def test_environment_formats(world: World) -> None:
    run = world.run
    assert world.client.get(f"{API}/runs/{run}/environment", headers=world.h("admin")).status_code == 404
    world.client.post(
        f"{API}/runs/{run}/repro",
        json={"packages": PKGS, "python_version": "3.12.4", "git_commit": COMMIT},
        headers=world.h("admin"),
    )
    req = world.client.get(f"{API}/runs/{run}/environment?format=requirements", headers=world.h("viewer"))
    assert req.status_code == 200 and "attachment" in req.headers["content-disposition"]
    assert "numpy==2.1.0" in req.text
    conda = world.client.get(f"{API}/runs/{run}/environment?format=conda", headers=world.h("viewer"))
    assert conda.status_code == 200 and "dependencies" in conda.text and "numpy" in conda.text
    js = world.client.get(f"{API}/runs/{run}/environment?format=json", headers=world.h("viewer"))
    assert js.status_code == 200 and js.json()["env_hash"]
    bad = world.client.get(f"{API}/runs/{run}/environment?format=yaml", headers=world.h("viewer"))
    assert bad.status_code == 422 and bad.json()["code"] == "repro_format_invalid"


# ---------------------------------------------------------------- reproduce


def test_reproduce_flow_reproduced(stage) -> None:
    w, _a, _ds, run_id = stage
    _finish(run_id)
    r = w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=w.h("editor"))
    assert r.status_code == 202, r.text
    rep = r.json()
    assert rep["status"] == "running" and rep["new_run_id"] and rep["source_run_id"] == run_id
    assert rep["request_info"]["data"]["checked"] is True and rep["request_info"]["data"]["match"] is True
    # While the repeat runs the comparison is not computed.
    mid = w.client.get(f"{API}/reproductions/{rep['id']}", headers=w.h("viewer")).json()
    assert mid["status"] == "running" and mid["report"] is None
    from pycaret_server.db import Run

    with _sess() as db:
        new = db.get(Run, rep["new_run_id"])
        assert new.snapshot["triggered_by"] == "reproduce" and new.snapshot["triggered_by_id"] == run_id
    _finish(rep["new_run_id"])
    done = w.client.get(f"{API}/reproductions/{rep['id']}", headers=w.h("viewer")).json()
    assert done["status"] == "reproduced" and done["report"]["verdict"] == "reproduced"
    assert done["completed_at"]
    listed = w.client.get(f"{API}/runs/{run_id}/reproductions", headers=w.h("viewer")).json()
    assert [x["id"] for x in listed] == [rep["id"]]


def test_reproduce_flow_diverged_explains_itself(stage) -> None:
    w, _a, _ds, run_id = stage
    _finish(run_id, {"Accuracy": 0.9})
    rep = w.client.post(f"{API}/runs/{run_id}/reproduce", json={"rtol": 1e-9}, headers=w.h("admin")).json()
    _finish(rep["new_run_id"], {"Accuracy": 0.8})
    done = w.client.get(f"{API}/reproductions/{rep['id']}", headers=w.h("admin")).json()
    assert done["status"] == "diverged"
    assert done["report"]["verdict"] == "diverged" and done["report"]["explanations"]
    assert done["report"]["trials"]["match"] is False


def test_reproduce_with_a_failed_repeat(stage) -> None:
    from pycaret_server.db import Run

    w, _a, _ds, run_id = stage
    _finish(run_id)
    rep = w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=w.h("admin")).json()
    with _sess() as db:
        new = db.get(Run, rep["new_run_id"])
        new.status, new.error = "failed", "boom"
        db.commit()
    done = w.client.get(f"{API}/reproductions/{rep['id']}", headers=w.h("admin")).json()
    assert done["status"] == "failed" and done["report"]["verdict"] == "failed"


def test_reproduce_refusals(stage) -> None:
    w, _a, _ds, run_id = stage
    url = f"{API}/runs/{run_id}/reproduce"
    r = w.client.post(url, json={}, headers=w.h("admin"))  # still queued
    assert r.status_code == 409 and r.json()["code"] == "repro_run_not_finished"
    _finish(run_id)
    assert w.client.post(url, json={}, headers=w.h("viewer")).status_code == 403
    assert w.client.post(url, json={}, headers=w.h("outsider")).status_code in (403, 404)
    assert w.client.post(url, json={"rtol": 5}, headers=w.h("admin")).status_code == 422
    # A run logged from the user's own code cannot be re-run by the platform.
    code_run = w.client.post(f"{API}/runs/{w.run}/reproduce", json={}, headers=w.h("admin"))
    assert code_run.status_code == 409 and code_run.json()["code"] == "repro_code_run_not_reproducible"
    from pycaret_server.db import Run

    with _sess() as db:
        db.get(Run, run_id).snapshot = {**db.get(Run, run_id).snapshot, "plan": "setup"}
        db.commit()
    r = w.client.post(url, json={}, headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "repro_plan_not_reproducible"


def test_reproduce_refuses_changed_data_unless_allowed(stage, monkeypatch) -> None:
    from pycaret_server.repro import service

    w, _a, _ds, run_id = stage
    _finish(run_id)
    changed = {"checked": True, "match": False, "original": SHA, "current": "d" * 64}
    monkeypatch.setattr(service, "check_data_unchanged", lambda *a, **k: changed)
    url = f"{API}/runs/{run_id}/reproduce"
    r = w.client.post(url, json={}, headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "repro_data_changed"
    ok = w.client.post(url, json={"allow_data_change": True}, headers=w.h("admin"))
    assert ok.status_code == 202
    assert ok.json()["request_info"]["forced_data_change"] is True


def test_reproduction_not_found_and_access(stage) -> None:
    w, _a, _ds, run_id = stage
    assert w.client.get(f"{API}/reproductions/nope", headers=w.h("admin")).status_code == 404
    _finish(run_id)
    rep = w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=w.h("admin")).json()
    assert w.client.get(f"{API}/reproductions/{rep['id']}", headers=w.h("outsider")).status_code in (403, 404)


# ---------------------------------------------------------------- caps


def _limits(monkeypatch, **caps):
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("evaluation", PlanLimits(**caps)))


def test_reproductions_per_day_cap(stage, monkeypatch) -> None:
    w, _a, _ds, run_id = stage
    _finish(run_id)
    _limits(monkeypatch, max_reproductions_per_day=1)
    url = f"{API}/runs/{run_id}/reproduce"
    assert w.client.post(url, json={}, headers=w.h("admin")).status_code == 202
    r = w.client.post(url, json={}, headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "reproduction_daily_limit"


def test_cost_budgets_cap(world: World, monkeypatch) -> None:
    _limits(monkeypatch, max_cost_budgets=1)
    url = f"{API}/workspaces/{world.ws}/costs/budgets"
    body = {"name": "A", "amount": 10}
    assert world.client.post(url, json=body, headers=world.h("admin")).status_code == 201
    r = world.client.post(url, json=body, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "cost_budget_limit"


def test_caps_are_in_the_evaluation_limits() -> None:
    from pycaret_server.config import DEFAULT_PLAN_LIMITS

    ev = DEFAULT_PLAN_LIMITS["evaluation"]
    assert ev["max_reproductions_per_day"] > 0 and ev["max_cost_budgets"] > 0


# ---------------------------------------------------------------- prices and usage


def _set_price(w: World, target: str = "default", **kw):
    body = {"cpu_hour": 2.0, "gpu_hour": 0.0, "mem_gb_hour": 0.0, **kw}
    return w.client.put(f"{API}/workspaces/{w.ws}/costs/prices/{target}", json=body, headers=w.h("admin"))


def test_prices_crud_and_validation(world: World) -> None:
    base = f"{API}/workspaces/{world.ws}/costs"
    listed = world.client.get(f"{base}/prices", headers=world.h("viewer")).json()
    assert listed["prices"] == [] and "default" in listed["targets"] and listed["currency"] == "USD"
    r = _set_price(world, currency="eur")
    assert r.status_code == 200 and r.json()["currency"] == "EUR" and r.json()["cpu_hour"] == 2.0
    assert world.client.put(f"{base}/prices/default", json={}, headers=world.h("editor")).status_code == 403
    bad = _set_price(world, "gpu-farm")
    assert bad.status_code == 422 and bad.json()["code"] == "cost_price_target_invalid"
    ghost = _set_price(world, "agent:nope")
    assert ghost.status_code == 404 and ghost.json()["code"] == "cost_agent_not_found"
    cur = _set_price(world, currency="U$D")
    assert cur.status_code == 422 and cur.json()["code"] == "cost_currency_invalid"
    assert _set_price(world, cpu_hour=-1).status_code == 422
    assert world.client.get(f"{base}/prices", headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.delete(f"{base}/prices/default", headers=world.h("admin")).status_code == 204
    gone = world.client.delete(f"{base}/prices/default", headers=world.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "cost_price_not_found"


def test_agent_price_overrides_default(stage) -> None:
    w, a, _ds, _run = stage
    assert _set_price(w).status_code == 200
    assert _set_price(w, f"agent:{a['id']}", cpu_hour=0.5).status_code == 200
    prices = {p["target"]: p for p in w.client.get(f"{API}/workspaces/{w.ws}/costs/prices", headers=w.h("admin")).json()["prices"]}
    assert prices["default"]["cpu_hour"] == 2.0 and prices[f"agent:{a['id']}"]["cpu_hour"] == 0.5


def _price_trial(run_id: str) -> None:
    from pycaret_server.costs.usage import record_trial_usage
    from pycaret_server.db import Trial

    with _sess() as db:
        for t in db.query(Trial).filter(Trial.run_id == run_id).all():
            record_trial_usage(db, t)


def test_run_cost_summary_and_csv(stage) -> None:
    w, _a, _ds, run_id = stage
    assert _set_price(w).status_code == 200
    _finish(run_id, duration_ms=3_600_000)
    _price_trial(run_id)
    _price_trial(run_id)  # pricing a trial twice keeps its first price
    cost = w.client.get(f"{API}/runs/{run_id}/cost", headers=w.h("viewer")).json()
    assert cost["priced"] is True and cost["seconds"] == pytest.approx(3600.0)
    assert cost["cost"] == pytest.approx(2.0 * cost["cpu_hours"]) and cost["cost"] > 0
    assert len(cost["trials"]) == 1 and cost["trials"][0]["source"] == "agent"
    base = f"{API}/workspaces/{w.ws}/costs"
    s = w.client.get(f"{base}/summary?group_by=project", headers=w.h("admin")).json()
    assert s["compute_total"] == pytest.approx(cost["cost"])
    assert s["items"][0]["key"] == w.project and s["items"][0]["name"]
    by_kind = w.client.get(f"{base}/summary", headers=w.h("admin")).json()
    assert by_kind["items"][0]["key"] == "trial"
    csv_resp = w.client.get(f"{base}/export.csv", headers=w.h("admin"))
    assert csv_resp.status_code == 200 and csv_resp.headers["content-type"].startswith("text/csv")
    lines = csv_resp.text.strip().splitlines()
    assert len(lines) >= 2 and "cost" in lines[0].lower()


def test_summary_visibility_and_validation(stage) -> None:
    w, _a, _ds, run_id = stage
    _set_price(w)
    _finish(run_id, duration_ms=60_000)
    _price_trial(run_id)
    base = f"{API}/workspaces/{w.ws}/costs/summary"
    own = w.client.get(base, headers=w.h("editor"))
    assert own.status_code == 200 and own.json()["compute_total"] == 0  # the run is the admin's
    other = w.client.get(f"{base}?user_id={w.ids['admin']}", headers=w.h("editor"))
    assert other.status_code == 403
    assert w.client.get(base, headers=w.h("outsider")).status_code in (403, 404)
    bad = w.client.get(f"{base}?start=2026-02-01T00:00:00Z&end=2026-01-01T00:00:00Z", headers=w.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "cost_range_invalid"
    assert w.client.get(f"{base}?group_by=nonsense", headers=w.h("admin")).status_code == 422


def test_idle_report_is_admin_only(world: World) -> None:
    url = f"{API}/workspaces/{world.ws}/costs/idle"
    ok = world.client.get(url, headers=world.h("admin"))
    assert ok.status_code == 200
    body = ok.json()
    assert body["deployments"] == [] and body["notebooks"] == [] and "potential_monthly_saving" in body
    assert world.client.get(url, headers=world.h("editor")).status_code == 403
    assert world.client.get(f"{url}?deployment_days=0", headers=world.h("admin")).status_code == 422


def test_deployment_cost_not_found(world: World) -> None:
    assert world.client.get(f"{API}/deployments/nope/cost", headers=world.h("admin")).status_code == 404


# ---------------------------------------------------------------- budgets


def _spend(ws: str, project: str, micro: int, *, user_id: str | None = None) -> None:
    from pycaret_server.db import CostUsage

    with _sess() as db:
        db.add(
            CostUsage(
                workspace_id=ws, project_id=project, user_id=user_id, subject_kind="trial",
                subject_id=f"t{micro}{user_id}", bucket="final", target="server",
                ended_at=datetime.now(UTC), seconds=1.0, cost_micro=micro, currency="USD", source="worker",
            )
        )
        db.commit()


def test_budget_crud_state_and_alerts(world: World) -> None:
    base = f"{API}/workspaces/{world.ws}/costs"
    r = world.client.post(f"{base}/budgets", json={"name": "Month", "amount": 10, "warn_pct": 80}, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["state"] == "ok" and b["spent"] == 0 and b["blocking"] is False
    _spend(world.ws, world.project, 9_000_000)
    got = world.client.get(f"{base}/budgets", headers=world.h("admin")).json()
    assert got[0]["state"] == "warn" and got[0]["percent"] == 90.0
    p = world.client.patch(f"{API}/costs/budgets/{b['id']}", json={"amount": 5}, headers=world.h("admin")).json()
    assert p["state"] == "exceeded"
    alerts = world.client.get(f"{base}/alerts", headers=world.h("admin")).json()
    assert sorted(a["level"] for a in alerts) == ["exceeded", "warn"]
    world.client.get(f"{base}/budgets", headers=world.h("admin"))
    again = world.client.get(f"{base}/alerts", headers=world.h("admin")).json()
    assert len(again) == 2  # each level once per budget and month
    off = world.client.patch(f"{API}/costs/budgets/{b['id']}", json={"enabled": False}, headers=world.h("admin")).json()
    assert off["state"] == "disabled"
    assert world.client.delete(f"{API}/costs/budgets/{b['id']}", headers=world.h("admin")).status_code == 204
    gone = world.client.delete(f"{API}/costs/budgets/{b['id']}", headers=world.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "cost_budget_not_found"


def test_budget_scopes_and_permissions(world: World) -> None:
    base = f"{API}/workspaces/{world.ws}/costs/budgets"
    ok = world.client.post(
        base, json={"name": "P", "scope_kind": "project", "scope_id": world.project, "amount": 1}, headers=world.h("admin")
    )
    assert ok.status_code == 201
    for body in (
        {"name": "x", "scope_kind": "project", "amount": 1},
        {"name": "x", "scope_kind": "project", "scope_id": "nope", "amount": 1},
        {"name": "x", "scope_kind": "user", "scope_id": world.ids["outsider"], "amount": 1},
    ):
        r = world.client.post(base, json=body, headers=world.h("admin"))
        assert r.status_code == 422 and r.json()["code"] == "cost_budget_scope_invalid", body
    assert world.client.post(base, json={"name": "x", "amount": 0}, headers=world.h("admin")).status_code == 422
    assert world.client.post(base, json={"name": "x", "amount": 1}, headers=world.h("editor")).status_code == 403
    assert world.client.get(base, headers=world.h("editor")).status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/costs/alerts", headers=world.h("editor")).status_code == 403
    assert world.client.patch(f"{API}/costs/budgets/nope", json={"amount": 1}, headers=world.h("admin")).status_code == 404


def test_budget_blocks_new_runs_with_402(stage) -> None:
    w, a, ds, _run = stage
    base = f"{API}/workspaces/{w.ws}/costs/budgets"
    b = w.client.post(
        base, json={"name": "Hard cap", "amount": 1, "block_new_jobs": True}, headers=w.h("admin")
    ).json()
    assert _dispatch(w, ds, a["id"]).status_code == 202  # nothing spent yet
    _spend(w.ws, w.project, 2_000_000)
    r = _dispatch(w, ds, a["id"])
    assert r.status_code == 402, r.text
    assert r.json()["code"] == "cost_budget_blocks_new_jobs" and r.json()["params"]["name"] == "Hard cap"
    row = w.client.get(base, headers=w.h("admin")).json()[0]
    assert row["blocking"] is True
    # Reproducing is a new run too.
    _finish(_first_run(w))
    rep = w.client.post(f"{API}/runs/{_first_run(w)}/reproduce", json={}, headers=w.h("admin"))
    assert rep.status_code == 402 and rep.json()["code"] == "cost_budget_blocks_new_jobs"
    # Turning the block off lets runs through; the alert stays.
    w.client.patch(f"{API}/costs/budgets/{b['id']}", json={"block_new_jobs": False}, headers=w.h("admin"))
    assert _dispatch(w, ds, a["id"]).status_code == 202


def _first_run(w: World) -> str:
    from pycaret_server.db import Run

    with _sess() as db:
        run = (
            db.query(Run).filter(Run.experiment_id == w.experiment, Run.id != w.run)
            .order_by(Run.created_at).first()
        )
        return run.id


def test_project_budget_only_blocks_its_own_project(stage) -> None:
    w, a, ds, _run = stage
    other = w.client.post(f"{API}/workspaces/{w.ws}/projects", json={"name": "Other"}, headers=w.h("admin")).json()["id"]
    w.client.post(
        f"{API}/workspaces/{w.ws}/costs/budgets",
        json={"name": "Other only", "scope_kind": "project", "scope_id": other, "amount": 1, "block_new_jobs": True},
        headers=w.h("admin"),
    )
    _spend(w.ws, other, 5_000_000)
    assert _dispatch(w, ds, a["id"]).status_code == 202


def test_user_budget_blocks_only_that_user(stage) -> None:
    w, a, ds, _run = stage
    w.client.post(
        f"{API}/workspaces/{w.ws}/costs/budgets",
        json={"name": "Ed", "scope_kind": "user", "scope_id": w.ids["editor"], "amount": 1, "block_new_jobs": True},
        headers=w.h("admin"),
    )
    _spend(w.ws, w.project, 5_000_000, user_id=w.ids["editor"])
    blocked = _dispatch(w, ds, a["id"], "editor")
    assert blocked.status_code == 402 and blocked.json()["code"] == "cost_budget_blocks_new_jobs"
    assert _dispatch(w, ds, a["id"], "admin").status_code == 202


# ---------------------------------------------------------------- notebook hook


def test_notebook_idle_stop_hook_and_start_gate(world: World) -> None:
    from datetime import timedelta

    from pycaret_server.costs import notebook_hook as hook
    from pycaret_server.db import Notebook, NotebookSession

    with _sess() as db:
        nb = Notebook(project_id=world.project, workspace_id=world.ws, name="nb", created_by=world.ids["admin"])
        db.add(nb)
        db.flush()
        now = datetime.now(UTC)
        idle = NotebookSession(
            workspace_id=world.ws, notebook_id=nb.id, user_id=world.ids["admin"], status="running",
            started_at=now - timedelta(hours=5), last_active_at=now - timedelta(hours=4),
        )
        busy = NotebookSession(
            workspace_id=world.ws, notebook_id=nb.id, user_id=world.ids["admin"], status="running",
            started_at=now - timedelta(hours=5), last_active_at=now - timedelta(minutes=5),
        )
        db.add_all([idle, busy])
        db.commit()
        idle_id, busy_id = idle.id, busy.id
    seen: list[str] = []

    def stopper(db, sess):
        seen.append(sess.id)
        sess.status = "stopped"

    hook.set_session_stopper(stopper)
    try:
        with _sess() as db:
            assert hook.stop_idle_sessions(db, hours=0) == []  # 0 = off
            out = hook.stop_idle_sessions(db, hours=2)
        assert [o["session_id"] for o in out] == [idle_id] and seen == [idle_id]
        with _sess() as db:
            assert db.get(NotebookSession, idle_id).status == "stopped"
            assert db.get(NotebookSession, busy_id).status == "running"
    finally:
        hook.set_session_stopper(None)
    # The start gate is the budget block.
    world.client.post(
        f"{API}/workspaces/{world.ws}/costs/budgets",
        json={"name": "All", "amount": 1, "block_new_jobs": True},
        headers=world.h("admin"),
    )
    _spend(world.ws, world.project, 3_000_000)
    from pycaret_server.errors import ApiError

    with _sess() as db, pytest.raises(ApiError) as exc:
        hook.check_notebook_start(db, world.ws, world.ids["admin"])
    assert exc.value.status_code == 402


# ---------------------------------------------------------------- scopes


def test_required_scopes_of_the_new_routes() -> None:
    from pycaret_server.auth.scopes import required_scopes

    p = "/api/v1"
    assert required_scopes("GET", f"{p}/runs/{{run_id}}/repro") == {"read"}
    assert required_scopes("GET", f"{p}/runs/{{run_id}}/environment") == {"read"}
    assert required_scopes("POST", f"{p}/runs/{{run_id}}/repro") == {"track"}
    assert required_scopes("POST", f"{p}/runs/{{run_id}}/reproduce") == {"write"}
    assert required_scopes("GET", f"{p}/workspaces/{{workspace_id}}/costs/summary") == {"read"}
    assert required_scopes("PUT", f"{p}/workspaces/{{workspace_id}}/costs/prices/{{target}}") == {"write"}
    assert required_scopes("POST", f"{p}/workspaces/{{workspace_id}}/costs/budgets") == {"write"}
    assert required_scopes("DELETE", f"{p}/costs/budgets/{{budget_id}}") == {"write"}


def _mint(w: World, scopes: list[str]) -> dict[str, str]:
    r = w.client.post(f"{API}/auth/api-keys", headers=w.h("admin"), json={"name": "k", "scopes": scopes})
    assert r.status_code == 201, r.text
    return {"X-API-Key": r.json()["token"]}


def test_api_key_scopes_on_repro_and_cost_routes(stage) -> None:
    w, _a, _ds, run_id = stage
    _finish(run_id)
    read = _mint(w, ["read"])
    assert w.client.get(f"{API}/runs/{run_id}/repro", headers=read).status_code == 200
    assert w.client.get(f"{API}/runs/{run_id}/cost", headers=read).status_code == 200
    assert w.client.get(f"{API}/workspaces/{w.ws}/costs/summary", headers=read).status_code == 200
    assert w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=read).status_code == 403
    assert w.client.post(f"{API}/workspaces/{w.ws}/costs/budgets", json={"name": "x", "amount": 1}, headers=read).status_code == 403
    assert w.client.put(f"{API}/workspaces/{w.ws}/costs/prices/default", json={}, headers=read).status_code == 403
    # A logging-only key may report provenance of a run of its own code, and nothing else.
    track = _mint(w, ["track"])
    ok = w.client.post(f"{API}/runs/{w.run}/repro", json={"git_commit": COMMIT}, headers=track)
    assert ok.status_code == 201, ok.text
    assert w.client.get(f"{API}/runs/{run_id}/repro", headers=track).status_code == 403
    assert w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=track).status_code == 403
    write = _mint(w, ["write"])
    assert w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=write).status_code == 202


def test_new_routes_are_documented_with_registered_tags(client) -> None:  # noqa: F811
    spec = client.get("/api/v1/openapi.json").json()
    tags = {t["name"]: t.get("description") for t in spec.get("tags", [])}
    for tag in ("reproducibility", "costs"):
        assert tags.get(tag), tag
    for path in (
        "/api/v1/runs/{run_id}/repro",
        "/api/v1/runs/{run_id}/reproduce",
        "/api/v1/workspaces/{workspace_id}/costs/budgets",
        "/api/v1/runs/{run_id}/cost",
    ):
        assert path in spec["paths"], path


def test_usage_counters_behind_the_usage_page(stage) -> None:
    from pycaret_server.costs import limits

    w, _a, _ds, run_id = stage
    with _sess() as db:
        assert limits.reproductions_today(db, w.ws) == 0 and limits.budget_count(db, w.ws) == 0
    _finish(run_id)
    w.client.post(f"{API}/runs/{run_id}/reproduce", json={}, headers=w.h("admin"))
    w.client.post(f"{API}/workspaces/{w.ws}/costs/budgets", json={"name": "B", "amount": 5}, headers=w.h("admin"))
    with _sess() as db:
        assert limits.reproductions_today(db, w.ws) == 1 and limits.budget_count(db, w.ws) == 1


def test_usage_item_keys_include_the_new_caps() -> None:
    from pycaret_server.api.billing import UsageItem

    UsageItem(key="reproductions", label="x", current=1, max=10, unit="count", period="day")
    UsageItem(key="cost_budgets", label="x", current=1, max=5, unit="count")
