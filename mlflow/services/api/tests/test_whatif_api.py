"""What-if routes on a real trained run: access, caps, rate limits, nothing written."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 200
    income = rng.normal(50, 15, n)
    debt = rng.normal(20, 8, n)
    return pd.DataFrame(
        {
            "income": income.round(1),
            "debt": debt.round(1),
            "age": rng.integers(20, 70, n),
            "region": rng.choice(["north", "south"], n),
            "y": np.where(income - 1.5 * debt + rng.normal(0, 3, n) > 25, "yes", "no"),
        }
    )


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    h = w.h("admin")
    r = client.post(
        f"/api/v1/pipeline-specs/{w.spec}/execute",
        json={"data_inline": _frame().to_dict("records")},
        headers=h,
    )
    assert r.status_code < 300, r.text
    run = r.json().get("run_id") or r.json()["id"]
    deadline = time.time() + scaled(120)
    while time.time() < deadline:
        status = client.get(f"/api/v1/runs/{run}", headers=h).json()["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert status == "succeeded"
    trials = client.get(f"/api/v1/runs/{run}/trials", headers=h).json()
    trials = trials["items"] if isinstance(trials, dict) else trials
    w.run = run
    w.trial = next(t for t in trials if t["model_id"] == "lr" and not t.get("is_baseline"))["id"]
    return w


def _url(w: World, tail: str = "") -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/whatif{tail}"


def _deployment(w: World) -> str:
    from pycaret_server.db import Deployment, Pipeline, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        t = db.get(Trial, w.trial)
        p = Pipeline(
            workspace_id=w.ws,
            name="wi",
            stored_path=t.stored_path,
            origin_run_id=w.run,
            created_by=w.ids["admin"],
        )
        db.add(p)
        db.flush()
        t.fitted_pipeline_id = p.id
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            endpoint_slug="whatif-dep",
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id


def _declined_row(w: World) -> dict:
    meta = w.client.get(_url(w), headers=w.h("admin")).json()
    row = dict(meta["samples"][0]["values"])
    row.update(income=30.0, debt=30.0)
    return row


def test_meta_predict_sensitivity_and_changes(world: World) -> None:
    c, h = world.client, world.h("admin")
    meta = c.get(_url(world), headers=h).json()
    by = {f["name"]: f for f in meta["features"]}
    assert set(by) == {"income", "debt", "age", "region"}
    assert by["age"]["blocked"] == "protected" and not by["age"]["changeable"]
    assert by["income"]["changeable"] and by["region"]["kind"] == "choice"
    assert meta["task"] == "classification" and meta["classes"] == ["no", "yes"]
    assert 0 < len(meta["samples"]) <= 40 and "actual" in meta["samples"][0]

    row = _declined_row(world)
    pred = c.post(_url(world, "/predict"), json={"row": row}, headers=h).json()
    assert pred["prediction"] == "no" and abs(sum(pred["probabilities"].values()) - 1) < 1e-6
    assert pred["reasons"] and pred["row"]["income"] == 30.0

    line = c.post(
        _url(world, "/sensitivity"),
        json={"row": row, "feature": "income", "positive_class": "yes"},
        headers=h,
    ).json()
    assert line["feature"] == "income" and len(line["points"]) >= 10
    assert line["points"][-1]["score"] > line["points"][0]["score"]

    body = {"row": row, "features": ["income", "debt"], "goal": {"class": "yes"}}
    res = c.post(_url(world, "/changes"), json=body, headers=h).json()
    assert res["found"] and res["suggestions"][0]["prediction"] == "yes"
    assert res["suggestions"][0]["text"]["en"] and res["suggestions"][0]["text"]["es"]
    again = c.post(_url(world, "/changes"), json=body, headers=h).json()
    assert again["suggestions"] == res["suggestions"]


def test_changes_refuses_protected_and_bad_requests(world: World) -> None:
    c, h = world.client, world.h("admin")
    row = _declined_row(world)
    goal = {"class": "yes"}

    def post(**kw):
        return c.post(_url(world, "/changes"), json={"row": row, "goal": goal, **kw}, headers=h)

    r = post(features=["age"])
    assert r.status_code == 422 and r.json()["code"] == "whatif_feature_not_changeable"
    assert post(features=[]).json()["code"] == "whatif_changes_features_count"
    four = ["income", "debt", "region", "age"]
    assert post(features=four).json()["code"] == "whatif_changes_features_count"
    assert post(features=["ghost"]).json()["code"] == "whatif_unknown_feature"
    assert post(features=["income"], goal={"class": "maybe"}).json()["code"] == "whatif_bad_goal"
    r = c.post(_url(world, "/predict"), json={"row": {"income": "lots"}}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "whatif_bad_value"
    big = {"row": {f"k{i}": 1 for i in range(400)}}
    assert c.post(_url(world, "/predict"), json=big, headers=h).json()["code"] == "whatif_row_too_large"


def test_not_for_other_model_types(world: World, monkeypatch) -> None:
    monkeypatch.setattr("pycaret_server.api.plots._resolve_run_task", lambda run: "clustering")
    r = world.client.get(_url(world), headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "whatif_not_available_for_task"


def test_access_follows_the_model_and_nothing_is_written(world: World) -> None:
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    c = world.client
    body = {"row": {"income": 40}}
    for who, ok in (("admin", True), ("viewer", True), ("outsider", False)):
        r = c.post(_url(world, "/predict"), json=body, headers=world.h(who))
        assert (r.status_code == 200) is ok, (who, r.status_code, r.text)
        g = c.get(_url(world), headers=world.h(who))
        assert (g.status_code == 200) is ok
    assert c.post(_url(world, "/predict"), json=body).status_code == 401
    with sess_mod.session_factory() as db:
        assert db.query(PredictionLog).count() == 0


def test_rate_limits_per_user(world: World) -> None:
    from pycaret_server.config import get_settings

    s = get_settings()
    s.rate_limit_whatif_search = 2
    s.rate_limit_whatif = 4
    c, h = world.client, world.h("admin")
    row = _declined_row(world)  # one meta call
    body = {"row": row, "features": ["income"], "goal": {"class": "yes"}}
    codes = [c.post(_url(world, "/changes"), json=body, headers=h).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    # The cheap calls have their own budget: meta (1) + three more predictions, then 429.
    ok = [c.post(_url(world, "/predict"), json={"row": row}, headers=h).status_code for _ in range(4)]
    assert ok == [200, 200, 200, 429]
    # Another user is not affected.
    assert c.post(_url(world, "/predict"), json={"row": row}, headers=world.h("viewer")).status_code == 200


def test_demo_accounts_get_the_lower_limit(world: World) -> None:
    from pycaret_server import demo
    from pycaret_server.api import whatif as api

    class U:
        id = "demo-user"
        is_demo = True

    assert demo.is_demo(U())
    from pycaret_server.config import get_settings

    s = get_settings()
    assert s.rate_limit_whatif_demo < s.rate_limit_whatif
    assert s.rate_limit_whatif_search_demo < s.rate_limit_whatif_search
    assert api._limit  # the demo choice lives in one place


def test_deployment_routes(world: World) -> None:
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    dep = _deployment(world)
    base = f"/api/v1/deployments/{dep}/whatif"
    c = world.client
    meta = c.get(base, headers=world.h("viewer"))
    assert meta.status_code == 200, meta.text
    row = dict(meta.json()["samples"][0]["values"])
    row.update(income=30.0, debt=30.0)
    r = c.post(base + "/predict", json={"row": row}, headers=world.h("viewer"))
    assert r.status_code == 200 and r.json()["prediction"] == "no"
    r = c.post(
        base + "/changes",
        json={"row": row, "features": ["income"], "goal": {"class": "yes"}},
        headers=world.h("viewer"),
    )
    assert r.status_code == 200 and r.json()["found"]
    r = c.post(
        base + "/sensitivity",
        json={"row": row, "feature": "debt"},
        headers=world.h("viewer"),
    )
    assert r.status_code == 200
    # Same workspace gate as predicting: strangers and anonymous callers are out.
    assert c.get(base, headers=world.h("outsider")).status_code in (403, 404)
    assert c.post(base + "/predict", json={"row": row}, headers=world.h("outsider")).status_code in (
        403,
        404,
    )
    assert c.get(base).status_code == 401
    # No prediction log, no counter.
    with sess_mod.session_factory() as db:
        from pycaret_server.db import Deployment

        assert db.query(PredictionLog).count() == 0
        assert db.get(Deployment, dep).inference_count == 0


def test_paused_deployment_is_refused(world: World) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    dep = _deployment(world)
    with sess_mod.session_factory() as db:
        db.get(Deployment, dep).status = "paused"
        db.commit()
    r = world.client.get(f"/api/v1/deployments/{dep}/whatif", headers=world.h("admin"))
    assert r.status_code == 409
