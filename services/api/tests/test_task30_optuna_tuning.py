"""Studio v2 Task 30 — Bayesian (optuna) tuning on the per-algorithm tuning path."""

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


def _tuned(model_id: str, tuning: dict) -> dict:
    return {"models": [{"id": model_id, "mode": "auto", "params": {}, "tuning": tuning}]}


def _validate(tuning: dict) -> None:
    from pycaret_server.api.model_selection import validate_model_selection

    validate_model_selection("classification", _tuned("rf", tuning))


@pytest.mark.parametrize(
    ("tuning", "needle"),
    [
        ({"method": "optuna", "n_trials": 0}, "n_trials"),
        ({"method": "optuna", "n_trials": 201}, "n_trials"),
        ({"method": "optuna", "n_trials": 2.5}, "n_trials"),
        ({"method": "optuna", "timeout": 9}, "timeout"),
        ({"method": "optuna", "timeout": 3601}, "timeout"),
        ({"method": "optuna", "folds": 1}, "folds"),
    ],
)
def test_optuna_limits_rejected(tuning, needle):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _validate(tuning)
    assert exc.value.status_code == 422
    assert needle in str(exc.value.detail)


def test_optuna_without_the_extra_is_a_clear_422(monkeypatch):
    from fastapi import HTTPException

    from pycaret_server.api import model_selection

    monkeypatch.setattr(model_selection, "optuna_available", lambda: False)
    with pytest.raises(HTTPException) as exc:
        _validate({"method": "optuna"})
    assert exc.value.status_code == 422
    assert "pycaret-server[tuning]" in str(exc.value.detail)
    assert model_selection.tuning_methods() == ["random", "grid", "hpo"]


def test_run_plan_fills_optuna_defaults_and_drops_foreign_keys():
    from pycaret_server.api.model_selection import run_plan_from_selection
    from pycaret_server.tuning_limits import DEFAULT_TUNING_TIMEOUT_S, DEFAULT_TUNING_TRIALS

    _, _, params = run_plan_from_selection(
        {
            "models": [
                {"id": "lr", "mode": "auto", "tuning": {"method": "optuna", "n_iter": 7}},
                {"id": "dt", "mode": "auto", "tuning": {"method": "optuna", "n_trials": 4}},
            ]
        }
    )
    assert params["model_tuning"]["lr"] == {
        "method": "optuna",
        "folds": 5,
        "n_trials": DEFAULT_TUNING_TRIALS,
        "timeout": DEFAULT_TUNING_TIMEOUT_S,
    }
    assert params["model_tuning"]["dt"]["n_trials"] == 4


def test_describe_model_lists_the_server_tuning_methods(client, monkeypatch):
    headers, _ = _bootstrap_and_project(client)
    from pycaret_server.api import model_selection

    monkeypatch.setattr(model_selection, "optuna_available", lambda: False)
    r = client.get("/api/v1/describe/models/lr", params={"task": "classification"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["tuning_methods"] == ["random", "grid", "hpo"]
    monkeypatch.setattr(model_selection, "optuna_available", lambda: True)
    r = client.get("/api/v1/describe/models/lr", params={"task": "classification"}, headers=headers)
    assert r.json()["tuning_methods"] == ["random", "grid", "optuna", "hpo"]


def test_describe_model_sends_the_tuning_limits(client):
    """The UI renders its tuning controls from these; it keeps no copy."""
    from pycaret.core.supervised import DEFAULT_MAX_GRID_SIZE

    from pycaret_server import tuning_limits as tl

    headers, _ = _bootstrap_and_project(client)
    r = client.get("/api/v1/describe/models/lr", params={"task": "classification"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["tuning_limits"] == {
        "max_grid_combinations": tl.MAX_GRID_COMBINATIONS,
        "grid_fallback_iter": min(tl.MAX_GRID_COMBINATIONS, 200),
        "n_iter": {"default": tl.DEFAULT_TUNING_ITER, "min": 1, "max": 200},
        "folds": {"default": tl.DEFAULT_TUNING_FOLDS, "min": 2, "max": 10},
        "n_trials": {"default": tl.DEFAULT_TUNING_TRIALS, "min": 1, "max": 200},
        "timeout_s": {"default": tl.DEFAULT_TUNING_TIMEOUT_S, "min": 10, "max": 3600},
    }
    # The same discrete option counts the server multiplies for its grid check.
    grid = r.json()["tuning_grid"]["sizes"]
    assert grid and all(isinstance(n, int) and n >= 1 for n in grid.values())
    # One source for the grid cap: the engine's default.
    assert tl.MAX_GRID_COMBINATIONS == DEFAULT_MAX_GRID_SIZE == 500


def test_optuna_run_persists_history_and_never_tunes_the_baseline(client):
    pytest.importorskip("optuna")
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "models": [
            {
                "id": "dummy",
                "mode": "auto",
                "params": {},
                "tuning": {"method": "optuna", "n_trials": 3, "folds": 3, "timeout": 120},
            },
            {"id": "lr", "mode": "auto", "params": {}},
        ]
    }
    spec = _create(client, headers, pid, selection)
    assert spec.status_code == 201, spec.text
    r = client.post(
        f"/api/v1/pipeline-specs/{spec.json()['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(180))
    with sess_mod.session_factory() as db:
        jobs = {
            j.correlation_id: j.payload
            for j in db.scalars(select(Job).where(Job.run_id == run_id, Job.kind == "trial"))
        }
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()

    assert all(t.status == "succeeded" for t in trials), [t.error for t in trials]
    user_dummy = next(t for t in trials if t.model_id == "dummy" and not t.is_baseline)
    assert jobs[user_dummy.id]["tuning"] == {
        "method": "optuna",
        "folds": 3,
        "n_trials": 3,
        "timeout": 120,
    }
    tuning = user_dummy.params["_tuning"]
    assert tuning["method"] == "optuna"
    assert tuning["n_trials"] == 3 and tuning["timeout"] == 120
    assert tuning["trials_run"] == 3 and tuning["stopped_by_timeout"] is False
    history = user_dummy.params["_cv_history"]
    assert len(history["mean_test_score"]) == 3
    assert len(history["params"]) == 3
    assert history["state"] == ["complete"] * 3
    assert user_dummy.params["_best_params"] == tuning["best_params"]

    for t in trials:
        if t.is_baseline:
            assert "tuning" not in jobs[t.id]
            assert "_tuning" not in (t.params or {})
            assert "_cv_history" not in (t.params or {})
        elif t.model_id == "lr":
            assert "_tuning" not in (t.params or {})
    assert any(t.is_baseline for t in trials)


def test_optuna_missing_at_run_time_fails_only_that_trial_clearly(client, monkeypatch):
    """Saved on a server with optuna, executed by a worker without it."""
    from pycaret_server.api import model_selection
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(model_selection, "optuna_available", lambda: True)
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "models": [
            {"id": "dt", "mode": "auto", "params": {}, "tuning": {"method": "optuna"}},
            {"id": "lr", "mode": "auto", "params": {}},
        ]
    }
    spec = _create(client, headers, pid, selection)
    assert spec.status_code == 201, spec.text

    monkeypatch.setattr(orchestrator, "optuna_available", lambda: False)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec.json()['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    orchestrator.get_orchestrator().wait_for(run_id, timeout=scaled(180))
    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    by_model = {t.model_id: t for t in trials if not t.is_baseline}
    assert by_model["dt"].status == "failed"
    assert "pycaret-server[tuning]" in by_model["dt"].error
    assert by_model["lr"].status == "succeeded", by_model["lr"].error
    assert all(t.status == "succeeded" for t in trials if t.is_baseline)
