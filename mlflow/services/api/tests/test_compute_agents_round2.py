"""Compute agents, second security review: ONNX queue and mode, purge, upload and claim limits."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_compute_agents import (
    API,
    _age_heartbeat,
    _bearer,
    _claim,
    _finish,
    _hello,
    _new_agent,
    _seed_job,
    _sess,
    _upload,
)
from test_compute_agents_hardening import _artifacts, _claimed, _env, _files_of


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture(autouse=True)
def _fresh_onnx_pool():
    yield
    from pycaret_server.agents import service

    service.reset_onnx_pool()


def _finish_with_onnx(world: World, blob: bytes = b"junk"):
    a, ids, job = _claimed(world)
    up = _upload(world, job["uploads"]["onnx"]["url"], a["token"], blob)
    assert up.status_code == 200, up.text
    r = _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
                artifacts={"onnx": {"artifact_id": up.json()["artifact_id"]}})
    return a, ids, r


# ------------------------------------------------------------ N1: ONNX


def test_the_onnx_queue_is_bounded_per_workspace_and_globally(world: World, monkeypatch) -> None:
    from pycaret_server.agents import service

    monkeypatch.setattr(service, "schedule_onnx_verification", lambda i: None)  # nothing drains
    _env(monkeypatch, agent_onnx_pending_per_workspace=2, agent_onnx_queue_max=20)
    states = [_finish_with_onnx(world)[2].json()["onnx"] for _ in range(4)]
    assert states == ["pending", "pending", "skipped", "skipped"]
    assert sorted(r.status for r in _artifacts()) == ["pending", "pending", "skipped", "skipped"]
    assert all(r.detail for r in _artifacts() if r.status == "skipped")
    # the server-wide cap, across workspaces
    _env(monkeypatch, agent_onnx_pending_per_workspace=50, agent_onnx_queue_max=3)
    assert _finish_with_onnx(world)[2].json()["onnx"] == "pending"
    assert _finish_with_onnx(world)[2].json()["onnx"] == "skipped"


def test_the_onnx_child_is_niced_and_the_timeout_is_short() -> None:
    from pycaret_server.agents import onnx_check
    from pycaret_server.config import Settings

    assert "os.nice(10)" in onnx_check._CHILD
    assert Settings().agent_onnx_check_timeout_seconds == 20
    assert "skipped" in onnx_check.DETAILS


# ---------------------------------------------------- the verify setting


def test_onnx_is_off_in_production_and_local_elsewhere(monkeypatch) -> None:
    from pycaret_server.agents import onnx_check

    def mode(env: str, setting: str | None, url: str = "") -> str:
        fake = SimpleNamespace(agent_onnx_verify=setting, environment=env, onnx_sandbox_url=url)
        monkeypatch.setattr(onnx_check, "get_settings", lambda: fake)
        return onnx_check.verify_mode()

    assert mode("prod", None) == "off"
    assert mode("dev", None) == "local" and mode("staging", None) == "local"
    # production never parses in the API container: it needs the sandbox service
    assert mode("prod", "local") == "off" and mode("prod", "sandbox") == "off"
    assert mode("prod", "sandbox", "http://s") == "sandbox" and mode("prod", "local", "http://s") == "sandbox"
    assert mode("prod", None, "http://s") == "off"  # turned on deliberately, not by the URL alone
    assert mode("dev", None, "http://s") == "sandbox" and mode("dev", "off", "http://s") == "off"
    assert mode("dev", "off") == "off"
    assert mode("dev", "garbage") == "local" and mode("prod", "garbage") == "off"


def test_with_verification_off_an_onnx_upload_is_refused_and_agents_are_told(world: World, monkeypatch) -> None:
    _env(monkeypatch, agent_onnx_verify="off")
    a, ids, job = _claimed(world)
    assert _hello(world, a["token"])["onnx_upload"] is False
    r = _upload(world, job["uploads"]["onnx"]["url"], a["token"], b"anything")
    assert r.status_code == 409 and r.json()["code"] == "agent_onnx_not_available"
    assert _artifacts() == []
    # the model upload is not affected
    assert _upload(world, job["uploads"]["model"]["url"], a["token"], b"model").status_code == 200
    _env(monkeypatch, agent_onnx_verify="local")
    assert _hello(world, a["token"])["onnx_upload"] is True


def test_the_agent_does_not_build_onnx_when_the_server_does_not_take_it(world: World, monkeypatch) -> None:
    from pycaret_server.agents import client as agent_client
    from pycaret_server.agents.runner import TrainResult

    seen: list[bool] = []

    def fake_train(job, frame, logger, *, want_onnx=True):
        seen.append(want_onnx)
        return TrainResult({"status": "failed", "error": "stop here"})

    monkeypatch.setattr("pycaret_server.agents.runner.train_job", fake_train)
    _env(monkeypatch, agent_onnx_verify="off")
    a = _new_agent(world)
    _seed_job(world.experiment, a["id"], world.ws)
    assert agent_client.run_agent("http://testserver", a["token"], http=world.client, once=True, wait_seconds=0) == 0
    assert seen == [False]


# --------------------------------------------------------------- N2: purge


def _upload_for(world: World):
    a, ids, job = _claimed(world)
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], b"m" * 40).json()
    return a, ids, job, up


def test_the_abandoned_sweep_follows_the_job_state_in_the_real_flow(world: World) -> None:
    from pycaret_server.agents.service import purge_abandoned_artifacts
    from pycaret_server.db import AgentArtifact, Job, Trial

    # (1) real shape: trial_id is set at upload. Job failed, file old: swept.
    a, ids, job, up = _upload_for(world)
    with _sess() as db:
        art = db.get(AgentArtifact, up["artifact_id"])
        assert art.trial_id == ids["trial"]  # not NULL, as the old sweep assumed
        art.created_at = datetime.now(UTC) - timedelta(hours=1)
        db.get(Job, ids["job"]).status = "failed"
        db.commit()
    with _sess() as db:
        assert purge_abandoned_artifacts(db) == 1
    assert _artifacts() == []
    # (2) a running job's upload is never touched, however old
    a2, ids2, job2, up2 = _upload_for(world)
    with _sess() as db:
        db.get(AgentArtifact, up2["artifact_id"]).created_at = datetime.now(UTC) - timedelta(hours=5)
        db.commit()
    with _sess() as db:
        assert purge_abandoned_artifacts(db) == 0
    # (3) its trial vanished (deleted with its project / experiment / run): swept
    with _sess() as db:
        db.get(Job, ids2["job"]).status = "succeeded"
        t = db.get(Trial, ids2["trial"])
        db.delete(t)
        db.commit()
    with _sess() as db:
        assert purge_abandoned_artifacts(db) == 1
    # (4) a finished trial keeps its file
    a3, ids3, job3, up3 = _upload_for(world)
    _finish(world, a3["token"], ids3["job"], status="succeeded", metrics={"Accuracy": 1},
            artifacts={"model": {"artifact_id": up3["artifact_id"]}})
    with _sess() as db:
        db.get(AgentArtifact, up3["artifact_id"]).created_at = datetime.now(UTC) - timedelta(days=3)
        db.commit()
    with _sess() as db:
        assert purge_abandoned_artifacts(db) == 0
    assert len(_artifacts()) == 1


def test_deleting_an_experiment_or_a_project_deletes_the_agents_files(world: World) -> None:
    a, ids, job, up = _upload_for(world)
    rows = _artifacts()
    assert _files_of(rows)
    r = world.client.delete(f"{API}/projects/{world.project}/experiments/{world.experiment}", headers=world.h("admin"))
    assert r.status_code == 204, r.text
    assert _artifacts() == [] and not _files_of(rows)
    # the same for a whole project
    ws2_project = world.client.post(f"{API}/workspaces/{world.ws}/projects", json={"name": "P3"}, headers=world.h("admin")).json()["id"]
    exp = world.client.post(f"{API}/projects/{ws2_project}/experiments",
                            json={"name": "E3", "task": "classification", "target": "y"}, headers=world.h("admin")).json()["id"]
    a2 = _new_agent(world, "second")
    ids2 = _seed_job(exp, a2["id"], world.ws)
    job2 = _claim(world, a2["token"]).json()
    _upload(world, job2["uploads"]["model"]["url"], a2["token"], b"m" * 40)
    rows2 = _artifacts()
    assert _files_of(rows2) and ids2
    r = world.client.delete(f"{API}/workspaces/{world.ws}/projects/{ws2_project}", headers=world.h("admin"))
    assert r.status_code == 204, r.text
    assert _artifacts() == [] and not _files_of(rows2)


def test_cancelling_a_run_deletes_what_the_agent_already_uploaded(world: World) -> None:
    a, ids, job, up = _upload_for(world)
    rows = _artifacts()
    assert world.client.post(f"{API}/runs/{ids['run']}/cancel", headers=world.h("admin")).status_code == 200
    assert _artifacts() == [] and not _files_of(rows)


def test_an_upload_that_arrives_after_its_job_ended_is_refused(world: World) -> None:
    from pycaret_server.api.agent_protocol import _store_artifact
    from pycaret_server.agents.auth import AgentPrincipal
    from pycaret_server.db import Job
    from pycaret_server.errors import ApiError

    a, ids, job = _claimed(world)
    with _sess() as db:
        db.get(Job, ids["job"]).status = "failed"  # ended while the bytes were arriving
        db.commit()
    import io

    principal = AgentPrincipal(a["id"], world.ws, a["name"])
    with pytest.raises(ApiError) as ei:
        _store_artifact(principal, ids["job"], "model", io.BytesIO(b"late"), "0" * 64, 4)
    assert ei.value.code == "agent_job_not_active"
    assert _artifacts() == []


# ----------------------------------------------------------- should-fix


class _Req:
    """A request whose body arrives as ``plan``: (seconds to wait, bytes) pairs."""

    def __init__(self, plan):
        self.plan = plan

    async def stream(self):
        for wait, data in self.plan:
            await asyncio.sleep(wait)
            yield data


def _spool(plan, declared=10_000, cap=10_000):
    import io

    from pycaret_server.api.agent_protocol import _spool_body

    return asyncio.run(_spool_body(_Req(plan), io.BytesIO(), declared, cap))


def test_an_upload_has_a_total_deadline_and_a_minimum_speed(monkeypatch) -> None:
    from pycaret_server.errors import ApiError

    _env(monkeypatch, agent_upload_max_seconds=5, agent_upload_grace_seconds=0, agent_upload_min_bytes_per_second=0)
    digest, total = _spool([(0, b"abc"), (0, b"def")])  # fast: fine
    assert total == 6 and len(digest) == 64
    # total deadline: a trickle that never ends is cut at max seconds
    _env(monkeypatch, agent_upload_max_seconds=5, agent_upload_grace_seconds=0, agent_upload_min_bytes_per_second=0)
    t0 = time.monotonic()
    with pytest.raises(ApiError) as ei:
        _spool([(0.5, b"x")] * 40)
    assert ei.value.status_code == 408 and ei.value.code == "agent_upload_too_slow"
    assert time.monotonic() - t0 < 9
    # minimum speed once the grace is over
    _env(monkeypatch, agent_upload_max_seconds=100, agent_upload_grace_seconds=0, agent_upload_min_bytes_per_second=1_000_000)
    with pytest.raises(ApiError) as ei:
        _spool([(0.2, b"x"), (0.2, b"x")])
    assert ei.value.code == "agent_upload_too_slow"
    # the declared size is still enforced
    _env(monkeypatch, agent_upload_max_seconds=100, agent_upload_grace_seconds=30)
    with pytest.raises(ApiError) as ei:
        _spool([(0, b"x" * 20)], declared=10)
    assert ei.value.status_code == 413


def test_a_slow_upload_releases_the_slot_and_the_staging_file(world: World, monkeypatch) -> None:
    from pycaret_server.api import agent_protocol

    async def too_slow(request, tmp, declared, cap):
        raise agent_protocol.ApiError(408, "agent_upload_too_slow", "slow")

    monkeypatch.setattr(agent_protocol, "_spool_body", too_slow)
    a, ids, job = _claimed(world)
    r = _upload(world, job["uploads"]["model"]["url"], a["token"], b"x" * 10)
    assert r.status_code == 408
    assert a["id"] not in agent_protocol._uploading
    assert agent_protocol._inflight_bytes.get(world.ws, 0) == 0
    import os

    assert not os.listdir(agent_protocol._spool_dir())


def test_claims_in_flight_are_capped_per_agent_and_per_workspace(world: World, monkeypatch) -> None:
    from pycaret_server.api import agent_protocol

    _env(monkeypatch, agent_max_claims_per_agent=2, agent_max_claims_per_workspace=3)
    a, b = _new_agent(world, "a"), _new_agent(world, "b")
    agent_protocol._claims.clear()
    agent_protocol._claims[f"a:{a['id']}"] = 2
    r = _claim(world, a["token"])
    assert r.status_code == 429 and r.json()["code"] == "agent_claim_busy"
    agent_protocol._claims.clear()
    agent_protocol._claims[f"w:{world.ws}"] = 3
    assert _claim(world, b["token"]).status_code == 429
    agent_protocol._claims.clear()
    assert _claim(world, a["token"]).status_code == 204
    assert agent_protocol._claims == {}  # released


def test_in_flight_bytes_count_against_the_quota_and_uploads_are_capped_globally(world: World, monkeypatch) -> None:
    from pycaret_server.api import agent_protocol

    seen: list[int] = []
    monkeypatch.setattr(agent_protocol, "check_storage_left", lambda db, ws, adding=0: seen.append(adding))
    a, ids, job = _claimed(world)
    agent_protocol._inflight_bytes[world.ws] = 700  # another agent of the workspace is sending 700
    try:
        assert _upload(world, job["uploads"]["model"]["url"], a["token"], b"x" * 100).status_code == 200
        assert seen[0] == 800  # 100 declared + 700 reserved
        assert agent_protocol._inflight_bytes.get(world.ws) == 700  # this one's reservation was released
    finally:
        agent_protocol._inflight_bytes.clear()
    # a server-wide ceiling on uploads at once
    _env(monkeypatch, agent_max_concurrent_uploads=2)
    agent_protocol._uploading.update({"x1", "x2"})
    try:
        r = _upload(world, job["uploads"]["onnx"]["url"], a["token"], b"x")
        assert r.status_code == 429 and r.json()["code"] == "agent_upload_busy"
    finally:
        agent_protocol._uploading.clear()


def test_a_failure_code_must_be_one_the_server_knows(world: World) -> None:
    from pycaret_server.agents.service import known_failure_codes
    from pycaret_server.db import Trial

    assert {"model_out_of_memory", "step_values_too_large", "agent_lost", "agent_failed"} <= known_failure_codes()
    a, ids, _ = _claimed(world)
    _finish(world, a["token"], ids["job"], status="failed", error="x", error_code="model_out_of_memory",
            error_params={"model_id": "lr", "note": "y" * 500})
    with _sess() as db:
        err = db.get(Trial, ids["trial"]).params["_error"]
        assert err["code"] == "model_out_of_memory" and len(err["params"]["note"]) == 80
    a2, ids2, _ = _claimed(world)
    _finish(world, a2["token"], ids2["job"], status="failed", error="x", error_code="pay_me_now_please")
    with _sess() as db:
        assert db.get(Trial, ids2["trial"]).params["_error"]["code"] == "agent_failed"


def test_the_audit_memory_is_a_bounded_lru_with_an_overall_sample(world: World) -> None:
    from pycaret_server.agents import auth
    from pycaret_server.db import AuditLog

    auth._last_failure_audit.clear()
    auth._global_audit.update(window=0.0, count=0)
    for i in range(1500):  # a scanner rotating through addresses
        auth.audit_auth_failure(f"10.0.{i // 250}.{i % 250}")
    assert len(auth._last_failure_audit) <= auth._AUDIT_LRU_MAX
    with _sess() as db:
        rows = db.query(AuditLog).filter(AuditLog.action == "agent.auth_failed").count()
    assert rows == auth._AUDIT_PER_MINUTE  # not one per request


def test_the_plans_run_time_cap_applies_to_agent_jobs(world: World, monkeypatch) -> None:
    from pycaret_server.agents.service import sweep
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits
    from pycaret_server.db import Job, Trial

    a, ids, _ = _claimed(world)
    with _sess() as db:
        db.get(Job, ids["job"]).started_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
    with _sess() as db:
        assert sweep(db)["failed"] == 0  # no plan cap: allowed (24 h server cap)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("free", PlanLimits(max_run_seconds=60)))
    _age_heartbeat(ids["job"], 1)
    with _sess() as db:
        assert sweep(db)["failed"] == 1
    with _sess() as db:
        assert db.get(Trial, ids["trial"]).params["_error"]["code"] == "agent_job_timeout"


def test_the_command_is_read_only_limited_and_honest_about_history(world: World) -> None:
    a = _new_agent(world)
    run = [x for x in a["command"].splitlines() if x.startswith("docker run")][0]
    for flag in ("--read-only", "--tmpfs /tmp", "--memory", "--cpus", "--cap-drop ALL", "--env-file mlflow-agent.env"):
        assert flag in run
    assert a["token"] not in run
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"
    for lang in ("en", "es"):
        note = json.loads((root / lang / "settings.json").read_text(encoding="utf8"))["compute"]["fileNote"]
        assert ("history" in note or "historial" in note) and "history -d" in note
        assert "--memory" in note
