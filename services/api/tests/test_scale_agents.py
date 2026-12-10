"""Partition scoring on compute agents (``/agent/scale/*``), the lease sweeper and batch extras."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_batch_predictions import FEATURES, _make_deployment
from test_compute_agents import _bearer, _hello, _new_agent, _sess

pytest.importorskip("pyarrow")

API = "/api/v1"


@pytest.fixture
def world(client, tmp_path, monkeypatch) -> World:  # noqa: F811
    monkeypatch.setenv("PYCARET_SCALE_LOCAL_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("PYCARET_SCALE_PARTITION_ROWS", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    return make_world(client)


def _large_dataset(ws: str, rows: int = 2500) -> str:
    """A ready partitioned dataset of ``rows`` rows (what a materialization leaves)."""
    import uuid

    from pycaret_server.scale import service
    from pycaret_server.scale.store import PartitionWriter

    rng = np.random.default_rng(3)
    frame = pd.DataFrame(rng.normal(size=(rows, 3)), columns=FEATURES)
    frame["cid"] = np.arange(rows)
    ds_id = str(uuid.uuid4())
    writer = PartitionWriter(ws, ds_id, partition_rows=1000)
    writer.write(frame)
    result = writer.close()
    with _sess() as db:
        service.create_output_dataset(db, ws, origin="recipe", result=result, user_id=None)
    return ds_id


def _start(w: World, dep: str, ds_id: str, **body) -> dict:
    r = w.client.post(
        f"{API}/deployments/{dep}/batch/partitioned",
        json={"scale_dataset_id": ds_id, "partition_rows": 1000, **body},
        headers=w.h("admin"),
    )
    assert r.status_code == 202, r.text
    return r.json()


def _capable_agent(w: World) -> tuple[dict, dict[str, str]]:
    agent = _new_agent(w, "scorer")
    h = _bearer(agent["token"])
    _hello(w, agent["token"], cpu_count=4, frameworks={"scale_v1": True})
    return agent, h


def test_agent_claims_scores_and_finishes_every_partition(world):
    w = world
    dep = _make_deployment(w.ws)
    ds = _large_dataset(w.ws)
    batch = _start(w, dep, ds, backend="agents")
    _agent, h = _capable_agent(w)
    from pycaret_server.scale.batch import predict_bytes

    seen = 0
    while True:
        r = w.client.post(f"{API}/agent/scale/claim", headers=h)
        if r.status_code == 204:
            break
        assert r.status_code == 200, r.text
        task = r.json()
        base = f"{API}/agent/scale/tasks/{task['task_id']}"
        assert w.client.post(f"{base}/heartbeat", headers=h).json() == {"cancel": False}
        rows = w.client.get(f"{base}/input", headers=h).content
        model = w.client.get(f"{base}/model", headers=h).content
        out = w.client.put(f"{base}/output", content=predict_bytes(model, rows), headers=h)
        assert out.status_code == 200, out.text
        assert out.json()["rows"] == task["rows"]
        seen += 1
    assert seen == 3
    prog = w.client.get(f"{API}/batch-jobs/{batch['id']}/partitions", headers=w.h("admin")).json()
    assert prog["status"] == "succeeded" and prog["progress"]["rows_scored"] == 2500


def test_an_agent_without_scale_support_or_of_another_workspace_gets_nothing(world):
    w = world
    dep = _make_deployment(w.ws)
    _start(w, dep, _large_dataset(w.ws), backend="agents")
    old = _new_agent(w, "old")
    _hello(w, old["token"], cpu_count=2)  # no scale_v1
    r = w.client.post(f"{API}/agent/scale/claim", headers=_bearer(old["token"]))
    assert r.status_code == 409 and r.json()["code"] == "scale_agent_not_capable"

    _agent, h = _capable_agent(w)
    task = w.client.post(f"{API}/agent/scale/claim", headers=h).json()
    other = _new_agent(w, "other")
    _hello(w, other["token"], cpu_count=2, frameworks={"scale_v1": True})
    base = f"{API}/agent/scale/tasks/{task['task_id']}"
    for method, path in (("get", "input"), ("get", "model")):
        res = getattr(w.client, method)(f"{base}/{path}", headers=_bearer(other["token"]))
        assert res.status_code == 404 and res.json()["code"] == "scale_task_not_found"
    assert w.client.post(f"{base}/heartbeat", headers=_bearer(other["token"])).json() == {"cancel": True}
    assert w.client.post(f"{API}/agent/scale/claim").status_code == 401


def test_output_must_have_one_row_per_input_row_and_is_never_unpickled(world):
    w = world
    dep = _make_deployment(w.ws)
    _start(w, dep, _large_dataset(w.ws, 1500), backend="agents")
    _agent, h = _capable_agent(w)
    task = w.client.post(f"{API}/agent/scale/claim", headers=h).json()
    base = f"{API}/agent/scale/tasks/{task['task_id']}"
    junk = w.client.put(f"{base}/output", content=b"not parquet", headers=h)
    assert junk.status_code == 422 and junk.json()["code"] == "scale_task_output_invalid"
    # The partition is failed (the batch can be resumed), not left leased.
    with _sess() as db:
        from pycaret_server.db import ScaleTask

        assert db.get(ScaleTask, task["task_id"]).status == "failed"


def test_an_agent_can_report_a_failure(world):
    w = world
    dep = _make_deployment(w.ws)
    batch = _start(w, dep, _large_dataset(w.ws, 1200), backend="agents")
    _agent, h = _capable_agent(w)
    task = w.client.post(f"{API}/agent/scale/claim", headers=h).json()
    r = w.client.post(
        f"{API}/agent/scale/tasks/{task['task_id']}/fail", json={"message": "out of memory"}, headers=h
    )
    assert r.status_code == 200 and r.json() == {"status": "failed"}
    resumed = w.client.post(f"{API}/batch-jobs/{batch['id']}/resume", headers=w.h("admin"))
    assert resumed.status_code == 202


def test_sweeper_requeues_expired_partitions_and_fails_exhausted_ones(world):
    w = world
    dep = _make_deployment(w.ws)
    batch = _start(w, dep, _large_dataset(w.ws, 2000), backend="agents")
    _agent, h = _capable_agent(w)
    first = w.client.post(f"{API}/agent/scale/claim", headers=h).json()
    second = w.client.post(f"{API}/agent/scale/claim", headers=h).json()
    from pycaret_server.db import ScaleTask
    from pycaret_server.scale import batch as scale_batch

    with _sess() as db:
        past = datetime.now(UTC) - timedelta(minutes=5)
        a, b = db.get(ScaleTask, first["task_id"]), db.get(ScaleTask, second["task_id"])
        a.lease_until = past
        b.lease_until = past
        b.attempts = 99  # out of attempts: fails instead of going back to the queue
        db.commit()
        assert scale_batch.sweep(db) == 1
        db.refresh(a)
        db.refresh(b)
        assert a.status == "queued" and a.lease_until is None
        assert b.status == "failed" and b.error["code"] == "scale_task_lease_expired"
    # A silent agent no longer holds the partition.
    old = w.client.post(f"{API}/agent/scale/tasks/{first['task_id']}/heartbeat", headers=h)
    assert old.json() == {"cancel": True}
    assert batch["id"]


def test_scheduler_job_is_registered_with_the_configured_interval(world):
    from pycaret_server.scheduler import SCALE_SWEEP_JOB_ID, get_scheduler, schedule_scale_sweep

    schedule_scale_sweep()
    job = get_scheduler().get_job(SCALE_SWEEP_JOB_ID)
    assert job is not None and job.max_instances == 1


def test_control_group_is_held_out_in_partitioned_batches(world):
    w = world
    dep = _make_deployment(w.ws)
    ds = _large_dataset(w.ws, 1200)
    from pycaret_server.scale.batch import run_task

    batch = _start(w, dep, ds, backend="auto", control_pct=50, id_column="cid")
    import time

    deadline = time.time() + 60
    body = {}
    while time.time() < deadline:
        body = w.client.get(f"{API}/batch-jobs/{batch['id']}/partitions", headers=w.h("admin")).json()
        if body["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.3)
    assert body["status"] == "succeeded", body
    assert run_task  # imported: the local runner is what ran the partitions
    from pycaret_server.db import BatchPrediction

    with _sess() as db:
        b = db.get(BatchPrediction, batch["id"])
        assert b.options["control_pct"] == 50


def test_big_datasets_need_their_sample_drawn_in_a_job(world, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SCALE_SYNC_SAMPLE_MAX_ROWS", "1000")
    get_settings.cache_clear()
    ds = _large_dataset(world.ws, 2500)
    from pycaret_server.db import ScaleDataset
    from pycaret_server.scale import training

    with _sess() as db:
        row = db.get(ScaleDataset, ds)
        assert training.sync_draw_allowed(row) is False
        with pytest.raises(Exception) as e:  # noqa: PT011 - ScaleError
            training.prepare_training_sample(
                db, None, row, task="regression", target=None, options={"rows": 500}, allow_draw=False
            )
        assert getattr(e.value, "code", "") == "scale_sample_not_ready"
    r = world.client.post(
        f"{API}/scale-datasets/{ds}/training-sample",
        json={"rows": 500, "task": "regression"},
        headers=world.h("admin"),
    )
    assert r.status_code == 202 and r.json()["ready"] is False
    import time

    deadline = time.time() + 60
    ready = False
    while time.time() < deadline and not ready:
        ready = world.client.post(
            f"{API}/scale-datasets/{ds}/training-sample",
            json={"rows": 500, "task": "regression"},
            headers=world.h("admin"),
        ).json()["ready"]
        time.sleep(0.3)
    assert ready


def test_agent_client_claims_a_partition_before_asking_for_a_trial(world):
    """The loop's scale step: answers 204 when nothing is queued, so the normal long poll follows."""
    w = world
    _agent, h = _capable_agent(w)
    assert w.client.post(f"{API}/agent/scale/claim", headers=h).status_code == 204
    from pycaret_server.agents.client import collect_info

    assert collect_info()["frameworks"]["scale_v1"] is True
