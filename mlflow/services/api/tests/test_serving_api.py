"""Model serving through the API: runtimes, gateway, SLOs, rollouts, async, streams, load tests."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from _project_world import World, client, make_world  # noqa: F401

CHAMP, CHALL = "file:///champ.pkl", "file:///chall.pkl"
RUNTIMES = "/api/v1/workspaces/{ws}/serving-runtimes"
SERVING = "/api/v1/deployments/{dep}/serving"
PREDICT = "/api/v1/deployments/{slug}/predict"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    from pycaret_server import challengers
    from pycaret_server.serving_ops import gateway, launcher

    challengers.reset_dispatcher()
    challengers.seed_rng(7)
    yield make_world(client)
    challengers.reset_dispatcher()
    gateway.reset_client()
    launcher.reset_launcher()


@pytest.fixture
def fake(monkeypatch):
    """In-process models: path -> answer, with an optional failure set."""
    from pycaret_server import serving

    state = {"fail": set(), "calls": []}
    answers = {CHAMP: "champ", CHALL: "chall"}

    def predict(self, slug, path, rows):  # noqa: ARG001
        state["calls"].append((slug, path))
        if path in state["fail"]:
            raise RuntimeError("boom")
        return [{"index": i, "prediction": answers.get(path, "?")} for i, _ in enumerate(rows)], 2.0

    def input_columns(self, slug, path):  # noqa: ARG001
        return ["x"]

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", predict)
    monkeypatch.setattr(serving.DeploymentRegistry, "input_columns", input_columns)
    return state


@pytest.fixture
def hooks(monkeypatch) -> list:
    from pycaret_server import webhooks

    fired: list = []
    monkeypatch.setattr(webhooks, "fire_event_async", lambda e, p: fired.append((e, p)))
    return fired


def _env(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _pipeline(w: World, name: str, path: str) -> str:
    from pycaret_server.db import Pipeline

    with _session() as db:
        p = Pipeline(workspace_id=w.ws, name=name, stored_path=path, created_by=w.ids["admin"])
        db.add(p)
        db.commit()
        return p.id


def _deployment(w: World, slug: str = "dep-s") -> tuple[str, str]:
    from pycaret_server.db import Deployment

    pid = _pipeline(w, "champion", CHAMP)
    with _session() as db:
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=pid,
            endpoint_slug=slug,
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id, pid


def _runtime(w: World, name: str = "fraud", **body) -> dict:
    r = w.client.post(RUNTIMES.format(ws=w.ws), json={"name": name, **body}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()


def _predict(w: World, slug: str, who: str = "editor", x: int = 1):
    return w.client.post(PREDICT.format(slug=slug), json={"rows": [{"x": x}]}, headers=w.h(who))


# ================================================================== runtimes


def test_runtime_crud_roles_and_validation(world: World) -> None:
    w = world
    url = RUNTIMES.format(ws=w.ws)
    assert w.client.post(url, json={"name": "x"}, headers=w.h("editor")).status_code == 403
    r = w.client.post(url, json={"name": "Bad Name"}, headers=w.h("admin"))
    assert r.status_code == 400 and r.json()["code"] == "serving_runtime_name_invalid"
    rt = _runtime(w, max_replicas=3, autoscale_metric="rps", autoscale_target=50, gpu=True)
    assert rt["gpu_count"] == 1 and rt["max_replicas"] == 3 and rt["deployments"] == []
    r = w.client.post(url, json={"name": "fraud"}, headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "serving_runtime_name_taken"
    r = w.client.post(url, json={"name": "y", "min_replicas": 3, "max_replicas": 2}, headers=w.h("admin"))
    assert r.status_code == 400 and r.json()["code"] == "serving_replicas_invalid"
    r = w.client.post(url, json={"name": "y", "cpu": 0}, headers=w.h("admin"))
    assert r.status_code == 400 and r.json()["code"] == "serving_value_out_of_range"
    assert r.json()["params"]["field"] == "cpu"
    listing = w.client.get(url, headers=w.h("viewer")).json()
    assert [i["name"] for i in listing["items"]] == ["fraud"]
    assert listing["launcher"] == "external" and listing["limits"]["runtimes"] == 1
    r = w.client.patch(
        f"/api/v1/serving-runtimes/{rt['id']}", json={"scale_to_zero": True}, headers=w.h("admin")
    )
    assert r.status_code == 200 and r.json()["min_replicas"] == 0
    # Manifests (any member).
    r = w.client.get(f"/api/v1/serving-runtimes/{rt['id']}/manifests?format=kubernetes", headers=w.h("viewer"))
    assert r.status_code == 200 and "ScaledObject" in r.json()["content"]
    r = w.client.get(f"/api/v1/serving-runtimes/{rt['id']}/manifests?format=compose", headers=w.h("viewer"))
    assert "services:" in r.json()["content"]
    # Start / stop only with the process launcher.
    r = w.client.post(f"/api/v1/serving-runtimes/{rt['id']}/start", headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "serving_launcher_external"
    # Health without a configured runtime.
    h = w.client.get(f"/api/v1/serving-runtimes/{rt['id']}/health", headers=w.h("viewer")).json()
    assert h["ready"] is False
    # Outsiders see nothing.
    assert w.client.get(f"/api/v1/serving-runtimes/{rt['id']}", headers=w.h("outsider")).status_code in (403, 404)
    assert w.client.delete(f"/api/v1/serving-runtimes/{rt['id']}", headers=w.h("admin")).status_code == 204


def test_runtime_in_use_cannot_be_deleted(world: World, fake) -> None:
    w = world
    dep, _ = _deployment(w)
    rt = _runtime(w)
    r = w.client.put(SERVING.format(dep=dep), json={"mode": "dedicated", "runtime_id": rt["id"]}, headers=w.h("editor"))
    assert r.status_code == 200, r.text
    assert w.client.get(f"/api/v1/serving-runtimes/{rt['id']}", headers=w.h("admin")).json()["deployments"][0][
        "id"
    ] == dep
    r = w.client.delete(f"/api/v1/serving-runtimes/{rt['id']}", headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "serving_runtime_in_use"


def test_evaluation_caps_runtimes_and_replicas(world: World, monkeypatch) -> None:
    w = world
    _env(monkeypatch, PYCARET_EVALUATION_MODE="true")
    url = RUNTIMES.format(ws=w.ws)
    r = w.client.post(url, json={"name": "a", "max_replicas": 3}, headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "serving_replicas_limit"
    assert r.json()["params"]["max"] == 1
    _runtime(w, "a")
    r = w.client.post(url, json={"name": "b"}, headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "serving_runtime_limit_reached"
    usage = w.client.get(f"/api/v1/workspaces/{w.ws}/billing", headers=w.h("admin")).json()["usage"]
    by_key = {u["key"]: u for u in usage}
    assert by_key["serving_runtimes"]["current"] == 1 and by_key["serving_runtimes"]["max"] == 1
    assert by_key["stream_consumers"]["max"] == 2


# ================================================================== deployment serving + gateway


def test_serving_config_defaults_and_validation(world: World, fake) -> None:
    w = world
    dep, _ = _deployment(w)
    body = w.client.get(SERVING.format(dep=dep), headers=w.h("viewer")).json()
    assert body["config"]["mode"] == "in_process" and body["slo"]["state"] == "off"
    assert body["rollout"] is None and body["launcher"] == "external"
    r = w.client.put(SERVING.format(dep=dep), json={"mode": "dedicated"}, headers=w.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "serving_runtime_required"
    r = w.client.put(SERVING.format(dep=dep), json={"mode": "x"}, headers=w.h("editor"))
    assert r.json()["code"] == "serving_mode_invalid"
    assert w.client.put(SERVING.format(dep=dep), json={}, headers=w.h("wsviewer")).status_code == 403
    r = w.client.put(
        SERVING.format(dep=dep),
        json={"batching": {"enabled": True, "max_rows": 64, "window_ms": 5}, "slo": {"p95_ms": 100, "error_rate": 0.02}},
        headers=w.h("editor"),
    )
    cfg = r.json()["config"]
    assert cfg["batching"] == {"enabled": True, "max_rows": 64, "window_ms": 5}
    assert cfg["slo"]["p95_ms"] == 100 and r.json()["slo"]["state"] == "no_data"
    # In-process deployments keep answering as before.
    assert _predict(w, "dep-s").json()["predictions"][0]["prediction"] == "champ"


def test_dedicated_without_configuration_falls_back_or_refuses(world: World, fake) -> None:
    w = world
    dep, _ = _deployment(w)
    rt = _runtime(w)
    w.client.put(SERVING.format(dep=dep), json={"mode": "dedicated", "runtime_id": rt["id"]}, headers=w.h("editor"))
    # No token on this server: the in-process fallback answers.
    r = _predict(w, "dep-s")
    assert r.status_code == 200 and r.json()["predictions"][0]["prediction"] == "champ"
    w.client.put(SERVING.format(dep=dep), json={"fallback_in_process": False}, headers=w.h("editor"))
    r = _predict(w, "dep-s")
    assert r.status_code == 503 and r.json()["code"] == "serving_runtime_not_configured"


class FakeRuntime:
    """An httpx MockTransport standing in for a runtime process."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/readyz":
            return httpx.Response(200, json={"ready": True, "models_loaded": 1, "errors": {}})
        if self.mode == "down":
            raise httpx.ConnectError("refused", request=request)
        if self.mode == "slow":
            raise httpx.ReadTimeout("slow", request=request)
        if self.mode == "schema":
            return httpx.Response(
                422,
                json={
                    "error": {
                        "code": "predict_missing_columns",
                        "message": "the input is missing 1 column(s) the model was trained on: x",
                        "params": {"columns": ["x"]},
                    }
                },
            )
        body = json.loads(request.content or b"{}")
        if request.url.path.endswith("/load"):
            return httpx.Response(200, json={"model": "m", "loaded": True, "input_columns": ["x"]})
        rows = body.get("rows") or []
        tag = "remote-chall" if body.get("path") == CHALL else "remote"
        return httpx.Response(
            200,
            json={
                "model": body.get("model"),
                "request_id": "r",
                "predictions": [{"index": i, "prediction": tag} for i, _ in enumerate(rows)],
                "latency_ms": 3.5,
                "ignored_columns": [],
                "input_columns": ["x"],
            },
        )


@pytest.fixture
def remote(monkeypatch) -> FakeRuntime:
    from pycaret_server.serving_ops import gateway

    _env(
        monkeypatch,
        PYCARET_SERVING_RUNTIME_TOKEN="shared-token",
        PYCARET_SERVING_RUNTIME_URL_TEMPLATE="http://serving-{name}.test:8040",
    )
    fake_rt = FakeRuntime()
    gateway.reset_client()
    gateway._client = httpx.Client(transport=httpx.MockTransport(fake_rt.handler))
    gateway._columns_cache.clear()
    return fake_rt


def _dedicated(w: World, **cfg) -> tuple[str, dict]:
    dep, _ = _deployment(w)
    rt = _runtime(w)
    r = w.client.put(
        SERVING.format(dep=dep), json={"mode": "dedicated", "runtime_id": rt["id"], **cfg}, headers=w.h("editor")
    )
    assert r.status_code == 200, r.text
    return dep, rt


def test_gateway_routes_to_the_runtime(world: World, fake, remote: FakeRuntime) -> None:
    w = world
    dep, _rt = _dedicated(w, batching={"enabled": True, "max_rows": 32, "window_ms": 4})
    r = _predict(w, "dep-s")
    assert r.status_code == 200, r.text
    assert r.json()["predictions"][0]["prediction"] == "remote"
    sent = [q for q in remote.requests if q.url.path == "/v1/predict"][-1]
    assert sent.url.host == "serving-fraud.test"
    assert sent.headers["authorization"] == "Bearer shared-token"
    body = json.loads(sent.content)
    assert body["model"] == "dep-s" and body["path"] == CHAMP
    assert body["batching"] == {"enabled": True, "max_rows": 32, "window_ms": 4}
    assert fake["calls"] == [], "the in-process registry should not have scored this"
    # Logged like any online call (monitoring stays in the gateway).
    from pycaret_server.db import PredictionLog

    with _session() as db:
        logs = db.query(PredictionLog).filter(PredictionLog.deployment_id == dep).all()
        assert len(logs) == 1 and logs[0].status == "ok" and logs[0].latency_ms == 3.5


def test_gateway_fallback_unavailable_timeout_and_schema(world: World, fake, remote: FakeRuntime) -> None:
    from pycaret_server.serving_ops import gateway

    w = world
    dep, _rt = _dedicated(w)
    remote.mode = "down"
    r = _predict(w, "dep-s")
    assert r.status_code == 200 and r.json()["predictions"][0]["prediction"] == "champ"
    assert gateway.stats["fallbacks"] >= 1
    w.client.put(SERVING.format(dep=dep), json={"fallback_in_process": False}, headers=w.h("editor"))
    r = _predict(w, "dep-s")
    assert r.status_code == 503 and r.json()["code"] == "serving_runtime_unavailable"
    assert r.headers.get("retry-after") == "5"
    remote.mode = "slow"
    r = _predict(w, "dep-s")
    assert r.status_code == 504 and r.json()["code"] == "serving_runtime_timeout"
    remote.mode = "schema"
    r = _predict(w, "dep-s")
    assert r.status_code == 422 and r.json()["code"] == "predict_missing_columns"
    # Runtime failures count as failed requests of the deployment (SLOs, rollout guards).
    from pycaret_server.db import PredictionLog

    with _session() as db:
        errs = (
            db.query(PredictionLog)
            .filter(PredictionLog.deployment_id == dep, PredictionLog.status == "error")
            .count()
        )
    assert errs >= 3


def test_multi_model_endpoint_and_challenger_on_runtime(world: World, fake, remote: FakeRuntime) -> None:
    w = world
    dep, rt = _dedicated(w)
    url = f"/api/v1/serving-runtimes/{rt['id']}/predict"
    r = w.client.post(url, json={"model": "dep-s", "rows": [{"x": 1}]}, headers=w.h("editor"))
    assert r.status_code == 200, r.text
    assert r.json()["endpoint_slug"] == "dep-s" and r.json()["predictions"][0]["prediction"] == "remote"
    r = w.client.post(url, json={"model": "nope", "rows": [{"x": 1}]}, headers=w.h("editor"))
    assert r.status_code == 404 and r.json()["code"] == "serving_model_not_on_runtime"
    assert w.client.post(url, json={"model": "dep-s", "rows": [{"x": 1}]}).status_code == 401
    # A 100 % split challenger on a dedicated deployment is scored by the runtime too.
    pid = _pipeline(w, "chall", CHALL)
    r = w.client.post(
        f"/api/v1/deployments/{dep}/challengers",
        json={"pipeline_id": pid, "mode": "split", "split_percent": 100},
        headers=w.h("editor"),
    )
    assert r.status_code == 201, r.text
    assert _predict(w, "dep-s").json()["predictions"][0]["prediction"] == "remote-chall"


# ================================================================== SLOs


def _logs(dep: str, ws: str, n: int, *, latency: float = 10.0, status: str = "ok", source=None, ago: int = 5) -> None:
    from pycaret_server.db import PredictionLog

    with _session() as db:
        for i in range(n):
            db.add(
                PredictionLog(
                    deployment_id=dep,
                    workspace_id=ws,
                    request_id=f"r{i}-{time.time_ns()}",
                    n_rows=1,
                    latency_ms=latency if status == "ok" else None,
                    status=status,
                    source=source,
                    created_at=datetime.now(UTC) - timedelta(seconds=ago),
                )
            )
        db.commit()


def test_slo_breach_alerts_and_recovery(world: World, fake, hooks) -> None:
    from pycaret_server.db import MetricPoint
    from pycaret_server.serving_ops import slo

    w = world
    dep, _ = _deployment(w)
    w.client.put(SERVING.format(dep=dep), json={"slo": {"p95_ms": 50, "window_seconds": 300}}, headers=w.h("editor"))
    _logs(dep, w.ws, 30, latency=120.0)
    _logs(dep, w.ws, 30, latency=999.0, source="batch")  # batch runs never count
    with _session() as db:
        changes = slo.check_all(db)
    assert [c["event"] for c in changes] == ["deployment.slo_breached"]
    assert ("deployment.slo_breached", changes[0]["payload"]) in hooks
    body = w.client.get(SERVING.format(dep=dep), headers=w.h("viewer")).json()
    assert body["slo"]["state"] == "breach" and body["slo"]["requests"] == 30
    assert body["slo"]["p95_ms"] == 120.0 and body["slo"]["breached_at"]
    with _session() as db:
        # Evaluated again with no change: no second alert.
        assert slo.check_all(db) == []
        pts = db.query(MetricPoint).filter(MetricPoint.deployment_id == dep, MetricPoint.metric == "slo_breach").all()
        assert [p.value for p in pts] == [1.0]
    w.client.put(SERVING.format(dep=dep), json={"slo": {"p95_ms": 500}}, headers=w.h("editor"))
    with _session() as db:
        changes = slo.check_all(db)
    assert [c["event"] for c in changes] == ["deployment.slo_recovered"]


def test_slo_error_rate_target(world: World, fake, hooks) -> None:
    from pycaret_server.serving_ops import slo

    w = world
    dep, _ = _deployment(w)
    w.client.put(SERVING.format(dep=dep), json={"slo": {"error_rate": 0.1}}, headers=w.h("editor"))
    _logs(dep, w.ws, 20)
    _logs(dep, w.ws, 10, status="error", source="stream")
    with _session() as db:
        assert [c["event"] for c in slo.check_all(db)] == ["deployment.slo_breached"]


# ================================================================== rollouts


def _challenger(w: World, dep: str, path: str = CHALL) -> tuple[str, str]:
    pid = _pipeline(w, "chall", path)
    r = w.client.post(f"/api/v1/deployments/{dep}/challengers", json={"pipeline_id": pid}, headers=w.h("editor"))
    assert r.status_code == 201, r.text
    return r.json()["id"], pid


def _challenger_logs(cid: str, dep: str, n: int, *, status: str = "ok", latency: float = 5.0) -> None:
    from pycaret_server.db import ChallengerLog

    with _session() as db:
        for i in range(n):
            db.add(
                ChallengerLog(
                    challenger_id=cid,
                    deployment_id=dep,
                    request_id=f"c{i}-{time.time_ns()}",
                    served=True,
                    n_rows=1,
                    latency_ms=latency if status == "ok" else None,
                    status=status,
                )
            )
        db.commit()


def _action(w: World, rid: str, action: str, who: str = "admin"):
    return w.client.post(f"/api/v1/rollouts/{rid}/{action}", headers=w.h(who))


def test_canary_steps_promotes_and_completes(world: World, fake, hooks) -> None:
    from pycaret_server.db import Deployment, DeploymentChallenger

    w = world
    dep, champ_pid = _deployment(w)
    cid, chall_pid = _challenger(w, dep)
    url = f"/api/v1/deployments/{dep}/rollouts"
    r = w.client.post(url, json={"challenger_id": cid, "strategy": "canary"}, headers=w.h("editor"))
    assert r.status_code == 403 and r.json()["code"] == "rollout_admins_only"
    r = w.client.post(
        url,
        json={"challenger_id": cid, "strategy": "canary", "steps": [10, 50], "step_seconds": 60},
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    ro = r.json()
    assert ro["state"] == "running" and ro["current_percent"] == 10 and ro["guard"]["min_requests"] == 50
    assert hooks and hooks[-1][0] == "deployment.rollout_started"
    with _session() as db:
        assert db.get(DeploymentChallenger, cid).split_percent == 10
    r = w.client.post(url, json={"challenger_id": cid}, headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "rollout_already_running"
    # Within the bake time the tick changes nothing.
    from pycaret_server.serving_ops import rollouts

    with _session() as db:
        assert rollouts.advance_all(db) == 1
    assert w.client.get(url, headers=w.h("viewer")).json()["items"][0]["current_percent"] == 10
    ro = _action(w, ro["id"], "advance").json()
    assert ro["current_percent"] == 50 and ro["step_index"] == 1
    ro = _action(w, ro["id"], "advance").json()
    assert ro["state"] == "verifying" and ro["current_percent"] == 100
    with _session() as db:
        d = db.get(Deployment, dep)
        assert d.pipeline_id == chall_pid
        former = db.query(DeploymentChallenger).filter(DeploymentChallenger.deployment_id == dep).one()
        assert former.pipeline_id == champ_pid and former.former_champion
    assert _predict(w, "dep-s").json()["predictions"][0]["prediction"] == "chall"
    ro = _action(w, ro["id"], "advance").json()
    assert ro["state"] == "completed" and ro["finished_at"]
    assert [e["event"] for e in ro["history"]] == ["started", "step", "promoted", "completed"]
    assert any(e == "deployment.rollout_completed" for e, _ in hooks)
    r = _action(w, ro["id"], "rollback")
    assert r.status_code == 409 and r.json()["code"] == "rollout_not_active"


def test_canary_rolls_back_automatically_on_errors(world: World, fake, hooks) -> None:
    from pycaret_server.db import DeploymentChallenger
    from pycaret_server.serving_ops import rollouts

    w = world
    dep, _ = _deployment(w)
    cid, _ = _challenger(w, dep)
    r = w.client.post(
        f"/api/v1/deployments/{dep}/rollouts",
        json={"challenger_id": cid, "guard": {"max_error_rate": 0.1, "min_requests": 10}},
        headers=w.h("admin"),
    )
    ro = r.json()
    _challenger_logs(cid, dep, 8)
    _challenger_logs(cid, dep, 4, status="error")
    with _session() as db:
        rollouts.advance_all(db)
    got = w.client.get(f"/api/v1/deployments/{dep}/rollouts", headers=w.h("viewer")).json()["items"][0]
    assert got["id"] == ro["id"] and got["state"] == "rolled_back"
    assert got["reason"] == "error_rate_above_guard" and got["current_percent"] == 0
    assert got["last_check"]["requests"] == 12
    with _session() as db:
        c = db.get(DeploymentChallenger, cid)
        assert c.mode == "paused" and c.split_percent == 0
    assert any(e == "deployment.rollout_rolled_back" for e, _ in hooks)


def test_canary_latency_guard(world: World, fake) -> None:
    from pycaret_server.serving_ops import rollouts

    w = world
    dep, _ = _deployment(w)
    cid, _ = _challenger(w, dep)
    w.client.post(
        f"/api/v1/deployments/{dep}/rollouts",
        json={"challenger_id": cid, "guard": {"max_p95_ms": 100, "min_requests": 5}},
        headers=w.h("admin"),
    )
    _challenger_logs(cid, dep, 10, latency=400.0)
    with _session() as db:
        rollouts.advance_all(db)
    got = w.client.get(f"/api/v1/deployments/{dep}/rollouts", headers=w.h("viewer")).json()["items"][0]
    assert got["state"] == "rolled_back" and got["reason"] == "latency_above_guard"


def test_blue_green_switch_and_rollback_after_verification_breach(world: World, fake, hooks) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.serving_ops import rollouts

    w = world
    dep, champ_pid = _deployment(w)
    cid, chall_pid = _challenger(w, dep)
    r = w.client.post(
        f"/api/v1/deployments/{dep}/rollouts",
        json={"challenger_id": cid, "strategy": "blue_green", "guard": {"max_error_rate": 0.2, "min_requests": 10}},
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    ro = r.json()
    assert ro["state"] == "verifying" and ro["current_percent"] == 100 and ro["steps"] == []
    with _session() as db:
        assert db.get(Deployment, dep).pipeline_id == chall_pid
    # The new champion fails in verification: the former one comes back.
    _logs(dep, w.ws, 5)
    _logs(dep, w.ws, 10, status="error", ago=0)
    with _session() as db:
        rollouts.advance_all(db)
    got = w.client.get(f"/api/v1/deployments/{dep}/rollouts", headers=w.h("viewer")).json()["items"][0]
    assert got["state"] == "rolled_back" and got["reason"] == "error_rate_above_guard"
    with _session() as db:
        assert db.get(Deployment, dep).pipeline_id == champ_pid
    assert _predict(w, "dep-s").json()["predictions"][0]["prediction"] == "champ"


def test_rollout_pause_resume_manual_rollback(world: World, fake) -> None:
    w = world
    dep, _ = _deployment(w)
    cid, _ = _challenger(w, dep)
    ro = w.client.post(f"/api/v1/deployments/{dep}/rollouts", json={"challenger_id": cid}, headers=w.h("admin")).json()
    assert _action(w, ro["id"], "resume").json()["code"] == "rollout_not_paused"
    ro = _action(w, ro["id"], "pause", who="editor").json()
    assert ro["state"] == "paused" and ro["current_percent"] == 10
    assert _action(w, ro["id"], "resume", who="editor").status_code == 403
    ro = _action(w, ro["id"], "resume").json()
    assert ro["state"] == "running"
    assert _action(w, ro["id"], "jump").json()["code"] == "rollout_action_unknown"
    ro = _action(w, ro["id"], "rollback", who="editor").json()
    assert ro["state"] == "rolled_back" and ro["reason"] == "manual"


def test_rollout_respects_approvals_and_split_cap(world: World, fake, monkeypatch) -> None:
    w = world
    dep, _ = _deployment(w)
    cid, _ = _challenger(w, dep)
    url = f"/api/v1/deployments/{dep}/rollouts"
    r = w.client.post(url, json={"challenger_id": cid, "steps": [10, 120]}, headers=w.h("admin"))
    assert r.status_code == 400 and r.json()["code"] == "rollout_steps_invalid"
    r = w.client.post(url, json={"challenger_id": cid, "step_seconds": 1}, headers=w.h("admin"))
    assert r.status_code == 400 and r.json()["code"] == "rollout_step_seconds_invalid"
    r = w.client.post(url, json={"challenger_id": "nope"}, headers=w.h("admin"))
    assert r.status_code == 404
    from pycaret_server import model_approvals

    # Approvals on (decisions 2026-12-09): a rollout is allowed once the challenger is approved.
    monkeypatch.setattr(model_approvals, "is_required", lambda db, ws: True)
    monkeypatch.setattr(model_approvals, "model_is_approved", lambda db, ws, pid: False)
    r = w.client.post(url, json={"challenger_id": cid}, headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "challenger_not_approved"
    monkeypatch.setattr(model_approvals, "model_is_approved", lambda db, ws, pid: True)
    r = w.client.post(url, json={"challenger_id": cid}, headers=w.h("admin"))
    assert r.status_code == 201, r.text


# ================================================================== async


def _wait_async(w: World, aid: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = w.client.get(f"/api/v1/async-predictions/{aid}", headers=w.h("editor")).json()
        if body["status"] not in ("queued", "running"):
            return body
        time.sleep(0.1)
    raise AssertionError("queued prediction did not finish")


def test_async_prediction_poll(world: World, fake, hooks) -> None:
    from pycaret_server.db import PredictionLog

    w = world
    dep, _ = _deployment(w)
    r = w.client.post("/api/v1/deployments/dep-s/predict-async", json={"rows": [{"x": 1}, {"x": 2}]}, headers=w.h("editor"))
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued" and body["callback_secret"] is None
    assert body["status_url"].endswith(body["id"])
    done = _wait_async(w, body["id"])
    assert done["status"] == "succeeded" and done["n_rows"] == 2
    assert [p["prediction"] for p in done["result"]["predictions"]] == ["champ", "champ"]
    with _session() as db:
        logs = db.query(PredictionLog).filter(PredictionLog.deployment_id == dep).all()
        assert [l.source for l in logs] == ["async"]
    items = w.client.get(f"/api/v1/deployments/{dep}/async-predictions", headers=w.h("viewer")).json()["items"]
    assert items[0]["id"] == body["id"] and "result" not in items[0]
    assert w.client.get(f"/api/v1/async-predictions/{body['id']}", headers=w.h("outsider")).status_code in (403, 404)
    assert any(e == "async_prediction.finished" for e, _ in hooks)


def test_async_prediction_failure_is_recorded(world: World, fake) -> None:
    w = world
    _deployment(w)
    fake["fail"].add(CHAMP)
    r = w.client.post("/api/v1/deployments/dep-s/predict-async", json={"rows": [{"x": 1}]}, headers=w.h("editor"))
    done = _wait_async(w, r.json()["id"])
    assert done["status"] == "failed" and done["result"] is None
    assert done["error"]["code"] == "prediction_failed"


def test_async_validation_and_caps(world: World, fake, monkeypatch) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.serving_ops.models import AsyncPrediction

    w = world
    dep, _ = _deployment(w)
    url = "/api/v1/deployments/dep-s/predict-async"
    assert w.client.post(url, json={"rows": [{"x": 1}]}).status_code == 401
    assert w.client.post(url, json={"rows": []}, headers=w.h("editor")).status_code == 400
    r = w.client.post(url, json={"rows": [{"x": 1}], "callback_url": "http://127.0.0.1/hook"}, headers=w.h("editor"))
    assert r.status_code == 422 and r.json()["code"] == "destination_not_allowed"
    _env(monkeypatch, PYCARET_ASYNC_PREDICT_MAX_ROWS="2")
    r = w.client.post(url, json={"rows": [{"x": 1}] * 3}, headers=w.h("editor"))
    assert r.status_code == 413 and r.json()["code"] == "async_predict_too_many_rows"
    _env(monkeypatch, PYCARET_ASYNC_PREDICT_MAX_PENDING="1")
    with _session() as db:
        d = db.get(Deployment, dep)
        db.add(
            AsyncPrediction(
                deployment_id=d.id,
                workspace_id=d.workspace_id,
                status="queued",
                rows=[{"x": 1}],
                n_rows=1,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        db.commit()
    r = w.client.post(url, json={"rows": [{"x": 1}]}, headers=w.h("editor"))
    assert r.status_code == 429 and r.json()["code"] == "async_predict_queue_full"
    assert w.client.post(url, json={"rows": [{"x": 1}]}, headers=w.h("outsider")).status_code == 404


def test_async_callback_is_signed(world: World, fake, monkeypatch) -> None:
    import hashlib
    import hmac

    from pycaret_server.security import egress
    from pycaret_server.serving_ops import async_predict

    sent: list = []

    class FakeClient:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, content, headers):
            sent.append((url, content, headers))
            return httpx.Response(200)

    monkeypatch.setattr(egress, "guarded_http_client", lambda **kw: FakeClient(**kw))
    w = world
    _deployment(w)
    r = w.client.post(
        "/api/v1/deployments/dep-s/predict-async",
        json={"rows": [{"x": 1}], "callback_url": "https://hooks.example.com/done"},
        headers=w.h("editor"),
    )
    assert r.status_code == 202, r.text
    secret = r.json()["callback_secret"]
    assert secret
    done = _wait_async(w, r.json()["id"])
    assert done["callback_status"] == "delivered"
    url, content, headers = sent[0]
    assert url == "https://hooks.example.com/done"
    assert headers["X-Mymlflow-Event"] == "async_prediction.finished"
    expected = "sha256=" + hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()
    assert headers["X-Mymlflow-Signature"] == expected
    assert json.loads(content)["result"]["predictions"][0]["prediction"] == "champ"
    assert async_predict.signature(secret, content) == expected


def test_async_expiry(world: World, fake) -> None:
    from pycaret_server.serving_ops import async_predict
    from pycaret_server.serving_ops.models import AsyncPrediction

    w = world
    _deployment(w)
    r = w.client.post("/api/v1/deployments/dep-s/predict-async", json={"rows": [{"x": 1}]}, headers=w.h("editor"))
    aid = r.json()["id"]
    _wait_async(w, aid)
    with _session() as db:
        a = db.get(AsyncPrediction, aid)
        a.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
        assert async_predict.expire(db) == 1
    body = w.client.get(f"/api/v1/async-predictions/{aid}", headers=w.h("editor")).json()
    assert body["status"] == "expired" and body["result"] is None


# ================================================================== streams


def _consumer_row(w: World, dep: str, **cfg) -> str:
    from pycaret_server.serving_ops.models import StreamConsumer

    with _session() as db:
        c = StreamConsumer(
            deployment_id=dep,
            workspace_id=w.ws,
            name="c",
            kind="redis_streams",
            config={"input": "in", "output": "out", "max_batch": 10, "max_per_second": 1000, **cfg},
            enabled=True,
            state="stopped",
            processed_messages=0,
            processed_rows=0,
            error_count=0,
        )
        db.add(c)
        db.commit()
        return c.id


def test_stream_consumer_api(world: World, fake, monkeypatch) -> None:
    from pycaret_server.serving_ops.streams.sources import kafka_available

    w = world
    dep, _ = _deployment(w)
    url = f"/api/v1/deployments/{dep}/stream-consumers"
    listing = w.client.get(url, headers=w.h("viewer")).json()
    assert listing["items"] == [] and listing["platform_available"] is False
    r = w.client.post(url, json={"name": "p", "kind": "platform", "input": "in"}, headers=w.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "stream_backend_unavailable"
    r = w.client.post(
        url, json={"name": "r", "kind": "redis_streams", "input": "in", "url": "redis://10.0.0.5:6379/0"}, headers=w.h("editor")
    )
    assert r.status_code == 422 and r.json()["code"] == "stream_host_not_allowed"
    r = w.client.post(url, json={"name": "r", "kind": "redis_streams", "input": "in", "url": "http://x"}, headers=w.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "stream_url_invalid"
    r = w.client.post(url, json={"name": "r", "kind": "redis_streams", "input": "bad name!"}, headers=w.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "stream_name_invalid"
    _env(monkeypatch, PYCARET_STREAM_ALLOWED_HOSTS='["10.0.0.5"]')
    r = w.client.post(
        url,
        json={
            "name": "orders",
            "kind": "redis_streams",
            "input": "orders.in",
            "output": "orders.out",
            "url": "redis://:pw@10.0.0.5:6379/0",
            "max_batch": 20,
        },
        headers=w.h("editor"),
    )
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["has_secret"] is True and c["enabled"] is False and c["state"] == "stopped"
    assert "pw@" not in r.text
    r = w.client.post(url, json={"name": "k", "kind": "kafka", "input": "t", "hosts": "b1.example.com:9092"}, headers=w.h("editor"))
    if kafka_available():
        assert r.status_code == 201, r.text
        assert r.json()["hosts"] == "b1.example.com:9092"
    else:
        assert r.status_code == 409 and r.json()["code"] == "stream_kafka_unavailable"
    r = w.client.patch(f"/api/v1/stream-consumers/{c['id']}", json={"enabled": True, "max_per_second": 5}, headers=w.h("editor"))
    assert r.json()["enabled"] is True and r.json()["max_per_second"] == 5
    assert w.client.patch(f"/api/v1/stream-consumers/{c['id']}", json={}, headers=w.h("wsviewer")).status_code == 403
    assert w.client.delete(f"/api/v1/stream-consumers/{c['id']}", headers=w.h("editor")).status_code == 204


def test_stream_consumer_limit(world: World, fake, monkeypatch) -> None:
    w = world
    dep, _ = _deployment(w)
    _env(monkeypatch, PYCARET_EVALUATION_MODE="true", PYCARET_STREAM_ALLOWED_HOSTS='["10.0.0.5"]')
    url = f"/api/v1/deployments/{dep}/stream-consumers"
    body = {"kind": "redis_streams", "input": "in", "url": "redis://10.0.0.5:6379/0"}
    for i in range(2):
        assert w.client.post(url, json={"name": f"c{i}", **body}, headers=w.h("editor")).status_code == 201
    r = w.client.post(url, json={"name": "c3", **body}, headers=w.h("editor"))
    assert r.status_code == 402 and r.json()["code"] == "stream_consumer_limit_reached"


def test_consumer_runner_scores_writes_records_and_acks(world: World, fake) -> None:
    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod
    from pycaret_server.serving_ops.models import StreamConsumer
    from pycaret_server.serving_ops.streams.consumer import ConsumerRunner
    from pycaret_server.serving_ops.streams.sources import MemorySource

    w = world
    dep, _ = _deployment(w)
    cid = _consumer_row(w, dep)
    src = MemorySource()
    src.push('{"rows": [{"x": 1}, {"x": 2}]}', key="k1")
    src.push("not json")
    src.push(json.dumps({"x": 3}))
    runner = ConsumerRunner(cid, sess_mod.session_factory, source=src)
    assert runner.run_batch() == 3
    assert src.acked == ["1-0", "2-0", "3-0"]
    out = [(k, json.loads(v)) for k, v in src.output]
    assert out[0][0] == "k1" and [p["prediction"] for p in out[0][1]["predictions"]] == ["champ", "champ"]
    assert out[0][1]["input_id"] == "1-0" and out[0][1]["deployment"] == "dep-s"
    assert out[1][1]["error"]["code"] == "stream_message_not_json"
    assert [p["index"] for p in out[2][1]["predictions"]] == [0]
    with _session() as db:
        c = db.get(StreamConsumer, cid)
        assert (c.processed_messages, c.processed_rows, c.error_count, c.state) == (3, 3, 1, "running")
        logs = db.query(PredictionLog).filter(PredictionLog.deployment_id == dep).all()
        assert sorted(l.source for l in logs) == ["stream", "stream"]
    # Nothing new: nothing written.
    assert runner.run_batch() == 0


def test_consumer_runner_model_failure_per_message_and_disabled(world: World, fake) -> None:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.serving_ops.models import StreamConsumer
    from pycaret_server.serving_ops.streams.consumer import ConsumerRunner
    from pycaret_server.serving_ops.streams.sources import MemorySource

    w = world
    dep, _ = _deployment(w)
    cid = _consumer_row(w, dep)
    fake["fail"].add(CHAMP)
    src = MemorySource(['{"x": 1}'])
    runner = ConsumerRunner(cid, sess_mod.session_factory, source=src)
    assert runner.run_batch() == 1
    assert json.loads(src.output[0][1])["error"]["code"] == "prediction_failed"
    with _session() as db:
        db.get(StreamConsumer, cid).enabled = False
        db.commit()
    src.push('{"x": 2}')
    assert runner.run_batch() == 0 and len(src.output) == 1


def test_consumer_runner_stops_at_the_monthly_volume(world: World, fake, monkeypatch) -> None:
    from pycaret_server.billing import account_limits
    from pycaret_server.db import session as sess_mod
    from pycaret_server.errors import ApiError
    from pycaret_server.serving_ops.models import StreamConsumer
    from pycaret_server.serving_ops.streams import consumer as consumer_mod
    from pycaret_server.serving_ops.streams.sources import MemorySource

    def over(db, ws, adding):
        raise ApiError(429, "monthly_prediction_limit_reached", "over", used=1, cap=1)

    monkeypatch.setattr(account_limits, "check_endpoint_predictions", over)
    w = world
    dep, _ = _deployment(w)
    cid = _consumer_row(w, dep)
    src = MemorySource(['{"x": 1}'])
    assert consumer_mod.ConsumerRunner(cid, sess_mod.session_factory, source=src).run_batch() == 0
    assert src.acked == [] and src.output == []
    with _session() as db:
        c = db.get(StreamConsumer, cid)
        assert c.state == "error" and c.last_error.startswith("monthly_prediction_limit_reached")


def test_supervisor_leases(world: World) -> None:
    from pycaret_server.serving_ops.streams.supervisor import claim, release

    w = world
    dep, _ = _deployment(w)
    cid = _consumer_row(w, dep)
    with _session() as db:
        assert claim(db, cid, "a") is True
        assert claim(db, cid, "b") is False
        assert claim(db, cid, "a") is True  # renew
        release(db, cid, "a")
        assert claim(db, cid, "b") is True


# ================================================================== load test, tick, misc


def test_load_test_endpoint(world: World, fake, monkeypatch) -> None:
    w = world
    dep, _ = _deployment(w)
    url = f"/api/v1/deployments/{dep}/load-test"
    r = w.client.post(url, json={"requests": 20, "concurrency": 4, "rows": [{"x": 1}]}, headers=w.h("editor"))
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["requests"] == 20 and rep["ok"] == 20 and rep["backend"] == "in_process"
    assert set(rep["latency_ms"]) == {"min", "mean", "p50", "p95", "p99", "max"}
    assert w.client.get(SERVING.format(dep=dep), headers=w.h("viewer")).json()["last_load_test"]["requests"] == 20
    from pycaret_server.db import PredictionLog

    with _session() as db:
        assert db.query(PredictionLog).filter(PredictionLog.deployment_id == dep).count() == 0
    assert w.client.post(url, json={"requests": 5}, headers=w.h("wsviewer")).status_code == 403
    r = w.client.post(url, json={"requests": 5}, headers=w.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "load_test_rows_invalid"
    r = w.client.post(url, json={"requests": 5, "concurrency": 999, "rows": [{"x": 1}]}, headers=w.h("editor"))
    assert r.status_code == 400 and r.json()["code"] == "serving_value_out_of_range"
    _env(monkeypatch, PYCARET_EVALUATION_MODE="true")
    r = w.client.post(url, json={"requests": 500, "rows": [{"x": 1}]}, headers=w.h("editor"))
    assert r.status_code == 402 and r.json()["code"] == "load_test_requests_limit"


def test_serving_tick_runs_every_part(world: World, fake) -> None:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.serving_ops.tick import run_tick

    w = world
    _deployment(w)
    _runtime(w)
    out = run_tick(sess_mod.session_factory)
    # deploy_targets: status sync of models deployed to customer platforms (deploytargets)
    assert set(out) == {"rollouts", "slo", "autoscale", "async_expired", "async_requeued", "runtimes", "streams", "deploy_targets"}
    assert "failed" not in out.values()


def test_new_webhook_events_and_demo_restrictions() -> None:
    from pycaret_server.api.webhooks import VALID_EVENT_TYPES
    from pycaret_server.demo import route_restriction

    for ev in (
        "deployment.slo_breached",
        "deployment.slo_recovered",
        "deployment.rollout_started",
        "deployment.rollout_completed",
        "deployment.rollout_rolled_back",
        "async_prediction.finished",
    ):
        assert ev in VALID_EVENT_TYPES
    assert route_restriction("POST", "/api/v1/deployments/{endpoint_slug}/predict-async")
    assert route_restriction("POST", "/api/v1/workspaces/{workspace_id}/serving-runtimes")
    assert route_restriction("GET", "/api/v1/deployments/{deployment_id}/serving") is None


def test_openapi_has_the_serving_tag(client) -> None:  # noqa: F811
    spec = client.get("/api/v1/openapi.json")
    if spec.status_code != 200:
        spec = client.get("/openapi.json")
    data = spec.json()
    assert any(t["name"] == "serving" for t in data.get("tags", []))
    ops = [
        op
        for path, item in data["paths"].items()
        if "serving-runtimes" in path or path.endswith("/rollouts") or "predict-async" in path
        for op in item.values()
        if isinstance(op, dict)
    ]
    # /serving-runtimes/{id}/apply-to-target belongs to the deploy-targets tag (deploytargets)
    assert ops and all(op.get("summary") and {"serving", "deploy-targets"} & set(op.get("tags", [])) for op in ops)
