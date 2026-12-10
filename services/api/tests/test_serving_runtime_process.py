"""The standalone serving runtime as a real process, with a tiny trained model.

Starts ``python -m pycaret_server.serving_runtime`` on a free port (manifest mode: no
database), waits for ``/readyz``, then calls it directly and through the API gateway's
``ServingTarget``.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

TOKEN = "runtime-test-token-0123456789"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def tiny_model(tmp_path_factory) -> Path:
    import cloudpickle
    import pandas as pd
    from sklearn.linear_model import LogisticRegression

    X = pd.DataFrame({"a": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0], "b": [1.0, 0.0, 1.0, 0.0, 1.0, 0.0]})
    y = [0, 0, 0, 1, 1, 1]
    model = LogisticRegression().fit(X, y)
    path = tmp_path_factory.mktemp("model") / "tiny.pkl"
    path.write_bytes(cloudpickle.dumps(model))
    return path


@pytest.fixture(scope="module")
def runtime(tiny_model, tmp_path_factory):
    d = tmp_path_factory.mktemp("rt")
    manifest = d / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "models": [
                    {"key": "tiny", "path": str(tiny_model)},
                    {
                        "key": "tiny-batched",
                        "path": str(tiny_model),
                        "batching": {"enabled": True, "max_rows": 64, "window_ms": 20},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    port = _free_port()
    env = dict(os.environ)
    env["PYCARET_SERVING_RUNTIME_TOKEN"] = TOKEN
    env["PYCARET_DATABASE_URL"] = f"sqlite:///{d / 'unused.db'}"
    env.setdefault("PYCARET_JWT_SECRET", "test-secret-only")
    proc = subprocess.Popen(  # noqa: S603 - fixed argv
        [
            sys.executable,
            "-m",
            "pycaret_server.serving_runtime",
            "--manifest",
            str(manifest),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--name",
            "test-rt",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 90
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            if httpx.get(f"{url}/readyz", timeout=2).status_code == 200:
                ready = True
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    if not ready:
        proc.kill()
        out = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
        pytest.fail(f"serving runtime did not become ready:\n{out[-4000:]}")
    yield url
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_probes_and_auth(runtime) -> None:
    assert httpx.get(f"{runtime}/healthz").json() == {"ok": True, "name": "test-rt"}
    ready = httpx.get(f"{runtime}/readyz").json()
    assert ready["ready"] is True and ready["models_loaded"] == 2
    r = httpx.post(f"{runtime}/v1/models/tiny/predict", json={"rows": [{"a": 1, "b": 0}]})
    assert r.status_code == 401
    assert httpx.get(f"{runtime}/metrics").status_code == 401


def test_predict_direct_and_gateway_contract(runtime, tiny_model) -> None:
    r = httpx.post(
        f"{runtime}/v1/models/tiny/predict",
        json={"rows": [{"a": 0.0, "b": 1.0}, {"a": 5.0, "b": 0.0, "noise": 1}]},
        headers=_auth(),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    preds = body["predictions"]
    assert [p["index"] for p in preds] == [0, 1]
    assert preds[0]["prediction"] == 0 and preds[1]["prediction"] == 1
    assert set(preds[0]["probabilities"]) == {"0", "1"}
    assert body["ignored_columns"] == ["noise"]
    assert body["input_columns"] == ["a", "b"]
    # The same contract as the in-process registry.
    from pycaret_server.serving import load_pipeline, score_rows

    local, _ = score_rows(load_pipeline(str(tiny_model)), [{"a": 0.0, "b": 1.0}, {"a": 5.0, "b": 0.0}])
    assert [p["prediction"] for p in local] == [p["prediction"] for p in preds]
    models = httpx.get(f"{runtime}/v1/models", headers=_auth()).json()["models"]
    assert {m["key"] for m in models} == {"tiny", "tiny-batched"}


def test_dynamic_batching_under_concurrency(runtime) -> None:
    from concurrent.futures import ThreadPoolExecutor

    def one(i: int) -> int:
        r = httpx.post(
            f"{runtime}/v1/models/tiny-batched/predict",
            json={"rows": [{"a": float(i % 6), "b": 0.0}]},
            headers=_auth(),
            timeout=30,
        )
        assert r.status_code == 200, r.text
        return r.json()["predictions"][0]["index"]

    with ThreadPoolExecutor(max_workers=8) as ex:
        idx = list(ex.map(one, range(24)))
    assert idx == [0] * 24
    text = httpx.get(f"{runtime}/metrics", headers=_auth()).text
    assert 'mymlflow_serving_batch_rows_count{model="tiny-batched"}' in text
    count_line = next(
        line for line in text.splitlines() if line.startswith('mymlflow_serving_batch_rows_count{model="tiny-batched"}')
    )
    sum_line = next(
        line for line in text.splitlines() if line.startswith('mymlflow_serving_batch_rows_sum{model="tiny-batched"}')
    )
    batches, rows = int(count_line.split()[-1]), float(sum_line.split()[-1])
    assert rows == 24 and batches <= 24


def test_schema_error_is_coded(runtime) -> None:
    r = httpx.post(f"{runtime}/v1/models/tiny/predict", json={"rows": [{"a": 1.0}]}, headers=_auth())
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "predict_missing_columns" and err["params"]["columns"] == ["b"]


def test_metrics_after_traffic(runtime) -> None:
    httpx.post(f"{runtime}/v1/models/tiny/predict", json={"rows": [{"a": 1.0, "b": 0.0}]}, headers=_auth())
    text = httpx.get(f"{runtime}/metrics", headers=_auth()).text
    assert 'mymlflow_serving_requests_total{model="tiny",status="ok"}' in text
    assert 'mymlflow_serving_request_duration_seconds_bucket{le="+Inf",model="tiny"}' in text or (
        'mymlflow_serving_request_duration_seconds_bucket{model="tiny",le="+Inf"}' in text
    )
    assert "mymlflow_serving_models_loaded 2" in text


def test_gateway_target_calls_the_runtime(runtime, tiny_model) -> None:
    from pycaret_server.serving_ops import gateway

    gateway.reset_client()
    t = gateway.ServingTarget(
        mode="dedicated",
        url=runtime,
        token=TOKEN,
        fallback=False,
        batching={"enabled": False, "max_rows": 256, "window_ms": 10},
        runtime_name="test-rt",
    )
    # Pool mode: the gateway names the model and its path; the runtime loads it lazily.
    preds, latency, ignored = t.predict("gw-model", str(tiny_model), [{"a": 5.0, "b": 0.0, "x": 1}])
    assert preds[0]["prediction"] == 1 and latency >= 0 and ignored == ["x"]
    assert t.input_columns("gw-model", str(tiny_model)) == ["a", "b"]
    assert gateway.stats["remote"] >= 1
    # A wrong token is "unavailable" (no fallback here: 503).
    from pycaret_server.errors import ApiError

    bad = gateway.ServingTarget(mode="dedicated", url=runtime, token="wrong", fallback=False)
    with pytest.raises(ApiError) as e:
        bad.predict("gw-model", str(tiny_model), [{"a": 1.0, "b": 0.0}])
    assert e.value.code == "serving_runtime_unavailable"
    gateway.reset_client()
