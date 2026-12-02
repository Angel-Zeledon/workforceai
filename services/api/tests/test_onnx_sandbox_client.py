"""The API-side client of the ONNX sandbox, against a real sandbox app (TestClient) and stubs."""

from __future__ import annotations

import httpx
import pytest

pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")

from _onnx_models import (  # noqa: E402
    external_tensor,
    f32_input,
    f32_output,
    linear_model,
    make_model,
)
from fastapi.testclient import TestClient  # noqa: E402
from onnx import helper  # noqa: E402

from pycaret_server.config import get_settings  # noqa: E402
from pycaret_server.errors import ApiError  # noqa: E402
from pycaret_server.onnx_sandbox import client as client_mod  # noqa: E402
from pycaret_server.onnx_sandbox.client import OnnxSandboxClient  # noqa: E402
from pycaret_server.onnx_sandbox.service import SandboxConfig, create_app  # noqa: E402

TOKEN = "client-test-token-" + "z" * 24


def raw(model) -> bytes:
    return model.SerializeToString()


@pytest.fixture
def cfg(tmp_path):
    return SandboxConfig(token=TOKEN, model_dir=tmp_path / "models")


@pytest.fixture
def sandbox(cfg):
    http = TestClient(create_app(cfg), base_url="http://sandbox")
    return OnnxSandboxClient("http://sandbox", TOKEN, http=http)


def stub(handler, **kw) -> OnnxSandboxClient:
    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://sandbox")
    return OnnxSandboxClient("http://sandbox", TOKEN, http=http, **kw)


def fails(call, code: str, status: int | None = None) -> ApiError:
    with pytest.raises(ApiError) as info:
        call()
    assert info.value.code == code
    if status is not None:
        assert info.value.status_code == status
    return info.value


# ------------------------------------------------------------------ happy paths
def test_verify_load_predict_round_trip(sandbox):
    data = raw(linear_model())
    v = sandbox.verify(data)
    assert v.ok and v.signature["inputs"][0]["name"] == "x" and not v.stored
    loaded = sandbox.load(data)
    assert loaded.stored and loaded.hash == v.hash
    out = sandbox.predict(loaded.hash, rows=[[1, 2, 3]])
    assert out.get("y")["data"] == [[4.5, 4.5]]
    assert out.get()["name"] == "y"
    assert sandbox.signature(loaded.hash)["outputs"][0]["name"] == "y"
    assert sandbox.delete(loaded.hash) is True
    assert sandbox.healthy()


def test_a_refused_file_is_a_verdict_for_verify_and_a_coded_error_for_load(sandbox):
    bad = raw(
        make_model(
            [helper.make_node("Add", ["x", "ext"], ["y"])],
            [f32_input("x", [None, 2])],
            [f32_output("y", [None, 2])],
            [external_tensor("ext")],
        )
    )
    v = sandbox.verify(bad)
    assert v.ok is False and v.code == "external_data"
    fails(v.raise_if_rejected, "onnx_external_data", 422)
    fails(lambda: sandbox.load(bad), "onnx_external_data", 422)


def test_a_refused_operator_names_it(sandbox):
    m = make_model([helper.make_node("Tile", ["x"], ["y"])], [f32_input()], [f32_output()])
    err = fails(lambda: sandbox.load(raw(m)), "onnx_op_not_allowed", 422)
    assert err.params == {"op": "Tile"}


def test_predict_errors_are_coded(sandbox):
    digest = sandbox.load(raw(linear_model())).hash
    err = fails(lambda: sandbox.predict(digest, rows=[[1, 2]]), "onnx_bad_input", 422)
    assert err.params["reason"]
    fails(lambda: sandbox.predict("a" * 64, rows=[[1, 2, 3]]), "onnx_model_not_loaded", 404)


# ------------------------------------------------------------------- failure modes
def test_wrong_token_is_a_misconfiguration(cfg):
    http = TestClient(create_app(cfg), base_url="http://sandbox")
    c = OnnxSandboxClient("http://sandbox", "wrong-token", http=http)
    fails(lambda: c.verify(b"x"), "onnx_sandbox_misconfigured", 502)


def test_sandbox_down_is_a_coded_503_and_verify_retries_once_but_predict_never():
    calls: list[str] = []

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        raise httpx.ConnectError("refused", request=request)

    c = stub(down)
    fails(lambda: c.verify(b"abc"), "onnx_sandbox_unavailable", 503)
    assert calls == ["/verify", "/verify"]
    calls.clear()
    fails(lambda: c.load(b"abc"), "onnx_sandbox_unavailable", 503)
    assert len(calls) == 2
    calls.clear()
    fails(lambda: c.predict("a" * 64, rows=[[1]]), "onnx_sandbox_unavailable", 503)
    assert calls == ["/predict"]
    assert c.healthy() is False


def test_a_read_timeout_is_a_504_and_never_retried():
    calls: list[str] = []

    def slow(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        raise httpx.ReadTimeout("slow", request=request)

    c = stub(slow)
    fails(lambda: c.verify(b"abc"), "onnx_sandbox_timeout", 504)
    fails(lambda: c.predict("a" * 64, rows=[[1]]), "onnx_sandbox_timeout", 504)
    assert len(calls) == 2


def test_service_side_failures_map_to_codes():
    def reply(status: int, code: str, reason: str = ""):
        return lambda request: httpx.Response(status, json={"ok": False, "code": code, "reason": reason})

    fails(lambda: stub(reply(503, "busy")).predict("a" * 64, rows=[[1]]), "onnx_sandbox_busy", 503)
    fails(lambda: stub(reply(504, "timeout")).predict("a" * 64, rows=[[1]]), "onnx_sandbox_timeout", 504)
    fails(lambda: stub(reply(422, "limits_exceeded")).predict("a" * 64, rows=[[1]]), "onnx_limits_exceeded", 422)
    fails(lambda: stub(reply(422, "model_failed")).predict("a" * 64, rows=[[1]]), "onnx_model_failed", 422)
    fails(lambda: stub(reply(413, "too_large")).verify(b"abc"), "onnx_file_too_large", 413)
    fails(lambda: stub(reply(507, "store_full")).load(b"abc"), "onnx_store_full", 507)
    fails(lambda: stub(reply(401, "unauthorized")).verify(b"abc"), "onnx_sandbox_misconfigured", 502)


def test_garbage_from_the_sandbox_is_unavailable_not_a_crash():
    fails(
        lambda: stub(lambda r: httpx.Response(200, content=b"<html>proxy</html>")).verify(b"a"),
        "onnx_sandbox_unavailable",
    )
    fails(lambda: stub(lambda r: httpx.Response(502, json=["x"])).verify(b"a"), "onnx_sandbox_unavailable")
    fails(lambda: stub(lambda r: httpx.Response(500, json={})).predict("a" * 64, rows=[[1]]), "onnx_sandbox_unavailable")


def test_the_token_is_sent_as_a_bearer_header():
    seen: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["authorization"])
        return httpx.Response(200, json={"ok": True, "deleted": False})

    stub(spy).delete("a" * 64)
    assert seen == [f"Bearer {TOKEN}"]


# ----------------------------------------------------------------------- settings
@pytest.fixture
def settings_env(monkeypatch):
    def apply(url: str | None, token: str | None):
        for name, val in (("URL", url), ("TOKEN", token)):
            if val is None:
                monkeypatch.delenv(f"PYCARET_ONNX_SANDBOX_{name}", raising=False)
            else:
                monkeypatch.setenv(f"PYCARET_ONNX_SANDBOX_{name}", val)
        get_settings.cache_clear()
        client_mod._cached = None

    yield apply
    get_settings.cache_clear()
    client_mod._cached = None


def test_empty_url_means_the_feature_is_off(settings_env):
    settings_env(None, None)
    assert client_mod.sandbox_enabled() is False
    fails(client_mod.get_client, "onnx_sandbox_off", 503)


def test_url_without_token_is_a_misconfiguration(settings_env):
    settings_env("http://onnx-sandbox:8030", None)
    assert client_mod.sandbox_enabled() is True
    fails(client_mod.get_client, "onnx_sandbox_misconfigured", 502)


def test_get_client_builds_one_shared_client_from_settings(settings_env):
    settings_env("http://onnx-sandbox:8030/", TOKEN)
    a = client_mod.get_client()
    assert a is client_mod.get_client()
    assert a._headers == {"Authorization": f"Bearer {TOKEN}"}
    assert "onnx-sandbox" in str(a._http.base_url)
    assert TOKEN not in repr(get_settings().onnx_sandbox_token)
