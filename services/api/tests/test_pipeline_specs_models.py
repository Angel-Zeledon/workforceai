"""Per-algorithm hyperparameters in ``PipelineSpec.model_selection.models``."""

from __future__ import annotations

import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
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
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_orchestrator()


def _bootstrap_and_project(client: TestClient) -> tuple[dict, str]:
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
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers)
    return headers, r.json()["id"]


_counter = [0]


def _create(client, headers, project_id, selection, task="classification"):
    _counter[0] += 1
    return client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": f"S{_counter[0]}",
            "task": task,
            "target_column": "target",
            "steps": [],
            "model_selection": selection,
        },
        headers=headers,
    )


def _manual(model_id: str, params: dict) -> dict:
    return {"models": [{"id": model_id, "mode": "manual", "params": params}]}


@pytest.mark.parametrize(
    "selection",
    [
        {"mode": "single", "model_id": "lr"},
        {"mode": "compare", "include": ["lr", "rf"], "n_select": 2},
        {"mode": "compare", "models": []},
    ],
)
def test_old_shapes_still_accepted(client, selection):
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, selection)
    assert r.status_code == 201, r.text
    assert r.json()["model_selection"] == selection


def test_valid_manual_params_accepted(client):
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "models": [
            {"id": "rf", "mode": "manual", "params": {"n_estimators": 50, "criterion": "entropy"}},
            {"id": "lr", "mode": "auto", "params": {}},
        ]
    }
    r = _create(client, headers, pid, selection)
    assert r.status_code == 201, r.text
    # Search-space ranges are hints; the hard limit (10000 trees) is enforced.
    assert _create(client, headers, pid, _manual("rf", {"n_estimators": 9000})).status_code == 201
    r = _create(client, headers, pid, _manual("rf", {"n_estimators": 100000}))
    assert r.status_code == 422 and r.json()["code"] == "param_out_of_range", r.text
    # None is legal where the default is None; bool is legal for bool kinds.
    ok = _manual("rf", {"max_depth": None, "bootstrap": False, "min_impurity_decrease": 1})
    assert _create(client, headers, pid, ok).status_code == 201


@pytest.mark.parametrize(
    ("selection", "needles"),
    [
        (_manual("not_a_model", {}), ["not_a_model"]),
        (_manual("rf", {"bogus": 1}), ["rf", "bogus"]),
        (_manual("rf", {"criterion": "nope"}), ["rf", "criterion"]),
        (_manual("rf", {"n_estimators": 2.5}), ["rf", "n_estimators"]),
        (_manual("rf", {"n_estimators": True}), ["rf", "n_estimators"]),
        (_manual("rf", {"n_estimators": "50"}), ["rf", "n_estimators"]),
        (_manual("rf", {"min_impurity_decrease": "x"}), ["rf", "min_impurity_decrease"]),
        (_manual("rf", {"bootstrap": "yes"}), ["rf", "bootstrap"]),
        (_manual("rf", {"bootstrap": 1}), ["rf", "bootstrap"]),
        ({"models": [{"id": "rf", "mode": "weird"}]}, ["rf", "mode"]),
        ({"models": "rf"}, ["models"]),
        ({"models": [{"id": "not_a_model", "mode": "auto"}]}, ["not_a_model"]),
        (
            {"models": [{"id": "rf", "mode": "auto"}, {"id": "rf", "mode": "manual"}]},
            ["rf", "more than once"],
        ),
        (_manual("rf", {"bootstrap": 1}), ["bootstrap"]),
        (_manual("rf", {"criterion": True}), ["criterion"]),
        ({"models": [{"id": "rf", "mode": "manual", "params": []}]}, ["params"]),
        ({"models": [{"id": "rf", "mode": "manual", "params": 0}]}, ["params"]),
        ({"models": [{"id": "rf", "mode": "manual", "params": ""}]}, ["params"]),
    ],
)
def test_invalid_manual_params_rejected_on_create(client, selection, needles):
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, selection)
    assert r.status_code == 422, r.text
    detail = str(r.json())
    for needle in needles:
        assert needle in detail


def test_mistyped_card_and_default_shortcut(client):
    headers, pid = _bootstrap_and_project(client)
    for value in ("sqrt", "log2", 0.5, None):
        r = _create(client, headers, pid, _manual("rf", {"max_features": value}))
        assert r.status_code == 201, (value, r.text)


def test_default_equality_shortcut_and_enum_typing():
    from fastapi import HTTPException
    from pycaret.api.cards import ParameterCard, ParameterKind

    from pycaret_server.api.model_selection import _check_value

    def card(kind, default, choices=None):
        return ParameterCard(
            name="p", kind=kind, default=default, description="", choices=choices,
            minimum=None, maximum=None, required=False, group="Other parameters",
        )  # fmt: skip

    # The default itself is legal even where the declared kind would refuse it...
    _check_value("m", card(ParameterKind.INT, "auto"), "auto")
    # ...but other values of the wrong type are not.
    with pytest.raises(HTTPException):
        _check_value("m", card(ParameterKind.INT, "auto"), "other")
    # Enum membership is type-aware: True is not 1, 1.0 is 1.
    enum = card(ParameterKind.ENUM, 1, [1, 2])
    _check_value("m", enum, 1.0)
    with pytest.raises(HTTPException):
        _check_value("m", enum, True)


def test_run_plan_ignores_stale_legacy_include_keys():
    from pycaret_server.api.model_selection import run_plan_from_selection

    plan, model_id, params = run_plan_from_selection(
        {
            "mode": "compare",
            "include": ["svm"],
            "include_models": ["svm"],
            "exclude": ["lr"],
            "n_select": 2,
            "models": [
                {"id": "rf", "mode": "manual", "params": {"n_estimators": 5}},
                {"id": "lr", "mode": "auto", "params": {}},
            ],
        }
    )
    assert (plan, model_id) == ("compare", None)
    assert params == {
        "include": ["rf", "lr"],
        "n_select": 2,
        "model_params": {"rf": {"n_estimators": 5}},
    }


def test_invalid_params_rejected_on_update(client):
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "single", "model_id": "lr"}).json()["id"]
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"model_selection": _manual("rf", {"n_estimators": "many"})},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert "n_estimators" in str(r.json())
    ok = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"model_selection": _manual("rf", {"n_estimators": 20})},
        headers=headers,
    )
    assert ok.status_code == 201, ok.text


def test_invalid_params_rejected_on_execute(client):
    """A spec stored before validation existed must still fail cleanly at execute."""
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "single", "model_id": "lr"}).json()["id"]

    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        spec = db.get(PipelineSpec, spec_id)
        spec.model_selection_json = _manual("rf", {"n_estimators": "many"})
        db.commit()
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert "n_estimators" in str(r.json())


def test_execute_gives_each_trial_only_its_own_params(client):
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "mode": "single",
        "models": [
            {"id": "rf", "mode": "manual", "params": {"n_estimators": 50}},
            {"id": "lr", "mode": "auto", "params": {}},
        ],
    }
    spec_id = _create(client, headers, pid, selection).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(60))

    with sess_mod.session_factory() as db:
        jobs = db.scalars(select(Job).where(Job.run_id == run_id, Job.kind == "trial")).all()
        by_model = {
            j.payload["model_id"]: j.payload["plan_params"]
            for j in jobs
            if not j.payload.get("is_baseline")
        }
        trials = {
            t.model_id: t
            for t in db.scalars(select(Trial).where(Trial.run_id == run_id))
            if not t.is_baseline
        }

    assert set(by_model) == {"rf", "lr"}
    assert by_model["rf"]["n_estimators"] == 50
    assert "n_estimators" not in by_model["lr"]
    assert all("model_params" not in p and "include" not in p for p in by_model.values())

    assert client.get(f"/api/v1/runs/{run_id}", headers=headers).json()["status"] == "succeeded"
    assert trials["rf"].params["n_estimators"] == 50
    assert trials["lr"].params.get("n_estimators") is None


def _tuned(model_id: str, tuning: dict, **extra) -> dict:
    return {"models": [{"id": model_id, "mode": "auto", "params": {}, "tuning": tuning, **extra}]}


@pytest.mark.parametrize(
    ("model_id", "tuning", "needle"),
    [
        ("rf", {"method": "bayes"}, "method"),
        ("rf", {"method": "random", "n_iter": 0}, "n_iter"),
        ("rf", {"method": "random", "n_iter": 201}, "n_iter"),
        ("rf", {"method": "random", "folds": 1}, "folds"),
        ("rf", {"method": "random", "folds": 11}, "folds"),
        ("rf", {"method": "random", "extra": 1}, "unknown"),
        ("rf", {"method": "grid", "strict_grid": True}, "combinations"),
    ],
)
def test_invalid_tuning_rejected(client, model_id, tuning, needle):
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, _tuned(model_id, tuning))
    assert r.status_code == 422, r.text
    assert needle in str(r.json())


def test_tuning_without_search_space_rejected(client, monkeypatch):
    from pycaret_server.api import model_selection

    monkeypatch.setattr(
        model_selection, "tuning_space", lambda *_a, **_k: {"params": [], "grid_sizes": {}}
    )
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, _tuned("lr", {"method": "random"}))
    assert r.status_code == 422, r.text
    assert "search space" in str(r.json())


def test_tuning_not_available_for_other_tasks():
    from fastapi import HTTPException

    from pycaret_server.api.model_selection import validate_model_selection

    with pytest.raises(HTTPException) as exc:
        validate_model_selection("time_series", _tuned("naive", {"method": "random"}))
    assert exc.value.status_code == 422


def test_valid_tuning_accepted_and_none_is_noop(client):
    headers, pid = _bootstrap_and_project(client)
    ok = _create(client, headers, pid, _tuned("lr", {"method": "random", "n_iter": 5, "folds": 3}))
    assert ok.status_code == 201, ok.text
    none = _create(client, headers, pid, _tuned("lr", {"method": "none"}))
    assert none.status_code == 201, none.text


def test_run_plan_carries_only_tuned_models():
    from pycaret_server.api.model_selection import run_plan_from_selection

    _, _, params = run_plan_from_selection(
        {
            "models": [
                {"id": "lr", "mode": "auto", "tuning": {"method": "random"}},
                {"id": "rf", "mode": "auto", "tuning": {"method": "none"}},
                {"id": "dt", "mode": "auto"},
            ]
        }
    )
    assert params["model_tuning"] == {"lr": {"method": "random", "folds": 5, "n_iter": 10}}


def test_execute_runs_tune_after_create_with_manual_params_fixed(client):
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "models": [
            {
                "id": "dt",
                "mode": "manual",
                "params": {"criterion": "entropy"},
                "tuning": {"method": "random", "n_iter": 3, "folds": 3},
            },
            {"id": "lr", "mode": "auto", "params": {}},
        ]
    }
    spec_id = _create(client, headers, pid, selection).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(120))

    with sess_mod.session_factory() as db:
        jobs = {
            j.payload["model_id"]: j.payload
            for j in db.scalars(select(Job).where(Job.run_id == run_id, Job.kind == "trial"))
        }
        trials = {t.model_id: t for t in db.scalars(select(Trial).where(Trial.run_id == run_id))}

    assert "tuning" not in jobs["lr"]
    assert jobs["dt"]["tuning"]["method"] == "random"
    assert jobs["dt"]["fixed_params"] == ["criterion"]
    assert all("model_tuning" not in j["plan_params"] for j in jobs.values())
    assert trials["dt"].status == "succeeded", trials["dt"].error
    tuning = trials["dt"].params["_tuning"]
    assert tuning["method"] == "random" and tuning["folds"] == 3
    assert "criterion" not in tuning["best_params"]
    assert trials["dt"].params["criterion"] == "entropy"
    assert "_tuning" not in (trials["lr"].params or {})


def test_tuning_with_no_search_space_is_not_recorded_as_tuned(client, monkeypatch):
    from types import SimpleNamespace

    from pycaret.core.supervised import SupervisedExperiment

    def fake_tune(self, estimator, **_kw):
        return SimpleNamespace(
            pipeline=estimator, search=None, best_params={}, cv_results=None, metrics=None
        )

    monkeypatch.setattr(SupervisedExperiment, "tune_model", fake_tune)
    headers, pid = _bootstrap_and_project(client)
    selection = _tuned("lr", {"method": "random", "n_iter": 2, "folds": 3})
    spec_id = _create(client, headers, pid, selection).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(120))
    with sess_mod.session_factory() as db:
        # The run also carries a (never tuned) baseline trial since T20.
        trial = db.scalars(
            select(Trial).where(Trial.run_id == run_id, Trial.is_baseline.is_(False))
        ).one()
    assert trial.status == "succeeded", trial.error
    assert "_tuning" not in trial.params
    assert trial.params["_tuning_skipped"] == "no search space"


def _oversize_grid_model() -> str:
    from pycaret.api.catalogue import tuning_space
    from pycaret.core.tasks import TaskType

    from pycaret_server.tuning_limits import MAX_GRID_COMBINATIONS, grid_combinations

    for model_id in ("rbfsvm", "rf", "et", "mlp"):
        space = tuning_space(TaskType.CLASSIFICATION, model_id)
        if space and grid_combinations(space["grid_sizes"]) > MAX_GRID_COMBINATIONS:
            return model_id
    pytest.skip("no bundled model has an oversize grid")


def test_oversize_grid_is_saved_as_random_search(client):
    model_id = _oversize_grid_model()
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, _tuned(model_id, {"method": "grid", "folds": 3}))
    assert r.status_code in (200, 201), r.text
    tuning = r.json()["model_selection"]["models"][0]["tuning"]
    assert tuning["method"] == "random"
    assert tuning["fallback"]["from"] == "grid"
    assert tuning["fallback"]["reason"] == "grid_too_large"


def test_forced_grid_error_carries_code_and_params(client):
    model_id = _oversize_grid_model()
    headers, pid = _bootstrap_and_project(client)
    r = _create(client, headers, pid, _tuned(model_id, {"method": "grid", "strict_grid": True}))
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "tuning_grid_too_large"
    assert body["params"]["limit"] == 500
    assert body["params"]["combinations"] > 500
    assert "combinations" in body["detail"]  # the English text stays for scripts
