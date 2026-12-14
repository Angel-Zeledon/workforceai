"""Deploy targets, target deployments, GPU pools, edge export (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client, DeployTargets, MlflowEsError

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


def _body(route: respx.Route, index: int = -1) -> dict:
    return json.loads(route.calls[index].request.content)


def test_client_exposes_deploy_targets(client):
    assert isinstance(client.deploy_targets, DeployTargets)


@respx.mock
def test_target_crud_and_test(client):
    dt = client.deploy_targets
    respx.get(f"{API}/workspaces/w1/deploy-targets").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "t1"}], "limits": {}})
    )
    assert dt.list("w1")["items"][0]["id"] == "t1"
    r = respx.post(f"{API}/workspaces/w1/deploy-targets").mock(
        return_value=httpx.Response(201, json={"id": "t1"})
    )
    dt.create("w1", "prod", "kubernetes", {"namespace": "ml"}, {"token": "x"})
    assert _body(r) == {
        "name": "prod",
        "kind": "kubernetes",
        "config": {"namespace": "ml"},
        "credentials": {"token": "x"},
    }
    respx.get(f"{API}/deploy-targets/t1").mock(return_value=httpx.Response(200, json={"id": "t1"}))
    assert dt.get("t1")["id"] == "t1"
    u = respx.patch(f"{API}/deploy-targets/t1").mock(return_value=httpx.Response(200, json={"id": "t1"}))
    dt.update("t1", name="new")
    assert _body(u) == {"name": "new"}
    respx.post(f"{API}/deploy-targets/t1/test").mock(
        return_value=httpx.Response(200, json={"ok": True, "identity": "me"})
    )
    assert dt.test("t1")["ok"] is True
    d = respx.delete(f"{API}/deploy-targets/t1").mock(return_value=httpx.Response(204))
    assert dt.delete("t1") is None and d.called


@respx.mock
def test_deployments_lifecycle(client):
    dt = client.deploy_targets
    respx.get(f"{API}/deploy-targets/t1/deployments").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    assert dt.list_deployments("t1") == {"items": []}
    respx.get(f"{API}/workspaces/w1/target-deployments").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "d1"}]})
    )
    assert dt.list_workspace_deployments("w1")["items"][0]["id"] == "d1"
    r = respx.post(f"{API}/deploy-targets/t1/deployments").mock(
        return_value=httpx.Response(201, json={"id": "d1"})
    )
    dt.deploy("t1", "churn", engine="image", image="reg/x:1", autoscale={"min_replicas": 1})
    assert _body(r)["image"] == "reg/x:1" and _body(r)["name"] == "churn"
    respx.get(f"{API}/target-deployments/d1").mock(
        return_value=httpx.Response(200, json={"id": "d1", "state": "ready"})
    )
    assert dt.get_deployment("d1")["state"] == "ready"
    respx.post(f"{API}/target-deployments/d1/sync").mock(
        return_value=httpx.Response(200, json={"id": "d1", "state": "ready"})
    )
    assert dt.sync("d1")["id"] == "d1"
    rev = respx.post(f"{API}/target-deployments/d1/revisions").mock(
        return_value=httpx.Response(201, json={"id": "r2"})
    )
    dt.add_revision("d1", traffic_percent=10, image="reg/x:2")
    assert _body(rev) == {"traffic_percent": 10, "image": "reg/x:2"}
    tr = respx.put(f"{API}/target-deployments/d1/traffic").mock(
        return_value=httpx.Response(200, json={"id": "d1"})
    )
    dt.set_traffic("d1", {"r1": 50, "r2": 50})
    assert _body(tr) == {"traffic": {"r1": 50, "r2": 50}}
    rb = respx.post(f"{API}/target-deployments/d1/rollback").mock(
        return_value=httpx.Response(200, json={"id": "d1"})
    )
    dt.rollback("d1")
    assert _body(rb) == {}
    dt.rollback("d1", "r1")
    assert _body(rb) == {"to_revision_id": "r1"}
    sc = respx.patch(f"{API}/target-deployments/d1/scaling").mock(
        return_value=httpx.Response(200, json={"id": "d1"})
    )
    dt.scaling("d1", autoscale={"max_replicas": 2}, gpu_pool_id="g1")
    assert _body(sc) == {"autoscale": {"max_replicas": 2}, "gpu_pool_id": "g1"}
    de = respx.delete(f"{API}/target-deployments/d1").mock(return_value=httpx.Response(204))
    dt.delete_deployment("d1", forget=True)
    assert de.calls.last.request.url.params["forget"] == "true"


@respx.mock
def test_wait_ready_polls_and_raises_on_failed(client):
    dt = client.deploy_targets
    respx.get(f"{API}/target-deployments/d1").mock(
        side_effect=[
            httpx.Response(200, json={"state": "deploying"}),
            httpx.Response(200, json={"state": "ready"}),
        ]
    )
    assert dt.wait_ready("d1")["state"] == "ready"
    respx.get(f"{API}/target-deployments/d2").mock(
        return_value=httpx.Response(200, json={"state": "failed", "state_detail": "boom"})
    )
    with pytest.raises(MlflowEsError):
        dt.wait_ready("d2")


@respx.mock
def test_gpu_pools_and_runtimes(client):
    dt = client.deploy_targets
    respx.get(f"{API}/workspaces/w1/gpu-pools").mock(return_value=httpx.Response(200, json={"items": []}))
    assert dt.list_gpu_pools("w1") == {"items": []}
    c = respx.post(f"{API}/workspaces/w1/gpu-pools").mock(return_value=httpx.Response(201, json={"id": "g1"}))
    dt.create_gpu_pool("w1", "a100", "nvidia-a100", 2, {"pool": "gpu"})
    assert _body(c) == {
        "name": "a100",
        "accelerator": "nvidia-a100",
        "gpu_capacity": 2,
        "node_selector": {"pool": "gpu"},
    }
    u = respx.patch(f"{API}/gpu-pools/g1").mock(return_value=httpx.Response(200, json={"id": "g1"}))
    dt.update_gpu_pool("g1", gpu_capacity=1)
    assert _body(u) == {"gpu_capacity": 1}
    d = respx.delete(f"{API}/gpu-pools/g1").mock(return_value=httpx.Response(204))
    dt.delete_gpu_pool("g1")
    assert d.called
    a = respx.post(f"{API}/serving-runtimes/rt1/apply-to-target").mock(
        return_value=httpx.Response(200, json={"applied": True})
    )
    assert dt.apply_runtime("rt1", "t1", "img:1")["applied"] is True
    assert _body(a) == {"target_id": "t1", "image": "img:1"}
    respx.get(f"{API}/serving-runtimes/rt1/llm").mock(
        return_value=httpx.Response(200, json={"provider": {"kind": "vllm"}})
    )
    assert dt.runtime_llm("rt1")["provider"]["kind"] == "vllm"


@respx.mock
def test_edge_preview_and_export_bytes(client):
    dt = client.deploy_targets
    p = respx.get(f"{API}/runs/r1/trials/t1/edge-export/preview").mock(
        return_value=httpx.Response(200, json={"accepted": True, "ratio": 0.3})
    )
    assert dt.edge_preview("r1", "t1")["accepted"] is True
    assert p.calls.last.request.url.params["quantization"] == "dynamic_int8"
    e = respx.get(f"{API}/runs/r1/trials/t1/edge-export").mock(
        return_value=httpx.Response(200, content=b"PK\x03\x04zip")
    )
    data = dt.edge_export("r1", "t1", ort_format=True)
    assert data == b"PK\x03\x04zip"
    assert e.calls.last.request.url.params["ort_format"] == "true"


@respx.mock
def test_register_external_by_model_ref(client):
    r = respx.post(f"{API}/workspaces/w1/external-deployments").mock(
        return_value=httpx.Response(201, json={"source": "reference", "key": "pck_x"})
    )
    out = client.deploy_targets.register_external(
        "w1", "churn", "azure-ml", model_ref={"name": "churn", "columns": [{"name": "a", "dtype": "float"}]}
    )
    assert out["source"] == "reference"
    assert _body(r)["model_ref"]["name"] == "churn" and "trial_id" not in _body(r)
