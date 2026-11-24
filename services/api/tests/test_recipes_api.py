"""Per-algorithm recipes through the API: variants, entries, trials, ensembles."""

from __future__ import annotations

import json
from collections.abc import Generator

import pytest
from _timeouts import scaled, scaled_s
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

IRIS = ["sepal length (cm)", "sepal width (cm)", "petal length (cm)", "petal width (cm)"]


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()
    event_broker.clear()


def _project(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    pid = client.post(f"/api/v1/workspaces/{ws}/projects", json={"name": "P"}, headers=headers)
    return headers, pid.json()["id"]


_n = [0]


def _spec(client, headers, pid, selection, *, variants=None, steps=None, expect=201):
    _n[0] += 1
    body = {
        "name": f"R{_n[0]}",
        "task": "classification",
        "target_column": "target",
        "steps": steps or [],
        "model_selection": selection,
    }
    if variants is not None:
        body["recipe_variants"] = variants
    r = client.post(f"/api/v1/projects/{pid}/pipeline-specs", json=body, headers=headers)
    assert r.status_code == expect, r.text
    return r.json()


def _robust(columns):
    return {
        "id": "rs",
        "type": "robust_scaler",
        "columns": columns,
        "params": {},
        "enabled": True,
    }


def _entry(model_id, recipe=None):
    entry = {"id": model_id, "mode": "auto", "params": {}}
    if recipe is not None:
        entry["recipe"] = recipe
    return entry


# ------------------------------------------------------------- validation


def test_old_specs_carry_no_recipes(client) -> None:
    from pycaret_server.api.model_selection import run_plan_from_selection

    selection = {"models": [_entry("lr"), _entry("rf")]}
    headers, pid = _project(client)
    spec = _spec(client, headers, pid, selection)
    assert spec["recipe_variants"] == []
    assert spec["model_selection"] == selection
    _plan, _model, params = run_plan_from_selection(selection, "classification")
    assert "trial_entries" not in params and params["include"] == ["lr", "rf"]


def test_variants_round_trip_and_are_validated_like_steps(client) -> None:
    headers, pid = _project(client)
    variants = [{"id": "v1", "name": "Robust", "steps": [_robust(IRIS[:2])]}]
    spec = _spec(client, headers, pid, {"models": [_entry("knn")]}, variants=variants)
    assert spec["recipe_variants"] == variants
    assert spec["model_selection"]["recipe_variants"] == variants

    bad_params = [{"id": "v1", "name": "x", "steps": [{**_robust([]), "type": "nope"}]}]
    r = client.post(
        f"/api/v1/projects/{pid}/pipeline-specs",
        json={
            "name": "bad",
            "task": "classification",
            "target_column": "target",
            "recipe_variants": bad_params,
        },
        headers=headers,
    )
    assert r.status_code == 422
    assert r.json()["code"] == "step_unknown_type"
    assert r.json()["params"]["variant_id"] == "v1"

    for variants_in, code in (
        ([{"id": "a b", "name": "x", "steps": []}], "recipe_variant_id_invalid"),
        (
            [{"id": "a", "name": "x", "steps": []}, {"id": "a", "name": "y", "steps": []}],
            "recipe_variant_id_duplicate",
        ),
        ([{"id": "a", "name": " ", "steps": []}], "recipe_variant_name_invalid"),
    ):
        r = client.post(
            f"/api/v1/projects/{pid}/pipeline-specs",
            json={"name": "bad2", "task": "classification", "recipe_variants": variants_in},
            headers=headers,
        )
        assert r.status_code == 422 and r.json()["code"] == code, r.text


def test_entries_pick_a_recipe_and_the_same_algorithm_may_repeat(client) -> None:
    from pycaret_server.api.model_selection import run_plan_from_selection

    headers, pid = _project(client)
    variants = [{"id": "v1", "name": "Robust", "steps": [_robust(IRIS[:2])]}]
    models = [
        _entry("knn", {"mode": "base"}),
        _entry("knn", {"mode": "auto"}),
        _entry("knn", {"mode": "custom", "variant_id": "v1"}),
    ]
    spec = _spec(client, headers, pid, {"models": models}, variants=variants)
    _plan, _id, params = run_plan_from_selection(spec["model_selection"], "classification")
    assert [e["key"] for e in params["trial_entries"]] == ["knn", "knn@auto", "knn@v1"]
    assert params["include"] == ["knn"] and "recipe_variants" not in params

    def invalid(models_in, code):
        r = client.post(
            f"/api/v1/projects/{pid}/pipeline-specs",
            json={
                "name": f"x{len(str(models_in))}",
                "task": "classification",
                "model_selection": {"models": models_in},
                "recipe_variants": variants,
            },
            headers=headers,
        )
        assert r.status_code == 422 and r.json()["code"] == code, r.text

    invalid(
        [_entry("knn", {"mode": "auto"}), _entry("knn", {"mode": "auto"})],
        "model_model_id_is_listed_more_than",
    )
    invalid([_entry("knn", {"mode": "custom", "variant_id": "gone"})], "recipe_variant_not_found")
    invalid([_entry("knn", {"mode": "weird"})], "recipe_mode_invalid")
    invalid([_entry("knn", "auto")], "recipe_must_be_object")


def test_updating_keeps_variants_unless_replaced(client) -> None:
    headers, pid = _project(client)
    variants = [{"id": "v1", "name": "Robust", "steps": [_robust(IRIS[:2])]}]
    spec = _spec(client, headers, pid, {"models": [_entry("knn")]}, variants=variants)
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec['id']}",
        json={"model_selection": {"models": [_entry("rf")]}},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["recipe_variants"] == variants
    r = client.patch(
        f"/api/v1/pipeline-specs/{r.json()['id']}", json={"recipe_variants": []}, headers=headers
    )
    assert (
        r.json()["recipe_variants"] == [] and "recipe_variants" not in r.json()["model_selection"]
    )


def test_validate_checks_variant_steps_against_the_columns(client) -> None:
    headers, pid = _project(client)
    variants = [{"id": "v1", "name": "Robust", "steps": [_robust(["missing"])]}]
    spec = _spec(client, headers, pid, {"models": [_entry("knn")]}, variants=variants)
    body = {"available_columns": {c: "numeric" for c in IRIS}}
    r = client.post(f"/api/v1/pipeline-specs/{spec['id']}/validate", json=body, headers=headers)
    out = r.json()
    assert out["valid"] is False and out["errors"][0]["variant_id"] == "v1"
    r = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/validate",
        json={**body, "recipe_variants": []},
        headers=headers,
    )
    assert r.json()["valid"] is True


# -------------------------------------------------------------- training


def _wait_run(client, headers, run_id) -> dict:
    run = client.post(
        f"/api/v1/runs/{run_id}/wait?timeout_s={scaled_s(240)}", headers=headers
    ).json()
    assert run["status"] == "succeeded", run.get("error")
    return run


def _wait_trial(client, headers, run_id, trial_id) -> dict:
    import time

    deadline = time.monotonic() + scaled(180)
    while time.monotonic() < deadline:
        items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
        row = next(t for t in items if t["id"] == trial_id)
        if row["status"] not in ("queued", "running"):
            return row
        time.sleep(0.3)
    raise AssertionError("trial did not finish")


def _load(trial_id: str):
    import cloudpickle

    from pycaret_server.db import Trial, get_session
    from pycaret_server.storage import get_object_store

    s = get_session()
    try:
        uri = s.get(Trial, trial_id).stored_path
    finally:
        s.close()
    return cloudpickle.loads(get_object_store().get_bytes(uri))


def _iris_rows(n: int = 12) -> list[dict]:
    from sklearn.datasets import load_iris

    frame = load_iris(as_frame=True).frame
    return frame.drop(columns="target").head(n).to_dict(orient="records")


def test_each_trial_trains_on_its_own_recipe(client) -> None:
    import pandas as pd

    headers, pid = _project(client)
    variants = [{"id": "v1", "name": "Robust", "steps": [_robust(IRIS[:2])]}]
    models = [
        _entry("knn", {"mode": "base"}),
        _entry("knn", {"mode": "auto"}),
        _entry("rf", {"mode": "auto"}),
        _entry("lr", {"mode": "custom", "variant_id": "v1"}),
    ]
    spec = _spec(client, headers, pid, {"models": models}, variants=variants)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    _wait_run(client, headers, run_id)
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    by_name = {t["name"]: t for t in items}
    assert set(by_name) == {"knn", "knn@auto", "rf@auto", "lr@v1", "baseline"}

    base = by_name["knn"]["recipe"]
    assert (base["mode"], base["steps"], base["notes"]) == ("base", [], [])
    auto = by_name["knn@auto"]["recipe"]
    assert auto["mode"] == "auto"
    assert [n["code"] for n in auto["notes"]] == ["recipe_scaling_added"]
    assert [s["type"] for s in auto["steps"]] == ["_auto_scale"]
    assert [n["code"] for n in by_name["rf@auto"]["recipe"]["notes"]] == ["recipe_base_used"]
    custom = by_name["lr@v1"]["recipe"]
    assert (custom["mode"], custom["variant_id"], custom["name"]) == ("custom", "v1", "Robust")
    assert [s["type"] for s in custom["steps"]] == ["robust_scaler"]
    assert any(d["kind"] == "auto_scale" for d in auto["applied"])

    # Scaling a distance model helps; the same algorithm is two trials.
    assert (
        by_name["knn@auto"]["metrics"]["Accuracy"] >= by_name["knn"]["metrics"]["Accuracy"] - 0.05
    )

    # Every variant predicts online from raw rows.
    raw = pd.DataFrame(_iris_rows())
    for name in ("knn", "knn@auto", "rf@auto", "lr@v1"):
        model = _load(by_name[name]["id"])
        assert len(model.predict(raw)) == len(raw)

    # A blend of members with different recipes keeps each member's recipe.
    a, b = by_name["knn@auto"]["id"], by_name["lr@v1"]["id"]
    blend = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": [a, b], "method": "soft"},
        headers=headers,
    )
    assert blend.status_code == 202, blend.text
    row = _wait_trial(client, headers, run_id, blend.json()["id"])
    assert row["status"] == "succeeded", row["error"]
    assert row["recipe"]["mode"] == "members"
    assert [m["recipe"]["mode"] for m in row["recipe"]["members"]] == ["auto", "custom"]
    assert len(_load(row["id"]).predict(raw)) == len(raw)

    # Retraining dispatches the same spec: the same trials with the same recipes.
    again = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    ).json()["id"]
    _wait_run(client, headers, again)
    items2 = client.get(f"/api/v1/runs/{again}/trials", headers=headers).json()["items"]
    assert {t["name"]: json.dumps(t["recipe"]["notes"]) for t in items2} == {
        t["name"]: json.dumps(t["recipe"]["notes"]) for t in items
    }


def test_a_tuned_trial_keeps_its_recipe(client) -> None:
    headers, pid = _project(client)
    selection = {
        "models": [
            {
                **_entry("knn", {"mode": "auto"}),
                "tuning": {"method": "random", "n_iter": 3, "folds": 2},
            }
        ]
    }
    spec = _spec(client, headers, pid, selection)
    run_id = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    ).json()["id"]
    _wait_run(client, headers, run_id)
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    tuned = next(t for t in items if t["name"] == "knn@auto")
    assert tuned["recipe"]["mode"] == "auto"
    pipeline = _load(tuned["id"])
    import pandas as pd

    assert len(pipeline.predict(pd.DataFrame(_iris_rows()))) == 12
