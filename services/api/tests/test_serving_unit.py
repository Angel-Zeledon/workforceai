"""Model serving building blocks without the API: runtime, batching, SLO math, manifests."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time

import pytest
import yaml

# ----------------------------------------------------------------- metrics


def test_metrics_render_counters_gauges_and_histograms() -> None:
    from pycaret_server.serving_runtime.metrics import Metrics

    m = Metrics()
    m.describe("reqs_total", "counter", "Requests.")
    m.describe("inflight", "gauge", "In flight.")
    m.describe("lat_seconds", "histogram", "Latency.", buckets=(0.1, 1.0))
    m.inc("reqs_total", {"model": 'a"b\\c\nd'})
    m.inc("reqs_total", {"model": 'a"b\\c\nd'}, 2)
    m.set("inflight", 3)
    for v in (0.05, 0.5, 5.0):
        m.observe("lat_seconds", v, {"model": "x"})
    text = m.render()
    assert "# TYPE reqs_total counter" in text
    assert 'reqs_total{model="a\\"b\\\\c\\nd"} 3' in text
    assert "inflight 3" in text
    # Cumulative buckets, +Inf, sum and count.
    assert 'lat_seconds_bucket{model="x",le="0.1"} 1' in text
    assert 'lat_seconds_bucket{model="x",le="1"} 2' in text
    assert 'lat_seconds_bucket{model="x",le="+Inf"} 3' in text
    assert 'lat_seconds_count{model="x"} 3' in text
    assert m.value("reqs_total", {"model": 'a"b\\c\nd'}) == 3
    assert m.histogram_count("lat_seconds", {"model": "x"}) == 3


def test_runtime_metrics_declares_the_serving_series() -> None:
    from pycaret_server.serving_runtime.metrics import runtime_metrics

    text = runtime_metrics().render()
    for name in (
        "mymlflow_serving_requests_total",
        "mymlflow_serving_errors_total",
        "mymlflow_serving_request_duration_seconds",
        "mymlflow_serving_batch_rows",
        "mymlflow_serving_models_loaded",
    ):
        assert f"# TYPE {name}" in text


# ----------------------------------------------------------------- batcher


def test_batcher_merges_concurrent_requests_and_splits_answers() -> None:
    from pycaret_server.serving_runtime.batcher import DynamicBatcher

    calls: list[int] = []

    def score(rows):
        calls.append(len(rows))
        return [{"index": i, "prediction": r["x"] * 10} for i, r in enumerate(rows)]

    sizes: list[int] = []
    b = DynamicBatcher(score, max_rows=100, window_ms=80, on_batch=sizes.append)
    out: dict[int, list] = {}

    def one(i: int) -> None:
        out[i] = b.submit([{"x": i}, {"x": i + 100}], timeout=10)

    threads = [threading.Thread(target=one, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    b.close()
    assert sum(calls) == 10
    assert len(calls) < 5, "concurrent requests were not batched"
    for i in range(5):
        assert [p["prediction"] for p in out[i]] == [i * 10, (i + 100) * 10]
        assert [p["index"] for p in out[i]] == [0, 1]
    assert sum(sizes) == 10


def test_batcher_respects_max_rows_and_isolates_a_bad_request() -> None:
    from pycaret_server.serving_runtime.batcher import DynamicBatcher

    calls: list[int] = []

    def score(rows):
        calls.append(len(rows))
        if any(r.get("bad") for r in rows):
            raise ValueError("bad row")
        return [{"index": i, "prediction": 1} for i, _ in enumerate(rows)]

    b = DynamicBatcher(score, max_rows=3, window_ms=60)
    results: dict[str, object] = {}

    def run(name: str, rows) -> None:
        try:
            results[name] = b.submit(rows, timeout=10)
        except Exception as exc:  # noqa: BLE001
            results[name] = exc

    ts = [
        threading.Thread(target=run, args=("good", [{"x": 1}, {"x": 2}])),
        threading.Thread(target=run, args=("bad", [{"bad": True}])),
        threading.Thread(target=run, args=("big", [{"x": 1}] * 3)),
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    b.close()
    assert isinstance(results["bad"], ValueError)
    assert len(results["good"]) == 2  # type: ignore[arg-type]
    assert len(results["big"]) == 3  # type: ignore[arg-type]
    assert max(calls) <= 3


# ----------------------------------------------------------------- model store


class _Echo:
    def __init__(self, path: str) -> None:
        self.path = path

    def predict_rows(self, rows):
        if any("boom" in r for r in rows):
            from pycaret.core.errors import PredictSchemaError

            raise PredictSchemaError("missing x", code="predict_missing_columns", columns=["x"])
        return [{"index": i, "prediction": f"{self.path}:{r.get('x')}"} for i, r in enumerate(rows)]

    def input_columns(self):
        return ["x"]


@pytest.fixture
def echo_flavor():
    from pycaret_server.serving_runtime import models

    loads: list[str] = []

    def loader(path: str):
        if path.startswith("missing"):
            raise FileNotFoundError(path)
        loads.append(path)
        return _Echo(path)

    models.register_loader("echo-test", loader)
    yield loads
    models._LOADERS.pop("echo-test", None)


def test_model_store_lru_expected_and_swaps(echo_flavor) -> None:
    from pycaret_server.serving_runtime.models import Batching, ModelStore, ModelUnknown

    changes: list[int] = []
    s = ModelStore(2, on_change=changes.append)
    s.expected = {"a"}
    assert not s.ready()
    s.get("a", "p1", flavor="echo-test")
    assert s.ready()
    s.get("b", "p2", flavor="echo-test")
    s.get("c", "p3", flavor="echo-test")
    # "a" is expected (warm): the lazy "b" goes instead.
    assert sorted(s.keys()) == ["a", "c"]
    with pytest.raises(ModelUnknown):
        s.get("b")
    # Same path: cached; new path: swapped (a promotion).
    s.get("a", "p1", flavor="echo-test")
    assert echo_flavor.count("p1") == 1
    e = s.get("a", "p1b", flavor="echo-test")
    assert s.predict(e, [{"x": 1}])[0]["prediction"] == "p1b:1"
    # Batching on: answers still come back per request.
    e = s.get("a", batching=Batching(enabled=True, max_rows=10, window_ms=5))
    assert e.batcher is not None
    assert s.predict(e, [{"x": 2}])[0]["prediction"] == "p1b:2"
    with pytest.raises(FileNotFoundError):
        s.get("d", "missing-file", flavor="echo-test")
    assert "d" in s.load_errors
    assert s.unload("a") and "a" not in s.expected
    assert changes, "the loaded-model gauge was never updated"
    snap = s.snapshot()
    assert {x["key"] for x in snap} == {"c"}


def test_batching_from_dict_clamps() -> None:
    from pycaret_server.serving_runtime.models import Batching

    assert Batching.from_dict(None) == Batching()
    b = Batching.from_dict({"enabled": True, "max_rows": 10**9, "window_ms": -5})
    assert b.enabled and b.max_rows == 10_000 and b.window_ms == 0
    assert Batching.from_dict({"max_rows": "x"}) == Batching()


# ----------------------------------------------------------------- runtime app (in process)


@pytest.fixture
def runtime_client(echo_flavor):
    from fastapi.testclient import TestClient

    from pycaret_server.serving_runtime.app import RuntimeState, create_runtime_app

    state = RuntimeState(token="t0k3n", max_models=5, name="unit")
    state.store.expected = {"m"}
    with TestClient(create_runtime_app(state)) as c:
        yield c, state


def test_runtime_app_auth_probes_predict_and_metrics(runtime_client) -> None:
    c, state = runtime_client
    auth = {"Authorization": "Bearer t0k3n"}
    assert c.get("/healthz").json()["ok"] is True
    assert c.get("/readyz").status_code == 503
    assert c.post("/v1/predict", json={"model": "m", "rows": [{"x": 1}]}).status_code == 401
    assert (
        c.post(
            "/v1/predict", json={"model": "m", "rows": [{"x": 1}]}, headers={"Authorization": "Bearer nope"}
        ).status_code
        == 401
    )
    state.store.get("m", "path-m", flavor="echo-test")
    assert c.get("/readyz").status_code == 200
    r = c.post("/v1/predict", json={"model": "m", "rows": [{"x": 1, "extra": 2}]}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["predictions"][0]["prediction"] == "path-m:1"
    assert body["ignored_columns"] == ["extra"] and body["input_columns"] == ["x"]
    # Unknown key without a path: 404 coded.
    r = c.post("/v1/predict", json={"model": "nope", "rows": [{"x": 1}]}, headers=auth)
    assert r.status_code == 404 and r.json()["error"]["code"] == "model_unknown"
    # Engine schema errors keep their code and params.
    r = c.post("/v1/models/m/predict", json={"rows": [{"boom": 1}]}, headers=auth)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "predict_missing_columns" and err["params"]["columns"] == ["x"]
    # Bad body.
    assert c.post("/v1/predict", json={"rows": []}, headers=auth).status_code == 400
    # Metrics need the token unless opened.
    assert c.get("/metrics").status_code == 401
    text = c.get("/metrics", headers=auth).text
    assert 'mymlflow_serving_requests_total{model="m",status="ok"} 1' in text
    assert 'mymlflow_serving_errors_total{code="predict_missing_columns",model="m"} 1' in text or (
        "predict_missing_columns" in text
    )
    assert c.get("/v1/models", headers=auth).json()["models"][0]["key"] == "m"
    assert c.delete("/v1/models/m", headers=auth).json()["unloaded"] is True


def test_runtime_without_token_refuses_everything(echo_flavor) -> None:
    from fastapi.testclient import TestClient

    from pycaret_server.serving_runtime.app import RuntimeState, create_runtime_app

    with TestClient(create_runtime_app(RuntimeState(token=None))) as c:
        r = c.post("/v1/predict", json={"model": "m", "rows": [{"x": 1}]}, headers={"Authorization": "Bearer "})
        assert r.status_code == 401


def test_runner_refuses_to_start_without_a_token(monkeypatch, tmp_path) -> None:
    from pycaret_server.serving_runtime import runner

    monkeypatch.delenv("PYCARET_SERVING_RUNTIME_TOKEN", raising=False)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    manifest = tmp_path / "m.json"
    manifest.write_text('{"models": []}', encoding="utf-8")
    assert runner.main(["--manifest", str(manifest)]) == 2


def test_manifest_specs_validation(tmp_path) -> None:
    from pycaret_server.serving_runtime.runner import manifest_specs

    p = tmp_path / "m.json"
    p.write_text('{"models": [{"key": "a", "path": "/x.pkl"}]}', encoding="utf-8")
    assert manifest_specs(p)[0]["key"] == "a"
    p.write_text('{"models": [{"key": "a"}]}', encoding="utf-8")
    with pytest.raises(ValueError):
        manifest_specs(p)


# ----------------------------------------------------------------- SLO / rollout math


def test_percentile_and_slo_evaluation() -> None:
    from pycaret_server.serving_ops import slo

    assert slo.percentile([], 0.5) is None
    vals = [float(i) for i in range(1, 101)]
    assert slo.percentile(vals, 0.5) == 50.0
    assert slo.percentile(vals, 0.95) == 95.0
    assert slo.percentile(vals, 0.99) == 99.0
    stats = {"requests": 100, "p95_ms": 120.0, "error_rate": 0.01}
    assert slo.evaluate(stats, None, None) == "off"
    assert slo.evaluate({"requests": 3}, 100.0, None) == "no_data"
    assert slo.evaluate(stats, 100.0, None) == "breach"
    assert slo.evaluate(stats, 200.0, 0.05) == "ok"
    assert slo.evaluate(stats, 200.0, 0.001) == "breach"


def test_rollout_validation_helpers() -> None:
    from pycaret_server.errors import ApiError
    from pycaret_server.serving_ops import rollouts

    assert rollouts.clean_steps(None, 100) == [10, 25, 50]
    assert rollouts.clean_steps(None, 20) == [10]
    assert rollouts.clean_steps([5, 50, 90], 100) == [5, 50, 90]
    for bad in ([], [50, 10], [0], [100], [10.5], "10", [True]):
        with pytest.raises(ApiError) as e:
            rollouts.clean_steps(bad, 100)
        assert e.value.code == "rollout_steps_invalid"
    with pytest.raises(ApiError) as e:
        rollouts.clean_steps([10, 60], 50)
    assert e.value.code == "challenger_split_limit"
    assert rollouts.clean_step_seconds(None) == 600
    with pytest.raises(ApiError):
        rollouts.clean_step_seconds(5)
    g = rollouts.clean_guard({}, 250.0, None)
    assert g == {"max_error_rate": 0.05, "max_p95_ms": 250.0, "min_requests": 50}
    with pytest.raises(ApiError):
        rollouts.clean_guard({"max_error_rate": 2}, None, None)
    guard = {"max_error_rate": 0.1, "max_p95_ms": 100.0, "min_requests": 10}
    assert rollouts.breach_reason({"requests": 5, "error_rate": 1.0}, guard) is None
    assert rollouts.breach_reason({"requests": 20, "error_rate": 0.5, "p95_ms": 10}, guard) == "error_rate_above_guard"
    assert rollouts.breach_reason({"requests": 20, "error_rate": 0.0, "p95_ms": 500}, guard) == "latency_above_guard"
    assert rollouts.breach_reason({"requests": 20, "error_rate": 0.0, "p95_ms": 50}, guard) is None


# ----------------------------------------------------------------- streams


def test_parse_rows_shapes() -> None:
    from pycaret_server.serving_ops.streams.consumer import BadMessage, parse_rows

    assert parse_rows(b'{"rows": [{"x": 1}, {"x": 2}]}', 10) == [{"x": 1}, {"x": 2}]
    assert parse_rows('{"row": {"x": 1}}', 10) == [{"x": 1}]
    assert parse_rows('{"x": 1}', 10) == [{"x": 1}]
    assert parse_rows('[{"x": 1}]', 10) == [{"x": 1}]
    assert parse_rows({"x": "1"}, 10) == [{"x": "1"}]
    for raw, code in (
        (b"\xff", "stream_message_not_json"),
        ("not json", "stream_message_not_json"),
        ("[]", "stream_message_no_rows"),
        ("3", "stream_message_no_rows"),
        ('{"rows": [{"x": 1}, {"x": 2}]}', "stream_message_too_many_rows"),
    ):
        with pytest.raises(BadMessage) as e:
            parse_rows(raw, 1)
        assert e.value.code == code
    assert BadMessage


def test_memory_source_ack_and_redelivery() -> None:
    from pycaret_server.serving_ops.streams.sources import MemorySource

    src = MemorySource(['{"x": 1}', '{"x": 2}'])
    first = src.read(10, 0)
    assert [m.id for m in first] == ["1-0", "2-0"]
    src.ack(first[:1])
    # Not acknowledged: delivered again.
    assert [m.id for m in src.read(10, 0)] == ["2-0"]


def test_redis_stream_source_parses_entries() -> None:
    from pycaret_server.serving_ops.streams.sources import RedisStreamSource

    class FakeRedis:
        def __init__(self) -> None:
            self.acked: list = []
            self.added: list = []
            self.reads: list = []

        def xgroup_create(self, *a, **k):
            raise RuntimeError("BUSYGROUP Consumer Group name already exists")

        def xreadgroup(self, group, consumer, streams, count=None, block=None):
            self.reads.append(dict(streams))
            if list(streams.values())[0] == "0":
                return [[b"in", [(b"1-0", {b"value": b'{"x": 1}'})]]] if len(self.reads) == 1 else [[b"in", []]]
            return [[b"in", [(b"2-0", {b"a": b"1", b"b": b"2"})]]]

        def xack(self, stream, group, *ids):
            self.acked.extend(ids)

        def pipeline(self):
            outer = self

            class P:
                def xadd(self, name, fields, maxlen=None, approximate=None):
                    outer.added.append((name, fields))

                def execute(self):
                    return None

            return P()

        def close(self):
            pass

    r = FakeRedis()
    src = RedisStreamSource(r, input_stream="in", output_stream="out", group="g", consumer="c1")
    pending = src.read(10, 0)
    assert pending[0].id == "1-0" and pending[0].value == '{"x": 1}'
    src.read(10, 0)  # backlog empty -> switches to new messages
    fresh = src.read(10, 0)
    assert fresh[0].value == {"a": "1", "b": "2"}
    src.ack(fresh)
    assert r.acked == ["2-0"]
    src.write([("k", b'{"p": 1}')])
    assert r.added == [("out", {"value": b'{"p": 1}', "key": "k"})]


def test_broker_hosts_and_allowlist(monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.serving_ops.streams.hosts import broker_hosts, check_broker_url
    from pycaret_server.serving_ops.streams.sources import SourceUnavailable

    assert broker_hosts("redis_streams", "redis://:pw@redis.example.com:6380/1") == [("redis.example.com", 6380)]
    assert broker_hosts("kafka", "b1.example.com:9092, b2.example.com:9093") == [
        ("b1.example.com", 9092),
        ("b2.example.com", 9093),
    ]
    for kind, bad in (("redis_streams", "http://x"), ("redis_streams", ""), ("kafka", "h:port")):
        with pytest.raises(SourceUnavailable) as e:
            broker_hosts(kind, bad)
        assert e.value.code == "stream_url_invalid"
    with pytest.raises(SourceUnavailable) as e:
        check_broker_url("redis_streams", "redis://127.0.0.1:6379/0", resolve=False)
    assert e.value.code == "stream_host_not_allowed"
    monkeypatch.setenv("PYCARET_STREAM_ALLOWED_HOSTS", '["127.0.0.1", "*.internal"]')
    get_settings.cache_clear()
    try:
        check_broker_url("redis_streams", "redis://127.0.0.1:6379/0", resolve=False)
        check_broker_url("kafka", "k1.internal:9092", resolve=True)
    finally:
        monkeypatch.delenv("PYCARET_STREAM_ALLOWED_HOSTS")
        get_settings.cache_clear()


def test_kafka_source_with_fake_client(monkeypatch) -> None:
    import sys
    import types

    from pycaret_server.serving_ops.streams.sources import KafkaSource

    committed: list = []

    class TP:
        def __init__(self, t, p, o):
            self.topic, self.partition, self.offset = t, p, o

    fake_mod = types.SimpleNamespace(TopicPartition=TP)
    monkeypatch.setitem(sys.modules, "confluent_kafka", fake_mod)

    class Msg:
        def __init__(self, off, err=None):
            self.off, self.err = off, err

        def error(self):
            return self.err

        def key(self):
            return b"k"

        def value(self):
            return b'{"x": 1}'

        def topic(self):
            return "in"

        def partition(self):
            return 0

        def offset(self):
            return self.off

    class Consumer:
        def subscribe(self, topics):
            self.topics = topics

        def consume(self, num_messages, timeout):
            return [Msg(4), Msg(5, err="EOF"), Msg(6)]

        def commit(self, offsets, asynchronous):
            committed.extend((o.topic, o.partition, o.offset) for o in offsets)

        def close(self):
            pass

    class Producer:
        def __init__(self):
            self.sent = []

        def produce(self, topic, value, key):
            self.sent.append((topic, key, value))

        def flush(self, t):
            return 0

    prod = Producer()
    src = KafkaSource(
        bootstrap="b:9092", input_topic="in", output_topic="out", group="g", consumer=Consumer(), producer=prod
    )
    msgs = src.read(10, 100)
    assert [m.id for m in msgs] == ["0:4", "0:6"] and msgs[0].key == "k"
    src.ack(msgs)
    assert committed == [("in", 0, 7)]
    src.write([("k", b"{}")])
    assert prod.sent == [("out", "k", b"{}")]


# ----------------------------------------------------------------- manifests


def _rt(**kw):
    from pycaret_server.serving_ops.models import ServingRuntime

    base = dict(
        id="rt-1",
        workspace_id="ws",
        name="fraud",
        min_replicas=1,
        max_replicas=4,
        scale_to_zero=False,
        autoscale_metric="cpu",
        autoscale_target=60.0,
        gpu=False,
        gpu_count=0,
        cpu=2.0,
        memory_mb=2048,
        max_models=10,
    )
    base.update(kw)
    return ServingRuntime(**base)


def test_kubernetes_manifest_with_hpa_and_gpu() -> None:
    from pycaret_server.serving_ops import manifests

    docs = list(yaml.safe_load_all(manifests.kubernetes(_rt(gpu=True, gpu_count=2))))
    kinds = [d["kind"] for d in docs]
    assert kinds == ["Deployment", "Service", "HorizontalPodAutoscaler"]
    dep = docs[0]
    c = dep["spec"]["template"]["spec"]["containers"][0]
    assert c["command"][:4] == ["pycaret-server", "serving-runtime", "--runtime-id", "rt-1"]
    assert c["resources"]["limits"]["nvidia.com/gpu"] == 2
    assert c["readinessProbe"]["httpGet"]["path"] == "/readyz"
    hpa = docs[2]["spec"]
    assert hpa["minReplicas"] == 1 and hpa["maxReplicas"] == 4
    assert hpa["metrics"][0]["resource"]["target"]["averageUtilization"] == 60


def test_kubernetes_manifest_rps_latency_and_scale_to_zero() -> None:
    from pycaret_server.serving_ops import manifests

    rps = list(yaml.safe_load_all(manifests.kubernetes(_rt(autoscale_metric="rps", autoscale_target=25))))
    assert rps[2]["spec"]["metrics"][0]["pods"]["metric"]["name"] == "mymlflow_serving_requests_per_second"
    lat = list(yaml.safe_load_all(manifests.kubernetes(_rt(autoscale_metric="latency", autoscale_target=200))))
    assert lat[2]["spec"]["metrics"][0]["pods"]["target"]["averageValue"] == "200m"
    zero = list(yaml.safe_load_all(manifests.kubernetes(_rt(scale_to_zero=True, min_replicas=0))))
    assert zero[2]["kind"] == "ScaledObject" and zero[2]["spec"]["minReplicaCount"] == 0
    assert zero[0]["spec"]["replicas"] == 0
    fixed = list(yaml.safe_load_all(manifests.kubernetes(_rt(max_replicas=1))))
    assert [d["kind"] for d in fixed] == ["Deployment", "Service"]


def test_compose_manifest_uses_the_backend_env_anchor() -> None:
    from pycaret_server.serving_ops import manifests

    text = manifests.compose(_rt(gpu=True, gpu_count=1))
    assert "environment: *backend-env" in text
    body = text.replace("*backend-env", "{}")
    svc = yaml.safe_load(body)["services"]["serving-fraud"]
    assert svc["deploy"]["replicas"] == 1
    assert svc["deploy"]["resources"]["reservations"]["devices"][0]["count"] == 1


# ----------------------------------------------------------------- load test / async signature


def test_loadtest_run_reports_percentiles_and_errors() -> None:
    from pycaret_server.serving_ops import loadtest

    n = {"i": 0}
    lock = threading.Lock()

    def call():
        with lock:
            n["i"] += 1
            i = n["i"]
        if i % 10 == 0:
            raise RuntimeError("boom")
        time.sleep(0.001)

    rep = loadtest.run(call, requests=50, concurrency=4, backend="in_process")
    assert rep["requests"] == 50 and rep["ok"] == 45 and rep["errors"] == 5
    lat = rep["latency_ms"]
    assert lat["min"] <= lat["p50"] <= lat["p95"] <= lat["p99"] <= lat["max"]
    assert rep["error_samples"] == ["RuntimeError"]
    assert rep["rps"] and rep["backend"] == "in_process"


def test_callback_signature_is_hmac_sha256() -> None:
    from pycaret_server.serving_ops.async_predict import signature

    body = b'{"id":"a"}'
    expected = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert signature("s3cret", body) == expected
