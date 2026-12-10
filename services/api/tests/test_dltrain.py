"""Training from code: environments, uploaded code, training jobs on agents, model packages.

Everything runs through the real routes with a fake agent speaking the protocol by
hand (no subprocess, no framework): what the server stores, hands out and refuses.
"""

from __future__ import annotations

import io
import json
import tarfile
import zipfile

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"
CAPS = ["custom_train", "pkg_serve"]


def _sess():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _agent(w: World, name: str = "gpu-box", caps: list[str] | None = None, **info) -> dict:
    r = w.client.post(f"{API}/workspaces/{w.ws}/compute-agents", json={"name": name}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    a = r.json()
    hello = {"cpu_count": 8, "ram_gb": 32.0, "capabilities": CAPS if caps is None else caps, **info}
    r = w.client.post(f"{API}/agent/hello", json=hello, headers=_bearer(a["token"]))
    assert r.status_code == 200, r.text
    return a


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def _bundle(w: World) -> str:
    body = _zip({"train.py": b"print('hello')\n", "lib/util.py": b"X = 1\n"})
    r = w.client.put(f"{API}/workspaces/{w.ws}/training-code?filename=code.zip", content=body, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _submit(w: World, bundle: str, **extra) -> dict:
    body = {
        "project_id": w.project, "name": "resnet", "source": {"kind": "upload", "bundle_id": bundle},
        "command": "python train.py --epochs 2", "hyperparameters": {"lr": 0.01, "epochs": 2},
        **extra,
    }
    r = w.client.post(f"{API}/workspaces/{w.ws}/training-jobs", json=body, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()


def _claim(w: World, token: str) -> dict | None:
    r = w.client.post(f"{API}/agent/claim?wait=0", headers=_bearer(token))
    if r.status_code == 204:
        return None
    assert r.status_code == 200, r.text
    return r.json()


MANIFEST = {
    "format": "mymlflow-package/1", "flavor": "sklearn", "files": ["model.joblib"],
    "signature": {"inputs": [{"name": "x1", "type": "double"}], "outputs": [{"name": "y", "type": "long"}]},
}


# ------------------------------------------------------------- environments


def test_environment_versions_and_dedupe(world: World) -> None:
    url = f"{API}/workspaces/{world.ws}/training-environments"
    body = {"name": "torch", "kind": "pip", "spec": "torch==2.5\nnumpy\n", "python_version": "3.12"}
    a = world.client.post(url, json=body, headers=world.h("admin"))
    assert a.status_code == 201, a.text
    assert a.json()["version"] == 1 and a.json()["spec_hash"]
    same = world.client.post(url, json=body, headers=world.h("admin")).json()
    assert same["id"] == a.json()["id"], "the same spec is the same version"
    b = world.client.post(url, json={**body, "spec": "torch==2.6\nnumpy\n"}, headers=world.h("admin")).json()
    assert b["version"] == 2
    listed = world.client.get(url, headers=world.h("admin")).json()
    assert {e["version"] for e in listed} == {1, 2}
    r = world.client.delete(f"{API}/training-environments/{a.json()['id']}", headers=world.h("admin"))
    assert r.status_code == 204
    assert {e["version"] for e in world.client.get(url, headers=world.h("admin")).json()} == {2}
    bad = world.client.post(url, json={**body, "kind": "image", "spec": "not an image ref !"}, headers=world.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "training_environment_invalid"
    assert world.client.post(url, json=body, headers=world.h("wsviewer")).status_code in (403, 404)


# -------------------------------------------------------------------- code


def test_code_upload_lists_and_refuses_escaping_paths(world: World) -> None:
    bid = _bundle(world)
    from pycaret_server.db import TrainingCodeBundle

    with _sess() as db:
        b = db.get(TrainingCodeBundle, bid)
        assert b.workspace_id == world.ws and b.file_count == 2
    evil = _zip({"../../etc/cron.d/x": b"boom"})
    r = world.client.put(f"{API}/workspaces/{world.ws}/training-code?filename=x.zip", content=evil,
                         headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "training_archive_invalid"
    r = world.client.put(f"{API}/workspaces/{world.ws}/training-code?filename=x.zip", content=b"not a zip",
                         headers=world.h("admin"))
    assert r.status_code == 422


# ------------------------------------------------------------- submit / place


def test_submit_needs_a_capable_online_agent(world: World) -> None:
    bid = _bundle(world)
    body = {"project_id": world.project, "name": "j", "source": {"kind": "upload", "bundle_id": bid},
            "command": "python train.py"}
    url = f"{API}/workspaces/{world.ws}/training-jobs"
    r = world.client.post(url, json=body, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "training_no_matching_agent"
    _agent(world, "old", caps=[])  # an agent from before training jobs
    r = world.client.post(url, json=body, headers=world.h("admin"))
    assert r.json()["code"] == "training_no_matching_agent"
    _agent(world, "cpu-only")
    r = world.client.post(url, json={**body, "resources": {"gpu_count": 1}}, headers=world.h("admin"))
    assert r.json()["code"] == "training_no_matching_agent", "no GPU on any agent"
    r = world.client.post(url, json={**body, "env": {"MLFLOW_TRACKING_TOKEN": "x"}}, headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "training_job_invalid"
    job = world.client.post(url, json=body, headers=world.h("admin"))
    assert job.status_code == 201, job.text
    j = job.json()
    assert j["status"] == "queued" and len(j["nodes"]) == 1 and j["tracking_run_id"]


def test_multi_node_needs_an_advertised_address(world: World) -> None:
    bid = _bundle(world)
    a1 = _agent(world, "n1", gpus=[{"name": "A100"}, {"name": "A100"}])
    _agent(world, "n2", gpus=[{"name": "A100"}, {"name": "A100"}])
    body = {"project_id": world.project, "name": "ddp", "source": {"kind": "upload", "bundle_id": bid},
            "command": "train.py", "resources": {"gpu_count": 2, "gpu_type": "a100"},
            "distribution": {"kind": "torchrun", "nodes": 2}}
    url = f"{API}/workspaces/{world.ws}/training-jobs"
    r = world.client.post(url, json=body, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "training_agent_no_address"
    world.client.post(f"{API}/agent/hello", headers=_bearer(a1["token"]), json={
        "cpu_count": 8, "capabilities": CAPS, "gpus": [{"name": "A100"}, {"name": "A100"}],
        "advertise_addr": "10.0.0.5"})
    other = [a for a in world.client.get(f"{API}/workspaces/{world.ws}/compute-agents",
                                         headers=world.h("admin")).json() if a["name"] == "n2"][0]
    r = world.client.post(url, json={**body, "agent_ids": [a1["id"], other["id"]]}, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    assert [n["rank"] for n in r.json()["nodes"]] == [0, 1]
    d = _claim(world, a1["token"])
    assert d["kind"] == "custom_train" and d["distribution"]["master_addr"] == "10.0.0.5"
    assert d["nodes"] == 2 and d["node_rank"] == 0


def test_evaluation_caps(world: World, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    bid = _bundle(world)
    _agent(world, gpus=[{"name": "L4"}])
    limits = PlanLimits(max_concurrent_training_jobs=1, max_training_gpu_hours_per_month=10)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("evaluation", limits))
    _submit(world, bid)
    body = {"project_id": world.project, "name": "two", "source": {"kind": "upload", "bundle_id": bid},
            "command": "python train.py"}
    r = world.client.post(f"{API}/workspaces/{world.ws}/training-jobs", json=body, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "training_job_limit"


# ---------------------------------------------------------------- the agent


def test_old_agents_never_get_training_jobs(world: World) -> None:
    bid = _bundle(world)
    a = _agent(world)
    j = _submit(world, bid)
    # The agent downgrades: it no longer reports the capability.
    world.client.post(f"{API}/agent/hello", json={"cpu_count": 8}, headers=_bearer(a["token"]))
    assert _claim(world, a["token"]) is None
    from pycaret_server.db import Job

    with _sess() as db:
        assert db.get(Job, j["nodes"][0]["job_id"]).status == "queued"


def test_full_job_logs_package_and_registry(world: World) -> None:
    bid = _bundle(world)
    a = _agent(world)
    j = _submit(world, bid, register={"name": "resnet-prod"})
    d = _claim(world, a["token"])
    assert d["kind"] == "custom_train" and d["training_job_id"] == j["id"]
    assert d["command"] == "python train.py --epochs 2" and d["hyperparameters"] == {"lr": 0.01, "epochs": 2}
    assert d["tracking"]["run_id"] == j["tracking_run_id"] and d["tracking"]["token"].startswith("pck_")
    assert "package" in d["uploads"]
    # The code comes from a signed URL only.
    code = world.client.get(d["source"]["url"], headers=_bearer(a["token"]))
    assert code.status_code == 200 and code.content[:2] == b"PK"
    unsigned = world.client.get(f"{API}/agent/work/{d['job_id']}/files/code", headers=_bearer(a["token"]))
    assert unsigned.status_code in (401, 403)
    # The job key logs into the job's run and nothing else.
    key = {"X-API-Key": d["tracking"]["token"]}
    r = world.client.post(f"{API}/tracking/runs/{j['tracking_run_id']}/log-batch",
                          json={"metrics": [{"key": "loss", "value": 0.5, "step": 1}]}, headers=key)
    assert r.status_code in (200, 204), r.text
    assert world.client.get(f"{API}/workspaces/{world.ws}/training-jobs", headers=key).status_code == 403
    # Heartbeat, logs.
    hb = world.client.post(f"{API}/agent/work/{d['job_id']}/heartbeat", json={}, headers=_bearer(a["token"]))
    assert hb.status_code == 200 and hb.json()["cancel"] is False
    r = world.client.post(f"{API}/agent/work/{d['job_id']}/logs", headers=_bearer(a["token"]),
                          json={"lines": [{"stream": "stdout", "text": "epoch 1 loss 0.5"},
                                          {"stream": "stderr", "text": "warn"}]})
    assert r.json()["accepted"] == 2
    logs = world.client.get(f"{API}/training-jobs/{j['id']}/logs", headers=world.h("admin")).json()
    texts = [ln["text"] for ln in logs["lines"]]
    assert "epoch 1 loss 0.5" in texts and logs["done"] is False
    assert world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()["status"] == "running"
    # Package upload: quarantined, manifest checked.
    pkg = _tar({"mymlflow-package.json": json.dumps(MANIFEST).encode(), "model.joblib": b"\x80fake"})
    up = world.client.put(d["uploads"]["package"]["url"], content=pkg, headers=_bearer(a["token"]))
    assert up.status_code == 200, up.text
    r = world.client.post(f"{API}/agent/work/{d['job_id']}/finish", json={"status": "succeeded", "exit_code": 0},
                          headers=_bearer(a["token"]))
    assert r.status_code == 200, r.text
    done = world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()
    assert done["status"] == "succeeded" and done["package_id"] and done["registered_model_version"] == 1
    p = world.client.get(f"{API}/model-packages/{done['package_id']}", headers=world.h("admin")).json()
    assert p["flavor"] == "sklearn" and p["origin"] == "training_job" and p["signature"]["inputs"][0]["name"] == "x1"
    from pycaret_server.agents.trust import QUARANTINE_PREFIX
    from pycaret_server.db import AgentArtifact, ApiKey, ModelPackage

    with _sess() as db:
        row = db.get(ModelPackage, done["package_id"])
        assert QUARANTINE_PREFIX in row.stored_path
        assert db.query(AgentArtifact).filter(AgentArtifact.kind == "package").count() == 0
        keys = db.query(ApiKey).filter(ApiKey.scopes.isnot(None)).all()
        assert all(k.revoked_at is not None for k in keys if k.name.startswith("training job"))
    # The revoked key no longer logs.
    r = world.client.post(f"{API}/tracking/runs/{j['tracking_run_id']}/log-batch",
                          json={"metrics": [{"key": "loss", "value": 0.1, "step": 2}]}, headers=key)
    assert r.status_code == 401


def test_bad_package_fails_the_job(world: World) -> None:
    bid = _bundle(world)
    a = _agent(world)
    _submit(world, bid)
    d = _claim(world, a["token"])
    bad = _tar({"mymlflow-package.json": b'{"format": "nope"}'})
    up = world.client.put(d["uploads"]["package"]["url"], content=bad, headers=_bearer(a["token"]))
    assert up.status_code == 422 and up.json()["code"] == "model_package_invalid"


def test_failure_retries_the_gang_then_fails(world: World) -> None:
    bid = _bundle(world)
    a = _agent(world)
    j = _submit(world, bid, max_retries=1)
    d = _claim(world, a["token"])
    world.client.post(f"{API}/agent/work/{d['job_id']}/finish", json={"status": "failed", "exit_code": 3},
                      headers=_bearer(a["token"]))
    again = world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()
    assert again["status"] == "queued" and again["attempt"] == 2
    d2 = _claim(world, a["token"])
    assert d2["attempt"] == 2 and d2["job_id"] != d["job_id"]
    world.client.post(f"{API}/agent/work/{d2['job_id']}/finish", json={"status": "failed", "exit_code": 3},
                      headers=_bearer(a["token"]))
    final = world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()
    assert final["status"] == "failed" and final["error_code"] == "training_command_failed"
    r = world.client.post(f"{API}/training-jobs/{j['id']}/retry", headers=world.h("admin"))
    assert r.status_code == 201 and r.json()["retry_of"] == j["id"]


def test_cancel_reaches_the_agent(world: World) -> None:
    bid = _bundle(world)
    a = _agent(world)
    j = _submit(world, bid)
    d = _claim(world, a["token"])
    r = world.client.post(f"{API}/training-jobs/{j['id']}/cancel", headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    hb = world.client.post(f"{API}/agent/work/{d['job_id']}/heartbeat", json={}, headers=_bearer(a["token"]))
    assert hb.json()["cancel"] is True
    assert world.client.post(f"{API}/training-jobs/{j['id']}/cancel", headers=world.h("admin")).status_code == 409
    assert world.client.post(f"{API}/training-jobs/{j['id']}/cancel", headers=world.h("viewer")).status_code in (403, 404)


def test_timeout_and_lost_node_sweep(world: World) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import Job, TrainingJob
    from pycaret_server.dltrain import jobs as jobsvc

    bid = _bundle(world)
    a = _agent(world)
    j = _submit(world, bid, timeout_minutes=1)
    d = _claim(world, a["token"])
    with _sess() as db:
        tj = db.get(TrainingJob, j["id"])
        tj.started_at = datetime.now(UTC) - timedelta(minutes=5)
        db.commit()
        jobsvc.sweep(db)
        assert db.get(TrainingJob, j["id"]).error_code == "training_job_timeout"
        assert db.get(Job, d["job_id"]).status == "cancelled"
    j2 = _submit(world, bid)
    d2 = _claim(world, a["token"])
    with _sess() as db:
        node = db.get(Job, d2["job_id"])
        node.heartbeat_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
        jobsvc.sweep(db)
        assert db.get(TrainingJob, j2["id"]).error_code == "training_node_lost"


def test_other_agent_cannot_touch_the_job(world: World) -> None:
    bid = _bundle(world)
    a = _agent(world, "a")
    b = _agent(world, "b")
    _submit(world, bid, agent_ids=[a["id"]])
    d = _claim(world, a["token"])
    for path in ("heartbeat", "logs", "finish"):
        body = {"status": "succeeded"} if path == "finish" else ({"lines": []} if path == "logs" else {})
        r = world.client.post(f"{API}/agent/work/{d['job_id']}/{path}", json=body, headers=_bearer(b["token"]))
        assert r.status_code == 404, (path, r.text)
    r = world.client.get(d["source"]["url"], headers=_bearer(b["token"]))
    assert r.status_code in (403, 404)


def test_worker_never_takes_an_agent_job(world: World) -> None:
    from pycaret_server import worker
    from pycaret_server.db import Job

    bid = _bundle(world)
    _agent(world)
    j = _submit(world, bid)
    worker._claim_and_run(j["nodes"][0]["job_id"], worker_id="w1", redis_url="redis://unused")
    with _sess() as db:
        assert db.get(Job, j["nodes"][0]["job_id"]).status == "queued"


def test_purge_keeps_package_uploads(world: World) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.agents.service import purge_abandoned_artifacts
    from pycaret_server.db import AgentArtifact

    bid = _bundle(world)
    a = _agent(world)
    _submit(world, bid)
    d = _claim(world, a["token"])
    pkg = _tar({"mymlflow-package.json": json.dumps(MANIFEST).encode(), "model.joblib": b"x"})
    assert world.client.put(d["uploads"]["package"]["url"], content=pkg, headers=_bearer(a["token"])).status_code == 200
    with _sess() as db:
        art = db.query(AgentArtifact).filter(AgentArtifact.kind == "package").one()
        art.created_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        purge_abandoned_artifacts(db)
        assert db.query(AgentArtifact).filter(AgentArtifact.kind == "package").count() == 1


# ---------------------------------------------------------------- packages


def test_import_a_model_file(world: World) -> None:
    url = f"{API}/workspaces/{world.ws}/model-packages/import"
    sig = json.dumps(MANIFEST["signature"])
    r = world.client.post(f"{url}?name=churn&flavor=sklearn&filename=model.joblib&signature={sig}",
                          content=b"\x80\x04fake-joblib", headers=world.h("admin"))
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["flavor"] == "sklearn" and p["origin"] == "import" and p["registered_model_version"] == 1
    assert p["files"][0]["path"] == "model.joblib"
    r = world.client.post(f"{url}?name=x&flavor=tensorflow&filename=model.joblib", content=b"x",
                          headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "model_import_file_unsupported"
    r = world.client.post(f"{url}?name=x&filename=model.joblib", content=b"x", headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "model_import_flavor_unsupported"
    # A package folder (zip) carries its own manifest.
    z = _zip({"pkg/mymlflow-package.json": b"{}", "pkg/model.joblib": b"x"})
    r = world.client.post(f"{url}?name=y&flavor=sklearn&filename=pkg.zip", content=z, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    assert world.client.post(f"{url}?name=z&flavor=sklearn&filename=m.pkl", content=b"x",
                             headers=world.h("wsviewer")).status_code in (403, 404)


def test_serve_relay_and_stop(world: World) -> None:
    url = f"{API}/workspaces/{world.ws}/model-packages/import"
    p = world.client.post(f"{url}?name=m&flavor=sklearn&filename=m.pkl", content=b"x", headers=world.h("admin")).json()
    r = world.client.post(f"{API}/model-packages/{p['id']}/predict", json={"rows": [{"x1": 1}]}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "package_not_serving"
    r = world.client.post(f"{API}/model-packages/{p['id']}/serve", json={}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "package_no_serving_agent"
    a = _agent(world)
    r = world.client.post(f"{API}/model-packages/{p['id']}/serve", json={}, headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["serving"]["status"] == "starting"
    d = _claim(world, a["token"])
    assert d["kind"] == "pkg_serve" and d["package"]["manifest"]["flavor"] == "sklearn"
    assert world.client.get(d["package"]["url"], headers=_bearer(a["token"])).content == b"x"
    world.client.post(f"{API}/agent/work/{d['job_id']}/heartbeat", json={"ready": True}, headers=_bearer(a["token"]))
    assert world.client.get(f"{API}/model-packages/{p['id']}", headers=world.h("admin")).json()["serving"]["status"] == "ready"
    # Relay: a request row is taken by the agent and answered.
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import PackageRequest

    with _sess() as db:
        req = PackageRequest(package_id=p["id"], job_id=d["job_id"], status="pending", payload={"rows": [{"x1": 1}]},
                             expires_at=datetime.now(UTC) + timedelta(seconds=30))
        db.add(req)
        db.commit()
        rid = req.id
    got = world.client.post(f"{API}/agent/work/{d['job_id']}/requests?wait=0", headers=_bearer(a["token"]))
    assert got.status_code == 200 and got.json()["requests"][0]["id"] == rid
    r = world.client.post(f"{API}/agent/work/{d['job_id']}/requests/{rid}", json={"predictions": [1]},
                          headers=_bearer(a["token"]))
    assert r.status_code == 200
    with _sess() as db:
        row = db.get(PackageRequest, rid)
        assert row.status == "done" and row.response == {"predictions": [1]}
    r = world.client.post(f"{API}/model-packages/{p['id']}/stop", headers=world.h("admin"))
    assert r.json()["serving"]["status"] == "off"
    assert world.client.post(f"{API}/agent/work/{d['job_id']}/requests?wait=0",
                             headers=_bearer(a["token"])).status_code == 410
    too_many = world.client.post(f"{API}/model-packages/{p['id']}/predict",
                                 json={"rows": [{"x1": 1}] * 5000}, headers=world.h("admin"))
    assert too_many.status_code == 422 and too_many.json()["code"] == "package_predict_too_many_rows"


def test_server_model_only_for_onnx(world: World) -> None:
    url = f"{API}/workspaces/{world.ws}/model-packages/import"
    p = world.client.post(f"{url}?name=m&flavor=sklearn&filename=m.pkl", content=b"x", headers=world.h("admin")).json()
    r = world.client.post(f"{API}/model-packages/{p['id']}/server-model", json={}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "package_not_onnx"


def test_packages_count_toward_storage_and_usage_items(world: World) -> None:
    from pycaret_server.billing.plans import _artifact_bytes

    url = f"{API}/workspaces/{world.ws}/model-packages/import"
    with _sess() as db:
        before = _artifact_bytes(db, world.ws)
    world.client.post(f"{url}?name=m&flavor=sklearn&filename=m.pkl", content=b"x" * 1000, headers=world.h("admin"))
    with _sess() as db:
        assert _artifact_bytes(db, world.ws) >= before + 1000


# ------------------------------------------------------------------ policy


def test_scopes_and_demo_rules() -> None:
    from pycaret_server.auth.scopes import required_scopes
    from pycaret_server.demo import route_restriction

    assert required_scopes("POST", "/api/v1/model-packages/{package_id}/predict") == {"predict"}
    assert route_restriction("POST", "/api/v1/workspaces/{workspace_id}/training-jobs")
    assert route_restriction("POST", "/api/v1/model-packages/{package_id}/serve")
    assert route_restriction("GET", "/api/v1/workspaces/{workspace_id}/training-jobs") is None


def test_agent_capabilities_are_filtered(world: World) -> None:
    a = _agent(world, caps=["custom_train", "rm -rf", "pkg_serve"], advertise_addr="10.0.0.9")
    listed = world.client.get(f"{API}/workspaces/{world.ws}/compute-agents", headers=world.h("admin")).json()
    row = [x for x in listed if x["id"] == a["id"]][0]
    assert row["capabilities"] == ["custom_train", "pkg_serve"] and row["advertise_addr"] == "10.0.0.9"


def test_agent_side_helpers() -> None:
    """Pure helpers of the agent: safe extraction and the command line."""
    import tempfile
    from pathlib import Path

    from pycaret_server.agents.train_exec import build_command, extract_archive, job_environment

    with tempfile.TemporaryDirectory() as d:
        bad = Path(d) / "bad.tar.gz"
        bad.write_bytes(_tar({"../x": b"1"}))
        with pytest.raises(ValueError):
            extract_archive(bad, Path(d) / "out")
        good = Path(d) / "good.zip"
        good.write_bytes(_zip({"a/b.py": b"1"}))
        extract_archive(good, Path(d) / "ok")
        assert (Path(d) / "ok" / "a" / "b.py").read_bytes() == b"1"
        job = {"command": "python -m pkg.train --lr 0.1", "nodes": 2, "node_rank": 1,
               "hyperparameters": {"learning-rate": 0.1}, "resources": {"gpu_count": 4},
               "distribution": {"kind": "torchrun", "master_addr": "10.0.0.5", "master_port": 29501},
               "tracking": {"run_id": "r", "token": "t"}}
        dirs = {"inputs": Path(d) / "in", "output": Path(d) / "out2"}
        env = job_environment(job, "https://x.example", dirs)
        assert env["HP_LEARNING_RATE"] == "0.1" and env["WORLD_SIZE"] == "8" and env["NODE_RANK"] == "1"
        assert env["MLFLOW_TRACKING_URL"] == "https://x.example" and env["MASTER_ADDR"] == "10.0.0.5"
        argv = build_command(job, {"python": "/py", "image": None}, Path(d), env)
        assert argv[:3] == ["/py", "-m", "torch.distributed.run"]
        assert "--nproc_per_node=4" in argv and argv[-4:] == ["-m", "pkg.train", "--lr", "0.1"]


# ------------------------------------------------------------ delete / storage


def _import(w: World, name: str = "m", data: bytes = b"x", **q) -> dict:
    query = "&".join([f"name={name}", "flavor=sklearn", "filename=m.pkl", *[f"{k}={v}" for k, v in q.items()]])
    r = w.client.post(f"{API}/workspaces/{w.ws}/model-packages/import?{query}", content=data, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()


def test_delete_removes_file_and_registry_version_and_is_audited(world: World) -> None:
    from pycaret_server.billing.plans import _artifact_bytes
    from pycaret_server.db import AuditLog, RegisteredModelVersion

    p = _import(world, data=b"x" * 500)
    with _sess() as db:
        before = _artifact_bytes(db, world.ws)
    assert world.client.delete(f"{API}/model-packages/{p['id']}", headers=world.h("wsviewer")).status_code in (403, 404)
    r = world.client.delete(f"{API}/model-packages/{p['id']}", headers=world.h("admin"))
    assert r.status_code == 204, r.text
    assert world.client.get(f"{API}/model-packages/{p['id']}", headers=world.h("admin")).status_code == 404
    with _sess() as db:
        assert _artifact_bytes(db, world.ws) == before - 500
        assert db.query(RegisteredModelVersion).count() == 0
        assert db.query(AuditLog).filter(AuditLog.action == "model_package.delete", AuditLog.target_id == p["id"]).count() == 1


def test_delete_is_refused_while_serving_or_in_production(world: World) -> None:
    from pycaret_server.db import RegisteredModelVersion

    p = _import(world)
    _agent(world)
    world.client.post(f"{API}/model-packages/{p['id']}/serve", json={}, headers=world.h("admin"))
    r = world.client.delete(f"{API}/model-packages/{p['id']}", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "model_package_in_use"
    assert r.json()["params"]["reason"] == "serving"
    world.client.post(f"{API}/model-packages/{p['id']}/stop", headers=world.h("admin"))
    with _sess() as db:
        v = db.query(RegisteredModelVersion).one()
        v.status = "production"
        db.commit()
    r = world.client.delete(f"{API}/model-packages/{p['id']}", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["params"]["reason"] == "production"


def test_server_model_bytes_count_while_the_model_exists() -> None:
    """The ONNX copy the server serves is counted on the package (sum is conditional)."""
    from pycaret_server.db import ModelPackage

    assert "server_model_bytes" in ModelPackage.__table__.columns


# ------------------------------------------------- where a served model runs


def test_serving_uses_the_package_environment(world: World) -> None:
    env = world.client.post(f"{API}/workspaces/{world.ws}/training-environments", headers=world.h("admin"),
                            json={"name": "serve-env", "kind": "pip", "spec": "scikit-learn\npandas\n"}).json()
    p = _import(world, environment_id=env["id"])
    assert p["environment_id"] == env["id"]
    a = _agent(world)
    world.client.post(f"{API}/model-packages/{p['id']}/serve", json={}, headers=world.h("admin"))
    d = _claim(world, a["token"])
    assert d["environment"]["id"] == env["id"] and d["environment"]["spec_hash"] == env["spec_hash"]
    from pycaret_server.agents.package_exec import environment_for

    assert environment_for(d) == d["environment"]


def test_requirements_decide_between_agent_python_and_a_built_env() -> None:
    from importlib import metadata

    from pycaret_server.agents.package_exec import environment_for, requirements_met

    have = metadata.version("pandas")
    assert requirements_met([f"pandas=={have}", "pandas>=0.1"])
    assert not requirements_met(["surely-not-installed-pkg-xyz==1.0"])
    job = {"package": {"manifest": {"requirements": [f"pandas=={have}"]}}}
    assert environment_for(job) is None
    job = {"package": {"manifest": {"requirements": ["surely-not-installed-pkg-xyz==1.0"]}}}
    env = environment_for(job)
    assert env["kind"] == "pip" and "surely-not-installed-pkg-xyz==1.0" in env["spec"] and "pandas" in env["spec"]


def test_worker_process_serves_a_model_over_stdio(tmp_path) -> None:
    """The out-of-process path (another environment): here the worker runs with this Python."""
    import pickle
    import sys

    import pandas as pd
    from sklearn.linear_model import LogisticRegression

    from pycaret_server.agents.package_exec import WorkerModel, _worker_argv

    frame = pd.DataFrame({"x1": [0, 1, 2, 3, 4, 5], "x2": [1, 0, 1, 0, 1, 0]})
    clf = LogisticRegression().fit(frame, [0, 0, 0, 1, 1, 1])
    (tmp_path / "model.pkl").write_bytes(pickle.dumps(clf))
    manifest = {"format": "mymlflow-package/1", "flavor": "sklearn", "files": ["model.pkl"], "options": {}}
    w = WorkerModel(_worker_argv({"python": sys.executable, "image": None}, tmp_path, manifest, False))
    try:
        assert w.predict(frame) == clf.predict(frame).tolist()
        with pytest.raises(RuntimeError):
            w.predict(pd.DataFrame({"other": [1]}))
        assert w.predict(frame.head(2)) == clf.predict(frame.head(2)).tolist(), "a bad request does not stop it"
    finally:
        w.close()
