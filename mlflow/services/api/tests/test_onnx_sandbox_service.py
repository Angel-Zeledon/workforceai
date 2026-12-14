"""The ONNX sandbox service: auth, verdicts, store, limits, timeout kill (real child processes)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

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

from pycaret_server.onnx_sandbox import child as child_mod  # noqa: E402
from pycaret_server.onnx_sandbox.service import SandboxConfig, create_app  # noqa: E402

TOKEN = "s3cret-" + "x" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def raw(model) -> bytes:
    return model.SerializeToString()


@pytest.fixture
def cfg(tmp_path):
    return SandboxConfig(token=TOKEN, model_dir=tmp_path / "models", concurrency=2)


def test_production_defaults_are_small():
    c = SandboxConfig.from_env({"PYCARET_ONNX_SANDBOX_TOKEN": TOKEN})
    assert (c.concurrency, c.memory_mb) == (1, 1536)


@pytest.fixture
def client(cfg):
    return TestClient(create_app(cfg))


def external_model() -> bytes:
    return raw(
        make_model(
            [helper.make_node("Add", ["x", "ext"], ["y"])],
            [f32_input("x", [None, 2])],
            [f32_output("y", [None, 2])],
            [external_tensor("ext")],
        )
    )


def sleeper(tmp_path, seconds=60, pidfile=None) -> list[str]:
    script = tmp_path / "sleeper.py"
    script.write_text(
        "import os, sys, time\n"
        + (f"open({str(pidfile)!r}, 'w').write(str(os.getpid()))\n" if pidfile else "")
        + f"time.sleep({seconds})\n"
    )
    return [sys.executable, str(script)]


# ----------------------------------------------------------------------- auth
def test_the_service_refuses_to_start_without_a_real_token(tmp_path):
    with pytest.raises(ValueError):
        create_app(SandboxConfig(token="", model_dir=tmp_path))
    with pytest.raises(ValueError):
        create_app(SandboxConfig(token="short", model_dir=tmp_path))


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/verify"),
        ("post", "/load"),
        ("post", "/predict"),
        ("get", "/models/" + "a" * 64),
        ("delete", "/models/" + "a" * 64),
    ],
)
def test_every_route_but_healthz_needs_the_token(client, method, path):
    assert getattr(client, method)(path).status_code == 401
    wrong = {"Authorization": "Bearer nope"}
    assert getattr(client, method)(path, headers=wrong).status_code == 401
    other_scheme = {"Authorization": f"Basic {TOKEN}"}
    assert getattr(client, method)(path, headers=other_scheme).status_code == 401
    assert client.get("/healthz").status_code == 200


def test_healthz_says_nothing_but_ok(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_no_docs_or_openapi_are_exposed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# ---------------------------------------------------------------- verify/load
def test_verify_accepts_a_good_model_and_reports_its_signature(client, cfg):
    data = raw(linear_model())
    r = client.post("/verify", content=data, headers=AUTH)
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True
    assert body["hash"] == hashlib.sha256(data).hexdigest()
    sig = body["signature"]
    assert [i["name"] for i in sig["inputs"]] == ["x"]
    assert sig["inputs"][0]["shape"] == [None, 3]
    assert sig["outputs"][0]["name"] == "y"
    assert body["stats"]["nodes"] == 2
    assert not list(cfg.model_dir.glob("*.onnx")), "verify must not store anything"


def test_verify_returns_a_verdict_for_a_malicious_model(client, cfg):
    r = client.post("/verify", content=external_model(), headers=AUTH)
    assert r.status_code == 200
    assert r.json()["ok"] is False and r.json()["code"] == "external_data"
    r = client.post("/verify", content=b"hello", headers=AUTH)
    assert r.json()["code"] == "not_onnx"
    assert client.post("/verify", content=b"", headers=AUTH).status_code == 400


def test_load_stores_by_content_hash_and_refuses_bad_models(client, cfg):
    data = raw(linear_model())
    digest = hashlib.sha256(data).hexdigest()
    r = client.post("/load", content=data, headers=AUTH)
    assert r.json()["ok"] and r.json()["stored"] and r.json()["hash"] == digest
    assert (cfg.model_dir / f"{digest}.onnx").read_bytes() == data
    again = client.post("/load", content=data, headers=AUTH)
    assert again.json()["stored"] is True
    bad = client.post("/load", content=external_model(), headers=AUTH).json()
    assert bad["ok"] is False and bad["stored"] is False
    assert len(list(cfg.model_dir.glob("*.onnx"))) == 1
    info = client.get(f"/models/{digest}", headers=AUTH).json()
    assert info["signature"]["inputs"][0]["name"] == "x"


def test_upload_size_cap(cfg):
    cfg.max_upload_bytes = 1000
    c = TestClient(create_app(cfg))
    r = c.post("/verify", content=b"x" * 5000, headers=AUTH)
    assert r.status_code == 413 and r.json()["code"] == "too_large"


def test_store_caps(cfg):
    cfg.max_models = 1
    c = TestClient(create_app(cfg))
    assert c.post("/load", content=raw(linear_model()), headers=AUTH).json()["stored"]
    other = make_model(
        [helper.make_node("Identity", ["x"], ["y"])], [f32_input()], [f32_output("y", [None, 3])]
    )
    r = c.post("/load", content=raw(other), headers=AUTH)
    assert r.status_code == 507 and r.json()["code"] == "store_full"


def test_delete_removes_the_model(client, cfg):
    digest = client.post("/load", content=raw(linear_model()), headers=AUTH).json()["hash"]
    assert client.delete(f"/models/{digest}", headers=AUTH).json()["deleted"] is True
    assert client.get(f"/models/{digest}", headers=AUTH).status_code == 404
    assert not list(cfg.model_dir.iterdir())


# -------------------------------------------------------------------- predict
def loaded(client) -> str:
    return client.post("/load", content=raw(linear_model()), headers=AUTH).json()["hash"]


def test_predict_runs_the_stored_model(client):
    digest = loaded(client)
    r = client.post(
        "/predict", json={"hash": digest, "rows": [[1, 2, 3], [0, 0, 0]]}, headers=AUTH
    )
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True
    assert body["outputs"][0]["name"] == "y"
    assert body["outputs"][0]["data"] == [[4.5, 4.5], [0.5, -0.5]]
    named = client.post(
        "/predict", json={"hash": digest, "inputs": {"x": [[1, 1, 1]]}}, headers=AUTH
    ).json()
    assert named["outputs"][0]["data"] == [[2.5, 1.5]]


def test_predict_answers_nan_as_null(client):
    digest = loaded(client)
    r = client.post("/predict", json={"hash": digest, "rows": [[None, 1, 1]]}, headers=AUTH)
    assert r.json()["outputs"][0]["data"] == [[None, None]]


@pytest.mark.parametrize(
    "payload",
    [
        {"rows": [[1, 2]]},  # wrong width
        {"rows": [[1, 2, 3, 4]]},
        {"rows": [1, 2, 3]},  # wrong rank
        {"rows": [["a", "b", "c"]]},  # not numbers
        {"inputs": {"nope": [[1, 2, 3]]}},
        {},
    ],
)
def test_predict_rejects_input_that_does_not_fit(client, payload):
    digest = loaded(client)
    r = client.post("/predict", json={"hash": digest, **payload}, headers=AUTH)
    assert r.status_code == 422 and r.json()["code"] == "bad_input"


def test_predict_row_cap(cfg):
    cfg.child_limits["max_rows"] = 2
    c = TestClient(create_app(cfg))
    digest = loaded(c)
    r = c.post("/predict", json={"hash": digest, "rows": [[1, 1, 1]] * 3}, headers=AUTH)
    assert r.status_code == 422 and r.json()["code"] == "too_many_rows"


def test_predict_unknown_or_malformed_hash(client):
    for h in ("a" * 64, "../../etc/passwd", "short"):
        r = client.post("/predict", json={"hash": h, "rows": [[1, 2, 3]]}, headers=AUTH)
        assert r.status_code == 404 and r.json()["code"] == "model_not_found"
    assert client.post("/predict", content=b"{", headers=AUTH).status_code == 400
    assert client.post("/predict", json=[1], headers=AUTH).status_code == 400


def test_predict_body_cap(cfg):
    cfg.max_predict_body_bytes = 100
    c = TestClient(create_app(cfg))
    r = c.post("/predict", json={"hash": "a" * 64, "rows": [[1.5] * 200]}, headers=AUTH)
    assert r.status_code == 413


# ---------------------------------------------------------- limits and killing
@pytest.mark.skipif(os.name != "posix", reason="process kill checks are POSIX only")
def test_a_predict_that_overruns_is_killed_and_answers_504(client, cfg, tmp_path):
    digest = loaded(client)
    pidfile = tmp_path / "pid"
    cfg.child_command = sleeper(tmp_path, 60, pidfile)
    cfg.predict_timeout_seconds = 1.5
    t0 = time.monotonic()
    r = client.post("/predict", json={"hash": digest, "rows": [[1, 2, 3]]}, headers=AUTH)
    assert r.status_code == 504 and r.json()["code"] == "timeout"
    assert time.monotonic() - t0 < 10
    pid = int(pidfile.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert client.get("/healthz").status_code == 200


def test_a_verify_that_overruns_is_a_refusal_not_an_outage(client, cfg, tmp_path):
    cfg.child_command = sleeper(tmp_path, 60)
    cfg.verify_timeout_seconds = 1.0
    r = client.post("/verify", content=raw(linear_model()), headers=AUTH)
    assert r.status_code == 200
    assert r.json()["ok"] is False and r.json()["code"] == "limits_exceeded"


def test_a_child_that_dies_without_answering_is_reported_as_over_limits(client, cfg, tmp_path):
    digest = loaded(client)
    script = tmp_path / "die.py"
    script.write_text("import os\nos._exit(137)\n")
    cfg.child_command = [sys.executable, str(script)]
    r = client.post("/predict", json={"hash": digest, "rows": [[1, 2, 3]]}, headers=AUTH)
    assert r.status_code == 422 and r.json()["code"] == "limits_exceeded"


@pytest.mark.skipif(os.name != "posix", reason="RLIMIT_AS is POSIX only")
def test_a_tiny_memory_limit_makes_the_child_fail_cleanly_and_the_service_survives(client, cfg):
    cfg.memory_mb = 64
    r = client.post("/verify", content=raw(linear_model()), headers=AUTH)
    assert r.status_code == 200 and r.json()["ok"] is False
    cfg.memory_mb = 2048
    assert client.post("/verify", content=raw(linear_model()), headers=AUTH).json()["ok"]


def test_global_concurrency_is_small_and_extra_requests_get_busy(cfg, tmp_path):
    cfg.concurrency = 1
    cfg.queue_wait_seconds = 0.3
    cfg.child_command = sleeper(tmp_path, 60)
    cfg.verify_timeout_seconds = 3.0
    app = create_app(cfg)
    results: list[dict] = []

    def slow() -> None:
        results.append(
            TestClient(app).post("/verify", content=raw(linear_model()), headers=AUTH).json()
        )

    t = threading.Thread(target=slow)
    t.start()
    time.sleep(0.8)
    r = TestClient(app).post("/verify", content=raw(linear_model()), headers=AUTH)
    assert r.status_code == 503 and r.json()["code"] == "busy"
    assert r.headers.get("retry-after")
    t.join(timeout=20)
    assert results and results[0]["code"] == "limits_exceeded"


@pytest.mark.skipif(os.name != "posix", reason="temp dir listing is POSIX only")
def test_nothing_survives_in_tmp_after_requests(client):
    def mine() -> set[str]:
        return {p for p in os.listdir(tempfile.gettempdir()) if p.startswith("onnx-")}

    before = mine()
    client.post("/verify", content=raw(linear_model()), headers=AUTH)
    client.post("/verify", content=external_model(), headers=AUTH)
    assert mine() <= before


# ------------------------------------------------------------- review fixes
def test_store_quota_counts_every_file_not_only_models(cfg):
    data = raw(linear_model())
    cfg.max_store_bytes = len(data) + 5  # the model alone would fit; with its .json it does not
    c = TestClient(create_app(cfg))
    r = c.post("/load", content=data, headers=AUTH)
    assert r.status_code == 507 and r.json()["code"] == "store_full"
    assert not list(cfg.model_dir.iterdir())


def test_an_oversized_signature_is_refused(cfg):
    cfg.max_signature_bytes = 10
    c = TestClient(create_app(cfg))
    body = c.post("/load", content=raw(linear_model()), headers=AUTH).json()
    assert body["ok"] is False and body["code"] == "io_too_big" and body["stored"] is False


def test_a_model_with_a_huge_input_name_is_refused(client):
    name = "n" * 5000
    m = make_model(
        [helper.make_node("Identity", [name], ["y"])], [f32_input(name)], [f32_output()]
    )
    assert client.post("/verify", content=raw(m), headers=AUTH).json()["code"] == "io_too_big"


def test_predict_checks_the_stored_file_against_its_hash(client, cfg):
    digest = loaded(client)
    (cfg.model_dir / f"{digest}.onnx").write_bytes(raw(linear_model()) + b"tampered")
    r = client.post("/predict", json={"hash": digest, "rows": [[1, 2, 3]]}, headers=AUTH)
    assert r.status_code == 500 and r.json()["code"] == "store_corrupt"


def test_the_child_gets_a_copy_not_a_path_into_the_model_volume(client, cfg, tmp_path):
    digest = loaded(client)
    script = tmp_path / "spy.py"
    out = tmp_path / "argv.txt"
    script.write_text(
        f"import sys\nopen({str(out)!r}, 'w').write(sys.argv[2])\nprint('{{}}')\n"
    )
    cfg.child_command = [sys.executable, str(script)]
    client.post("/predict", json={"hash": digest, "rows": [[1, 2, 3]]}, headers=AUTH)
    seen = out.read_text()
    assert str(cfg.model_dir) not in seen and seen.endswith("model.onnx")


def test_a_child_that_floods_stdout_is_cut_off(client, cfg, tmp_path):
    digest = loaded(client)
    script = tmp_path / "flood.py"
    script.write_text("import sys\nfor _ in range(2000):\n    sys.stdout.write('x' * 65536)\n")
    cfg.child_command = [sys.executable, str(script)]
    cfg.max_child_output_bytes = 1_000_000
    t0 = time.monotonic()
    r = client.post("/predict", json={"hash": digest, "rows": [[1, 2, 3]]}, headers=AUTH)
    assert r.status_code == 422 and r.json()["code"] == "limits_exceeded"
    assert time.monotonic() - t0 < 15


def test_deeply_nested_json_is_a_400_not_a_500(client):
    body = b"[" * 200_000 + b"]" * 200_000
    r = client.post("/predict", content=body, headers=AUTH)
    assert r.status_code == 400


def test_extra_requests_are_turned_away_before_their_body_is_read(cfg, tmp_path):
    cfg.concurrency = 1
    cfg.queue_depth = 0
    cfg.child_command = sleeper(tmp_path, 60)
    cfg.verify_timeout_seconds = 3.0
    app = create_app(cfg)
    t = threading.Thread(
        target=lambda: TestClient(app).post("/verify", content=raw(linear_model()), headers=AUTH)
    )
    t.start()
    time.sleep(0.8)
    t0 = time.monotonic()
    r = TestClient(app).post("/verify", content=raw(linear_model()), headers=AUTH)
    assert r.status_code == 503 and r.json()["code"] == "busy"
    assert time.monotonic() - t0 < cfg.queue_wait_seconds  # no waiting in line
    t.join(timeout=20)


@pytest.mark.skipif(os.name != "posix", reason="RLIMIT_AS is POSIX only")
def test_a_child_that_cannot_get_its_limits_answers_misconfigured(client, cfg, tmp_path):
    wrapper = tmp_path / "wrap.py"
    wrapper.write_text(
        "import resource, runpy, sys\n"
        "resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))\n"
        "sys.argv = sys.argv[1:]\n"
        f"runpy.run_path({str(Path(child_mod.__file__))!r}, run_name='__main__')\n"
    )
    cfg.child_command = [sys.executable, str(wrapper), "child"]
    cfg.memory_mb = 4096  # above the hard limit the wrapper left: setrlimit must fail
    r = client.post("/verify", content=raw(linear_model()), headers=AUTH)
    assert r.status_code == 503 and r.json()["code"] == "sandbox_misconfigured"


@pytest.mark.skipif(sys.platform != "linux", reason="prctl is Linux only")
def test_harden_process_makes_the_service_non_dumpable():
    code = (
        "import ctypes\n"
        "from pycaret_server.onnx_sandbox.service import harden_process\n"
        "ok = harden_process()\n"
        "print(ok, ctypes.CDLL(None).prctl(3, 0, 0, 0, 0))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["True", "0"]
