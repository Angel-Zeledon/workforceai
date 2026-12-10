"""Fluent tracking API: active-run stack, statuses, buffering and flushing."""

from __future__ import annotations

import threading
import time

import pytest

import mlflow_es.tracking as tracking
from mlflow_es import MlflowEsError
from mlflow_es.errors import ConfigurationError
from mlflow_es.tracking import _fluent
from mlflow_es.tracking._buffer import MetricBuffer, TrackingFlushError


class FakeTracking:
    """Records what the fluent layer asks of a TrackingClient."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.runs: list[dict] = []
        self.metrics: dict[str, list[dict]] = {}
        self.params: dict[str, dict] = {}
        self.tags: dict[str, dict] = {}
        self.finished: dict[str, tuple] = {}
        self.models: list[dict] = []
        self.batches: list[int] = []
        self.fail_batches = False

    def get_or_create_experiment(self, project_id, name):
        return {"id": f"exp-{name}", "project_id": project_id, "name": name}

    def create_run(self, experiment_id, **kw):
        with self.lock:
            run = {"id": f"run{len(self.runs)}", "experiment_id": experiment_id, **kw}
            self.runs.append(run)
        return run

    def log_batch(self, run_id, *, params=None, tags=None, metrics=()):
        if self.fail_batches:
            raise RuntimeError("server down")
        pts = list(metrics)
        with self.lock:
            self.batches.append(len(pts))
            self.metrics.setdefault(run_id, []).extend(pts)

    def log_params(self, run_id, params):
        self.params.setdefault(run_id, {}).update(params)

    def set_tags(self, run_id, tags):
        self.tags.setdefault(run_id, {}).update(tags)

    def set_notes(self, run_id, notes):
        self.tags.setdefault(run_id, {})["notes"] = notes

    def finish_run(self, run_id, status="succeeded", end_time=None):
        self.finished[run_id] = (status, end_time)

    def log_model(self, model, name, **kw):
        self.models.append({"model": model, "name": name, **kw})
        return {"id": "m1"}

    def log_artifact(self, run_id, path, artifact_path=None):
        self.tags.setdefault(run_id, {})["artifact"] = (str(path), artifact_path)


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.delenv("MLFLOW_ES_PROJECT_ID", raising=False)
    _fluent.reset()
    client = FakeTracking()
    tracking.set_client(client)
    tracking.set_experiment("churn", project_id="p1")
    yield client
    while tracking.active_run() is not None:
        tracking.active_run().end("cancelled", raise_errors=False)
    _fluent.reset()


def test_set_experiment_needs_a_project(monkeypatch):
    monkeypatch.delenv("MLFLOW_ES_PROJECT_ID", raising=False)
    _fluent.reset()
    tracking.set_client(FakeTracking())
    with pytest.raises(ConfigurationError):
        tracking.set_experiment("x")
    monkeypatch.setenv("MLFLOW_ES_PROJECT_ID", "p9")
    assert tracking.set_experiment("x")["project_id"] == "p9"
    _fluent.reset()


def test_run_context_logs_and_finishes_succeeded(fake):
    with tracking.start_run("baseline", tags={"team": "a"}, params={"seed": 1}) as run:
        assert tracking.active_run() is run
        tracking.log_param("depth", 4)
        tracking.log_params({"lr": 0.1})
        tracking.set_tag("k", "v")
        tracking.log_metric("auc", 0.9, step=2, timestamp=123)
        tracking.log_metrics({"loss": 0.1, "acc": 0.8}, step=3)
    assert tracking.active_run() is None
    created = fake.runs[0]
    assert created["name"] == "baseline" and created["tags"] == {"team": "a"} and created["params"] == {"seed": 1}
    assert created["experiment_id"] == "exp-churn" and created["parent_run_id"] is None
    assert fake.params["run0"] == {"depth": 4, "lr": 0.1}
    assert fake.tags["run0"]["k"] == "v"
    by_key = {p["key"]: p for p in fake.metrics["run0"]}
    assert by_key["auc"] == {"key": "auc", "value": 0.9, "step": 2, "timestamp": 123}
    assert by_key["loss"]["step"] == 3 and set(by_key) == {"auc", "loss", "acc"}
    assert fake.finished["run0"][0] == "succeeded" and fake.finished["run0"][1] > 0


def test_nested_runs_set_parent_and_unwind(fake):
    with tracking.start_run("outer") as outer:
        with tracking.start_run("inner", nested=True) as inner:
            assert tracking.active_run() is inner
            with tracking.start_run("leaf", nested=True):
                pass
        assert tracking.active_run() is outer
    parents = {r["name"]: r["parent_run_id"] for r in fake.runs}
    assert parents == {"outer": None, "inner": "run0", "leaf": "run1"}
    assert all(s == "succeeded" for s, _ in fake.finished.values())


def test_second_run_without_nested_is_refused(fake):
    with tracking.start_run("a"):
        with pytest.raises(MlflowEsError, match="already active"):
            tracking.start_run("b")
    assert len(fake.runs) == 1


def test_explicit_parent_run_id(fake):
    with tracking.start_run(nested=True, parent_run_id="zzz"):
        pass
    assert fake.runs[0]["parent_run_id"] == "zzz"


def test_exception_marks_failed_and_propagates(fake):
    with pytest.raises(ValueError, match="boom"):
        with tracking.start_run():
            tracking.log_metric("m", 1)
            raise ValueError("boom")
    assert fake.finished["run0"][0] == "failed"
    assert len(fake.metrics["run0"]) == 1  # flushed even on failure
    assert tracking.active_run() is None


def test_keyboard_interrupt_marks_cancelled(fake):
    with pytest.raises(KeyboardInterrupt):
        with tracking.start_run():
            raise KeyboardInterrupt
    assert fake.finished["run0"][0] == "cancelled"


def test_end_run_status_and_idempotence(fake):
    run = tracking.start_run("manual")
    tracking.end_run("failed")
    run.end("succeeded")  # second end is a no-op
    assert fake.finished["run0"][0] == "failed"
    tracking.end_run()  # nothing active: no error


def test_flush_on_demand_and_on_end(fake):
    run = tracking.start_run()
    for i in range(10):
        tracking.log_metric("m", i, step=i)
    run.flush()
    assert len(fake.metrics["run0"]) == 10
    tracking.log_metric("m", 99, step=10)
    tracking.end_run()
    assert len(fake.metrics["run0"]) == 11


def test_flush_errors_surface_on_end_run_but_run_is_finished(fake, caplog):
    fake.fail_batches = True
    tracking.start_run()
    tracking.log_metric("m", 1)
    with caplog.at_level("ERROR", logger="mlflow_es.tracking"):
        with pytest.raises(TrackingFlushError) as exc:
            tracking.end_run()
    assert "server down" in str(exc.value) and len(exc.value.errors) == 1
    assert fake.finished["run0"][0] == "succeeded"
    assert any("could not upload" in r.message for r in caplog.records)


def test_flush_error_does_not_mask_user_exception(fake):
    fake.fail_batches = True
    with pytest.raises(KeyError):
        with tracking.start_run():
            tracking.log_metric("m", 1)
            raise KeyError("user")
    assert fake.finished["run0"][0] == "failed"


def test_non_finite_metrics_are_skipped(fake):
    with tracking.start_run():
        tracking.log_metric("bad", float("nan"))
        tracking.log_metrics({"inf": float("inf"), "ok": 1})
    assert [p["key"] for p in fake.metrics["run0"]] == ["ok"]


def test_logging_without_active_run_is_an_error(fake):
    with pytest.raises(MlflowEsError, match="no active run"):
        tracking.log_metric("m", 1)
    with pytest.raises(MlflowEsError):
        tracking.log_param("p", 1)


def test_active_run_is_per_thread(fake):
    seen = []
    with tracking.start_run():
        t = threading.Thread(target=lambda: seen.append(tracking.active_run()))
        t.start()
        t.join()
    assert seen == [None]


def test_log_model_and_notes_use_active_run(fake):
    with tracking.start_run():
        tracking.log_model(object(), "m", flavor="custom")
        tracking.set_notes("# note")
        tracking.log_artifact("/tmp/x.txt", "out")
    assert fake.models[0]["run_id"] == "run0" and fake.models[0]["experiment_id"] == "exp-churn"
    assert fake.tags["run0"]["notes"] == "# note" and fake.tags["run0"]["artifact"] == ("/tmp/x.txt", "out")


def test_system_metrics_sampler_started_and_stopped(fake, monkeypatch):
    events = []

    class Sampler:
        def __init__(self, log, interval):
            events.append(("init", interval))
            self.log = log

        def start(self):
            events.append("start")
            self.log({"system/cpu_percent": 5.0}, 0)
            return self

        def stop(self):
            events.append("stop")

    monkeypatch.setattr(_fluent, "SystemMetricsSampler", Sampler)
    tracking.enable_system_metrics_logging(interval=3)
    with tracking.start_run():
        pass
    assert events == [("init", 3.0), "start", "stop"]
    assert fake.metrics["run0"][0]["key"] == "system/cpu_percent"
    tracking.disable_system_metrics_logging()
    with tracking.start_run():
        pass
    assert events.count("start") == 1
    with tracking.start_run(log_system_metrics=True):
        pass
    assert events.count("start") == 2


def test_default_client_comes_from_environment(monkeypatch):
    _fluent.reset()
    monkeypatch.setenv("MLFLOW_ES_URL", "https://tracking.example/")
    monkeypatch.setenv("MLFLOW_ES_API_KEY", "pck_env")
    client = tracking.get_client()
    assert client._http.base_url == "https://tracking.example"
    assert client._http.headers["X-API-Key"] == "pck_env"
    assert tracking.get_client() is client
    _fluent.reset()


# ----------------------------------------------------------------- buffer


def _wait(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_buffer_flushes_on_interval():
    sent = []
    buf = MetricBuffer(sent.append, interval=0.05, max_points=1000)
    buf.add([{"key": "a"}])
    assert _wait(lambda: sent == [[{"key": "a"}]])
    assert buf.close() == []


def test_buffer_flushes_when_full_before_interval():
    sent = []
    buf = MetricBuffer(sent.append, interval=60, max_points=3)
    buf.add([{"i": 1}, {"i": 2}])
    time.sleep(0.1)
    assert sent == []
    buf.add([{"i": 3}])
    assert _wait(lambda: len(sent) == 1 and len(sent[0]) == 3)
    buf.close()


def test_buffer_close_flushes_rest_and_rejects_new_points():
    sent = []
    buf = MetricBuffer(sent.append, interval=60, max_points=1000)
    buf.add([{"i": 1}])
    assert buf.close() == []
    assert sent == [[{"i": 1}]]
    with pytest.raises(RuntimeError):
        buf.add([{"i": 2}])


def test_buffer_keeps_errors_and_continues():
    calls = []

    def send(batch):
        calls.append(batch)
        if len(calls) == 1:
            raise OSError("down")

    buf = MetricBuffer(send, interval=60, max_points=1000)
    buf.add([{"i": 1}])
    buf.flush()
    buf.add([{"i": 2}])
    errors = buf.close()
    assert len(calls) == 2 and len(errors) == 1 and isinstance(errors[0], OSError)


# ---------------------------------------------------------------- provenance (INT21c repro seam)


def test_start_run_sends_its_provenance(fake, monkeypatch, tmp_path) -> None:
    monkeypatch.delenv(_fluent.ENV_LOG_REPRO, raising=False)
    data = tmp_path / "train.csv"
    data.write_text("a,b\n1,2\n")
    with tracking.start_run("with-repro", data_path=data):
        pass
    repro = fake.runs[0]["repro"]
    assert repro["python_version"].count(".") == 2 and isinstance(repro["packages"], list)
    import hashlib

    assert repro["data_hash"] == hashlib.sha256(data.read_bytes()).hexdigest()


def test_start_run_provenance_can_be_turned_off(fake, monkeypatch) -> None:
    with tracking.start_run("explicit-off", log_repro=False):
        pass
    monkeypatch.setenv(_fluent.ENV_LOG_REPRO, "0")
    with tracking.start_run("env-off"):
        pass
    assert all("repro" not in r for r in fake.runs)


def test_nested_runs_do_not_resend_provenance(fake, monkeypatch) -> None:
    monkeypatch.delenv(_fluent.ENV_LOG_REPRO, raising=False)
    with tracking.start_run("parent"):
        with tracking.start_run("child", nested=True):
            pass
    parent, child = fake.runs
    assert "repro" in parent and "repro" not in child


def test_a_capture_failure_never_stops_the_run(fake, monkeypatch) -> None:
    monkeypatch.delenv(_fluent.ENV_LOG_REPRO, raising=False)
    import mlflow_es.reproducibility as repro_mod

    def boom(**_kw):
        raise OSError("no git")

    monkeypatch.setattr(repro_mod, "capture_provenance", boom)
    with tracking.start_run("still-runs") as run:
        assert run.id == "run0"
    assert "repro" not in fake.runs[0]
