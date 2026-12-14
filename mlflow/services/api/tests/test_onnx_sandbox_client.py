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


# ------------------------------------------------------------- review fixes
def good_verdict(data: bytes, **over) -> dict:
    import hashlib

    return {"ok": True, "hash": hashlib.sha256(data).hexdigest(), "size": len(data), **over}


def test_the_hash_in_the_answer_must_be_the_hash_of_what_was_sent():
    liar = stub(lambda r: httpx.Response(200, json={"ok": True, "hash": "a" * 64, "size": 3}))
    fails(lambda: liar.verify(b"abc"), "onnx_sandbox_unavailable", 503)
    fails(lambda: liar.load(b"abc"), "onnx_sandbox_unavailable", 503)
    honest = stub(lambda r: httpx.Response(200, json=good_verdict(b"abc")))
    assert honest.verify(b"abc").ok


def test_junk_in_a_verdict_is_unavailable_not_a_500():
    c = stub(lambda r: httpx.Response(200, json=good_verdict(b"abc", size="lots")))
    fails(lambda: c.verify(b"abc"), "onnx_sandbox_unavailable", 503)
    c = stub(lambda r: httpx.Response(200, json=good_verdict(b"abc", signature="x", stats=[1])))
    v = c.verify(b"abc")
    assert v.signature is None and v.stats is None


def test_a_hash_that_is_not_64_hex_never_leaves_the_api():
    calls: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True})

    c = stub(spy)
    for bad in ("../healthz", "a" * 63, "A" * 64, ("a" * 64) + "\n", "", None):
        fails(lambda bad=bad: c.signature(bad), "onnx_model_not_loaded", 404)
        fails(lambda bad=bad: c.delete(bad), "onnx_model_not_loaded", 404)
        fails(lambda bad=bad: c.predict(bad, rows=[[1]]), "onnx_model_not_loaded", 404)
    assert calls == []


def test_an_answer_bigger_than_the_cap_is_dropped():
    big = stub(lambda r: httpx.Response(200, content=b"x" * (3 * 1024 * 1024)))
    fails(lambda: big.verify(b"abc"), "onnx_sandbox_unavailable", 503)
    fails(lambda: big.signature("a" * 64), "onnx_sandbox_unavailable", 503)


@pytest.mark.parametrize(
    "outputs",
    [
        "nope",
        [1],
        [{"name": 3, "kind": "array", "data": []}],
        [{"name": "y", "kind": "pickle", "data": []}],
        [{"name": "y", "kind": "array", "data": "x"}],
        [{"name": "n" * 300, "kind": "array", "data": []}],
        [{"name": "y", "kind": "array", "dtype": "d" * 100, "data": []}],
        [{"name": "y", "kind": "array", "data": [[0] * 3000] * 2000}],
    ],
)
def test_predict_outputs_are_shape_checked(outputs):
    c = stub(lambda r: httpx.Response(200, json={"ok": True, "outputs": outputs, "elapsed_ms": 1}))
    fails(lambda: c.predict("a" * 64, rows=[[1]]), "onnx_sandbox_unavailable", 503)


def test_a_well_formed_prediction_passes_the_check():
    out = [{"name": "y", "kind": "array", "dtype": "float32", "data": [[1.0, None]]}]
    c = stub(lambda r: httpx.Response(200, json={"ok": True, "outputs": out, "elapsed_ms": 4}))
    assert c.predict("a" * 64, rows=[[1]]).get("y")["data"] == [[1.0, None]]


def test_predict_time_refusals_and_misconfiguration_are_coded():
    def reply(status, code, reason=""):
        return lambda r: httpx.Response(status, json={"ok": False, "code": code, "reason": reason})

    err = fails(
        lambda: stub(reply(422, "op_not_allowed", "Tile")).predict("a" * 64, rows=[[1]]),
        "onnx_op_not_allowed",
        422,
    )
    assert err.params == {"op": "Tile"}
    fails(
        lambda: stub(reply(503, "sandbox_misconfigured")).predict("a" * 64, rows=[[1]]),
        "onnx_sandbox_unavailable",
        503,
    )
    fails(
        lambda: stub(reply(200, "x")).verify(b"abc"),
        "onnx_sandbox_unavailable",
    )
    verdict = {"ok": False, "code": "io_too_big", "reason": ""}
    c = stub(lambda r: httpx.Response(200, json={**good_verdict(b"abc"), **verdict}))
    fails(lambda: c.load(b"abc"), "onnx_io_too_big", 422)


def test_one_user_cannot_hold_more_than_their_share_of_slots():
    import contextlib

    with client_mod.user_slot("u1"):
        err = fails(lambda: client_mod.user_slot("u1").__enter__(), "onnx_user_busy", 429)
        assert err.headers == {"Retry-After": "2"}
        with client_mod.user_slot("u2"):  # someone else is unaffected
            pass
    with contextlib.ExitStack() as stack:  # released when the first block ended
        stack.enter_context(client_mod.user_slot("u1"))


def test_a_slot_is_released_when_the_call_fails():
    with pytest.raises(RuntimeError), client_mod.user_slot("u3"):
        raise RuntimeError("boom")
    with client_mod.user_slot("u3"):
        pass


def test_model_quota_helper(monkeypatch):
    monkeypatch.setenv("PYCARET_ONNX_SANDBOX_MAX_MODELS_PER_USER", "2")
    get_settings.cache_clear()
    try:
        client_mod.ensure_model_quota(1)
        err = fails(lambda: client_mod.ensure_model_quota(2), "onnx_model_limit", 409)
        assert err.params == {"max": 2}
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
