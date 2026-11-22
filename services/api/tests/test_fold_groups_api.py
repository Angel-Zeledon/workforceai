"""Group-aware CV settings: ``model_selection.validation`` and ``setup_params``.

The Studio stores ``{fold, fold_strategy, fold_groups}`` on the selection; the
API validates it (shape at save, the group column against the target, the
steps and the dataset) and hands it to the engine as setup params at execute.
Classic experiments carry the same keys in ``setup_params``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server.api.cv_settings import (
    check_group_settings,
    validate_validation_block,
    validation_setup_params,
)
from pycaret_server.api.model_selection import run_plan_from_selection, validate_model_selection

GROUPED = {"fold": 3, "fold_strategy": "groupkfold", "fold_groups": "patient"}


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
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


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
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers)
    return headers, r.json()["id"]


def _spec(client, headers, pid, validation, *, steps=None, task="classification"):
    return client.post(
        f"/api/v1/projects/{pid}/pipeline-specs",
        json={
            "name": "grouped",
            "task": task,
            "target_column": "target",
            "steps": steps or [],
            "model_selection": {
                "models": [{"id": "lr", "mode": "auto", "params": {}}],
                "validation": validation,
            },
        },
        headers=headers,
    )


def _rows() -> list[dict]:
    rng = np.random.default_rng(3)
    n = 120
    df = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n)})
    df["patient"] = [f"p{i % 12}" for i in range(n)]
    df["target"] = (df["a"] + rng.normal(scale=0.5, size=n) > 0).astype(int)
    return df.to_dict(orient="records")


# ---------------------------------------------------------------- shape rules


@pytest.mark.parametrize(
    ("task", "block", "needle"),
    [
        ("time_series", GROUPED, "time series"),
        ("clustering", GROUPED, "classification and regression"),
        ("classification", {"fold": 1}, "fold must be an integer"),
        ("classification", {"fold": 21}, "fold must be an integer"),
        ("classification", {"seed": 1}, "unknown keys"),
        ("classification", {"fold_strategy": "timeseries"}, "fold_strategy must be one of"),
        ("regression", {"fold_strategy": "stratifiedkfold"}, "fold_strategy must be one of"),
        (
            "regression",
            {"fold_strategy": "stratifiedgroupkfold", "fold_groups": "patient"},
            "fold_strategy must be one of",
        ),
        ("classification", {"fold_strategy": "groupkfold"}, "needs fold_groups"),
        (
            "classification",
            {"fold_strategy": "stratifiedkfold", "fold_groups": "patient"},
            "ignores groups",
        ),
        ("regression", {"fold_strategy": "groupkfold", "fold_groups": ""}, "column name"),
        ("regression", {"fold_strategy": "groupkfold", "fold_groups": 3}, "column name"),
        ("classification", [1], "must be an object"),
    ],
)
def test_bad_validation_blocks_are_rejected(task, block, needle):
    with pytest.raises(HTTPException) as e:
        validate_model_selection(task, {"validation": block})
    assert e.value.status_code == 422
    assert needle in e.value.detail


@pytest.mark.parametrize(
    "block",
    [
        GROUPED,
        {"fold_strategy": "stratifiedgroupkfold", "fold_groups": "patient"},
        {"fold": 5, "fold_strategy": "kfold"},
        {},
    ],
)
def test_good_validation_blocks_pass(block):
    validate_validation_block("classification", block)


def test_group_column_rules_against_target_steps_and_dataset():
    def reject(needle, **kw):
        with pytest.raises(HTTPException) as e:
            check_group_settings("regression", GROUPED, where="w", **kw)
        assert needle in e.value.detail

    reject("target column", target="patient")
    reject("does not exist", columns=["a", "target"])
    reject(
        "can't use it",
        steps=[{"id": "s1", "type": "scale", "columns": ["patient", "a"], "enabled": True}],
    )
    # a disabled step and a present column are fine
    check_group_settings(
        "regression",
        GROUPED,
        where="w",
        target="target",
        columns=["a", "patient", "target"],
        steps=[{"id": "s1", "type": "scale", "columns": ["patient"], "enabled": False}],
    )
    # settings that never mention groups are not checked at all
    check_group_settings("time_series", {"fold_strategy": "expanding"}, where="w")


def test_validation_rides_on_setup_params_not_plan_params():
    selection = {"models": [{"id": "lr", "mode": "auto"}], "validation": GROUPED}
    assert validation_setup_params("classification", selection) == GROUPED
    assert validation_setup_params("classification", {"validation": {"fold": 4}}) == {"fold": 4}
    assert validation_setup_params("time_series", selection) == {}
    _, _, plan_params = run_plan_from_selection(selection)
    assert "validation" not in plan_params
    _, _, plan_params = run_plan_from_selection({"mode": "single", "validation": GROUPED})
    assert "validation" not in plan_params


def test_build_experiment_compiles_steps_without_the_group_column():
    from pycaret.core.tasks import TaskType

    from pycaret_server.runs.orchestrator import _build_experiment

    steps = [{"id": "s1", "type": "standard_scaler", "columns": ["a"], "params": {}}]
    exp = _build_experiment(
        TaskType.CLASSIFICATION,
        "target",
        {
            **GROUPED,
            "_pipeline_spec_steps": steps,
            "_pipeline_spec_columns": ["a", "b", "patient", "target"],
        },
    )
    assert exp.fold_groups == "patient" and exp.fold_strategy == "groupkfold"
    assert exp.custom_preprocessing is not None


# ----------------------------------------------------------------- endpoints


def test_spec_with_group_column_as_target_is_rejected(client):
    headers, pid = _project(client)
    r = _spec(client, headers, pid, {**GROUPED, "fold_groups": "target"})
    assert r.status_code == 422, r.text
    assert "target column" in r.text


def test_spec_with_step_on_group_column_is_rejected(client):
    headers, pid = _project(client)
    steps = [{"id": "s1", "type": "standard_scaler", "columns": ["patient"], "params": {}}]
    r = _spec(client, headers, pid, GROUPED, steps=steps)
    assert r.status_code == 422, r.text
    assert "group column" in r.text


def test_time_series_spec_cannot_set_validation(client):
    headers, pid = _project(client)
    r = _spec(client, headers, pid, GROUPED, task="time_series")
    assert r.status_code == 422, r.text


def test_execute_rejects_a_group_column_missing_from_the_data(client):
    headers, pid = _project(client)
    spec_id = _spec(client, headers, pid, GROUPED).json()["id"]
    rows = [{k: v for k, v in row.items() if k != "patient"} for row in _rows()]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"data_inline": rows},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert "does not exist" in r.text


def test_execute_passes_group_settings_to_the_engine(client):
    headers, pid = _project(client)
    r = _spec(client, headers, pid, GROUPED)
    assert r.status_code == 201, r.text
    r = client.post(
        f"/api/v1/pipeline-specs/{r.json()['id']}/execute",
        json={"data_inline": _rows()},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]

    from pycaret_server.db import Job, Run
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(90))
    with sess_mod.session_factory() as db:
        run = db.get(Run, run_id)
        jobs = db.scalars(select(Job).where(Job.run_id == run_id, Job.kind == "trial")).all()
        setup = (run.snapshot or {}).get("setup_params") or {}
        job_setups = [j.payload.get("setup_params") or {} for j in jobs]
    assert {k: setup.get(k) for k in GROUPED} == GROUPED
    assert job_setups and all(s.get("fold_groups") == "patient" for s in job_setups)
    body = client.get(f"/api/v1/runs/{run_id}", headers=headers).json()
    assert body["status"] == "succeeded", body


@pytest.mark.parametrize(
    ("task", "setup", "needle"),
    [
        ("classification", {**GROUPED, "fold_groups": "target"}, "target column"),
        ("time_series", GROUPED, "time series"),
        ("regression", {"fold_strategy": "groupkfold"}, "needs fold_groups"),
    ],
)
def test_classic_experiment_setup_params_are_checked(client, task, setup, needle):
    headers, pid = _project(client)
    r = client.post(
        f"/api/v1/projects/{pid}/experiments",
        json={"name": "e", "task": task, "target": "target", "setup_params": setup},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert needle in r.text


def test_classic_experiment_accepts_group_settings(client):
    headers, pid = _project(client)
    r = client.post(
        f"/api/v1/projects/{pid}/experiments",
        json={"name": "e", "task": "regression", "target": "target", "setup_params": GROUPED},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["setup_params"]["fold_groups"] == "patient"
