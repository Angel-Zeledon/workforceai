"""Cancelling a trial while it runs (Studio v2 Task 28, fix round 2).

The worker loads the Trial before fitting; a cancel that lands mid-fit must
not be overwritten with ``succeeded`` / ``failed`` when the fit ends, the
cancelled trial must not keep its artifact or fire side effects, and a
cancelled redis Job keeps its status (and is never re-queued).
"""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


class _Capture:
    def __init__(self) -> None:
        self.jobs: list[str] = []

    def submit_trial_job(self, job_id):
        self.jobs.append(job_id)

    def cancel(self, run_id):
        return False


@pytest.fixture
def captured(monkeypatch) -> _Capture:
    """Queue trial jobs without running them; the test runs them inline."""
    from pycaret_server.api import runs as runs_api
    from pycaret_server.runs import orchestrator

    fake = _Capture()
    real = orchestrator.get_orchestrator

    class _Proxy:
        def __getattr__(self, name):
            if name in ("submit_trial_job", "cancel"):
                return getattr(fake, name)
            return getattr(real(), name)

    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _Proxy())
    monkeypatch.setattr(runs_api, "get_orchestrator", lambda: _Proxy())
    return fake


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _dispatch_one(w: World) -> tuple[str, str]:
    r = w.client.post(
        f"/api/v1/projects/{w.project}/experiments",
        json={
            "name": "iris",
            "task": "classification",
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    r = w.client.post(
        f"/api/v1/experiments/{r.json()['id']}/runs",
        json={"plan": "create", "model_id": "lr", "sklearn_dataset": "iris"},
        headers=w.h("admin"),
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    [trial] = w.client.get(f"/api/v1/runs/{run_id}/trials", headers=w.h("admin")).json()["items"]
    return run_id, trial["id"]


def _cancel(run_id: str, trial_id: str) -> None:
    from pycaret_server.api.runs import _cancel_active_trials

    with _db() as db:
        assert _cancel_active_trials(db, run_id, trial_id=trial_id) == 1


def test_cancel_during_successful_fit_stays_cancelled(
    world: World, captured: _Capture, monkeypatch
) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs import orchestrator

    run_id, trial_id = _dispatch_one(world)
    [job_id] = captured.jobs
    saved: list[dict] = []
    fired: list[str] = []
    real_save = orchestrator.RunOrchestrator._save_trial_artifact

    def save_then_cancel(self, *a, **kw):
        artifact = real_save(self, *a, **kw)
        saved.append(artifact)
        _cancel(run_id, trial_id)  # the user cancels while the fit finishes
        return artifact

    monkeypatch.setattr(orchestrator.RunOrchestrator, "_save_trial_artifact", save_then_cancel)
    real_fire = orchestrator._fire_run_event
    monkeypatch.setattr(
        orchestrator,
        "_fire_run_event",
        lambda rid, kind, *a, **k: (fired.append(kind), real_fire(rid, kind, *a, **k))[1],
    )
    explained: list = []
    monkeypatch.setattr(orchestrator, "_safe_explain", lambda *a, **k: explained.append(a) or {})

    orchestrator.execute_trial_job(job_id)

    with _db() as db:
        t = db.get(Trial, trial_id)
        assert t.status == "cancelled"
        assert t.stored_path is None and t.metrics is None  # not saved as a result
    assert saved, "the fit ran"
    assert "trial.succeeded" not in fired
    assert explained == []
    from pycaret_server.storage import get_object_store

    assert not get_object_store().exists(saved[0]["stored_path"])
    r = world.client.get(f"/api/v1/runs/{run_id}", headers=world.h("admin"))
    assert r.json()["status"] == "cancelled"


def test_cancel_during_failing_fit_stays_cancelled(
    world: World, captured: _Capture, monkeypatch
) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs import orchestrator

    run_id, trial_id = _dispatch_one(world)
    [job_id] = captured.jobs

    def load_then_fail(self, spec):
        _cancel(run_id, trial_id)
        raise RuntimeError("boom after cancel")

    monkeypatch.setattr(orchestrator.RunOrchestrator, "_load_data", load_then_fail)
    orchestrator.execute_trial_job(job_id)
    with _db() as db:
        t = db.get(Trial, trial_id)
        assert t.status == "cancelled"
        assert "boom" not in (t.error or "")


def test_uncancelled_trial_still_records_its_failure(
    world: World, captured: _Capture, monkeypatch
) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs import orchestrator

    run_id, trial_id = _dispatch_one(world)
    [job_id] = captured.jobs

    def fail(self, spec):
        raise RuntimeError("plain failure")

    monkeypatch.setattr(orchestrator.RunOrchestrator, "_load_data", fail)
    orchestrator.execute_trial_job(job_id)
    with _db() as db:
        t = db.get(Trial, trial_id)
        assert t.status == "failed" and "plain failure" in t.error


def test_redis_worker_keeps_a_cancelled_job_cancelled(world: World) -> None:
    from pycaret_server import worker
    from pycaret_server.db import Job

    with _db() as db:
        done = Job(kind="trial", status="running", run_id=world.run, locked_by="w1")
        retry = Job(
            kind="trial",
            status="running",
            run_id=world.run,
            locked_by="w1",
            attempts=1,
            max_attempts=3,
        )
        db.add_all([done, retry])
        db.commit()
        ids = (done.id, retry.id)
    with _db() as db:
        for jid in ids:
            db.get(Job, jid).status = "cancelled"
        db.commit()
    with _db() as db:
        done, retry = (db.get(Job, jid) for jid in ids)
        worker._finish_job(db, done)
        worker._fail_job(db, retry, "boom")  # would otherwise re-queue
    with _db() as db:
        for jid in ids:
            j = db.get(Job, jid)
            assert (j.status, j.locked_by) == ("cancelled", None)


def test_viewer_cannot_cancel_a_trial(world: World) -> None:
    r = world.client.post(
        f"/api/v1/runs/{world.run}/trials/{world.trial}/cancel", headers=world.h("viewer")
    )
    assert r.status_code == 403
