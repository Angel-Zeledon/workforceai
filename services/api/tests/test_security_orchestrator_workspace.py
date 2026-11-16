"""Workspace-bound data loads in the orchestrator and the workers (follow-up ORCHWS).

sdc2 bound upload keys to their workspace and checked them on every API
read path, but the run orchestrator still called ``load_csv(path)`` with
no workspace, accepting any upload with an unambiguous owner. A Job
payload or RunSpec is stored in the DB and Redis, so it is treated as
untrusted: every server-side load of user data now checks the location
against the workspace of the Run, Deployment or batch row that owns the
work, and a foreign location fails the job with a message that never
names it.

Covered: the RunSpec loader, trial jobs, ensemble jobs, follow-on
actions, file batch predictions, scheduled batch predictions, the drift
training reference and the run-snapshot frame loaders.
"""

from __future__ import annotations

import io
import uuid

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from test_security_datasources import _admin, _other_tenant, _ws
from test_security_datasources import client as _client_fixture
from test_security_upload_workspace import (
    _VICTIM_CSV,
    _experiment,
    _run_with_snapshot,
    _upload_victim,
)

client = _client_fixture

_SECRETS = ("salary", "ssn", "111-22-3333")
# The model behind these deployments does not exist: an exact message shows
# the input was refused before the model was ever reached.
_INPUT_REFUSED = "the uploaded file could not be read; upload it again"


@pytest.fixture(autouse=True)
def _inprocess(monkeypatch):
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")
    from pycaret_server.runs.orchestrator import reset_orchestrator

    reset_orchestrator()
    yield
    reset_orchestrator()


def _train_csv(n: int = 80) -> bytes:
    rng = np.random.default_rng(0)
    x1 = rng.normal(size=n)
    x2 = rng.normal(size=n)
    b = (x1 + x2 > 0).astype(int)
    return pd.DataFrame({"x1": x1, "x2": x2, "b": b}).to_csv(index=False).encode()


def _upload_train(client: TestClient, headers: dict, ws_id: str) -> dict:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        headers=headers,
        data={"name": "train"},
        files={"file": ("train.csv", io.BytesIO(_train_csv()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _tenants(client: TestClient) -> tuple[str, dict, str, dict, dict]:
    """``(ws_a, headers_a, ws_b, headers_b, victim)``: B owns an upload with secrets."""
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    victim = _upload_victim(client, hb, ws_b)
    return ws_a, h, ws_b, hb, victim


def _assert_clean(text: str | None, path: str) -> None:
    text = text or ""
    assert path not in text
    for s in _SECRETS:
        assert s not in text, text


def _trial(run_id: str, *, model_id: str = "lr", stored_path: str | None = None, **kw) -> str:
    from pycaret_server.db import Experiment, Project, Run, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = db.get(Run, run_id)
        exp = db.get(Experiment, run.experiment_id)
        ws = db.get(Project, exp.project_id).workspace_id
        t = Trial(
            run_id=run_id,
            experiment_id=run.experiment_id,
            workspace_id=ws,
            name=model_id,
            model_id=model_id,
            kind=kw.pop("kind", "compare"),
            status=kw.pop("status", "queued"),
            stored_path=stored_path,
            **kw,
        )
        db.add(t)
        db.commit()
        return t.id


def _job(kind: str, payload: dict, run_id: str | None = None) -> str:
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        job = Job(kind=kind, status="queued", run_id=run_id, payload=payload)
        db.add(job)
        db.commit()
        return job.id


def _get(model, row_id: str):
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return db.get(model, row_id)


def _trial_payload(run_id: str, trial_id: str, exp_id: str, path: str) -> dict:
    return {
        "task": "classification",
        "target": "b",
        "setup_params": {"fold": 2, "session_id": 1},
        "plan": "create",
        "plan_params": {},
        "run_id": run_id,
        "trial_id": trial_id,
        "experiment_id": exp_id,
        "model_id": "lr",
        "data_source_path": path,
    }


# ----------------------------------------------------------- the validator


def test_upload_reads_without_a_workspace_are_refused(client: TestClient) -> None:
    """The permissive "any unambiguous owner" mode is gone."""
    _ws_a, _h, ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]

    from pycaret_server.datasources.uploads import authorize_upload
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.plans import load_csv

    with sess_mod.session_factory() as db:
        assert not authorize_upload(path, None, db=db)
        assert authorize_upload(path, ws_b, db=db)
        with pytest.raises(TypeError):
            load_csv(path)  # type: ignore[call-arg]
        with pytest.raises(ValueError):
            load_csv(path, workspace_id=None, db=db)  # type: ignore[arg-type]
        assert list(load_csv(path, workspace_id=ws_b, db=db).columns) == ["salary", "ssn"]


# ------------------------------------------------------------- RunSpec load


def test_run_spec_naming_a_foreign_upload_is_refused(client: TestClient) -> None:
    from pycaret.core.tasks import TaskType

    from pycaret_server.runs.orchestrator import RunOrchestrator, RunSpec

    ws_a, h, _ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    own = _upload_train(client, h, ws_a)["config"]["path"]
    exp_id, _uid = _experiment(ws_a)
    run_id = _run_with_snapshot(exp_id, {"task": "classification", "target": "b"})

    def spec(p: str, rid: str = run_id) -> RunSpec:
        return RunSpec(
            run_id=rid,
            experiment_id=exp_id,
            task=TaskType.CLASSIFICATION,
            target="b",
            setup_params={},
            data_source_path=p,
        )

    orch = RunOrchestrator(max_workers=1)
    try:
        with pytest.raises(ValueError) as exc:
            orch._load_data(spec(path))
        _assert_clean(str(exc.value), path)
        # A run id with no row has no workspace: refused too.
        with pytest.raises(ValueError):
            orch._load_data(spec(own, rid=str(uuid.uuid4())))
        # The run's own upload loads.
        df, target = orch._load_data(spec(own))
        assert list(df.columns) == ["x1", "x2", "b"]
    finally:
        orch.shutdown()


def test_legacy_setup_run_naming_a_foreign_upload_fails(client: TestClient) -> None:
    """The ``kind="run"`` path (setup plan) fails the Run without the location."""
    from pycaret.core.tasks import TaskType

    from pycaret_server.db import Run
    from pycaret_server.runs.orchestrator import RunOrchestrator, RunSpec

    ws_a, _h, _ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    exp_id, _uid = _experiment(ws_a)
    run_id = _run_with_snapshot(exp_id, {"task": "classification", "target": "b"})
    orch = RunOrchestrator(max_workers=1)
    try:
        orch.submit(
            RunSpec(
                run_id=run_id,
                experiment_id=exp_id,
                task=TaskType.CLASSIFICATION,
                target="b",
                setup_params={},
                plan="setup",
                data_source_path=path,
            )
        )
        orch.wait_for(run_id, timeout=60)
    finally:
        orch.shutdown()
    run = _get(Run, run_id)
    assert run.status == "failed"
    _assert_clean(run.error, path)
    assert "could not be read" in run.error


# --------------------------------------------------------------- trial jobs


def test_trial_job_naming_a_foreign_upload_fails_the_trial(client: TestClient) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs.orchestrator import execute_trial_job

    ws_a, _h, _ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    exp_id, _uid = _experiment(ws_a)
    run_id = _run_with_snapshot(exp_id, {"task": "classification", "target": "b"})
    trial_id = _trial(run_id)
    job_id = _job("trial", _trial_payload(run_id, trial_id, exp_id, path), run_id=run_id)

    execute_trial_job(job_id)

    t = _get(Trial, trial_id)
    assert t.status == "failed"
    assert t.stored_path is None
    _assert_clean(t.error, path)
    assert "could not be read" in t.error


def test_trial_job_with_its_own_upload_still_trains(client: TestClient) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs.orchestrator import execute_trial_job

    h = _admin(client)
    ws_a = _ws(client, h)
    own = _upload_train(client, h, ws_a)["config"]["path"]
    exp_id, _uid = _experiment(ws_a)
    run_id = _run_with_snapshot(exp_id, {"task": "classification", "target": "b"})
    trial_id = _trial(run_id)
    job_id = _job("trial", _trial_payload(run_id, trial_id, exp_id, own), run_id=run_id)

    execute_trial_job(job_id)

    t = _get(Trial, trial_id)
    assert t.status == "succeeded", t.error
    assert t.stored_path


def test_trial_job_whose_payload_names_another_runs_trial_is_refused(
    client: TestClient,
) -> None:
    """A payload pairing run A with a trial of run B never touches B's trial."""
    from pycaret_server.db import Trial
    from pycaret_server.runs.orchestrator import execute_trial_job

    ws_a, _h, ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    exp_a, _ = _experiment(ws_a)
    exp_b, _ = _experiment(ws_b)
    run_a = _run_with_snapshot(exp_a, {"task": "classification", "target": "b"})
    run_b = _run_with_snapshot(exp_b, {"task": "classification", "target": "b"})
    trial_b = _trial(run_b)

    # Payload run differs from the Job's run.
    job_id = _job("trial", _trial_payload(run_b, trial_b, exp_b, path), run_id=run_a)
    with pytest.raises(ValueError):
        execute_trial_job(job_id)
    # Trial of another run than the payload's.
    job_id = _job("trial", _trial_payload(run_a, trial_b, exp_a, path), run_id=run_a)
    with pytest.raises(ValueError):
        execute_trial_job(job_id)

    t = _get(Trial, trial_b)
    assert t.status == "queued" and t.error is None


# ------------------------------------------------------------ ensemble jobs


def _ensemble_job(run_id: str, trial_id: str, exp_id: str, path: str, members: list[str]) -> str:
    payload = {
        **_trial_payload(run_id, trial_id, exp_id, path),
        "ensemble": {"kind": "blend", "method": "auto", "member_trial_ids": members},
    }
    return _job("ensemble", payload, run_id=run_id)


def test_ensemble_job_naming_a_foreign_upload_fails_the_trial(client: TestClient) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs.ensembles import execute_ensemble_job

    ws_a, _h, _ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    exp_id, _ = _experiment(ws_a)
    run_id = _run_with_snapshot(exp_id, {"task": "classification", "target": "b"})
    members = [
        _trial(run_id, status="succeeded", stored_path=f"file:///nowhere/{i}.pkl") for i in (1, 2)
    ]
    ens = _trial(run_id, model_id="blend", kind="blended")

    execute_ensemble_job(_ensemble_job(run_id, ens, exp_id, path, members))

    t = _get(Trial, ens)
    assert t.status == "failed"
    _assert_clean(t.error, path)
    assert "could not be read" in t.error


def test_ensemble_job_with_a_member_of_another_run_is_refused(client: TestClient) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.runs.ensembles import execute_ensemble_job

    ws_a, h, ws_b, _hb, _victim = _tenants(client)
    own = _upload_train(client, h, ws_a)["config"]["path"]
    exp_a, _ = _experiment(ws_a)
    exp_b, _ = _experiment(ws_b)
    run_a = _run_with_snapshot(exp_a, {"task": "classification", "target": "b"})
    run_b = _run_with_snapshot(exp_b, {"task": "classification", "target": "b"})
    mine = _trial(run_a, status="succeeded", stored_path="file:///nowhere/a.pkl")
    foreign = _trial(run_b, status="succeeded", stored_path="file:///nowhere/b.pkl")
    ens = _trial(run_a, model_id="blend", kind="blended")

    execute_ensemble_job(_ensemble_job(run_a, ens, exp_a, own, [mine, foreign]))

    t = _get(Trial, ens)
    assert t.status == "failed"
    assert "not part of this run" in (t.error or "")
    assert "nowhere" not in t.error


# ---------------------------------------------------------- follow-on action


def test_followon_action_naming_a_foreign_upload_fails(client: TestClient) -> None:
    from pycaret.core.tasks import TaskType
    from sqlalchemy import select

    from pycaret_server.db import Event, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import RunOrchestrator, TrialActionSpec

    ws_a, _h, _ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    exp_id, _ = _experiment(ws_a)
    run_id = _run_with_snapshot(exp_id, {"task": "classification", "target": "b"})
    src = _trial(run_id, status="succeeded", stored_path="file:///nowhere/src.pkl")

    orch = RunOrchestrator(max_workers=1)
    try:
        ok = orch._run_action(
            TrialActionSpec(
                run_id=run_id,
                experiment_id=exp_id,
                workspace_id=ws_a,
                task=TaskType.CLASSIFICATION,
                target="b",
                setup_params={},
                data_source_path=path,
                action="tune",
                source_stored_paths=["file:///nowhere/src.pkl"],
                source_trial_ids=[src],
            )
        )
    finally:
        orch.shutdown()
    assert ok is False
    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
        assert [t.id for t in trials] == [src]
        events = db.scalars(select(Event).where(Event.run_id == run_id)).all()
        for ev in events:
            _assert_clean(str(ev.message) + str(ev.payload), path)
        assert any("could not be read" in (ev.message or "") for ev in events)


# -------------------------------------------------------- batch predictions


def _deployment(ws_id: str, *, run_id: str | None = None) -> str:
    from pycaret_server.db import Deployment, Workspace
    from pycaret_server.db import Pipeline as PipelineRow
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        owner = db.get(Workspace, ws_id).created_by
        pipe = PipelineRow(
            workspace_id=ws_id,
            name="m",
            model_id="lr",
            sha256="a" * 64,
            stored_path="file:///nowhere/model.pkl",
            tags=[],
            created_by=owner,
        )
        db.add(pipe)
        db.flush()
        dep = Deployment(
            workspace_id=ws_id,
            pipeline_id=None if run_id else pipe.id,
            run_id=run_id,
            endpoint_slug=f"dep-{uuid.uuid4().hex[:8]}",
            status="active",
            auth_mode="workspace",
            created_by=owner,
        )
        db.add(dep)
        db.commit()
        return dep.id


def _batch_row(ws_id: str, dep_id: str, input_uri: str, batch_id: str | None = None) -> str:
    from pycaret_server.db import BatchPrediction, Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        b = BatchPrediction(
            id=batch_id or str(uuid.uuid4()),
            workspace_id=ws_id,
            deployment_id=dep_id,
            status="queued",
            input_format="csv",
            input_filename="in.csv",
            input_uri=input_uri,
            options={},
            created_by=db.get(Workspace, ws_id).created_by,
        )
        db.add(b)
        db.commit()
        return b.id


def test_batch_row_pointing_outside_its_own_input_is_refused(client: TestClient) -> None:
    from pycaret_server.batch_predictions import execute_batch
    from pycaret_server.db import BatchPrediction
    from pycaret_server.storage import get_object_store

    ws_a, _h, ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    dep_a = _deployment(ws_a)

    # A batch row whose input names B's upload.
    bid = _batch_row(ws_a, dep_a, path)
    status, error = execute_batch(bid)
    assert status == "failed"
    assert error == _INPUT_REFUSED
    _assert_clean(error, path)
    b = _get(BatchPrediction, bid)
    assert b.output_uri is None
    _assert_clean(b.error, path)

    # Another batch's input, even of the same workspace.
    other = str(uuid.uuid4())
    other_uri = get_object_store().put_bytes(f"batch-predictions/{other}/input.csv", _VICTIM_CSV)
    bid = _batch_row(ws_a, dep_a, other_uri)
    status, error = execute_batch(bid)
    assert status == "failed" and error == _INPUT_REFUSED

    # A row of workspace B on A's deployment.
    mine = str(uuid.uuid4())
    uri = get_object_store().put_bytes(f"batch-predictions/{mine}/input.csv", _VICTIM_CSV)
    bid = _batch_row(ws_b, dep_a, uri, batch_id=mine)
    status, error = execute_batch(bid)
    assert status == "failed" and error == _INPUT_REFUSED
    assert _get(BatchPrediction, bid).output_uri is None


def test_batch_input_check_accepts_its_own_key(client: TestClient) -> None:
    from pycaret_server.batch_predictions import is_batch_input_uri
    from pycaret_server.storage import get_object_store

    _admin(client)
    bid = str(uuid.uuid4())
    uri = get_object_store().put_bytes(f"batch-predictions/{bid}/input.csv", b"a\n1\n")
    assert is_batch_input_uri(uri, bid)
    assert is_batch_input_uri(f"s3://bucket/batch-predictions/{bid}/input.parquet", bid)
    assert not is_batch_input_uri(uri, str(uuid.uuid4()))
    assert not is_batch_input_uri(f"s3://bucket/batch-predictions/{bid}/../x/input.csv", bid)
    assert not is_batch_input_uri(f"s3://bucket/data-sources/{bid}/input.csv", bid)
    assert not is_batch_input_uri("/etc/passwd", bid)


def test_batch_job_payload_for_another_batch_is_refused(client: TestClient) -> None:
    from pycaret_server.batch_predictions import handle_job
    from pycaret_server.db import BatchPrediction, Job
    from pycaret_server.db import session as sess_mod

    ws_a, _h, _ws_b, _hb, _victim = _tenants(client)
    dep_a = _deployment(ws_a)
    bid = _batch_row(ws_a, dep_a, "file:///nowhere/input.csv")
    job_id = _job("batch_predict_file", {"batch_prediction_id": bid})
    with sess_mod.session_factory() as db:
        with pytest.raises(ValueError):
            handle_job(db.get(Job, job_id), db)
    assert _get(BatchPrediction, bid).status == "queued"


def test_scheduled_batch_predict_with_a_foreign_data_source_is_refused(
    client: TestClient, monkeypatch
) -> None:
    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod
    from pycaret_server.worker import _handle_batch_predict

    ws_a, _h, _ws_b, _hb, victim = _tenants(client)
    dep_a = _deployment(ws_a)
    job_id = _job("batch_predict", {"deployment_id": dep_a, "input_data_source_id": victim["id"]})
    with sess_mod.session_factory() as db:
        job = db.get(Job, job_id)
        with pytest.raises(ValueError) as exc:
            _handle_batch_predict(job, db)
        _assert_clean(str(exc.value), victim["config"]["path"])
        assert "output_uri" not in (job.payload or {})

    # The schedule's own target wins over a spec that names another one.
    from pycaret_server import scheduler

    seen: list[dict] = []
    monkeypatch.setattr(scheduler, "_spawn_worker_job", lambda **kw: seen.append(kw["payload"]))
    from pycaret_server.db import ScheduledJob, Workspace

    with sess_mod.session_factory() as db:
        sched = ScheduledJob(
            workspace_id=ws_a,
            kind="batch_predict",
            target_id=dep_a,
            schedule={"interval_seconds": 3600},
            spec={"deployment_id": "someone-elses", "input_data_source_id": "x"},
            enabled=True,
            created_by=db.get(Workspace, ws_a).created_by,
        )
        db.add(sched)
        db.commit()
        sched_id = sched.id
    scheduler.run_batch_predict(sched_id)
    assert seen and seen[0]["deployment_id"] == dep_a


# --------------------------------------------------------------------- drift


def test_drift_training_reference_refuses_a_foreign_upload(client: TestClient) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod
    from pycaret_server.drift_monitor import _training_reference

    ws_a, h, _ws_b, _hb, victim = _tenants(client)
    path = victim["config"]["path"]
    own = _upload_train(client, h, ws_a)["config"]["path"]
    exp_id, _ = _experiment(ws_a)
    foreign_run = _run_with_snapshot(exp_id, {"target": "b", "data_source_path": path})
    own_run = _run_with_snapshot(exp_id, {"target": "b", "data_source_path": own})

    with sess_mod.session_factory() as db:
        dep = db.get(Deployment, _deployment(ws_a, run_id=foreign_run))
        assert _training_reference(db, dep) is None
        dep = db.get(Deployment, _deployment(ws_a, run_id=own_run))
        ref = _training_reference(db, dep)
        assert ref is not None and sorted(ref) == ["x1", "x2"]


# ------------------------------------------------- run-snapshot frame loaders


def test_run_frame_loaders_refuse_another_workspaces_data_source(client: TestClient) -> None:
    """A run snapshot naming B's genuine DataSource is not read for A's run."""
    from pycaret_server.api.plots import load_run_frame
    from pycaret_server.api.runs import _input_schema_for_run
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    ws_a, h, _ws_b, _hb, victim = _tenants(client)
    own = _upload_train(client, h, ws_a)
    exp_id, _ = _experiment(ws_a)
    foreign_run = _run_with_snapshot(exp_id, {"target": "b", "data_source_id": victim["id"]})
    own_run = _run_with_snapshot(exp_id, {"target": "b", "data_source_id": own["id"]})

    with sess_mod.session_factory() as db:
        run = db.get(Run, foreign_run)
        assert load_run_frame(run, db) is None
        assert _input_schema_for_run(run, db) is None
        df = load_run_frame(db.get(Run, own_run), db)
        assert df is not None and list(df.columns) == ["x1", "x2", "b"]
