"""``client.repro`` and ``client.costs``: endpoint mapping, polling and provenance capture (mocked HTTP)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from mlflow_es import Client, WaitTimeoutError
from mlflow_es.reproducibility import capture_provenance, file_sha256

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_get_and_environment_formats(client):
    respx.get(f"{API}/runs/r1/repro").mock(return_value=httpx.Response(200, json={"run_id": "r1", "recorded": True}))
    route = respx.get(f"{API}/runs/r1/environment").mock(return_value=httpx.Response(200, text="numpy==2.1.0\n"))
    assert client.repro.get("r1")["recorded"] is True
    assert client.repro.environment("r1") == "numpy==2.1.0\n"
    assert route.calls.last.request.url.params["format"] == "requirements"
    client.repro.environment("r1", format="conda", trial_id="t1")
    q = route.calls.last.request.url.params
    assert q["format"] == "conda" and q["trial_id"] == "t1"
    with pytest.raises(ValueError):
        client.repro.environment("r1", format="yaml")


@respx.mock
def test_log_posts_the_provenance(client):
    route = respx.post(f"{API}/runs/r1/repro").mock(return_value=httpx.Response(201, json={"id": "x"}))
    client.repro.log("r1", git_commit="a" * 40, data_hash="b" * 64)
    assert json.loads(route.calls.last.request.content) == {"git_commit": "a" * 40, "data_hash": "b" * 64}


@respx.mock
def test_reproduce_and_wait_until_the_comparison_is_ready(client):
    route = respx.post(f"{API}/runs/r1/reproduce").mock(
        return_value=httpx.Response(202, json={"id": "rep1", "status": "running"})
    )
    rep = client.repro.reproduce("r1", rtol=1e-4)
    assert rep["id"] == "rep1"
    assert json.loads(route.calls.last.request.content) == {"allow_data_change": False, "rtol": 1e-4}
    respx.get(f"{API}/reproductions/rep1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "rep1", "status": "running"}),
            httpx.Response(200, json={"id": "rep1", "status": "diverged", "report": {"explanations": ["no_seed"]}}),
        ]
    )
    done = client.repro.wait("rep1")
    assert done["status"] == "diverged" and done["report"]["explanations"] == ["no_seed"]
    respx.get(f"{API}/runs/r1/reproductions").mock(return_value=httpx.Response(200, json=[{"id": "rep1"}]))
    assert client.repro.reproductions("r1") == [{"id": "rep1"}]


@respx.mock
def test_wait_times_out(client):
    respx.get(f"{API}/reproductions/rep1").mock(return_value=httpx.Response(200, json={"status": "running"}))
    with pytest.raises(WaitTimeoutError):
        client.repro.wait("rep1", timeout=0.0)


def test_capture_provenance_reads_packages_and_hashes_data(tmp_path):
    data = tmp_path / "d.csv"
    data.write_bytes(b"a,b\n1,2\n")
    got = capture_provenance(cwd=str(tmp_path), data_path=data)
    assert got["packages"] and all("==" in p for p in got["packages"])
    assert got["python_version"].count(".") == 2
    assert got["data_hash"] == file_sha256(data) and len(got["data_hash"]) == 64
    assert "git_commit" not in got or len(got["git_commit"]) >= 7


@respx.mock
def test_log_current_sends_captured_values(client, tmp_path):
    route = respx.post(f"{API}/runs/r1/repro").mock(return_value=httpx.Response(201, json={}))
    client.repro.log_current("r1", cwd=str(tmp_path), seeds={"random_state": 1})
    body = json.loads(route.calls.last.request.content)
    assert body["seeds"] == {"random_state": 1} and body["packages"]


@respx.mock
def test_costs_summary_prices_and_budgets(client):
    s = respx.get(f"{API}/workspaces/w1/costs/summary").mock(return_value=httpx.Response(200, json={"total": 1.5}))
    assert client.costs.summary("w1", group_by="project", start="2026-12-01", project_id=None)["total"] == 1.5
    q = s.calls.last.request.url.params
    assert q["group_by"] == "project" and q["start"] == "2026-12-01" and "project_id" not in q
    respx.get(f"{API}/workspaces/w1/costs/export.csv").mock(return_value=httpx.Response(200, text="a,b\n"))
    assert client.costs.export_csv("w1") == "a,b\n"
    put = respx.put(f"{API}/workspaces/w1/costs/prices/default").mock(return_value=httpx.Response(200, json={}))
    client.costs.set_price("w1", "default", cpu_hour=0.04)
    assert json.loads(put.calls.last.request.content)["cpu_hour"] == 0.04
    respx.delete(f"{API}/workspaces/w1/costs/prices/default").mock(return_value=httpx.Response(204))
    assert client.costs.delete_price("w1", "default") is None
    post = respx.post(f"{API}/workspaces/w1/costs/budgets").mock(return_value=httpx.Response(201, json={"id": "b1"}))
    client.costs.create_budget("w1", "Team", 100, block_new_jobs=True)
    body = json.loads(post.calls.last.request.content)
    assert body["amount"] == 100 and body["block_new_jobs"] is True and "scope_id" not in body
    patch = respx.patch(f"{API}/costs/budgets/b1").mock(return_value=httpx.Response(200, json={}))
    client.costs.update_budget("b1", enabled=False)
    assert json.loads(patch.calls.last.request.content) == {"enabled": False}
    respx.get(f"{API}/workspaces/w1/costs/budgets").mock(return_value=httpx.Response(200, json=[{"id": "b1"}]))
    assert client.costs.budgets("w1") == [{"id": "b1"}]
    respx.get(f"{API}/runs/r1/cost").mock(return_value=httpx.Response(200, json={"cost": 2}))
    respx.get(f"{API}/deployments/d1/cost").mock(return_value=httpx.Response(200, json={"total": 3}))
    assert client.costs.run("r1")["cost"] == 2 and client.costs.deployment("d1")["total"] == 3
    respx.get(f"{API}/workspaces/w1/costs/idle").mock(return_value=httpx.Response(200, json={"deployments": []}))
    assert client.costs.idle("w1", deployment_days=3) == {"deployments": []}
