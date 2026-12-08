"""Baseline (dummy-model) trial added to every supervised compare run."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse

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

    get_orchestrator().wait_for(run_id, timeout=scaled(120))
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

    get_orchestrator().wait_for(run_id, timeout=scaled(120))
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
    get_orchestrator().wait_for(new_id, timeout=scaled(120))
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


_LB = [
    {"Model": "dummy", "Baseline": True, "Accuracy": 0.99},
    {"Model": "lr", "Accuracy": 0.95},
    {"Model": "dt", "Accuracy": 0.90},
]


def test_leaderboard_helpers_skip_baseline():
    from pycaret_server.runs.leaderboard import best_leaderboard_row, split_baseline

    assert best_leaderboard_row(_LB)["Model"] == "lr"
    assert best_leaderboard_row([_LB[0]]) is None
    assert best_leaderboard_row(None) is None
    assert best_leaderboard_row({"legacy": "dict"}) is None
    ranked, baseline = split_baseline(_LB)
    assert [r["Model"] for r in ranked] == ["lr", "dt"]
    assert baseline is _LB[0]
    assert split_baseline(None) == ([], None)


def test_run_summary_skips_baseline():
    from pycaret_server.runs.orchestrator import _summarise_metrics

    summary = _summarise_metrics(_LB)
    assert summary["best"]["Model"] == "lr"
    assert summary["rows"] == 3


def test_run_explanation_prompt_skips_baseline():
    from pycaret_server.llm.consultations.run_explanation import build_prompt

    system, user = build_prompt(
        run_snapshot={},
        status="succeeded",
        duration_ms=1.0,
        leaderboard=_LB,
        events=[],
        error=None,
    )
    payload = json.loads(user)
    assert payload["best_model"]["Model"] == "lr"
    assert [r["Model"] for r in payload["leaderboard"]] == ["lr", "dt"]
    assert payload["baseline"]["Model"] == "dummy"
    assert "baseline" in system


def test_deployment_risk_review_prompt_skips_baseline():
    from pycaret_server.llm.consultations.deployment_risk_review import build_prompt

    system, user = build_prompt(
        pipeline={"name": "p"},
        origin_run_snapshot={},
        leaderboard=_LB,
        origin_run_status="succeeded",
    )
    payload = json.loads(user)
    assert payload["best_model"]["Model"] == "lr"
    assert [r["Model"] for r in payload["leaderboard"]] == ["lr", "dt"]
    assert payload["baseline"]["Model"] == "dummy"
    assert "baseline" in system


def test_git_exporter_skips_baseline():
    from types import SimpleNamespace

    from pycaret_server.git.exporter import serialise_run, serialise_trial

    run = SimpleNamespace(
        id="r1",
        experiment_id="e1",
        status="succeeded",
        started_at=None,
        finished_at=None,
        duration_ms=1.0,
        error=None,
        snapshot={},
        metrics_summary=None,
        created_at=None,
        created_by="u1",
        leaderboard=_LB,
    )
    assert serialise_run(run)["best_model"]["Model"] == "lr"
    trial = SimpleNamespace(
        id="t1",
        run_id="r1",
        experiment_id="e1",
        name="baseline",
        model_id="dummy",
        kind="compare",
        status="succeeded",
        rank=None,
        is_best=False,
        is_baseline=True,
        parent_trial_ids=[],
        created_by_action_id=None,
        started_at=None,
        finished_at=None,
        duration_ms=1.0,
        error=None,
        notes=None,
        created_at=None,
        metrics={},
        params={},
        stored_path="file:///x/baseline.pkl",
        sha256="0",
        size_bytes=1,
    )
    meta = serialise_trial(trial)["metadata"]
    assert meta["is_baseline"] is True and meta["is_best"] is False


def test_explicit_dummy_and_baseline_have_distinct_artifacts(client):
    headers, pid = _bootstrap_and_project(client)
    run_id = _run(client, headers, pid, {"mode": "compare", "include": ["dummy", "lr"]})

    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.leaderboard import best_leaderboard_row

    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
        leaderboard = list(db.get(Run, run_id).leaderboard or [])
    assert all(t.status == "succeeded" for t in trials)
    dummies = [t for t in trials if t.model_id == "dummy"]
    assert len(dummies) == 2
    assert len({t.stored_path for t in dummies}) == 2
    for t in dummies:
        raw = urlparse(t.stored_path).path
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            raw = raw[1:]
        # Each trial's bytes are still its own (no overwrite by the other).
        assert hashlib.sha256(Path(raw).read_bytes()).hexdigest() == t.sha256
    base = next(t for t in dummies if t.is_baseline)
    user_dummy = next(t for t in dummies if not t.is_baseline)
    assert re.search(r"/baseline-[0-9a-f]+\.pkl$", base.stored_path)
    assert re.search(r"/dummy-[0-9a-f]+\.pkl$", user_dummy.stored_path)
    # Ranks / best cover only the two user-selected trials.
    assert base.rank is None and base.is_best is False
    assert sorted(t.rank for t in trials if not t.is_baseline) == [1, 2]
    assert sum(t.is_best for t in trials) == 1
    best = best_leaderboard_row(leaderboard)
    assert best is not None and not best.get("Baseline")

    # Downloads use distinct filenames.
    r = client.get(f"/api/v1/runs/{run_id}/trials/{base.id}/download", headers=headers)
    assert r.status_code == 200, r.text
    assert 'filename="baseline.pkl"' in r.headers["content-disposition"]
    r = client.get(f"/api/v1/runs/{run_id}/trials/{user_dummy.id}/download", headers=headers)
    assert r.status_code == 200, r.text
    assert 'filename="dummy.pkl"' in r.headers["content-disposition"]


def test_models_mode_run_gets_baseline(client):
    headers, pid = _bootstrap_and_project(client)
    selection = {"models": [{"id": "lr", "mode": "auto", "params": {}}]}
    run_id = _run(client, headers, pid, selection)

    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    assert sorted(t.is_baseline for t in trials) == [False, True]


def test_baseline_is_never_tuned_even_when_dummy_is(client):
    """T17 x T20: tuning a user-selected ``dummy`` must not tune the baseline."""
    headers, pid = _bootstrap_and_project(client)
    selection = {
        "models": [
            {
                "id": "dummy",
                "mode": "auto",
                "params": {},
                "tuning": {"method": "random", "n_iter": 2, "folds": 3},
            },
            {"id": "lr", "mode": "auto", "params": {}},
        ]
    }
    run_id = _run(client, headers, pid, selection)

    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        jobs = {
            j.correlation_id: j.payload
            for j in db.scalars(select(Job).where(Job.run_id == run_id, Job.kind == "trial"))
        }
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    base = next(t for t in trials if t.is_baseline)
    user_dummy = next(t for t in trials if t.model_id == "dummy" and not t.is_baseline)
    assert all(t.status == "succeeded" for t in trials), [t.error for t in trials]
    assert jobs[base.id]["is_baseline"] is True
    assert "tuning" not in jobs[base.id]
    assert jobs[base.id]["plan_params"]["strategy"] == "most_frequent"
    assert jobs[user_dummy.id]["tuning"]["method"] == "random"
    assert all("model_tuning" not in p["plan_params"] for p in jobs.values())
    assert "_tuning" not in (base.params or {})


def test_clustering_compare_gets_no_baseline(client):
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(
        client, headers, pid, {"mode": "compare", "include": ["kmeans"]}, task="clustering"
    ).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == r.json()["id"])).all()
    # The run must really have produced trials, or "no baseline" is vacuous.
    assert len(trials) >= 1
    assert not any(t.is_baseline for t in trials)


def test_baseline_only_for_supervised_tasks():
    # dispatch <-> api.runs import each other; load the router side first.
    import pycaret_server.api.runs  # noqa: F401
    from pycaret_server.runs.dispatch import _BASELINE_PARAMS

    assert set(_BASELINE_PARAMS) == {"classification", "regression"}


class _NoopOrchestrator:
    """Accepts trial jobs and never runs them, so trials stay in flight."""

    def submit_trial_job(self, job_id):
        return None


class _BrokenOrchestrator:
    def submit_trial_job(self, job_id):
        raise RuntimeError("worker pool is down")


def test_in_flight_rank_override_skips_the_baseline(client, monkeypatch):
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _NoopOrchestrator())
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "compare", "include": ["lr", "dt"]}).json()[
        "id"
    ]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    from datetime import UTC, datetime

    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    # Baseline first in the list, plus a failed trial that must not take a slot.
    with sess_mod.session_factory() as db:
        rows = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
        base_row = next(t for t in rows if t.is_baseline)
        base_row.created_at = datetime(2000, 1, 1, tzinfo=UTC)
        next(t for t in rows if not t.is_baseline).status = "failed"
        db.commit()
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    assert items[0]["is_baseline"] and items[0]["rank"] is None
    others = [i for i in items if not i["is_baseline"]]
    assert sorted((i["status"], i["rank"]) for i in others) == [("failed", None), ("queued", 1)]


def test_submit_failure_fails_jobs_and_trials(client, monkeypatch):
    from pycaret_server.db import Job, Run
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _BrokenOrchestrator())
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "compare", "include": ["lr", "dt"]}).json()[
        "id"
    ]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    assert items and all(i["status"] == "failed" for i in items)
    assert all("worker pool is down" in (i["error"] or "") for i in items)
    with sess_mod.session_factory() as db:
        jobs = db.scalars(select(Job).where(Job.run_id == run_id)).all()
        assert jobs and all(j.status == "failed" and j.error for j in jobs)
        run = db.get(Run, run_id)
        assert run.status == "failed" and "worker pool is down" in (run.error or "")


def test_fail_unsubmitted_never_clobbers_a_cancelled_trial(client, monkeypatch):
    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _NoopOrchestrator())
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "compare", "include": ["lr"]}).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    run_id = r.json()["id"]
    with sess_mod.session_factory() as db:
        jobs = db.scalars(select(Job).where(Job.run_id == run_id)).all()
        victim = db.get(Trial, jobs[0].correlation_id)
        victim.status = "cancelled"
        jobs[0].status = "cancelled"
        db.commit()
        ids = [j.id for j in jobs]
        victim_id = victim.id
    orchestrator.fail_unsubmitted_jobs(ids, "boom")
    with sess_mod.session_factory() as db:
        assert db.get(Trial, victim_id).status == "cancelled"
        assert db.get(Job, jobs[0].id).status == "cancelled"


class _FlakyOrchestrator:
    """First submit succeeds, every later one raises."""

    def __init__(self):
        self.submitted = []

    def submit_trial_job(self, job_id):
        if self.submitted:
            raise RuntimeError("worker pool is down")
        self.submitted.append(job_id)


def test_partial_submit_failure_leaves_the_submitted_trial_alone(client, monkeypatch):
    from pycaret_server.db import Job, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs import orchestrator

    orch = _FlakyOrchestrator()
    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: orch)
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "compare", "include": ["lr", "dt"]}).json()[
        "id"
    ]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    assert len(orch.submitted) == 1
    with sess_mod.session_factory() as db:
        ok_job = db.get(Job, orch.submitted[0])
        assert ok_job.status == "queued"
        assert db.get(Trial, ok_job.correlation_id).status == "queued"
        others = [
            j
            for j in db.scalars(select(Job).where(Job.run_id == run_id)).all()
            if j.id != ok_job.id
        ]
        assert len(others) == 2 and all(j.status == "failed" for j in others)
        assert all(db.get(Trial, j.correlation_id).status == "failed" for j in others)


def test_rank_placeholder_hidden_once_some_trials_are_ranked(client, monkeypatch):
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _NoopOrchestrator())
    headers, pid = _bootstrap_and_project(client)
    spec_id = _create(client, headers, pid, {"mode": "compare", "include": ["lr", "dt"]}).json()[
        "id"
    ]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    run_id = r.json()["id"]
    with sess_mod.session_factory() as db:
        rows = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
        next(t for t in rows if t.model_id == "lr").rank = 1
        db.commit()
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    by_model = {i["model_id"]: i["rank"] for i in items}
    assert by_model["lr"] == 1
    assert all(v is None for m, v in by_model.items() if m != "lr")


def test_redis_partial_enqueue_falls_back_only_for_the_rest(monkeypatch):
    import sys
    import types
    from types import SimpleNamespace

    import pycaret_server.api.runs  # noqa: F401  (load order: dispatch <-> api.runs)
    from pycaret_server.runs import dispatch, orchestrator

    enqueued: list[str] = []

    def _enqueue(job_id, queue, redis_url):
        if len(enqueued) == 2:
            raise ConnectionError("redis went away")
        enqueued.append(job_id)

    fake = types.ModuleType("pycaret_server.runs.queue_redis")
    fake.enqueue_job = _enqueue
    monkeypatch.setitem(sys.modules, "pycaret_server.runs.queue_redis", fake)

    submitted: list[str] = []

    class _Orch:
        def submit_trial_job(self, job_id):
            submitted.append(job_id)

    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _Orch())
    jobs = [SimpleNamespace(id=f"j{i}", queue="default") for i in range(4)]
    dispatch._enqueue_or_submit(jobs, SimpleNamespace(runs_backend="redis", redis_url="x"))
    assert enqueued == ["j0", "j1"]
    assert submitted == ["j2", "j3"]


def test_reset_orchestrator_does_not_deadlock_with_in_flight_worker():
    """A worker calling get_orchestrator() mid-shutdown must not block the reset."""
    import threading
    import time

    from pycaret_server.runs import orchestrator as orch_mod

    orch_mod.reset_orchestrator()
    orch = orch_mod.get_orchestrator()
    started = threading.Event()
    got = []

    def _job(_job_id):
        started.set()
        time.sleep(1.0)  # let reset_orchestrator start joining us first
        # What execute_trial_job does while training: needs the singleton lock.
        got.append(orch_mod.get_orchestrator())

    orch.submit_job("j1", _job)
    assert started.wait(10)
    t = threading.Thread(target=orch_mod.reset_orchestrator, daemon=True)
    t.start()
    t.join(15)
    assert not t.is_alive(), "reset_orchestrator deadlocked against an in-flight worker"
    orch_mod.reset_orchestrator()
