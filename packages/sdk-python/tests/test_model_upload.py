"""``client.models.upload``: multipart upload + register, mocked HTTP."""

from __future__ import annotations

import json

import httpx
import respx

from mlflow_es import Client

BASE = "https://api.test"
API = f"{BASE}/api/v1"


def _client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


@respx.mock
def test_upload_sends_file_sample_and_details_then_registers(tmp_path):
    model = tmp_path / "churn.joblib"
    model.write_bytes(b"\x80\x04fake")
    up = respx.post(f"{API}/workspaces/w1/model-uploads").mock(
        return_value=httpx.Response(201, json={"id": "u1", "status": "validated", "report": {"task": "classification"}})
    )
    reg = respx.post(f"{API}/model-uploads/u1/register").mock(
        return_value=httpx.Response(
            201, json={"upload": {"id": "u1"}, "registered_model_id": "rm1", "registered_model_version_id": "v1", "version": 1}
        )
    )
    out = _client().models.upload(
        "w1", model, name="churn", sample=b"a,b\n1,2\n", task="classification", columns=["a", "b"], classes=["no", "yes"]
    )
    assert out["registered_model_version_id"] == "v1" and out["version"] == 1
    body = up.calls.last.request.content
    assert b'filename="churn.joblib"' in body and b"\x80\x04fake" in body
    assert b'name="sample"' in body and b"a,b\n1,2" in body
    assert b'name="task"\r\n\r\nclassification' in body
    assert b'["a", "b"]' in body and b'["no", "yes"]' in body
    assert json.loads(reg.calls.last.request.content) == {"name": "churn"}


@respx.mock
def test_upload_without_name_only_checks(tmp_path):
    model = tmp_path / "m.onnx"
    model.write_bytes(b"\x08\x07")
    respx.post(f"{API}/workspaces/w1/model-uploads").mock(
        return_value=httpx.Response(201, json={"id": "u2", "status": "validated"})
    )
    out = _client().models.upload("w1", model)
    assert out == {"upload": {"id": "u2", "status": "validated"}}


@respx.mock
def test_uploads_lists_registered_ones():
    route = respx.get(f"{API}/workspaces/w1/model-uploads").mock(return_value=httpx.Response(200, json=[{"id": "u1"}]))
    assert _client().models.uploads("w1", registered=True) == [{"id": "u1"}]
    assert route.calls.last.request.url.params["registered"] == "true"
