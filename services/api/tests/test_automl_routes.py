"""AutoML routes: limits, insights, search log, compare, blueprint, quick challenger; caps and settings."""

from __future__ import annotations

import io

import joblib
import pytest
from _project_world import World, client, make_world  # noqa: F401
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline as SkPipeline
from sklearn.preprocessing import StandardScaler

from pycaret_server.automl import modes
from pycaret_server.errors import ApiError


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _fit_store(name: str) -> tuple[str, str]:
    import hashlib

    from sklearn.datasets import make_classification

    from pycaret_server.storage import get_object_store

    x, y = make_classification(n_samples=60, n_features=4, random_state=0)
    model = SkPipeline([("scale", StandardScaler()), ("lr", LogisticRegression())]).fit(x, y)
    buf = io.BytesIO()
    joblib.dump(model, buf)
    data = buf.getvalue()
    return get_object_store().put_bytes(f"t/{name}.pkl", data), hashlib.sha256(data).hexdigest()


def _trial(w: World, model_id: str, metrics: dict, **extra) -> str:
    from pycaret_server.db import Trial

    with _session() as db:
        t = Trial(
            run_id=w.run,
            experiment_id=w.experiment,
            workspace_id=w.ws,
            model_id=model_id,
            status="succeeded",
            metrics=metrics,
            **extra,
        )
        db.add(t)
        db.commit()
        return t.id


def _get(w: World, path: str, who: str = "viewer", **params):
    return w.client.get(f"/api/v1{path}", params=params, headers=w.h(who))


# ------------------------------------------------------------------ limits


def test_limits_lists_modes_and_search_shape(world: World) -> None:
    r = _get(world, "/automl/limits", experiment_id=world.experiment)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["modes"] == ["quick", "autopilot", "comprehensive", "manual"]
    assert body["search"]["autopilot_sample"] == pytest.approx(0.32)
    assert body["search"]["autopilot_top"] == 4
    assert body["max_models"]["max"] == 100


def test_limits_by_workspace(world: World) -> None:
    r = _get(world, "/automl/limits", workspace_id=world.ws)
    assert r.status_code == 200 and "cap" in r.json()["max_models"]
    assert _get(world, "/automl/limits", who="outsider", workspace_id=world.ws).status_code == 403


def test_limits_unknown_experiment_and_outsider(world: World) -> None:
    assert _get(world, "/automl/limits", experiment_id="nope").status_code == 404
    assert _get(world, "/automl/limits", who="outsider", experiment_id=world.experiment).status_code in (403, 404)


def test_search_shape_is_configurable(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AUTOML_AUTOPILOT_SAMPLE", "0.5")
    monkeypatch.setenv("PYCARET_AUTOML_AUTOPILOT_TOP", "6")
    get_settings.cache_clear()
    try:
        body = _get(world, "/automl/limits").json()
        assert body["search"]["autopilot_sample"] == 0.5 and body["search"]["autopilot_top"] == 6
        s = modes.parse({"mode": "autopilot"})
        assert modes.stage_one_sample("classification", s) == 0.5
        assert modes.stage_two_size(s) == 6
    finally:
        get_settings.cache_clear()


def test_sample_of_one_means_all_rows(monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AUTOML_AUTOPILOT_SAMPLE", "1.0")
    get_settings.cache_clear()
    try:
        assert modes.stage_one_sample("classification", modes.parse({"mode": "autopilot"})) is None
    finally:
        get_settings.cache_clear()


# -------------------------------------------------------------------- caps


def test_apply_caps_cuts_and_reports() -> None:
    s = modes.parse({"mode": "comprehensive", "max_models": 80})
    capped, cut = modes.apply_caps(s, 30, 20)
    assert (capped.max_models, capped.max_minutes) == (30, 20)
    assert cut == {"max_models": 30, "max_minutes": 20}
    ok, none = modes.apply_caps(modes.parse({"mode": "quick", "max_models": 5, "max_minutes": 3}), 30, 20)
    assert (ok.max_models, ok.max_minutes) == (5, 3) and none == {}
    free, cut = modes.apply_caps(s, None, None)
    assert free.max_models == 80 and cut == {}


def test_evaluation_plan_has_automl_caps() -> None:
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    lim = PlanLimits(**DEFAULT_PLAN_LIMITS["evaluation"])
    assert lim.max_automl_models and lim.max_automl_minutes
    assert PlanLimits(**DEFAULT_PLAN_LIMITS["evaluation"]).max_automl_models <= modes.MAX_MODELS_CAP


def test_plan_block_records_the_cut() -> None:
    s, cut = modes.apply_caps(modes.parse({"mode": "autopilot"}), 30, 30)
    block = modes.plan_block("classification", s, ["rf"], [], cut)
    assert block["capped_by_account"] == {"max_models": 30, "max_minutes": 30}
    assert block["max_models"] == 30


# ---------------------------------------------------------------- insights


def test_insights_and_log(world: World) -> None:
    a = _trial(world, "rf", {"Accuracy": 0.9, "F1": 0.88}, duration_ms=2000, size_bytes=5000)
    b = _trial(world, "lr", {"Accuracy": 0.89, "F1": 0.87}, duration_ms=100, size_bytes=900)
    r = _get(world, f"/runs/{world.run}/automl/insights", metric="Accuracy")
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert {x["trial_id"] for x in rows} >= {a, b}
    assert rows[0]["trial_id"] == a
    assert _get(world, f"/runs/{world.run}/automl/insights", who="outsider").status_code in (403, 404)
    log = _get(world, f"/runs/{world.run}/automl/log")
    assert log.status_code == 200, log.text


def test_compare_validates_count_and_ids(world: World) -> None:
    a = _trial(world, "rf", {"Accuracy": 0.9})
    b = _trial(world, "lr", {"Accuracy": 0.8})
    r = _get(world, f"/runs/{world.run}/automl/compare", trial_ids=f"{a},{b}")
    assert r.status_code == 200, r.text
    rows = r.json()["trials"]
    assert rows[1]["diff_to_first"]["Accuracy"] == pytest.approx(-0.1)
    one = _get(world, f"/runs/{world.run}/automl/compare", trial_ids=a)
    assert one.status_code == 422 and one.json()["code"] == "automl_compare_count"
    miss = _get(world, f"/runs/{world.run}/automl/compare", trial_ids=f"{a},zzz")
    assert miss.status_code == 404
    seven = ",".join(f"t{i}" for i in range(7))
    assert _get(world, f"/runs/{world.run}/automl/compare", trial_ids=seven).status_code == 422


# --------------------------------------------------------------- blueprint


def test_blueprint_of_a_stored_pipeline(world: World) -> None:
    path, sha = _fit_store("bp")
    tid = _trial(world, "lr", {"Accuracy": 0.9}, stored_path=path, sha256=sha)
    r = _get(world, f"/runs/{world.run}/trials/{tid}/blueprint")
    assert r.status_code == 200, r.text
    body = r.json()
    kinds = [n["kind"] for n in body["nodes"]]
    assert kinds[0] == "input" and kinds[-1] == "output" and "model" in kinds
    assert body["edges"]


def test_blueprint_needs_a_trained_model(world: World) -> None:
    from pycaret_server.db import Trial

    tid = _trial(world, "lr", {})
    with _session() as db:
        db.get(Trial, tid).status = "running"
        db.commit()
    r = _get(world, f"/runs/{world.run}/trials/{tid}/blueprint")
    assert r.status_code == 409 and r.json()["code"] == "blueprint_trial_not_ready"


# -------------------------------------------------------------- challenger


def test_challenger_needs_a_deployment(world: World) -> None:
    tid = _trial(world, "lr", {})
    r = world.client.post(
        f"/api/v1/runs/{world.run}/trials/{tid}/challenger", json={}, headers=world.h("admin")
    )
    assert r.status_code == 422 and r.json()["code"] == "challenger_deployment_required"


def test_challenger_promotes_then_adds(world: World, monkeypatch) -> None:
    from pycaret_server import serving
    from pycaret_server.db import Deployment, Pipeline

    monkeypatch.setattr(serving.DeploymentRegistry, "input_columns", lambda self, slug, path: ["x"])
    path, sha = _fit_store("ch")
    tid = _trial(world, "lr", {"Accuracy": 0.9}, stored_path=path, sha256=sha)
    with _session() as db:
        champ = Pipeline(workspace_id=world.ws, name="champ", stored_path="file:///c.pkl",
                         created_by=world.ids["admin"])
        db.add(champ)
        db.flush()
        dep = Deployment(workspace_id=world.ws, pipeline_id=champ.id, endpoint_slug="dep-x",
                         status="active", auth_mode="workspace", created_by=world.ids["admin"])
        db.add(dep)
        db.commit()
        dep_id = dep.id
    url = f"/api/v1/runs/{world.run}/trials/{tid}/challenger"
    viewer = world.client.post(url, json={"deployment_id": dep_id}, headers=world.h("viewer"))
    assert viewer.status_code in (403, 404)
    r = world.client.post(url, json={"deployment_id": dep_id, "label": "new"}, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["promoted"] is True and body["challenger"]["mode"] == "shadow"
    again = world.client.post(url, json={"deployment_id": dep_id}, headers=world.h("admin"))
    assert again.status_code == 409 and again.json()["code"] == "challenger_already_added"


# ------------------------------------------------------------- modes unit


def test_mode_validation_codes() -> None:
    with pytest.raises(ApiError) as exc:
        modes.parse({"mode": "turbo"})
    assert exc.value.code == "automl_mode_invalid"
    with pytest.raises(ApiError) as exc:
        modes.parse({"mode": "quick", "max_models": 0})
    assert exc.value.code == "automl_setting_invalid"


def test_openapi_registers_the_automl_tag(world: World) -> None:
    spec = world.client.get("/openapi.json").json()
    tags = {t["name"]: t.get("description") for t in spec["tags"]}
    assert tags.get("automl")
    paths = spec["paths"]
    assert "/api/v1/runs/{run_id}/automl/insights" in paths
    assert "/api/v1/runs/{run_id}/trials/{trial_id}/forecast/backtest" in paths
