"""Baseline (dummy-model) trial added to every supervised compare run."""

from __future__ import annotations

import pytest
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


def _create(client, headers, project_id, selection, task="classification", target="target"):
    _counter[0] += 1
    return client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": f"S{_counter[0]}",
            "task": task,
            "target_column": target,
            "steps": [],
            "model_selection": selection,
        },
        headers=headers,
    )


def _run(client, headers, pid, selection, dataset="iris", task="classification"):
    spec_id = _create(client, headers, pid, selection, task=task).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": dataset},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=120)
    return run_id


def test_compare_run_has_flagged_baseline_excluded_from_best(client):
    headers, pid = _bootstrap_and_project(client)
    run_id = _run(client, headers, pid, {"mode": "compare", "include": ["lr", "dt"]})

    from pycaret_server.db import Job, Run, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
        jobs = db.scalars(select(Job).where(Job.run_id == run_id)).all()
        run = db.get(Run, run_id)
        leaderboard = list(run.leaderboard or [])

    baselines = [t for t in trials if t.is_baseline]
    assert len(baselines) == 1
    b = baselines[0]
    assert (b.name, b.model_id, b.status) == ("baseline", "dummy", "succeeded")
    assert b.params["strategy"] == "most_frequent"
    assert b.rank is None and b.is_best is False
    others = [t for t in trials if not t.is_baseline]
    assert {t.model_id for t in others} == {"lr", "dt"}
    assert sorted(t.rank for t in others) == [1, 2]
    assert sum(t.is_best for t in trials) == 1
    assert any(j.payload["plan_params"] == {"strategy": "most_frequent"} for j in jobs)
    # Still listed in the leaderboard.
    assert len(leaderboard) == 3
    assert sum(1 for row in leaderboard if row.get("Baseline")) == 1


def test_baseline_cannot_be_promoted_and_api_exposes_flag(client):
    headers, pid = _bootstrap_and_project(client)
    run_id = _run(client, headers, pid, {"mode": "compare", "include": ["lr"]})
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    base = next(i for i in items if i["is_baseline"])
    assert base["rank"] is None
    assert [i["is_baseline"] for i in items].count(False) == 1
    r = client.post(
        f"/api/v1/runs/{run_id}/trials/{base['id']}/promote",
        json={"name": "nope"},
        headers=headers,
    )
    assert r.status_code == 400, r.text
    assert "baseline" in r.text


def test_regression_baseline_uses_mean(client):
    headers, pid = _bootstrap_and_project(client)
    run_id = _run(
        client,
        headers,
        pid,
        {"mode": "compare", "include": ["lr"]},
        dataset="diabetes",
        task="regression",
    )

    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        b = db.scalar(select(Trial).where(Trial.run_id == run_id, Trial.is_baseline.is_(True)))
    assert b is not None and b.params["strategy"] == "mean"


def test_single_create_run_has_no_baseline(client):
    headers, pid = _bootstrap_and_project(client)
    run_id = _run(client, headers, pid, {"mode": "single", "model_id": "lr"})

    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    assert len(trials) == 1 and not trials[0].is_baseline


def test_compare_only_knobs_not_leaked_into_trial_jobs(client):
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "compare", "include": ["lr"]}).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    # Drive dispatch directly with extra compare-only knobs.
    from pycaret_server.db import Experiment, Job, Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=120)
    with sess_mod.session_factory() as db:
        run = db.get(Run, run_id)
        exp = db.get(Experiment, run.experiment_id)
        from pycaret_server.api.schemas import RunCreate
        from pycaret_server.runs.dispatch import dispatch_run

        new = dispatch_run(
            db,
            exp,
            RunCreate(
                plan="compare",
                sklearn_dataset="iris",
                plan_params={"include": ["lr"], "sort": "Accuracy", "optimize": "Accuracy"},
            ),
            user_id=run.created_by,
        )
        new_id = new.id
    get_orchestrator().wait_for(new_id, timeout=120)
    with sess_mod.session_factory() as db:
        jobs = db.scalars(select(Job).where(Job.run_id == new_id, Job.kind == "trial")).all()
        trials = db.scalars(select(Trial).where(Trial.run_id == new_id)).all()
        snap = db.get(Run, new_id).snapshot
    assert jobs
    for j in jobs:
        assert "sort" not in j.payload["plan_params"]
        assert "optimize" not in j.payload["plan_params"]
    assert snap["plan_params"]["sort"] == "Accuracy"
    assert all(t.status == "succeeded" for t in trials)
