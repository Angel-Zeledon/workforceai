from __future__ import annotations

import json
import logging

import httpx
import pytest
import respx
from pycaret_monitor import Monitor, from_env

BASE = "https://studio.test/api/v1/external-deployments/abc"
PRED = f"{BASE}/predictions"
ACT = f"{BASE}/actuals"
OK = {"accepted": 1, "rejected": 0, "duplicates": 0, "errors": []}


def _mon(**kw) -> Monitor:
    kw.setdefault("flush_interval", 60.0)
    kw.setdefault("backoff", 0.01)
    return Monitor(PRED, "pcm_secret", **kw)


@respx.mock
def test_batches_and_sends_key_header():
    route = respx.post(PRED).mock(return_value=httpx.Response(200, json=OK))
    with _mon(batch_size=3) as m:
        for i in range(7):
            m.log({"a": i}, i, request_id=f"r{i}")
    sizes = [len(json.loads(c.request.content)["records"]) for c in route.calls]
    assert sizes == [3, 3, 1]
    assert all(c.request.headers["X-PyCaret-Monitor-Key"] == "pcm_secret" for c in route.calls)
    rec = json.loads(route.calls[0].request.content)["records"][0]
    assert rec["features"] == {"a": 0} and rec["request_id"] == "r0" and rec["timestamp"]


@respx.mock
def test_accepts_base_url_and_posts_actuals():
    pred = respx.post(PRED).mock(return_value=httpx.Response(200, json=OK))
    act = respx.post(ACT).mock(return_value=httpx.Response(200, json={"updated": 1}))
    m = Monitor(BASE, "k", flush_interval=60)
    rid = m.log({"a": 1}, 0.5, probabilities={"0": 0.5, "1": 0.5})
    m.log_actual(rid, 1)
    m.close()
    assert pred.called and act.called
    assert json.loads(act.calls[0].request.content)["records"] == [{"request_id": rid, "actual": 1}]


@respx.mock
def test_accepts_series_and_one_row_dataframe_and_numpy():
    import numpy as np
    import pandas as pd

    route = respx.post(PRED).mock(return_value=httpx.Response(200, json=OK))
    m = _mon()
    df = pd.DataFrame([{"x": np.float64(1.5), "y": "a"}])
    m.log(df, np.int64(3))
    m.log(df.iloc[0], 1, probabilities=np.array([0.2, 0.8]))
    assert m.log(pd.DataFrame({"x": [1, 2]}), 1) is None  # two rows: dropped, not raised
    m.close()
    recs = json.loads(route.calls[0].request.content)["records"]
    assert recs[0]["features"] == {"x": 1.5, "y": "a"} and recs[0]["prediction"] == 3
    assert recs[1]["probabilities"] == [0.2, 0.8]


@respx.mock
def test_retries_5xx_then_succeeds():
    route = respx.post(PRED).mock(
        side_effect=[
            httpx.Response(503),
            httpx.ConnectError("boom"),
            httpx.Response(200, json=OK),
        ]
    )
    m = _mon()
    m.log({"a": 1}, 1)
    m.close()
    assert route.call_count == 3


@respx.mock
def test_4xx_is_not_retried_and_warns(caplog):
    route = respx.post(PRED).mock(return_value=httpx.Response(401))
    m = _mon()
    with caplog.at_level(logging.WARNING, logger="pycaret_monitor"):
        m.log({"a": 1}, 1)
        m.close()
    assert route.call_count == 1
    assert "HTTP 401" in caplog.text and "pcm_secret" not in caplog.text


@respx.mock
def test_gives_up_after_max_retries_without_raising():
    route = respx.post(PRED).mock(return_value=httpx.Response(500))
    m = _mon(max_retries=2)
    m.log({"a": 1}, 1)
    m.close()
    assert route.call_count == 3


@respx.mock
def test_queue_overflow_drops_oldest_and_warns(caplog):
    route = respx.post(PRED).mock(return_value=httpx.Response(200, json=OK))
    m = _mon(max_queue=3, batch_size=1000)
    with caplog.at_level(logging.WARNING, logger="pycaret_monitor"):
        for i in range(5):
            m.log({"a": i}, i, request_id=f"r{i}")
    assert m.dropped == 2 and "queue full" in caplog.text
    m.close()
    ids = [r["request_id"] for r in json.loads(route.calls[0].request.content)["records"]]
    assert ids == ["r2", "r3", "r4"]


def test_log_never_raises_on_bad_input_or_dead_server():
    m = Monitor("http://127.0.0.1:1/x", "k", flush_interval=60, max_retries=0, backoff=0)
    assert m.log(object(), 1) is None  # features not a mapping
    assert m.log({"a": 1}, object()) is not None  # stringified
    m.log_actual(None, object())
    m.flush()  # connection refused: swallowed
    m.close()
    m.close()  # idempotent
    assert m.log({"a": 1}, 1) is None  # after close: nothing queued, nothing raised


@respx.mock
def test_background_thread_flushes_on_interval():
    import time

    route = respx.post(PRED).mock(return_value=httpx.Response(200, json=OK))
    m = Monitor(PRED, "k", flush_interval=0.1)
    m.log({"a": 1}, 1)
    deadline = time.time() + 5
    while not route.called and time.time() < deadline:
        time.sleep(0.05)
    assert route.called
    m.close()


def test_from_env(monkeypatch):
    monkeypatch.delenv("PYCARET_MONITOR_URL", raising=False)
    monkeypatch.delenv("PYCARET_MONITOR_KEY", raising=False)
    assert from_env() is None
    monkeypatch.setenv("PYCARET_MONITOR_URL", PRED)
    monkeypatch.setenv("PYCARET_MONITOR_KEY", "k")
    m = from_env()
    assert isinstance(m, Monitor)
    m.close()


@pytest.fixture(autouse=True)
def _quiet():
    logging.getLogger("pycaret_monitor").setLevel(logging.DEBUG)


@respx.mock
def test_non_finite_floats_become_null():
    import numpy as np

    route = respx.post(PRED).mock(return_value=httpx.Response(200, json=OK))
    m = _mon()
    m.log({"a": float("nan"), "b": np.float64("inf"), "c": 1.5}, float("-inf"), [float("nan"), 0.5])
    m.close()
    raw = route.calls[0].request.content.decode()
    assert "NaN" not in raw and "Infinity" not in raw
    rec = json.loads(raw)["records"][0]
    assert rec["features"] == {"a": None, "b": None, "c": 1.5}
    assert rec["prediction"] is None and rec["probabilities"] == [None, 0.5]


@respx.mock
def test_close_is_time_capped_on_a_failing_server():
    import time

    respx.post(PRED).mock(return_value=httpx.Response(503, headers={"Retry-After": "30"}))
    m = Monitor(PRED, "k", flush_interval=60, max_retries=10, backoff=5.0)
    for i in range(3):
        m.log({"a": i}, i)
    start = time.monotonic()
    m.close(timeout=1.0)
    assert time.monotonic() - start < 4.0


@respx.mock
def test_flush_honours_timeout():
    import time

    respx.post(PRED).mock(return_value=httpx.Response(503))
    m = Monitor(PRED, "k", flush_interval=60, max_retries=10, backoff=5.0)
    m.log({"a": 1}, 1)
    start = time.monotonic()
    m.flush(timeout=0.5)
    assert time.monotonic() - start < 3.0
    m.close(timeout=0.2)


def test_close_unregisters_atexit(monkeypatch):
    import atexit

    removed = []
    monkeypatch.setattr(atexit, "unregister", lambda fn: removed.append(fn))
    m = Monitor(PRED, "k", flush_interval=60, max_retries=0)
    m.close()
    assert removed == [m._atexit_cb]
