"""Trial and ensemble leaderboard metrics are the cross-validation mean.

Both job kinds used to store the *first fold* row of the engine's CV table.
These tests pin a fold table whose fold 0 differs from its ``Mean`` row and
run the real job functions against a fake engine experiment, so they fail on
the old behaviour.

Fixture + helpers are duplicated locally, matching this suite's convention
of self-contained test files.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

FOLD_TABLE = pd.DataFrame(
    {"Accuracy": [0.5, 0.9, 0.7, 0.2], "F1": [0.4, 0.8, 0.6, 0.2]},
    index=["Fold 0", "Fold 1", "Mean", "Std"],
)
CV_MEAN = {"Accuracy": 0.7, "F1": 0.6}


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
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


class _FakeExperiment:
    """Stands in for the engine: no training, every verb returns ``FOLD_TABLE``."""

    def __init__(self) -> None:
        self.logger: Any = None

    def fit(self, _df: Any) -> None:
        return None

    def _result(self) -> SimpleNamespace:
        from sklearn.dummy import DummyClassifier

        return SimpleNamespace(pipeline=DummyClassifier(), metrics=FOLD_TABLE.copy())

    def create_model(self, _model_id: str, **_kw: Any) -> SimpleNamespace:
        return self._result()

    def blend_models(self, _pipelines: list[Any], **_kw: Any) -> SimpleNamespace:
        return self._result()

    def stack_models(self, _pipelines: list[Any], **_kw: Any) -> SimpleNamespace:
        return self._result()


@pytest.fixture
def fake_engine(monkeypatch) -> None:
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(orchestrator, "_build_experiment", lambda *_a, **_k: _FakeExperiment())
    monkeypatch.setattr(orchestrator, "_safe_explain", lambda *_a, **_k: {"status": "skipped"})


def _run_with_trial(client: TestClient, tmp_path) -> dict[str, str]:
    """Insert Experiment/Run/member Trial rows directly; returns their ids."""
    import cloudpickle
    from sklearn.dummy import DummyClassifier

    from pycaret_server.db import Experiment, Project, Run, Trial, get_session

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
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": f"P {uuid.uuid4().hex[:6]}"},
        headers=headers,
    ).json()["id"]
    exp_id = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={"name": "cv", "task": "classification", "target": "target", "setup_params": {}},
        headers=headers,
    ).json()["id"]

    me = client.get("/api/v1/auth/me", headers=headers).json()
    member_pkl = tmp_path / "member.pkl"
    member_pkl.write_bytes(cloudpickle.dumps(DummyClassifier()))

    s = get_session()
    try:
        workspace_id = s.get(Project, s.get(Experiment, exp_id).project_id).workspace_id
        run = Run(
            experiment_id=exp_id,
            status="running",
            created_by=me["id"],
            snapshot={"task": "classification", "target": "target", "sklearn_dataset": "iris"},
        )
        s.add(run)
        s.commit()
        trial = Trial(
            run_id=run.id,
            experiment_id=exp_id,
            workspace_id=workspace_id,
            name="lr",
            model_id="lr",
            kind="compare",
            status="queued",
        )
        member = Trial(
            run_id=run.id,
            experiment_id=exp_id,
            workspace_id=workspace_id,
            name="nb",
            model_id="nb",
            kind="compare",
            status="succeeded",
            stored_path=str(member_pkl),
            metrics={"Accuracy": 0.9},
        )
        s.add_all([trial, member])
        s.commit()
        return {"run": run.id, "exp": exp_id, "trial": trial.id, "member": member.id}
    finally:
        s.close()


def _add_job(kind: str, run_id: str, payload: dict[str, Any]) -> str:
    from pycaret_server.db import Job, get_session

    s = get_session()
    try:
        job = Job(kind=kind, status="queued", run_id=run_id, payload=payload)
        s.add(job)
        s.commit()
        return job.id
    finally:
        s.close()


def _trial(trial_id: str):
    from pycaret_server.db import Trial, get_session

    s = get_session()
    try:
        return s.get(Trial, trial_id)
    finally:
        s.close()


def test_trial_metrics_are_the_cv_mean(client, fake_engine, tmp_path) -> None:
    from pycaret_server.runs.orchestrator import execute_trial_job

    ids = _run_with_trial(client, tmp_path)
    job_id = _add_job(
        "trial",
        ids["run"],
        {
            "trial_id": ids["trial"],
            "run_id": ids["run"],
            "experiment_id": ids["exp"],
            "task": "classification",
            "target": "target",
            "sklearn_dataset": "iris",
            "model_id": "lr",
        },
    )
    execute_trial_job(job_id)

    trial = _trial(ids["trial"])
    assert trial.status == "succeeded", trial.error
    assert trial.metrics == CV_MEAN


def test_ensemble_metrics_are_the_cv_mean(client, fake_engine, tmp_path) -> None:
    from pycaret_server.db import Trial, get_session
    from pycaret_server.runs.ensembles import execute_ensemble_job

    ids = _run_with_trial(client, tmp_path)
    s = get_session()
    try:
        # The ensemble trial is queued like ``create_ensemble_trial`` leaves it;
        # its members are the succeeded ``nb`` trial (listed twice for a pair).
        ens = s.get(Trial, ids["trial"])
        ens.kind = "blended"
        s.commit()
    finally:
        s.close()
    job_id = _add_job(
        "ensemble",
        ids["run"],
        {
            "task": "classification",
            "target": "target",
            "sklearn_dataset": "iris",
            "setup_params": {},
            "run_id": ids["run"],
            "trial_id": ids["trial"],
            "experiment_id": ids["exp"],
            "ensemble": {
                "kind": "blend",
                "method": "hard",
                "meta_learner": None,
                "member_trial_ids": [ids["member"], ids["member"]],
            },
        },
    )
    execute_ensemble_job(job_id)

    trial = _trial(ids["trial"])
    assert trial.status == "succeeded", trial.error
    assert trial.metrics == CV_MEAN


def test_cv_mean_metrics_shapes() -> None:
    from pycaret_server.runs.orchestrator import _cv_mean_metrics

    assert _cv_mean_metrics(FOLD_TABLE) == CV_MEAN
    # Unsupervised models carry no table; a table without a Mean row (one
    # hold-out score) keeps its only row.
    assert _cv_mean_metrics(None) == {}
    assert _cv_mean_metrics(pd.DataFrame()) == {}
    single = pd.DataFrame({"Model": ["lr"], "Accuracy": [0.8]})
    assert _cv_mean_metrics(single) == {"Accuracy": 0.8}
