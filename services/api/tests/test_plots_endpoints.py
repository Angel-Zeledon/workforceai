"""Plot endpoint integration tests (session 53).

Exercises:

- ``GET /api/v1/plots/registry`` — discoverability of plot kinds.
- Authenticated 404 paths for run-bound plots when there's no promoted
  pipeline / unknown task.
- ``GET /api/v1/datasets/{ds}/plots/eda/{kind}`` end-to-end on a real
  CSV upload (covers correlation heatmap + missingness map +
  profile_summary).

Heavier model-card render tests live in the engine plot-module tests
(s47-52). Here we just verify the HTTP wiring: routing, auth,
serialization shape.
"""

from __future__ import annotations

from collections.abc import Generator
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.errors import ApiError


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()

    app = create_app()
    with TestClient(app) as c:
        yield c


def _bootstrap_and_workspace(client: TestClient) -> tuple[dict, str]:
    """First-run bootstrap → returns (auth headers, workspace id)."""
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "owner@example.com",
            "password": "supersecret",
            "display_name": "Owner",
            "workspace_name": "Plotsville",
        },
    )
    assert r.status_code == 201, r.text
    tok = r.json()
    headers = {"Authorization": f"Bearer {tok['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return headers, ws_id


def _upload_csv(client: TestClient, headers: dict, ws_id: str, csv_bytes: bytes, name: str) -> str:
    resp = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": (name, BytesIO(csv_bytes), "text/csv")},
        data={"name": name},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


# ---------------------------------------------------------------------------
# Registry — public, no auth needed.
# ---------------------------------------------------------------------------


def test_plot_registry_lists_all_tasks(client):
    resp = client.get("/api/v1/plots/registry")
    assert resp.status_code == 200
    body = resp.json()
    # All five 4.0 tasks plus EDA category.
    for task in ("classification", "regression", "clustering", "anomaly", "time_series", "eda"):
        assert task in body["tasks"]
    # Per-kind detail dict.
    assert "details" in body
    assert "confusion_matrix" in body["tasks"]["classification"]


def test_plot_registry_describes_kind_requirements(client):
    resp = client.get("/api/v1/plots/registry")
    body = resp.json()
    cm = body["details"]["classification"]["confusion_matrix"]
    assert cm["requires"] == ["pipeline", "X_test", "y_test"]
    cal = body["details"]["classification"]["calibration_curve"]
    assert cal["binary_only"] is True


# ---------------------------------------------------------------------------
# Run-bound endpoints — error paths (we don't have a fitted run in the
# fixture, so success path is exercised by the engine plot tests).
# ---------------------------------------------------------------------------


def test_run_plot_unknown_run_returns_404(client):
    headers, ws_id = _bootstrap_and_workspace(client)
    resp = client.get("/api/v1/runs/no-such-run/plots/confusion_matrix", headers=headers)
    assert resp.status_code in (403, 404)  # access check or not-found


def test_run_plot_requires_auth(client):
    resp = client.get("/api/v1/runs/anything/plots/confusion_matrix")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Dataset-only EDA — full happy path.
# ---------------------------------------------------------------------------


_TINY_CSV = b"a,b,c\n1,2.0,x\n3,4.5,y\n5,,x\n7,8.1,y\n9,10.2,x\n"


def test_eda_correlation_heatmap_end_to_end(client):
    headers, ws_id = _bootstrap_and_workspace(client)

    ds_id = _upload_csv(client, headers, ws_id, _TINY_CSV, "tiny.csv")
    resp = client.get(f"/api/v1/datasets/{ds_id}/plots/eda/correlation_heatmap", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "correlation_heatmap"
    assert body["task"] == "eda"
    # Plotly figure dict has data + layout.
    fig = body["figure"]
    assert "data" in fig and "layout" in fig
    assert fig["data"][0]["type"] == "heatmap"


def test_eda_missingness_map_end_to_end(client):
    headers, ws_id = _bootstrap_and_workspace(client)

    ds_id = _upload_csv(client, headers, ws_id, _TINY_CSV, "tiny.csv")
    resp = client.get(f"/api/v1/datasets/{ds_id}/plots/eda/missingness_map", headers=headers)
    assert resp.status_code == 200, resp.text
    fig = resp.json()["figure"]
    # Bar chart with one row per column.
    assert fig["data"][0]["type"] == "bar"


def test_eda_column_distribution_requires_column_param(client):
    headers, ws_id = _bootstrap_and_workspace(client)

    ds_id = _upload_csv(client, headers, ws_id, _TINY_CSV, "tiny.csv")
    resp = client.get(f"/api/v1/datasets/{ds_id}/plots/eda/column_distribution", headers=headers)
    assert resp.status_code == 400


def test_eda_column_distribution_with_column(client):
    headers, ws_id = _bootstrap_and_workspace(client)

    ds_id = _upload_csv(client, headers, ws_id, _TINY_CSV, "tiny.csv")
    resp = client.get(
        f"/api/v1/datasets/{ds_id}/plots/eda/column_distribution",
        params={"column": "a"},
        headers=headers,
    )
    assert resp.status_code == 200
    fig = resp.json()["figure"]
    # Numeric column → histogram.
    assert fig["data"][0]["type"] == "histogram"


def test_eda_profile_summary(client):
    headers, ws_id = _bootstrap_and_workspace(client)

    ds_id = _upload_csv(client, headers, ws_id, _TINY_CSV, "tiny.csv")
    resp = client.get(f"/api/v1/datasets/{ds_id}/plots/eda/profile_summary", headers=headers)
    assert resp.status_code == 200
    fig = resp.json()["figure"]
    assert fig["data"][0]["type"] == "table"


def test_eda_unknown_kind_returns_400(client):
    headers, ws_id = _bootstrap_and_workspace(client)

    ds_id = _upload_csv(client, headers, ws_id, _TINY_CSV, "tiny.csv")
    resp = client.get(f"/api/v1/datasets/{ds_id}/plots/eda/not_a_real_plot", headers=headers)
    assert resp.status_code == 400


def test_plot_cache_writes_use_a_unique_temp_file(tmp_path, monkeypatch):
    """Concurrent cache misses must not share (and interleave) one temp file."""
    from pathlib import Path

    from pycaret_server.api import plots

    cache = tmp_path / "plot-cache" / "t1" / "score_distribution-abc-100.json"
    sources: list[Path] = []
    real_replace = Path.replace

    def _spy(self, target):
        sources.append(self)
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", _spy)
    plots._write_plot_cache(cache, {"n": 1})
    plots._write_plot_cache(cache, {"n": 2})
    assert len(set(sources)) == 2
    assert all(s.parent == cache.parent and s.name.endswith(".tmp") for s in sources)
    assert cache.read_text(encoding="utf-8") == '{"n": 2}'
    assert [p.name for p in cache.parent.iterdir()] == [cache.name]

    # A failed write leaves neither a cache file nor a stray temp file behind.
    def _boom(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", _boom)
    other = cache.with_name("other.json")
    plots._write_plot_cache(other, {"n": 3})
    assert [p.name for p in cache.parent.iterdir()] == [cache.name]


# ---------------------------------------------------------------------------
# Charts grid: every task's trial plots are cached, limited and queued.
# ---------------------------------------------------------------------------


def _fake_trial_plot(monkeypatch, task="classification", compute=None):
    """Route ``/runs/r1/trials/t1/plots/<kind>`` to stubs; returns the render-call log."""
    from types import SimpleNamespace

    from pycaret_server.api import plots, runs

    run = SimpleNamespace(id="r1", snapshot={}, experiment=None)
    trial = SimpleNamespace(id="t1", stored_path="x.pkl", sha256="abc123")
    monkeypatch.setattr(runs, "_trial_access", lambda *a, **k: (run, trial))
    monkeypatch.setattr(plots, "_resolve_run_task", lambda r: task)
    calls: list[str] = []

    def _render(run, trial, task, kind, cap):
        calls.append(kind)
        if compute is not None:
            compute(kind)
        return {"kind": kind, "task": task, "figure": {"data": [], "layout": {}}}

    monkeypatch.setattr(plots, "_render_trial_envelope", _render)
    return calls


def test_trial_plot_is_rendered_once_then_served_from_cache(client, monkeypatch):
    headers, _ = _bootstrap_and_workspace(client)
    calls = _fake_trial_plot(monkeypatch)
    url = "/api/v1/runs/r1/trials/t1/plots/confusion_matrix"
    first = client.get(url, headers=headers)
    second = client.get(url, headers=headers)
    assert first.status_code == 200 and second.status_code == 200, second.text
    assert first.json() == second.json()
    assert calls == ["confusion_matrix"]  # the second answer came from the cache
    client.get("/api/v1/runs/r1/trials/t1/plots/roc_curve", headers=headers)
    assert calls == ["confusion_matrix", "roc_curve"]  # keyed by kind


def test_trial_plot_cache_hits_do_not_spend_the_rate_limit(client, monkeypatch):
    from pycaret_server.config import get_settings

    headers, _ = _bootstrap_and_workspace(client)
    _fake_trial_plot(monkeypatch)
    monkeypatch.setattr(get_settings(), "rate_limit_trial_plots", 2)
    ok = "/api/v1/runs/r1/trials/t1/plots/"
    for _ in range(5):  # one render, four cache hits: never limited
        assert client.get(ok + "confusion_matrix", headers=headers).status_code == 200
    assert client.get(ok + "roc_curve", headers=headers).status_code == 200
    blocked = client.get(ok + "pr_curve", headers=headers)  # third render in the window
    assert blocked.status_code == 429
    assert blocked.headers.get("retry-after")
    assert blocked.json()["code"] == "too_many_requests_try_again_later"


def test_trial_plot_failure_is_a_coded_400_and_not_cached(client, monkeypatch):
    from pycaret_server.api import plots

    headers, _ = _bootstrap_and_workspace(client)
    _fake_trial_plot(monkeypatch)

    def _boom(run, trial, task, kind, cap):
        raise ApiError(400, "plot_kind_needs_two_classes", "two classes only", kind=kind)

    monkeypatch.setattr(plots, "_render_trial_envelope", _boom)
    r = client.get("/api/v1/runs/r1/trials/t1/plots/lift_curve", headers=headers)
    assert r.status_code == 400
    assert r.json()["code"] == "plot_kind_needs_two_classes"
    assert not list((plots.Path(plots.get_settings().artifact_dir) / "plot-cache").rglob("*.json"))


def test_unexpected_engine_error_becomes_a_coded_400(monkeypatch):
    import pytest

    from pycaret_server.api import plots

    def _explode(*a, **k):
        raise ValueError("needs predict_proba")

    from types import SimpleNamespace

    import contextlib

    monkeypatch.setattr(plots, "get_session", lambda: contextlib.nullcontext())
    monkeypatch.setattr(plots, "_load_pipeline_artifact", lambda p: object())
    monkeypatch.setattr(plots, "load_run_frame", lambda run, db: [1])
    monkeypatch.setattr(plots, "_compute_run_plot", _explode)
    run = SimpleNamespace(id="r", snapshot={"target": "y"})
    trial = SimpleNamespace(stored_path="x")
    with pytest.raises(ApiError) as e:
        plots._render_trial_envelope(run, trial, "classification", "roc_curve", None)
    assert e.value.status_code == 400
    assert e.value.code == "could_not_compute_the_kind_plot_exc"
    assert e.value.params["kind"] == "roc_curve"


def test_render_slots_are_capped_and_a_long_wait_says_busy(monkeypatch):
    import pytest

    from pycaret_server.api import plots

    from types import SimpleNamespace

    s = SimpleNamespace(
        plot_render_concurrency=1, plot_render_wait_seconds=0.05, plot_render_per_user=2
    )
    monkeypatch.setattr(plots, "_render_gate", None)
    with plots._render_slot(s):
        with pytest.raises(ApiError) as e, plots._render_slot(s):
            pass
        assert e.value.status_code == 503
        assert e.value.code == "chart_renderer_busy_try_again"
    with plots._render_slot(s):  # released: the slot is free again
        pass
    assert plots._render_inflight == {}  # nothing leaks from the per-user count


def test_one_user_cannot_hold_more_renders_than_the_per_user_cap():
    from types import SimpleNamespace

    import pytest

    from pycaret_server.api import plots

    s = SimpleNamespace(
        plot_render_concurrency=5, plot_render_wait_seconds=0.05, plot_render_per_user=2
    )
    with plots._render_slot(s, "u1"), plots._render_slot(s, "u1"):
        with pytest.raises(ApiError) as e, plots._render_slot(s, "u1"):
            pass
        assert e.value.status_code == 503
        with plots._render_slot(s, "u2"):  # another user is not affected
            pass
    assert plots._render_inflight == {}


def test_burst_of_uncached_requests_gets_503_fast_and_holds_no_db_connection(client, monkeypatch):
    """Renders above the cap are refused quickly, and nobody waits holding a DB session."""
    import threading
    import time

    from pycaret_server.api import plots
    from pycaret_server.db import session as sess_mod

    headers, _ = _bootstrap_and_workspace(client)
    _fake_trial_plot(monkeypatch)
    settings = plots.get_settings()
    monkeypatch.setattr(settings, "plot_render_concurrency", 1)
    monkeypatch.setattr(settings, "plot_render_wait_seconds", 0.2)
    monkeypatch.setattr(settings, "plot_render_per_user", 2)
    monkeypatch.setattr(plots, "_render_gate", None)

    started, release = threading.Event(), threading.Event()
    seen_checked_out: list[int] = []
    real_slot = plots._render_slot

    import contextlib

    @contextlib.contextmanager
    def spy_slot(st, user_key="anon"):
        # Entering the wait: the request's own session must already be given back.
        seen_checked_out.append(sess_mod.engine.pool.checkedout())
        with real_slot(st, user_key):
            yield

    monkeypatch.setattr(plots, "_render_slot", spy_slot)

    def slow(run, trial, task, kind, cap):
        started.set()
        release.wait(10)
        return {"kind": kind, "task": task, "figure": {"data": [], "layout": {}}}

    monkeypatch.setattr(plots, "_render_trial_envelope", slow)
    base = "/api/v1/runs/r1/trials/t1/plots/"
    results: dict[str, tuple[int, float]] = {}

    def fire(kind):
        t0 = time.monotonic()
        r = client.get(base + kind, headers=headers)
        results[kind] = (r.status_code, time.monotonic() - t0)

    first = threading.Thread(target=fire, args=("confusion_matrix",))
    first.start()
    assert started.wait(10)
    others = [
        threading.Thread(target=fire, args=(k,))
        for k in ("roc_curve", "pr_curve", "feature_importance", "calibration_curve")
    ]
    for th in others:
        th.start()
    for th in others:
        th.join(10)
    assert all(code == 503 and took < 3 for code, took in (results[k] for k in results if k != "confusion_matrix")), results
    assert len(results) == 4  # the four refused; the first is still rendering
    release.set()
    first.join(10)
    assert results["confusion_matrix"][0] == 200
    # The first request ran alone: at the slot it held no connection (the others' count
    # includes requests still in authentication, so only the first sample is exact).
    assert seen_checked_out and seen_checked_out[0] == 0


def test_multiclass_target_gets_a_clear_reason_for_binary_only_charts():
    import pandas as pd
    import pytest

    from pycaret_server.api import plots

    df = pd.DataFrame({"a": range(9), "y": [0, 1, 2] * 3})
    with pytest.raises(ApiError) as e:
        plots._compute_run_plot("classification", "lift_curve", object(), df, "y", {})
    assert e.value.code == "plot_kind_needs_two_classes"
