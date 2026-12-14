"""Managed compute: the Kubernetes client, manifests, pools, the scaler, quotas, checkpoints,
trial limits.

The cluster is the in-memory fake (``compute.k8s.MemoryKube``) behind the real routes; pool
nodes speak the agent protocol by hand (no subprocess), like ``test_dltrain.py``.
"""

from __future__ import annotations

import io
import json
import tarfile
import zipfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

API = "/api/v1"
KUBECONFIG = """
apiVersion: v1
kind: Config
clusters:
- name: c
  cluster: {server: "https://k8s.example:6443", insecure-skip-tls-verify: true}
users:
- name: u
  user: {token: "sa-token-123"}
contexts:
- name: ctx
  context: {cluster: c, user: u, namespace: team}
current-context: ctx
"""


def _sess():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    monkeypatch.setenv("PYCARET_K8S_AGENT_URL", "http://mymlflow-api.mymlflow:8020")
    from pycaret_server.compute import service as svc
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    svc.set_client_factory(lambda cluster: svc.memory_cluster(cluster.id, cluster.namespace))
    w = make_world(client)
    yield w
    svc.set_client_factory(None)


def _cluster(w: World) -> dict:
    r = w.client.post(f"{API}/workspaces/{w.ws}/compute/clusters", headers=w.h("admin"),
                      json={"name": "gke", "kind": "kubeconfig", "kubeconfig": KUBECONFIG})
    assert r.status_code == 201, r.text
    return r.json()


def _pool(w: World, cluster_id: str, **extra) -> dict:
    body = {"cluster_id": cluster_id, "name": "pool-a", "purposes": ["training", "automl"], "cpu": 4,
            "memory_gb": 16, "gpu_count": 1, "gpu_type": "L4", "min_nodes": 0, "max_nodes": 4,
            "idle_seconds": 300, **extra}
    r = w.client.post(f"{API}/workspaces/{w.ws}/compute/pools", headers=w.h("admin"), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _bundle(w: World) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("train.py", "print('hi')\n")
    r = w.client.put(f"{API}/workspaces/{w.ws}/training-code?filename=code.zip", content=buf.getvalue(),
                     headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _submit(w: World, pool_id: str | None, **extra) -> dict:
    body = {"project_id": w.project, "name": "net", "source": {"kind": "upload", "bundle_id": _bundle(w)},
            "command": "python train.py", "resources": {"gpu_count": 1},
            "compute": {"pool_id": pool_id, "spot": "never", "checkpoint": {"enabled": True}}, **extra}
    r = w.client.post(f"{API}/workspaces/{w.ws}/training-jobs", json=body, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()


def _kube(cluster_id: str):
    from pycaret_server.compute import service as svc

    return svc.memory_cluster(cluster_id)


def _tick(now: datetime | None = None) -> dict:
    from pycaret_server.compute import scaler

    with _sess() as db:
        return scaler.tick(db, now)


def _nodes(pool_id: str) -> list:
    from pycaret_server.compute.models import ComputePoolNode

    with _sess() as db:
        return list(db.query(ComputePoolNode).filter(ComputePoolNode.pool_id == pool_id)
                    .order_by(ComputePoolNode.created_at).all())


def _node_token(kube, node) -> str:
    secret = kube.get("Secret", f"{node.k8s_name}-token")
    return secret["stringData"]["token"]


def _online(w: World, token: str) -> None:
    r = w.client.post(f"{API}/agent/hello", headers=_bearer(token),
                      json={"cpu_count": 4, "ram_gb": 16.0, "capabilities": ["custom_train", "trial"],
                            "advertise_addr": "10.0.0.5"})
    assert r.status_code == 200, r.text


def _claim(w: World, token: str) -> dict | None:
    r = w.client.post(f"{API}/agent/claim?wait=0", headers=_bearer(token))
    if r.status_code == 204:
        return None
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ the REST client


def test_kubeconfig_parsing_refuses_plugins_and_files() -> None:
    from pycaret_server.compute import k8s

    cfg = k8s.parse_kubeconfig(KUBECONFIG)
    assert cfg.server == "https://k8s.example:6443" and cfg.token == "sa-token-123" and cfg.namespace == "team"
    exec_cfg = KUBECONFIG.replace('user: {token: "sa-token-123"}', "user: {exec: {command: aws}}")
    with pytest.raises(k8s.KubeError) as e:
        k8s.parse_kubeconfig(exec_cfg)
    assert e.value.reason == "kubeconfig_plugin"
    file_cfg = KUBECONFIG.replace('user: {token: "sa-token-123"}', "user: {tokenFile: /var/run/x}")
    with pytest.raises(k8s.KubeError) as e:
        k8s.parse_kubeconfig(file_cfg)
    assert e.value.reason in ("kubeconfig_file_reference", "kubeconfig_no_credentials")


def test_rest_client_paths_auth_and_errors() -> None:
    from pycaret_server.compute import k8s

    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.method == "GET" and req.url.path.endswith("/pods/missing"):
            return httpx.Response(404, json={"reason": "NotFound", "message": "gone"})
        if req.method == "POST" and req.url.path.endswith("/jobs"):
            return httpx.Response(201, json=json.loads(req.content))
        if req.method == "POST" and req.url.path.endswith("/secrets"):
            return httpx.Response(403, json={"reason": "Forbidden", "message": "no"})
        return httpx.Response(200, json={"items": []})

    cfg = k8s.parse_kubeconfig(KUBECONFIG)
    with k8s.KubeClient(cfg, transport=httpx.MockTransport(handler)) as kc:
        kc.create({"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": "j"}})
        assert kc.get("Pod", "missing") is None
        with pytest.raises(k8s.KubeError) as e:
            kc.create({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "s"}})
        assert e.value.status == 403
        assert kc.list("Pod", "a=b") == []
    assert seen[0].url.path == "/apis/batch/v1/namespaces/team/jobs"
    assert seen[0].headers["authorization"] == "Bearer sa-token-123"
    assert seen[-1].url.params["labelSelector"] == "a=b"


# ------------------------------------------------------------------ manifests


def test_pool_node_manifest_is_hardened_and_placed() -> None:
    from pycaret_server.compute import manifests as mf
    from pycaret_server.compute.models import ComputePool

    pool = ComputePool(id="p" * 36, workspace_id="w1", cluster_id="c1", name="gpu", purposes=["training"],
                       cpu=8, memory_gb=32, gpu_count=2, gpu_resource="nvidia.com/gpu", spot=True,
                       spot_provider="gke", node_selector={"pool": "a"}, tolerations=[], grace_seconds=90,
                       priority_class="batch-low")
    secret, job = mf.pool_node(pool, node_id="n1", name="mlfa-x", image="img:1", api_url="https://api",
                               idle_exit_seconds=600)
    spec = job["spec"]["template"]["spec"]
    c = spec["containers"][0]
    assert c["args"] == ["agent"] and c["securityContext"]["readOnlyRootFilesystem"] is True
    assert c["resources"]["limits"]["nvidia.com/gpu"] in (2, "2")
    assert spec["nodeSelector"] == {"pool": "a", "cloud.google.com/gke-spot": "true"}
    assert {t["key"] for t in spec["tolerations"]} == {"cloud.google.com/gke-spot", "nvidia.com/gpu"}
    assert spec["priorityClassName"] == "batch-low" and spec["terminationGracePeriodSeconds"] == 90
    assert spec["automountServiceAccountToken"] is False
    env = {e["name"]: e for e in c["env"]}
    assert env["MLFLOW_AGENT_POOL_NODE"]["value"] == "1"
    assert env["MLFLOW_AGENT_TOKEN"]["valueFrom"]["secretKeyRef"]["name"] == secret["metadata"]["name"]
    secret["stringData"]["token"] = "mlfa_secret"
    assert "mlfa_secret" not in json.dumps(mf.redacted([secret, job]))


# ------------------------------------------------------------------ REST


def test_clusters_and_pools_admin_only_and_kubeconfig_never_returned(world: World) -> None:
    from pycaret_server.db import WorkspaceMember

    c = _cluster(world)
    assert "kubeconfig" not in c and c["namespace"] == "mymlflow-compute"
    chk = world.client.post(f"{API}/workspaces/{world.ws}/compute/clusters/{c['id']}/check", headers=world.h("admin"))
    assert chk.status_code == 200 and chk.json()["status"] == "ok"
    bad = world.client.post(f"{API}/workspaces/{world.ws}/compute/clusters", headers=world.h("admin"),
                            json={"name": "x", "kind": "kubeconfig",
                                  "kubeconfig": KUBECONFIG.replace('token: "sa-token-123"', "exec: {command: x}")})
    assert bad.status_code == 422 and bad.json()["code"] == "compute_kubeconfig_invalid"
    inc = world.client.post(f"{API}/workspaces/{world.ws}/compute/clusters", headers=world.h("admin"),
                            json={"name": "y", "kind": "in_cluster"})
    assert inc.status_code == 403 and inc.json()["code"] == "compute_in_cluster_disabled"
    p = _pool(world, c["id"], spot=True, spot_provider="eks")
    assert p["spot_provider"] == "eks" and p["nodes_active"] == 0
    _uid, member = add_user(world.ws, "member@example.com", "member")
    with _sess() as db:
        assert db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == world.ws).count() >= 2
    ov = world.client.get(f"{API}/workspaces/{world.ws}/compute", headers=member)
    assert ov.status_code == 200 and [x["name"] for x in ov.json()["pools"]] == ["pool-a"]
    # the cluster's kind may read "kubeconfig"; its credentials never leave the server
    assert "sa-token-123" not in json.dumps(ov.json()) and all("kubeconfig" not in c for c in ov.json().get("clusters", []))
    denied = world.client.post(f"{API}/workspaces/{world.ws}/compute/pools", headers=member,
                               json={"cluster_id": c["id"], "name": "z"})
    assert denied.status_code == 403
    dup = world.client.delete(f"{API}/workspaces/{world.ws}/compute/clusters/{c['id']}", headers=world.h("admin"))
    assert dup.status_code == 409 and dup.json()["code"] == "compute_cluster_in_use"
    inv = world.client.patch(f"{API}/workspaces/{world.ws}/compute/pools/{p['id']}", headers=world.h("admin"),
                             json={"min_nodes": 9})
    assert inv.status_code == 422 and inv.json()["code"] == "compute_pool_invalid"


def test_evaluation_caps_pools(world: World, monkeypatch) -> None:
    from pycaret_server.compute import service as svc

    monkeypatch.setattr(svc, "cap", lambda db, ws, name: {"max_compute_pools": 1}.get(name))
    c = _cluster(world)
    _pool(world, c["id"])
    r = world.client.post(f"{API}/workspaces/{world.ws}/compute/pools", headers=world.h("admin"),
                          json={"cluster_id": c["id"], "name": "second"})
    assert r.status_code == 402 and r.json()["code"] == "compute_limit_reached"
    assert r.json()["params"]["max"] == 1


# ------------------------------------------------------------------ the scaler


def test_training_job_launches_a_node_runs_and_scales_to_zero(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"])
    j = _submit(world, p["id"])
    assert j["compute"]["pool_id"] == p["id"] and j["checkpoint"] is None
    q = world.client.get(f"{API}/workspaces/{world.ws}/compute/pools/{p['id']}/queue", headers=world.h("admin"))
    assert len(q.json()) == 1 and q.json()[0]["training_job_id"] == j["id"]

    t0 = datetime.now(UTC)
    _tick(t0)
    kube = _kube(c["id"])
    nodes = _nodes(p["id"])
    assert len(nodes) == 1 and nodes[0].status == "launching"
    assert kube.get("Job", nodes[0].k8s_name) is not None
    token = _node_token(kube, nodes[0])
    assert token.startswith("mlfa_")

    _online(world, token)
    kube.set_pod_phase(nodes[0].k8s_name, "Running")
    d = _claim(world, token)
    assert d is not None and d["kind"] == "custom_train" and d["training_job_id"] == j["id"]
    assert d["checkpoint"]["upload"] is True and d["checkpoint"]["resume"] is False
    _tick(t0 + timedelta(seconds=20))
    assert _nodes(p["id"])[0].status == "running"

    r = world.client.post(f"{API}/agent/work/{d['job_id']}/finish", headers=_bearer(token),
                          json={"status": "succeeded", "exit_code": 0})
    assert r.status_code == 200, r.text
    _online(world, token)
    _tick(t0 + timedelta(seconds=40))
    assert _nodes(p["id"])[0].status == "idle"
    _online(world, token)
    _tick(t0 + timedelta(seconds=40 + 301))
    n = _nodes(p["id"])[0]
    assert n.status == "stopped" and n.reason == "idle"
    assert kube.get("Job", n.k8s_name) is None and kube.get("Secret", f"{n.k8s_name}-token") is None
    from pycaret_server.db import ComputeAgent

    with _sess() as db:
        assert db.get(ComputeAgent, n.agent_id).revoked_at is not None


def test_preempted_node_resumes_without_using_a_retry_with_its_checkpoint(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"], spot=True, spot_provider="gke")
    j = _submit(world, p["id"], max_retries=0)
    t0 = datetime.now(UTC)
    _tick(t0)
    kube = _kube(c["id"])
    node = _nodes(p["id"])[0]
    token = _node_token(kube, node)
    _online(world, token)
    d = _claim(world, token)
    # The job saves a checkpoint, then the node is reclaimed.
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = b"epoch=3"
        ti = tarfile.TarInfo("state.txt")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    up = world.client.put(f"{API}/agent/work/{d['job_id']}/checkpoint", content=buf.getvalue(),
                          headers={**_bearer(token), "Content-Type": "application/octet-stream"})
    assert up.status_code == 200, up.text
    kube.preempt(node.k8s_name)
    _tick(t0 + timedelta(seconds=20))
    assert _nodes(p["id"])[0].status == "preempted"
    job = world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()
    assert job["status"] == "queued" and job["attempt"] == 2 and job["preemptions"] == 1
    assert job["checkpoint"]["size_bytes"] == len(buf.getvalue())

    _tick(t0 + timedelta(seconds=40))
    nodes = _nodes(p["id"])
    assert len(nodes) == 2 and nodes[1].status == "launching"
    token2 = _node_token(kube, nodes[1])
    _online(world, token2)
    d2 = _claim(world, token2)
    assert d2["checkpoint"]["resume"] is True and d2["checkpoint"]["preempted"] is True
    got = world.client.get(f"{API}/agent/work/{d2['job_id']}/checkpoint", headers=_bearer(token2))
    assert got.status_code == 200 and got.content == buf.getvalue()
    # The old node's token is dead.
    assert world.client.post(f"{API}/agent/claim?wait=0", headers=_bearer(token)).status_code == 401


def test_agent_reported_preemption_is_resumable(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"], spot=True)
    j = _submit(world, p["id"])
    _tick()
    kube = _kube(c["id"])
    token = _node_token(kube, _nodes(p["id"])[0])
    _online(world, token)
    d = _claim(world, token)
    r = world.client.post(f"{API}/agent/work/{d['job_id']}/finish", headers=_bearer(token),
                          json={"status": "failed", "reason": "preempted", "exit_code": 143})
    assert r.status_code == 200, r.text
    job = world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()
    assert job["status"] == "queued" and job["preemptions"] == 1


def test_quota_holds_work_and_priority_orders_the_queue(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"], max_nodes=1)
    r = world.client.put(f"{API}/projects/{world.project}/compute-quota", headers=world.h("admin"),
                         json={"priority": "low", "max_gpus": 0})
    assert r.status_code == 200 and r.json()["priority"] == "low"
    j = _submit(world, p["id"])
    _tick()
    assert _nodes(p["id"]) == []
    q = world.client.get(f"{API}/workspaces/{world.ws}/compute/pools/{p['id']}/queue", headers=world.h("admin")).json()
    assert q[0]["wait"] == "quota_gpus" and q[0]["priority"] == "low"
    usage = world.client.get(f"{API}/workspaces/{world.ws}/compute/usage", headers=world.h("admin")).json()
    row = next(x for x in usage["projects"] if x["project_id"] == world.project)
    assert row["queued"] == 1 and row["quota"]["max_gpus"] == 0
    # Back to defaults: it starts.
    assert world.client.delete(f"{API}/projects/{world.project}/compute-quota",
                               headers=world.h("admin")).status_code == 204
    _tick()
    assert len(_nodes(p["id"])) == 1
    assert j["id"]


def test_quota_validation_and_access(world: World) -> None:
    bad = world.client.put(f"{API}/projects/{world.project}/compute-quota", headers=world.h("admin"),
                           json={"priority": "normal", "trial_cpu": 0})
    assert bad.status_code == 422 and bad.json()["code"] == "compute_quota_invalid"
    _uid, member = add_user(world.ws, "m2@example.com", "member", world.project, "editor")
    denied = world.client.put(f"{API}/projects/{world.project}/compute-quota", headers=member,
                              json={"priority": "high"})
    assert denied.status_code == 403
    assert world.client.get(f"{API}/projects/{world.project}/compute-quota", headers=member).json()["is_default"]


def test_waiting_work_times_out(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"], max_queue_seconds=60)
    world.client.put(f"{API}/projects/{world.project}/compute-quota", headers=world.h("admin"),
                     json={"priority": "normal", "max_gpus": 0})
    j = _submit(world, p["id"])
    _tick(datetime.now(UTC) + timedelta(seconds=120))
    job = world.client.get(f"{API}/training-jobs/{j['id']}", headers=world.h("admin")).json()
    assert job["status"] == "failed" and job["error_code"] == "compute_pool_queue_timeout"


def test_cluster_error_marks_the_cluster_and_keeps_work_waiting(world: World) -> None:
    from pycaret_server.compute import k8s

    c = _cluster(world)
    p = _pool(world, c["id"])
    _submit(world, p["id"])
    _kube(c["id"]).fail_create = k8s.KubeError(403, "Forbidden", "jobs is forbidden")
    _tick()
    q = world.client.get(f"{API}/workspaces/{world.ws}/compute/pools/{p['id']}/queue", headers=world.h("admin")).json()
    assert q[0]["wait"] == "cluster_error"
    assert all(n.status == "failed" for n in _nodes(p["id"]))


def test_job_compute_validation(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"], gpu_count=0)
    body = {"project_id": world.project, "name": "n", "source": {"kind": "upload", "bundle_id": _bundle(world)},
            "command": "python train.py", "resources": {"gpu_count": 1}, "compute": {"pool_id": p["id"]}}
    r = world.client.post(f"{API}/workspaces/{world.ws}/training-jobs", json=body, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "compute_pool_too_small"
    body["compute"] = {"spot": "require"}
    r = world.client.post(f"{API}/workspaces/{world.ws}/training-jobs", json=body, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "compute_no_matching_pool"


def test_delete_pool_stops_idle_nodes(world: World) -> None:
    c = _cluster(world)
    p = _pool(world, c["id"], min_nodes=1)
    _tick()
    nodes = _nodes(p["id"])
    assert len(nodes) == 1  # kept warm
    r = world.client.delete(f"{API}/workspaces/{world.ws}/compute/pools/{p['id']}", headers=world.h("admin"))
    assert r.status_code == 204, r.text
    assert _kube(c["id"]).get("Job", nodes[0].k8s_name) is None


# ------------------------------------------------------------------ trial limits


def test_trial_limits_clamp_threads_and_stop_on_memory(monkeypatch) -> None:
    from pycaret_server.compute import trial_limits as tl

    with tl.applied(tl.Limits(cpu=2)):
        assert tl.cpu_cap() == 2 and tl.clamp_n_jobs(-1) == 2 and tl.clamp_n_jobs(8) == 2 and tl.clamp_n_jobs(1) == 1
    assert tl.cpu_cap() is None

    sizes = iter([100, 100 + (3 << 30)] + [100 + (3 << 30)] * 1000)
    monkeypatch.setattr(tl, "rss_bytes", lambda: next(sizes))
    with pytest.raises(tl.TrialMemoryExceeded) as e:
        with tl.applied(tl.Limits(memory_gb=1.0), interval=0.01):
            import time

            for _ in range(500):
                time.sleep(0.01)
    assert e.value.code == "trial_memory_limit"


def test_trial_slots_wait_then_time_out(world: World, monkeypatch) -> None:
    from pycaret_server.compute import trial_limits as tl
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_TRIAL_SLOT_WAIT_SECONDS", "0")
    get_settings.cache_clear()
    limits = tl.Limits(max_concurrent=1)
    with tl.applied(limits, world.project):
        with pytest.raises(tl.TrialSlotTimeout):
            with tl.applied(limits, world.project):
                pass
    with tl.applied(limits, world.project):
        pass  # the slot was given back


def test_resolve_takes_the_lower_of_server_and_project_limits(world: World, monkeypatch) -> None:
    from pycaret_server.compute import trial_limits as tl
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_TRIAL_CPU_LIMIT", "4")
    get_settings.cache_clear()
    world.client.put(f"{API}/projects/{world.project}/compute-quota", headers=world.h("admin"),
                     json={"priority": "normal", "trial_cpu": 2, "trial_memory_gb": 3, "max_concurrent_trials": 2})
    with _sess() as db:
        lim = tl.resolve(db, world.project)
    assert lim == tl.Limits(cpu=2, memory_gb=3.0, max_concurrent=2)


# ------------------------------------------------------------------ scale's ExecutionBackend seam


def test_pool_execution_backend_describes_and_refuses_unwired_map(world: World) -> None:
    from pycaret_server.compute.execution import PoolExecutionBackend
    from pycaret_server.db import session as sess_mod
    from pycaret_server.errors import ApiError

    c = _cluster(world)
    p = _pool(world, c["id"])
    be = PoolExecutionBackend(sess_mod.session_factory, world.ws, p["id"])
    be.check()
    assert be.describe()["available"] is True
    with pytest.raises(ApiError) as e:
        be.map(lambda x: x, [1])
    assert e.value.code == "compute_backend_not_wired"
    assert len(be.submit_tasks([{"x": 1}, {"x": 2}], project_id=world.project)) == 2
