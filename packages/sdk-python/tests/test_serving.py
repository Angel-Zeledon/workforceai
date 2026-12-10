"""Serving platform: runtimes, rollouts, async, streams, load tests (mocked HTTP)."""

from __future__ import annotations

import hashlib
import hmac
import itertools
import json
import threading

import httpx
import pytest
import respx

from mlflow_es import Client, Serving, WaitTimeoutError, verify_callback_signature
from mlflow_es.resources import latency_summary

BASE = "https://api.test"
API = f"{BASE}/api/v1"


@pytest.fixture
def client() -> Client:
    c = Client(BASE, api_key="pck_test")
    c._http.sleep = lambda s: None
    return c


def _body(route: respx.Route, index: int = -1) -> dict:
    return json.loads(route.calls[index].request.content)


def test_client_exposes_serving(client):
    assert isinstance(client.serving, Serving)


# ------------------------------------------------------------ deployment config


@respx.mock
def test_get_and_set_serving_send_only_given_fields(client):
    respx.get(f"{API}/deployments/d1/serving").mock(
        return_value=httpx.Response(
            200,
            json={
                "deployment_id": "d1",
                "config": {"mode": "in_process"},
                "slo": {"state": "off"},
                "rollout": None,
            },
        )
    )
    put = respx.put(f"{API}/deployments/d1/serving").mock(
        return_value=httpx.Response(200, json={"deployment_id": "d1", "config": {}})
    )
    assert client.serving.get_serving("d1")["config"]["mode"] == "in_process"
    client.serving.set_serving(
        "d1", mode="dedicated", runtime_id="rt1", slo={"p95_ms": 300, "error_rate": 0.01}
    )
    assert _body(put) == {
        "mode": "dedicated",
        "runtime_id": "rt1",
        "slo": {"p95_ms": 300, "error_rate": 0.01},
    }
    client.serving.set_serving("d1", fallback_in_process=False)
    assert _body(put) == {"fallback_in_process": False}


# ------------------------------------------------------------ runtimes


@respx.mock
def test_runtime_crud_health_and_manifests(client):
    listing = {
        "items": [{"id": "rt1", "name": "default", "status": "ready"}],
        "launcher": "external",
        "limits": {"max_serving_runtimes": 1, "gpu_allowed": False},
    }
    respx.get(f"{API}/workspaces/w1/serving-runtimes").mock(
        return_value=httpx.Response(200, json=listing)
    )
    create = respx.post(f"{API}/workspaces/w1/serving-runtimes").mock(
        return_value=httpx.Response(201, json={"id": "rt2", "name": "gpu"})
    )
    patch = respx.patch(f"{API}/serving-runtimes/rt2").mock(
        return_value=httpx.Response(200, json={"id": "rt2", "max_replicas": 4})
    )
    delete = respx.delete(f"{API}/serving-runtimes/rt2").mock(return_value=httpx.Response(204))
    respx.get(f"{API}/serving-runtimes/rt1/health").mock(
        return_value=httpx.Response(
            200, json={"status": "ready", "ready": True, "models_loaded": 2}
        )
    )
    manifests = respx.get(f"{API}/serving-runtimes/rt1/manifests").mock(
        return_value=httpx.Response(200, text="apiVersion: apps/v1\nkind: Deployment\n")
    )

    out = client.serving.list_runtimes("w1")
    assert out["launcher"] == "external" and out["items"][0]["id"] == "rt1"
    client.serving.create_runtime("w1", "gpu", gpu=True, max_replicas=2)
    assert _body(create) == {"name": "gpu", "gpu": True, "max_replicas": 2}
    assert client.serving.update_runtime("rt2", max_replicas=4)["max_replicas"] == 4
    assert _body(patch) == {"max_replicas": 4}
    assert client.serving.delete_runtime("rt2") is None and delete.called
    assert client.serving.runtime_health("rt1")["models_loaded"] == 2
    text = client.serving.runtime_manifests("rt1", format="compose")
    assert text.startswith("apiVersion")
    assert manifests.calls.last.request.url.params["format"] == "compose"
    with pytest.raises(ValueError):
        client.serving.runtime_manifests("rt1", format="helm")


# ------------------------------------------------------------ rollouts


@respx.mock
def test_rollout_start_list_and_actions(client):
    start = respx.post(f"{API}/deployments/d1/rollouts").mock(
        return_value=httpx.Response(201, json={"id": "ro1", "state": "running"})
    )
    respx.get(f"{API}/deployments/d1/rollouts").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "ro1", "state": "running"}]})
    )
    pause = respx.post(f"{API}/rollouts/ro1/pause").mock(
        return_value=httpx.Response(200, json={"id": "ro1", "state": "paused"})
    )

    ro = client.serving.start_rollout(
        "d1", "ch1", steps=[10, 25, 50], step_seconds=600, guard={"max_error_rate": 0.02}
    )
    assert ro["state"] == "running"
    assert _body(start) == {
        "challenger_id": "ch1",
        "strategy": "canary",
        "steps": [10, 25, 50],
        "step_seconds": 600,
        "guard": {"max_error_rate": 0.02},
    }
    client.serving.start_rollout("d1", "ch1", strategy="blue_green")
    assert _body(start) == {"challenger_id": "ch1", "strategy": "blue_green"}
    assert [r["id"] for r in client.serving.list_rollouts("d1")] == ["ro1"]
    assert client.serving.rollout_action("ro1", "pause")["state"] == "paused"
    assert pause.called
    with pytest.raises(ValueError):
        client.serving.rollout_action("ro1", "promote")
    with pytest.raises(ValueError):
        client.serving.start_rollout("d1", "ch1", strategy="linear")


# ------------------------------------------------------------ async predictions


@respx.mock
def test_predict_async_and_wait(client):
    send = respx.post(f"{API}/deployments/churn/predict-async").mock(
        return_value=httpx.Response(
            202,
            json={
                "id": "a1",
                "status": "queued",
                "status_url": "/api/v1/async-predictions/a1",
                "callback_secret": "s3cret",
            },
        )
    )
    respx.get(f"{API}/async-predictions/a1").mock(
        side_effect=[
            httpx.Response(200, json={"id": "a1", "status": "queued"}),
            httpx.Response(200, json={"id": "a1", "status": "running"}),
            httpx.Response(
                200,
                json={"id": "a1", "status": "succeeded", "result": {"predictions": [1]}},
            ),
        ]
    )
    queued = client.serving.predict_async(
        "churn", {"tenure": 3}, callback_url="https://hooks.example.com/x"
    )
    assert queued["callback_secret"] == "s3cret"
    assert _body(send) == {
        "rows": [{"tenure": 3}],
        "callback_url": "https://hooks.example.com/x",
    }
    done = client.serving.wait_async_prediction("a1", timeout=60)
    assert done["status"] == "succeeded" and done["result"]["predictions"] == [1]


@respx.mock
def test_wait_async_returns_failed_and_times_out(client):
    respx.get(f"{API}/async-predictions/bad").mock(
        return_value=httpx.Response(
            200, json={"id": "bad", "status": "failed", "error": {"code": "x", "message": "y"}}
        )
    )
    assert client.serving.wait_async_prediction("bad")["error"]["code"] == "x"
    respx.get(f"{API}/async-predictions/slow").mock(
        return_value=httpx.Response(200, json={"id": "slow", "status": "queued"})
    )
    with pytest.raises(WaitTimeoutError):
        client.serving.wait_async_prediction("slow", timeout=0)


@respx.mock
def test_list_async_predictions(client):
    respx.get(f"{API}/deployments/d1/async-predictions").mock(
        return_value=httpx.Response(200, json={"items": [{"id": "a1"}, {"id": "a2"}]})
    )
    assert [p["id"] for p in client.serving.list_async_predictions("d1")] == ["a1", "a2"]


def test_verify_callback_signature():
    body = b'{"id":"a1","status":"succeeded"}'
    good = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert verify_callback_signature("s3cret", body, good)
    assert Serving.verify_callback_signature("s3cret", body, good)
    assert not verify_callback_signature("other", body, good)
    assert not verify_callback_signature("s3cret", body + b" ", good)
    assert not verify_callback_signature("s3cret", body, good.removeprefix("sha256="))
    assert not verify_callback_signature("s3cret", body, None)
    assert not verify_callback_signature("", body, good)


# ------------------------------------------------------------ stream consumers


@respx.mock
def test_stream_consumer_lifecycle(client):
    respx.get(f"{API}/deployments/d1/stream-consumers").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [{"id": "sc1", "kind": "platform", "state": "stopped"}],
                "limits": {"max_stream_consumers": 2},
                "platform_available": True,
                "kafka_available": False,
            },
        )
    )
    create = respx.post(f"{API}/deployments/d1/stream-consumers").mock(
        return_value=httpx.Response(201, json={"id": "sc2", "kind": "redis_streams"})
    )
    patch = respx.patch(f"{API}/stream-consumers/sc2").mock(
        return_value=httpx.Response(200, json={"id": "sc2", "max_batch": 50})
    )
    start = respx.post(f"{API}/stream-consumers/sc2/start").mock(
        return_value=httpx.Response(200, json={"id": "sc2", "state": "running"})
    )
    stop = respx.post(f"{API}/stream-consumers/sc2/stop").mock(
        return_value=httpx.Response(200, json={"id": "sc2", "state": "stopped"})
    )
    respx.get(f"{API}/stream-consumers/sc2").mock(
        return_value=httpx.Response(200, json={"id": "sc2", "processed_messages": 7})
    )
    delete = respx.delete(f"{API}/stream-consumers/sc2").mock(return_value=httpx.Response(204))

    listing = client.serving.list_stream_consumers("d1")
    assert listing["platform_available"] and not listing["kafka_available"]
    client.serving.create_stream_consumer(
        "d1",
        name="orders",
        kind="redis_streams",
        input="orders-in",
        output="orders-out",
        url="redis://cache.example.com:6379/0",
    )
    assert _body(create) == {
        "name": "orders",
        "kind": "redis_streams",
        "input": "orders-in",
        "output": "orders-out",
        "url": "redis://cache.example.com:6379/0",
    }
    client.serving.update_stream_consumer("sc2", max_batch=50)
    assert _body(patch) == {"max_batch": 50}
    assert client.serving.start_stream_consumer("sc2")["state"] == "running"
    assert client.serving.stop_stream_consumer("sc2")["state"] == "stopped"
    assert start.called and stop.called
    assert client.serving.get_stream_consumer("sc2")["processed_messages"] == 7
    client.serving.delete_stream_consumer("sc2")
    assert delete.called
    with pytest.raises(ValueError):
        client.serving.create_stream_consumer("d1", name="x", kind="sqs", input="q")


# ------------------------------------------------------------ load tests


@respx.mock
def test_server_load_test(client):
    route = respx.post(f"{API}/deployments/d1/load-test").mock(
        return_value=httpx.Response(
            200,
            json={
                "requests": 50,
                "ok": 50,
                "errors": 0,
                "rps": 120.0,
                "latency_ms": {"p95": 12.0},
                "backend": "in_process",
            },
        )
    )
    out = client.serving.server_load_test("d1", requests=50, concurrency=5)
    assert out["backend"] == "in_process"
    assert _body(route) == {"requests": 50, "concurrency": 5}
    client.serving.server_load_test("d1", requests=10, concurrency=2, rows=[{"a": 1}])
    assert _body(route)["rows"] == [{"a": 1}]


def test_latency_summary_nearest_rank():
    s = latency_summary([float(v) for v in range(100, 0, -1)])
    assert s == {"min": 1.0, "mean": 50.5, "p50": 50.0, "p95": 95.0, "p99": 99.0, "max": 100.0}
    assert latency_summary([7.0]) == {
        "min": 7.0,
        "mean": 7.0,
        "p50": 7.0,
        "p95": 7.0,
        "p99": 7.0,
        "max": 7.0,
    }
    assert latency_summary([])["p95"] is None


@respx.mock
def test_client_side_load_test_counts_and_auth(client):
    lock = threading.Lock()
    counter = itertools.count()

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "pck_test"
        assert json.loads(request.content) == {"rows": [{"tenure": 3}]}
        with lock:
            n = next(counter)
        if n % 5 == 4:
            return httpx.Response(500, json={"detail": "boom"})
        return httpx.Response(200, json={"predictions": [{"prediction": 1}]})

    route = respx.post(f"{API}/deployments/churn/predict").mock(side_effect=answer)
    out = client.serving.load_test("churn", {"tenure": 3}, requests=20, concurrency=4)
    assert route.call_count == 20
    assert out["requests"] == 20 and out["ok"] == 16 and out["errors"] == 4
    assert out["concurrency"] == 4
    assert out["error_samples"] == ["HTTP 500"]
    lat = out["latency_ms"]
    assert lat["min"] <= lat["p50"] <= lat["p95"] <= lat["p99"] <= lat["max"]
    assert out["rps"] is None or out["rps"] > 0


@respx.mock
def test_client_side_load_test_records_connection_errors(client):
    respx.post(f"{API}/deployments/down/predict").mock(
        side_effect=httpx.ConnectError("refused")
    )
    out = client.serving.load_test("down", [{"a": 1}], requests=3, concurrency=10)
    assert out["ok"] == 0 and out["errors"] == 3 and out["concurrency"] == 3
    assert out["latency_ms"]["p50"] is None
    assert out["error_samples"] == ["ConnectError: refused"]


def test_client_side_load_test_validates_arguments(client):
    with pytest.raises(ValueError):
        client.serving.load_test("x", {"a": 1}, requests=0)
    with pytest.raises(ValueError):
        client.serving.load_test("x", {"a": 1}, concurrency=0)
