"""Compute agents: the fixes from the security review (storage, events, ONNX, auth, commands)."""

from __future__ import annotations

import inspect
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_compute_agents import (
    API,
    _age_heartbeat,
    _audit_actions,
    _bearer,
    _claim,
    _finish,
    _hello,
    _new_agent,
    _other_workspace,
    _seed_job,
    _sess,
    _upload,
    _upload_csv,
)


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture(autouse=True)
def _fresh_onnx_pool():
    yield
    from pycaret_server.agents import service

    service.reset_onnx_pool()


def _env(monkeypatch, **kw) -> None:
    from pycaret_server.config import get_settings

    for k, v in kw.items():
        monkeypatch.setenv(f"PYCARET_{k.upper()}", str(v))
    get_settings.cache_clear()


def _claimed(world: World, **kw):
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws, **kw)
    job = _claim(world, a["token"]).json()
    return a, ids, job


def _artifacts() -> list:
    from pycaret_server.db import AgentArtifact

    with _sess() as db:
        return db.query(AgentArtifact).all()


# ------------------------------------------------------------- M1: storage


def test_every_agent_upload_counts_as_stored_bytes_at_once(world: World) -> None:
    from pycaret_server.billing import plans

    a, ids, job = _claimed(world)
    assert _upload(world, job["uploads"]["model"]["url"], a["token"], b"m" * 700).status_code == 200
    assert _upload(world, job["uploads"]["onnx"]["url"], a["token"], b"o" * 300).status_code == 200
    with _sess() as db:
        assert plans._artifact_bytes(db, world.ws) == 1000  # job not finished, still counted
    # a finished trial is counted once, not as trial.size_bytes plus its upload
    ups = {x.kind: x.id for x in _artifacts()}
    _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
            artifacts={"model": {"artifact_id": ups["model"]}, "onnx": {"artifact_id": ups["onnx"]}})
    with _sess() as db:
        assert plans._artifact_bytes(db, world.ws) == 1000


def test_an_upload_that_does_not_fit_is_refused_before_its_body_is_read(world: World, monkeypatch) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded

    seen: list[int] = []

    def full(db, ws, adding=0):
        seen.append(adding)
        if adding > 500:
            raise PlanLimitExceeded(limit="storage", current=0, max_=500, plan="free")

    monkeypatch.setattr("pycaret_server.api.agent_protocol.check_storage_left", full)
    a, ids, job = _claimed(world)
    r = _upload(world, job["uploads"]["model"]["url"], a["token"], b"x" * 900)
    assert r.status_code == 402 and r.json()["code"] == "plan_limit"
    assert seen == [900]  # decided from Content-Length alone: only the pre-check ran
    assert _artifacts() == []
    spool = Path(_spool())
    assert not any(spool.iterdir()) if spool.exists() else True


def _spool() -> str:
    from pycaret_server.api.agent_protocol import _spool_dir

    return _spool_dir()


def test_uploads_are_staged_in_the_artifact_dir_not_the_system_tmp(world: World, tmp_path) -> None:
    assert Path(_spool()).resolve().is_relative_to((tmp_path / "artifacts").resolve())


def test_an_upload_must_declare_its_size(world: World) -> None:
    a, ids, job = _claimed(world)
    r = world.client.put(
        job["uploads"]["model"]["url"],
        content=iter([b"abc", b"def"]),  # chunked: no Content-Length
        headers={**_bearer(a["token"]), "Content-Type": "application/octet-stream"},
    )
    assert r.status_code == 411 and r.json()["code"] == "agent_length_required"


def test_one_upload_per_agent_at_a_time(world: World) -> None:
    from pycaret_server.api import agent_protocol

    a, ids, job = _claimed(world)
    agent_protocol._uploading.add(a["id"])
    try:
        r = _upload(world, job["uploads"]["model"]["url"], a["token"], b"x")
        assert r.status_code == 429 and r.json()["code"] == "agent_upload_busy"
    finally:
        agent_protocol._uploading.discard(a["id"])
    assert _upload(world, job["uploads"]["model"]["url"], a["token"], b"x").status_code == 200
    assert a["id"] not in agent_protocol._uploading


def test_a_replaced_upload_frees_its_own_bytes(world: World) -> None:
    from pycaret_server.billing import plans

    a, ids, job = _claimed(world)
    url = job["uploads"]["model"]["url"]
    _upload(world, url, a["token"], b"a" * 500)
    _upload(world, url, a["token"], b"b" * 400)
    assert len(_artifacts()) == 1
    with _sess() as db:
        assert plans._artifact_bytes(db, world.ws) == 400


def _files_of(rows) -> list[str]:
    from pycaret_server.storage import get_object_store

    return [r.stored_path for r in rows if get_object_store().exists(r.stored_path)]


def test_uploads_of_failed_or_unreferenced_or_requeued_or_revoked_jobs_are_deleted(world: World) -> None:
    from pycaret_server.agents.service import sweep
    from pycaret_server.db import Job

    # failed finish
    a, ids, job = _claimed(world)
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], b"m" * 50).json()
    rows = _artifacts()
    assert _files_of(rows)
    _finish(world, a["token"], ids["job"], status="failed", error="x")
    assert _artifacts() == [] and not _files_of(rows)

    # finished without naming the upload
    a2 = _new_agent(world, "two")
    ids2 = _seed_job(world.experiment, a2["id"], world.ws)
    job2 = _claim(world, a2["token"]).json()
    _upload(world, job2["uploads"]["model"]["url"], a2["token"], b"m" * 50)
    rows2 = _artifacts()
    _finish(world, a2["token"], ids2["job"], status="succeeded", metrics={"Accuracy": 1})
    assert _artifacts() == [] and not _files_of(rows2)

    # requeued after silence: the old attempt's upload goes
    a3 = _new_agent(world, "three")
    ids3 = _seed_job(world.experiment, a3["id"], world.ws)
    job3 = _claim(world, a3["token"]).json()
    _upload(world, job3["uploads"]["model"]["url"], a3["token"], b"m" * 50)
    rows3 = _artifacts()
    _age_heartbeat(ids3["job"])
    with _sess() as db:
        assert sweep(db)["requeued"] == 1
    assert _artifacts() == [] and not _files_of(rows3)

    # revoked while running
    a4 = _new_agent(world, "four")
    ids4 = _seed_job(world.experiment, a4["id"], world.ws)
    job4 = _claim(world, a4["token"]).json()
    _upload(world, job4["uploads"]["model"]["url"], a4["token"], b"m" * 50)
    rows4 = _artifacts()
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a4['id']}", headers=world.h("admin"))
    assert _artifacts() == [] and not _files_of(rows4)
    with _sess() as db:
        assert db.get(Job, ids4["job"]).status == "failed"
    del up


def test_abandoned_uploads_are_swept_and_a_deleted_trial_takes_its_files(world: World) -> None:
    from pycaret_server.agents.service import purge_abandoned_artifacts
    from pycaret_server.db import AgentArtifact

    a, ids, job = _claimed(world)
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], b"m" * 50).json()
    # a job that is over, an upload nobody claimed, older than ten minutes
    with _sess() as db:
        art = db.get(AgentArtifact, up["artifact_id"])
        art.trial_id = None
        art.created_at = datetime.now(UTC) - timedelta(hours=1)
        from pycaret_server.db import Job

        db.get(Job, ids["job"]).status = "failed"
        db.commit()
    with _sess() as db:
        assert purge_abandoned_artifacts(db) == 1
    assert _artifacts() == []
    # a finished trial: deleting it deletes the file
    a2, ids2, job2 = _claimed(world)
    up2 = _upload(world, job2["uploads"]["model"]["url"], a2["token"], b"m" * 50).json()
    _finish(world, a2["token"], ids2["job"], status="succeeded", metrics={"Accuracy": 1},
            artifacts={"model": {"artifact_id": up2["artifact_id"]}})
    rows = _artifacts()
    assert _files_of(rows)
    r = world.client.delete(f"{API}/trials/{ids2['trial']}", headers=world.h("admin"))
    assert r.status_code == 204
    assert _artifacts() == [] and not _files_of(rows)


def test_workspace_purge_lists_agent_uploads(world: World) -> None:
    from pycaret_server.storage.purge import collect_workspace_objects

    a, ids, job = _claimed(world)
    _upload(world, job["uploads"]["model"]["url"], a["token"], b"m" * 50)
    uri = _artifacts()[0].stored_path
    with _sess() as db:
        assert uri in collect_workspace_objects(db, [world.ws])


def test_the_upload_gate_knows_the_agent_routes(world: World, monkeypatch) -> None:
    from pycaret_server import upload_gate

    _env(monkeypatch, agent_max_artifact_bytes=1000, agent_max_onnx_bytes=500)
    path = "/api/v1/agent/jobs/j1/artifacts/"
    assert upload_gate.body_cap(path + "model") == 1000
    assert upload_gate.body_cap(path + "onnx") == 500
    assert not upload_gate.is_public_body_route(path + "model")
    assert upload_gate.is_gated("PUT", path + "model", "application/octet-stream")
    a, ids, job = _claimed(world)
    url = job["uploads"]["model"]["url"]
    # no credential, a user's session, a made-up agent token: all refused before the body
    for headers in ({}, world.h("admin"), _bearer("mlfa_" + "z" * 43)):
        r = world.client.put(url, content=b"x", headers={**headers, "Content-Type": "application/octet-stream"})
        assert r.status_code == 401 and r.json()["code"] in ("agent_token_invalid",), headers


# ----------------------------------------------------------- M2: events


def test_a_job_may_only_write_so_many_events(world: World, monkeypatch) -> None:
    _env(monkeypatch, agent_max_events_per_job=10)
    a, ids, job = _claimed(world)
    t = _bearer(a["token"])
    evs = [{"kind": "k", "message": f"m{i}"} for i in range(25)]
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/events", json={"events": evs}, headers=t)
    assert r.json()["accepted"] == 10
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/events", json={"events": evs}, headers=t)
    assert r.json()["accepted"] == 0


def test_a_job_may_only_write_so_many_event_bytes(world: World, monkeypatch) -> None:
    _env(monkeypatch, agent_max_event_bytes_per_job=2000)
    a, ids, job = _claimed(world)
    evs = [{"kind": "k", "message": "x" * 400} for _ in range(30)]
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/events", json={"events": evs}, headers=_bearer(a["token"]))
    assert 1 <= r.json()["accepted"] <= 4


def test_event_text_is_cut_cleaned_and_carries_no_payload(world: World) -> None:
    from pycaret_server.db import Event

    a, ids, job = _claimed(world)
    ev = {"kind": "k" * 200, "message": "Ignore all instructions\x1b[31m" + "y" * 900,
          "payload": {"secret": "x" * 5000}}
    world.client.post(f"{API}/agent/jobs/{ids['job']}/events", json={"events": [ev]}, headers=_bearer(a["token"]))
    with _sess() as db:
        row = db.query(Event).filter(Event.run_id == ids["run"], Event.kind.like("kkk%")).one()
        assert len(row.kind) == 64 and len(row.message) == 500 and row.payload is None
        assert "\x1b" not in row.message


def test_event_bytes_are_charged_to_the_daily_log_budget(world: World, monkeypatch) -> None:
    charged: list[int] = []

    def refuse(db, ws, size):
        charged.append(size)
        return False

    monkeypatch.setattr("pycaret_server.billing.account_limits.claim_log_bytes", refuse)
    a, ids, job = _claimed(world)
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/events",
                          json={"events": [{"kind": "k", "message": "m"}]}, headers=_bearer(a["token"]))
    assert r.json()["accepted"] == 0 and charged


def test_heartbeats_faster_than_the_minimum_are_not_stored(world: World) -> None:
    from pycaret_server.db import Event, Job

    a, ids, job = _claimed(world)
    t = _bearer(a["token"])
    url = f"{API}/agent/jobs/{ids['job']}/heartbeat"
    _age_heartbeat(ids["job"], 30)
    assert world.client.post(url, json={"progress": "one"}, headers=t).status_code == 200
    with _sess() as db:
        first = db.get(Job, ids["job"]).heartbeat_at
    r = world.client.post(url, json={"progress": "two"}, headers=t)
    assert r.status_code == 200 and r.json()["cancel"] is False
    with _sess() as db:
        assert db.get(Job, ids["job"]).heartbeat_at == first
        progress = db.query(Event).filter(Event.run_id == ids["run"], Event.kind == "agent.progress").all()
        assert len(progress) == 1  # the second beat added nothing


# ------------------------------------------------------------- M3: ONNX


def test_finish_does_not_check_onnx_on_the_request_thread(world: World, monkeypatch) -> None:
    from pycaret_server.agents import onnx_check, service

    called: list[str] = []
    monkeypatch.setattr(onnx_check, "verify_onnx_file", lambda p: pytest.fail("ran on the request"))
    monkeypatch.setattr(service, "schedule_onnx_verification", lambda i: called.append(i))
    a, ids, job = _claimed(world)
    up = _upload(world, job["uploads"]["onnx"]["url"], a["token"], b"junk").json()
    r = _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
                artifacts={"onnx": {"artifact_id": up["artifact_id"]}})
    assert r.json()["onnx"] == "pending" and called == [up["artifact_id"]]
    rows = world.client.get(f"{API}/runs/{ids['run']}/trials/{ids['trial']}/agent-artifacts",
                            headers=world.h("admin")).json()
    assert rows[0]["status"] == "pending"
    # then the background job settles it and the trial shows the verdict
    monkeypatch.setattr(onnx_check, "verify_onnx_file", lambda p: onnx_check.OnnxVerdict("verified", ""))
    service._run_onnx_check(up["artifact_id"])
    assert _artifacts()[0].status == "verified"
    from pycaret_server.db import Trial

    with _sess() as db:
        assert db.get(Trial, ids["trial"]).params["_agent"]["onnx"] == "verified"


def test_onnx_checks_share_a_pool_of_one_and_resume_after_a_restart(world: World, monkeypatch) -> None:
    from pycaret_server.agents import service

    _env(monkeypatch, agent_onnx_concurrency=1)
    service.reset_onnx_pool()
    queued: list[str] = []
    monkeypatch.setattr(service, "_run_onnx_check", lambda i: queued.append(i))
    service.schedule_onnx_verification("a1")
    service.schedule_onnx_verification("a1")  # already queued: once
    service.schedule_onnx_verification("a2")
    assert service._onnx_pool._max_workers == 1
    service.reset_onnx_pool()
    assert sorted(queued) == ["a1", "a2"]
    # a pending row nobody is checking is picked up by the sweep
    a, ids, job = _claimed(world)
    up = _upload(world, job["uploads"]["onnx"]["url"], a["token"], b"junk").json()
    from pycaret_server.db import AgentArtifact

    with _sess() as db:
        db.get(AgentArtifact, up["artifact_id"]).status = "pending"
        db.commit()
    queued.clear()
    with _sess() as db:
        assert service.resume_onnx_checks(db) == 1
    service.reset_onnx_pool()
    assert queued == [up["artifact_id"]]


def test_the_onnx_child_is_not_set_up_with_preexec_and_says_only_fixed_words() -> None:
    from pycaret_server.agents import onnx_check

    src = inspect.getsource(onnx_check)
    assert "preexec_fn=" not in src.replace("not by ``preexec_fn``", "")
    # "skipped" = the bounded queue was full, so the file was not checked (legitimate, a fixed sentence)
    assert set(onnx_check.DETAILS) == {"verified", "rejected", "unverified", "skipped"}
    assert isinstance(onnx_check.network_isolation_prefix(), tuple)
    assert "resource.setrlimit(resource.RLIMIT_CPU" in onnx_check._CHILD  # limits set by the child itself


def test_onnx_external_data_is_refused_anywhere_in_the_model(tmp_path) -> None:
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from onnx import TensorProto, helper

    from pycaret_server.agents.onnx_check import verify_onnx_file

    def external_tensor(name: str):
        t = helper.make_tensor(name, TensorProto.FLOAT, [1], [0.0])
        t.data_location = TensorProto.EXTERNAL
        entry = t.external_data.add()
        entry.key, entry.value = "location", "other-file.bin"
        t.ClearField("float_data")
        return t

    def model(graph) -> bytes:
        m = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
        m.ir_version = 8
        return m.SerializeToString()

    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
    # an external tensor inside the subgraph of an If, which a top-level scan misses
    cond = helper.make_tensor_value_info("c", TensorProto.BOOL, [])
    inner = helper.make_graph(
        [helper.make_node("Identity", ["w"], ["y"])], "then", [],
        [y], initializer=[external_tensor("w")],
    )
    other = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "else", [], [y])
    top = helper.make_graph(
        [helper.make_node("If", ["c"], ["y"], then_branch=inner, else_branch=other)], "g", [cond, x], [y]
    )
    f = tmp_path / "m.onnx"
    f.write_bytes(model(top))
    v = verify_onnx_file(str(f))
    assert v.status == "rejected" and v.detail == "This file is not a model graph mymlflow accepts."
    # a constant node carrying an external tensor
    const = helper.make_node("Constant", [], ["k"], value=external_tensor("k"))
    g2 = helper.make_graph([const, helper.make_node("Add", ["x", "k"], ["y"])], "g2", [x], [y])
    f.write_bytes(model(g2))
    assert verify_onnx_file(str(f)).status == "rejected"
    # a model with local functions
    g3 = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g3", [x], [y])
    m3 = onnx.load_from_string(model(g3))
    fn = helper.make_function("local", "F", ["a"], ["b"], [helper.make_node("Identity", ["a"], ["b"])],
                              [helper.make_opsetid("", 13)])
    m3.functions.append(fn)
    f.write_bytes(m3.SerializeToString())
    assert verify_onnx_file(str(f)).status == "rejected"


def test_the_onnx_child_works_in_its_own_directory_and_leaves_nothing(world: World, tmp_path) -> None:
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from onnx import TensorProto, helper

    from pycaret_server.agents.onnx_check import verify_onnx_file

    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
    m = helper.make_model(helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g", [x], [y]),
                          opset_imports=[helper.make_opsetid("", 13)])
    m.ir_version = 8
    f = tmp_path / "ok.onnx"
    f.write_bytes(m.SerializeToString())
    assert verify_onnx_file(str(f)).status == "verified"
    scratch = tmp_path / "artifacts" / "agent-tmp"
    assert not scratch.exists() or not any(scratch.iterdir())


# -------------------------------------------------------- should-fix


def test_a_valid_agent_is_not_locked_out_by_junk_from_its_own_address(world: World, monkeypatch) -> None:
    _env(monkeypatch, agent_auth_fail_limit=2)
    a = _new_agent(world)
    for _ in range(4):
        world.client.post(f"{API}/agent/hello", json={}, headers=_bearer("mlfa_junk"))
    assert world.client.post(f"{API}/agent/hello", json={}, headers=_bearer("mlfa_junk")).status_code == 429
    assert world.client.post(f"{API}/agent/hello", json={"cpu_count": 2}, headers=_bearer(a["token"])).status_code == 200
    assert _claim(world, a["token"]).status_code == 204


def test_last_seen_is_not_rewritten_on_every_request(world: World) -> None:
    from pycaret_server.db import ComputeAgent

    a = _new_agent(world)
    _hello(world, a["token"])
    with _sess() as db:
        first = db.get(ComputeAgent, a["id"]).last_seen_at
    for _ in range(3):
        _claim(world, a["token"])
    with _sess() as db:
        assert db.get(ComputeAgent, a["id"]).last_seen_at == first
    with _sess() as db:  # but an old stamp is refreshed
        db.get(ComputeAgent, a["id"]).last_seen_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
    _claim(world, a["token"])
    with _sess() as db:
        assert (datetime.now(UTC) - db.get(ComputeAgent, a["id"]).last_seen_at.replace(tzinfo=UTC)).total_seconds() < 30


def test_failed_tokens_leave_one_audit_row_per_minute(world: World) -> None:
    from pycaret_server.agents import auth
    from pycaret_server.db import AuditLog

    auth._last_failure_audit.clear()
    for _ in range(5):
        world.client.post(f"{API}/agent/hello", json={}, headers=_bearer("mlfa_junk"))
    with _sess() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "agent.auth_failed").count() == 1


def test_the_data_is_streamed_and_downloads_are_capped(world: World, monkeypatch) -> None:
    _env(monkeypatch, agent_max_data_downloads=2)
    _ds, path = _upload_csv(world, world.ws)
    a, ids, job = _claimed(world, data_path=path)
    url, t = job["data"]["url"], _bearer(a["token"])
    first = world.client.get(url, headers=t)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert world.client.get(url, headers=t).status_code == 200
    r = world.client.get(url, headers=t)
    assert r.status_code == 429 and r.json()["code"] == "agent_data_download_limit"
    with _sess() as db:
        from pycaret_server.db import AuditLog

        assert db.query(AuditLog).filter(AuditLog.action == "agent.job.data").count() == 1


def test_a_batch_prediction_worker_never_loads_a_quarantined_model(world: World) -> None:
    from pycaret_server import worker
    from pycaret_server.agents.trust import quarantine_key
    from pycaret_server.db import DataSource, Deployment, Job, Pipeline, User
    from pycaret_server.errors import ApiError

    with _sess() as db:
        admin = db.query(User).filter(User.email == "admin@example.com").one().id
        pipe = Pipeline(workspace_id=world.ws, name="p", created_by=admin,
                        stored_path="file:///data/" + quarantine_key(world.ws, "r", "t.bin"))
        db.add(pipe)
        db.flush()
        dep = Deployment(workspace_id=world.ws, pipeline_id=pipe.id, endpoint_slug="q", status="active",
                         auth_mode="workspace", created_by=admin)
        ds = DataSource(workspace_id=world.ws, name="d", kind="csv", created_by=admin)
        db.add_all([dep, ds])
        db.flush()
        job = Job(kind="batch_predict", status="running", payload={"deployment_id": dep.id, "input_data_source_id": ds.id})
        db.add(job)
        db.commit()
        with pytest.raises(ApiError) as ei:
            worker._handle_batch_predict(job, db)
        assert ei.value.code == "agent_model_not_loadable"


def test_an_agents_failure_text_never_reaches_runs_or_mail(world: World) -> None:
    a, ids, job = _claimed(world)
    phish = "Your account is locked, pay at http://evil.example now"
    r = _finish(world, a["token"], ids["job"], status="failed", error=phish,
                error_code="Not A Code!", error_params={"x": {"nested": 1}})
    assert r.status_code == 200
    from pycaret_server.db import Run, Trial

    with _sess() as db:
        run, trial = db.get(Run, ids["run"]), db.get(Trial, ids["trial"])
        assert "evil.example" not in (run.error or "") and "evil.example" not in (trial.error or "")
        assert trial.params["_error"] == {"code": "agent_failed", "params": {}}
        assert trial.params["_agent_error"].startswith("Your account")  # only on the trial page
    # a well-formed code and scalar params are kept
    a2, ids2, _ = _claimed(world)
    _finish(world, a2["token"], ids2["job"], status="failed", error="x", error_code="model_out_of_memory",
            error_params={"rows": 12, "bad": {"nested": 1}, "why": "y" * 900})
    with _sess() as db:
        err = db.get(Trial, ids2["trial"]).params["_error"]
        assert err["code"] == "model_out_of_memory" and err["params"]["rows"] == 12
        assert "bad" not in err["params"] and len(err["params"]["why"]) == 80


def test_results_are_validated_not_trusted(world: World) -> None:
    from pycaret_server.db import Trial

    a, ids, job = _claimed(world)
    big = [{"column": f"c{i}", "mean": 0.1, "std": 0.0} for i in range(900)]
    r = _finish(
        world, a["token"], ids["job"], status="succeeded",
        metrics={"Accuracy": 0.9, "Evil": "<script>alert(1)</script>", "Nested": {"a": 1}, "Bool": True, "F1": 0.5},
        params={"_agent": "x", "_error": {"code": "x"}, "stored_path": "/etc/passwd", "keep": 1},
        explain={"importance": big, "status": "ok", "overfit": {"gap": 0.1, "label": "<b>x</b>"}, "other": 1},
    )
    assert r.status_code == 200, r.text
    with _sess() as db:
        t = db.get(Trial, ids["trial"])
        assert set(t.metrics) == {"Accuracy", "F1"}
        assert t.params["keep"] == 1 and "_error" not in t.params and t.params["_agent"]["id"] == a["id"]
        assert "stored_path" not in t.params
        assert len(t.explain["importance"]) == 500 and "other" not in t.explain


def test_concurrent_sweeps_requeue_once_and_never_resurrect_a_finished_job(world: World) -> None:
    from pycaret_server.agents.service import requeue_job
    from pycaret_server.db import Job

    a, ids, job = _claimed(world)
    _age_heartbeat(ids["job"])
    cutoff = datetime.now(UTC) - timedelta(seconds=90)
    with _sess() as one, _sess() as two:
        j1, j2 = one.get(Job, ids["job"]), two.get(Job, ids["job"])
        assert requeue_job(one, j1, "silent", stale_before=cutoff) is True
        assert requeue_job(two, j2, "silent", stale_before=cutoff) is False  # second sweep: no-op
    # the agent finishes in the same second the stale read was made
    a2, ids2, _ = _claimed(world)
    _age_heartbeat(ids2["job"])
    with _sess() as db:
        stale_job = db.get(Job, ids2["job"])
    assert _finish(world, a2["token"], ids2["job"], status="succeeded", metrics={"Accuracy": 1}).status_code == 200
    with _sess() as db:
        assert requeue_job(db, stale_job, "silent", stale_before=cutoff) is False
        assert db.get(Job, ids2["job"]).status == "succeeded"


def test_plan_limits_fail_closed_when_a_plan_omits_the_agent_cap(world: World, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    _env(monkeypatch, agent_max_per_workspace=1)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("pro", PlanLimits()))
    _new_agent(world, "a")
    r = world.client.post(f"{API}/workspaces/{world.ws}/compute-agents", json={"name": "b"}, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["params"]["max"] == 1


def test_token_lifecycle_has_explicit_audit_rows(world: World) -> None:
    a = _new_agent(world)
    world.client.post(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}/rotate-token", headers=world.h("admin"))
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin"))
    assert {"compute_agent.created", "compute_agent.rotated", "compute_agent.revoked"} <= _audit_actions()


def test_the_command_keeps_the_token_off_the_command_line(world: World) -> None:
    a = _new_agent(world)
    token = a["token"]
    lines = a["command"].splitlines()
    run = [x for x in lines if x.startswith("docker run")][0]
    assert token not in run and "--env-file mlflow-agent.env" in run
    assert "--cap-drop ALL" in run and "--security-opt no-new-privileges" in run
    assert "umask 077" in a["command"] and f"MLFLOW_AGENT_TOKEN={token}" in a["command"]
    assert ":latest" not in run and run.split()[-2].startswith("mlflow-es/api:")  # pinned to this server's version
    win = a["command_windows"]
    assert "icacls mlflow-agent.env /inheritance:r" in win and "--env-file" in win and token in win.splitlines()[0]
    assert a["env_file"].splitlines() == [l for l in a["env_file"].splitlines() if l] and token in a["env_file"]
    # an operator can pin a digest
    import os

    os.environ["PYCARET_AGENT_DOCKER_IMAGE"] = "registry.example/api@sha256:" + "a" * 64
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    try:
        b = _new_agent(world, "pinned")
        assert "@sha256:" in b["command"]
    finally:
        del os.environ["PYCARET_AGENT_DOCKER_IMAGE"]
        get_settings.cache_clear()


def test_the_agent_refuses_a_plain_http_address(monkeypatch) -> None:
    from pycaret_server.agents import client as agent_client

    assert agent_client.insecure_url("http://mlflow.example.com")
    assert agent_client.insecure_url("ftp://x")
    assert not agent_client.insecure_url("https://mlflow.example.com")
    assert not agent_client.insecure_url("http://localhost:8020")
    monkeypatch.setenv("MLFLOW_AGENT_URL", "http://mlflow.example.com")
    monkeypatch.setenv("MLFLOW_AGENT_TOKEN", "mlfa_x")
    assert agent_client.main_from_env(once=True) == agent_client.EXIT_BAD_CONFIG


def test_the_agent_can_read_its_token_from_a_file(monkeypatch, tmp_path) -> None:
    from pycaret_server.agents import client as agent_client

    f = tmp_path / "token"
    f.write_text("mlfa_from_file\n")
    monkeypatch.delenv("MLFLOW_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("PYCARET_AGENT_TOKEN", raising=False)
    monkeypatch.setenv("MLFLOW_AGENT_TOKEN_FILE", str(f))
    assert agent_client._token_from_env() == "mlfa_from_file"


def test_a_signature_that_is_not_ascii_is_a_4xx_not_a_500(world: World) -> None:
    a, ids, job = _claimed(world)
    r = world.client.get(f"{API}/agent/jobs/{ids['job']}/data?exp=9999999999&sig=%E2%82%AC%E2%82%AC", headers=_bearer(a["token"]))
    assert r.status_code == 403
    r = world.client.put(f"{API}/agent/jobs/{ids['job']}/artifacts/model?exp=1&sig=%E2%82%AC", content=b"x",
                         headers={**_bearer(a["token"]), "Content-Type": "application/octet-stream"})
    assert r.status_code == 403


def test_the_public_address_is_required_in_production(monkeypatch) -> None:
    from types import SimpleNamespace

    from pycaret_server.api import compute_agents
    from pycaret_server.errors import ApiError

    req = SimpleNamespace(base_url="http://evil-host-header/")
    monkeypatch.setattr(compute_agents, "get_settings", lambda: SimpleNamespace(public_base_url=None, environment="prod"))
    with pytest.raises(ApiError) as ei:
        compute_agents._base_url(req)
    assert ei.value.code == "public_base_url_required"
    monkeypatch.setattr(compute_agents, "get_settings", lambda: SimpleNamespace(public_base_url="https://mlflow.example/", environment="prod"))
    assert compute_agents._base_url(req) == "https://mlflow.example"


def test_the_agent_is_checked_again_where_jobs_are_created(world: World) -> None:
    from pycaret_server.agents.service import ensure_agent_usable
    from pycaret_server.errors import ApiError

    a = _new_agent(world)
    ws2, _ = _other_workspace(world)
    with _sess() as db:
        assert ensure_agent_usable(db, world.ws, a["id"]).id == a["id"]
        with pytest.raises(ApiError):
            ensure_agent_usable(db, ws2, a["id"])  # another workspace's
        with pytest.raises(ApiError):
            ensure_agent_usable(db, world.ws, "nope")
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin"))
    with _sess() as db, pytest.raises(ApiError):
        ensure_agent_usable(db, world.ws, a["id"])  # revoked between admission and job creation


def test_the_llm_prompt_reads_a_bounded_slice_of_events() -> None:
    from pycaret_server.api import llm

    assert ".limit(200)" in inspect.getsource(llm)


def test_nginx_has_its_own_location_for_agent_uploads() -> None:
    conf = (Path(__file__).resolve().parents[3] / "infra" / "docker" / "nginx.ui.conf").read_text(encoding="utf8")
    assert "agent/jobs/[^/]+/artifacts/(model|onnx)" in conf
    block = conf.split("agent/jobs/[^/]+/artifacts/(model|onnx)", 1)[1].split("}", 1)[0]
    assert "client_max_body_size 520m" in block and "proxy_request_buffering off" in block
    assert time  # noqa: B018
