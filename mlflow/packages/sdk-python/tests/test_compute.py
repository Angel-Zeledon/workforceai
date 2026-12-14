"""client.compute (managed compute: clusters, pools, quotas) and training on a pool."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_cluster_pool_and_quota_calls(client):
    cl = respx.post(f"{API}/workspaces/w1/compute/clusters").mock(
        return_value=httpx.Response(201, json={"id": "c1", "name": "gke"})
    )
    pool = respx.post(f"{API}/workspaces/w1/compute/pools").mock(
        return_value=httpx.Response(201, json={"id": "p1"})
    )
    quota = respx.put(f"{API}/projects/pr1/compute-quota").mock(
        return_value=httpx.Response(200, json={"priority": "high"})
    )
    scale = respx.post(f"{API}/workspaces/w1/compute/pools/p1/scale-down").mock(
        return_value=httpx.Response(200, json={"stopped": 2})
    )
    respx.delete(f"{API}/projects/pr1/compute-quota").mock(return_value=httpx.Response(204))

    client.compute.create_cluster("w1", "gke", kubeconfig="apiVersion: v1")
    assert json.loads(cl.calls.last.request.content) == {
        "name": "gke", "kind": "kubeconfig", "namespace": "mymlflow-compute", "kubeconfig": "apiVersion: v1",
    }
    client.compute.create_pool("w1", "c1", "gpu", gpu_count=1, spot=True)
    assert json.loads(pool.calls.last.request.content) == {
        "cluster_id": "c1", "name": "gpu", "gpu_count": 1, "spot": True,
    }
    assert client.compute.set_quota("pr1", priority="high", max_gpus=2) == {"priority": "high"}
    assert json.loads(quota.calls.last.request.content) == {"priority": "high", "max_gpus": 2}
    assert client.compute.scale_down("w1", "p1") == 2 and scale.called
    client.compute.reset_quota("pr1")


def test_create_cluster_needs_one_kind_of_access(client):
    with pytest.raises(ValueError):
        client.compute.create_cluster("w1", "x")
    with pytest.raises(ValueError):
        client.compute.create_cluster("w1", "x", kubeconfig="k", in_cluster=True)


@respx.mock
def test_training_job_on_a_pool_sends_compute(client):
    route = respx.post(f"{API}/workspaces/w1/training-jobs").mock(
        return_value=httpx.Response(201, json={"id": "j1", "workspace_id": "w1", "project_id": "p1",
                                               "name": "n", "status": "queued"})
    )
    client.training_jobs.create(
        "w1", project_id="p1", name="n", command="python t.py", bundle_id="b1",
        compute={"pool_id": "pool-1", "spot": "prefer", "checkpoint": {"enabled": True}},
    )
    body = json.loads(route.calls.last.request.content)
    assert body["compute"] == {"pool_id": "pool-1", "spot": "prefer", "checkpoint": {"enabled": True}}
    assert "agent_ids" not in body
