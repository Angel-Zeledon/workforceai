"""Image digest of a training job and the builds of an environment version."""

from __future__ import annotations

import httpx
import pytest
import respx

from mlflow_es import Client

BASE = "https://api.test"
API = f"{BASE}/api/v1"
DIGEST = "sha256:" + "ab" * 32


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_job_carries_the_image(client):
    respx.get(f"{API}/training-jobs/j1").mock(
        return_value=httpx.Response(
            200,
            json={"id": "j1", "status": "succeeded",
                  "image": {"digest": DIGEST, "ref": "mymlflow-env:0123456789abcdef0123", "source": "built"}},
        )
    )
    job = client.training_jobs.get("j1")
    assert job.image["digest"] == DIGEST and job.image["source"] == "built"
    respx.get(f"{API}/training-jobs/j2").mock(return_value=httpx.Response(200, json={"id": "j2", "status": "queued"}))
    assert client.training_jobs.get("j2").image is None


@respx.mock
def test_environment_builds(client):
    route = respx.get(f"{API}/training-environments/e1/builds").mock(
        return_value=httpx.Response(200, json=[{"id": "b1", "image_digest": DIGEST, "use_count": 2}])
    )
    rows = client.training_environments.builds("e1")
    assert route.called and rows[0]["image_digest"] == DIGEST and rows[0]["use_count"] == 2


@respx.mock
def test_environment_latest_build(client):
    respx.get(f"{API}/training-environments/e1").mock(
        return_value=httpx.Response(200, json={"id": "e1", "latest_build": {"image_digest": DIGEST}})
    )
    assert client.training_environments.get("e1").latest_build["image_digest"] == DIGEST
