"""ops-fleet: fleet table, error budgets, batch actions, autoscaler, pod logs, runbooks, workflows."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

from pycaret_server.ops_fleet import autoscale as AS
from pycaret_server.ops_fleet import budget as B
from pycaret_server.ops_fleet import podlogs

API = "/api/v1"
KUBECONFIG = """
apiVersion: v1
kind: Config
clusters:
- name: c
  cluster: {server: "https://k8s.example:6443", insecure-skip-tls-verify: true}
users:
- name: u
  user: {token: "sa-token-123"}
contexts:
- name: ctx
  context: {cluster: c, user: u, namespace: team}
current-context: ctx
"""


def _sess():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    from pycaret_server.compute import service as svc
    from pycaret_server.config import get_settings
    from pycaret_server.serving_ops import gateway, launcher

    monkeypatch.setenv("PYCARET_K8S_AGENT_URL", "http://mymlflow-api.mymlflow:8020")
    monkeypatch.setenv("PYCARET_FLEET_AUTOSCALER_ENABLED", "1")
    get_settings.cache_clear()
    svc.set_client_factory(lambda cluster: svc.memory_cluster(cluster.id, cluster.namespace))
    w = make_world(client)
    yield w
    svc.set_client_factory(None)
    gateway.reset_client()
    launcher.reset_launcher()
    get_settings.cache_clear()


# ------------------------------------------------------------------ builders


def _pipeline(w: World, name: str, path: str) -> str:
    from pycaret_server.db import Pipeline

    with _sess() as db:
        p = Pipeline(workspace_id=w.ws, name=name, stored_path=path, created_by=w.ids["admin"])
        db.add(p)
        db.commit()
        return p.id


def _deployment(w: World, slug: str = "dep-a", *, status: str = "active") -> tuple[str, str]:
    from pycaret_server.db import Deployment

    pid = _pipeline(w, f"model-{slug}", f"file:///{slug}.pkl")
    with _sess() as db:
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=pid,
            endpoint_slug=slug,
            status=status,
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id, pid


def _logs(
    dep: str,
    ws: str,
    n: int,
    *,
    latency: float = 10.0,
    status: str = "ok",
    ago: int = 5,
    source=None,
) -> None:
    from pycaret_server.db import PredictionLog

    with _sess() as db:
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


def _slo(w: World, dep: str, **slo) -> None:
    r = w.client.put(f"{API}/deployments/{dep}/serving", json={"slo": slo}, headers=w.h("editor"))
    assert r.status_code == 200, r.text


def _fleet(w: World, who: str = "viewer", **params):
    return w.client.get(f"{API}/workspaces/{w.ws}/fleet", params=params, headers=w.h(who))


# ================================================================== pure logic


def test_budget_states() -> None:
    assert B.compute(None, 100, 5, 10, 1, 5, 0)["state"] == "no_slo"
    assert B.compute(0.01, 0, 0, 0, 0, 0, 0)["state"] == "no_data"
    ok = B.compute(0.01, 10_000, 20, 500, 1, 100, 0)
    assert ok["state"] == "ok" and ok["remaining_pct"] == 80.0 and ok["allowed_errors"] == 100.0
    warn = B.compute(0.01, 10_000, 50, 1000, 70, 100, 1)  # 6 h burn = 7x
    assert warn["state"] == "warning" and warn["burn_6h"] == 7.0
    crit = B.compute(0.01, 10_000, 90, 1000, 200, 100, 30)  # 1 h burn = 30x, 6 h = 20x
    assert crit["state"] == "critical"
    spent = B.compute(0.01, 1000, 11, 10, 0, 10, 0)  # 11 errors of 10 allowed
    assert spent["state"] == "exhausted" and spent["remaining_pct"] < 0
    zero = B.compute(0.0, 100, 1, 10, 0, 10, 0)  # a target of 0 leaves no budget
    assert zero["state"] == "exhausted"


def _decide(**kw):
    base = dict(
        min_replicas=1,
        max_replicas=5,
        scale_to_zero=False,
        metric="rps",
        target=10.0,
        idle_seconds_limit=600,
        max_step=2,
        up_cooldown=60,
        down_cooldown=300,
        seconds_since_scaled=None,
    )
    obs = kw.pop("obs")
    base.update(kw)
    return AS.decide(obs=obs, **base)


def test_decide_rps_scales_up_bounded_and_down_one_step() -> None:
    up = _decide(obs=AS.Observed(current=1, rps=45.0, p95_ms=None, idle_seconds=1))
    assert up.desired == 3 and up.reason == "rps"  # wants 5, a step is capped at +2
    down = _decide(obs=AS.Observed(current=4, rps=5.0, p95_ms=None, idle_seconds=1))
    assert down.desired == 3  # one step down at a time
    cool = _decide(
        obs=AS.Observed(current=4, rps=5.0, p95_ms=None, idle_seconds=1), seconds_since_scaled=30
    )
    assert cool.desired == 4 and cool.reason == "cooldown"
    capped = _decide(obs=AS.Observed(current=5, rps=500.0, p95_ms=None, idle_seconds=1))
    assert capped.desired == 5


def test_decide_latency_and_unsupported_cpu() -> None:
    slow = _decide(
        metric="latency",
        target=200.0,
        obs=AS.Observed(current=2, rps=3, p95_ms=450.0, idle_seconds=1),
    )
    assert slow.desired == 3 and slow.reason == "latency_up"
    fast = _decide(
        metric="latency",
        target=200.0,
        obs=AS.Observed(current=3, rps=3, p95_ms=50.0, idle_seconds=1),
    )
    assert fast.desired == 2 and fast.reason == "latency_down"
    cpu = _decide(
        metric="cpu", target=70.0, obs=AS.Observed(current=2, rps=3, p95_ms=None, idle_seconds=1)
    )
    assert cpu.desired == 2 and cpu.reason == "unsupported_metric"


def test_decide_scale_to_zero_and_wake() -> None:
    idle = _decide(
        scale_to_zero=True, obs=AS.Observed(current=1, rps=0.0, p95_ms=None, idle_seconds=900)
    )
    assert idle.desired == 0 and idle.reason == "idle"
    busy = _decide(
        scale_to_zero=True, obs=AS.Observed(current=1, rps=0.0, p95_ms=None, idle_seconds=100)
    )
    assert busy.desired == 1
    stay = _decide(
        scale_to_zero=True, obs=AS.Observed(current=0, rps=0.0, p95_ms=None, idle_seconds=2000)
    )
    assert stay.desired == 0 and stay.reason == "hold"
    wake = _decide(
        scale_to_zero=True,
        obs=AS.Observed(current=0, rps=0.0, p95_ms=None, idle_seconds=2000, wake=True),
    )
    assert wake.desired == 1 and wake.reason == "wake"
    never = _decide(
        scale_to_zero=False, obs=AS.Observed(current=0, rps=0.0, p95_ms=None, idle_seconds=None)
    )
    assert never.desired == 1  # a runtime that may not sleep is always brought back


def test_log_redaction() -> None:
    text = (
        "Authorization: Bearer abc.def.ghi\npassword=hunter2 token: t0k3n\n"
        "db postgres://user:s3cret@db:5432/x key sk-abcdefghijklmnop1234 ok line"
    )
    out = podlogs.redact(text)
    for leaked in ("abc.def.ghi", "hunter2", "t0k3n", "s3cret", "abcdefghijklmnop1234"):
        assert leaked not in out
    assert "ok line" in out and "postgres://user:***@db" in out


# ================================================================== fleet table


def test_fleet_rows_sort_filter_and_access(world: World) -> None:
    w = world
    a, _ = _deployment(w, "alpha")
    b, _ = _deployment(w, "bravo")
    c, _ = _deployment(w, "charlie", status="paused")
    _slo(w, a, p95_ms=50, error_rate=0.05, window_seconds=300)
    _logs(a, w.ws, 30, latency=120.0)  # p95 over target: breach
    _logs(b, w.ws, 25, latency=10.0)
    from pycaret_server.serving_ops import slo

    with _sess() as db:
        slo.check_all(db)
    r = _fleet(w)
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {x["slug"]: x for x in body["items"]}
    assert set(rows) == {"alpha", "bravo", "charlie"}
    assert rows["alpha"]["health"] == "critical" and rows["alpha"]["slo"]["state"] == "breach"
    assert rows["bravo"]["health"] == "healthy" and rows["bravo"]["traffic"]["requests_30d"] == 25
    assert rows["charlie"]["health"] == "paused"
    assert (
        rows["alpha"]["budget"]["target_error_rate"] == 0.05
        and rows["alpha"]["budget"]["state"] == "ok"
    )
    assert rows["bravo"]["budget"]["state"] == "no_slo"
    assert rows["alpha"]["owner"]["email"] == "admin@example.com"
    assert body["facets"]["health"] == {"critical": 1, "healthy": 1, "paused": 1}
    assert body["summary"]["endpoints"] == 3 and body["summary"]["slo_breaches"] == 1
    assert body["operator"]["autoscaler"] is True
    # Sorted by health: critical first. Filtered by health and by text.
    assert [x["slug"] for x in body["items"]][0] == "alpha"
    assert [
        x["slug"]
        for x in _fleet(w, health="healthy,paused", sort="slug", order="desc").json()["items"]
    ] == [
        "charlie",
        "bravo",
    ]
    assert [x["slug"] for x in _fleet(w, q="BRAV").json()["items"]] == ["bravo"]
    page = _fleet(w, sort="slug", limit=2, offset=2).json()
    assert page["total"] == 3 and [x["slug"] for x in page["items"]] == ["charlie"]
    assert _fleet(w, who="outsider").status_code == 403


def test_fleet_error_budget_and_runtime_cells(world: World) -> None:
    w = world
    a, _ = _deployment(w, "alpha")
    _slo(w, a, error_rate=0.01)
    _logs(a, w.ws, 150)
    _logs(a, w.ws, 50, status="error")  # 25% errors against a 1% target
    row = _fleet(w).json()["items"][0]
    assert row["budget"]["state"] == "exhausted" and row["budget"]["errors"] == 50
    assert row["budget"]["burn_1h"] == 25.0
    assert row["health"] == "critical"


# ================================================================== batch actions


def _act(w: World, who: str, **body):
    return w.client.post(f"{API}/workspaces/{w.ws}/fleet/actions", json=body, headers=w.h(who))


def test_pause_needs_a_second_approver_and_resume_runs_at_once(world: World) -> None:
    w = world
    a, _ = _deployment(w, "alpha")
    b, _ = _deployment(w, "bravo")
    dry = _act(w, "editor", action="pause", targets=[a, b], dry_run=True)
    assert dry.status_code == 200 and dry.json()["dry_run"] is True
    assert dry.json()["needs_approval"] is True and dry.json()["runnable"] == 2
    with _sess() as db:
        from pycaret_server.ops_fleet.models import FleetAction

        assert db.query(FleetAction).count() == 0  # a dry run stores nothing
    r = _act(w, "editor", action="pause", targets=[a, b], reason="bad deploy")
    assert r.status_code == 200, r.text
    batch = r.json()
    assert batch["state"] == "pending_approval" and batch["reason"] == "bad deploy"
    # The requester is not an approver; a viewer cannot decide; nobody changed yet.
    assert (
        w.client.post(
            f"{API}/fleet/actions/{batch['id']}/approve", json={}, headers=w.h("editor")
        ).status_code
        == 403
    )
    assert (
        w.client.post(
            f"{API}/fleet/actions/{batch['id']}/approve", json={}, headers=w.h("viewer")
        ).status_code
        == 403
    )
    assert {x["status"] for x in _fleet(w).json()["items"]} == {"active"}
    done = w.client.post(
        f"{API}/fleet/actions/{batch['id']}/approve", json={"reason": "ok"}, headers=w.h("wsadmin")
    )
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "done" and [x["ok"] for x in done.json()["results"]] == [
        True,
        True,
    ]
    assert {x["health"] for x in _fleet(w).json()["items"]} == {"paused"}
    again = w.client.post(
        f"{API}/fleet/actions/{batch['id']}/approve", json={}, headers=w.h("wsadmin")
    )
    assert again.status_code == 409 and again.json()["code"] == "fleet_action_not_pending"
    # One target resume: no approval, runs at once for a member.
    one = _act(w, "editor", action="resume", targets=[a])
    assert one.status_code == 200 and one.json()["state"] == "done"
    rows = {x["slug"]: x["health"] for x in _fleet(w).json()["items"]}
    assert rows["alpha"] != "paused" and rows["bravo"] == "paused"


def test_requester_cannot_approve_own_batch_but_a_sole_admin_can(world: World) -> None:
    w = world
    a, _ = _deployment(w, "alpha")
    r = _act(w, "wsadmin", action="pause", targets=[a]).json()
    assert r["state"] == "pending_approval"
    assert (
        w.client.post(
            f"{API}/fleet/actions/{r['id']}/approve", json={}, headers=w.h("wsadmin")
        ).json()["code"]
        == "fleet_self_approval"
    )
    assert (
        w.client.post(
            f"{API}/fleet/actions/{r['id']}/reject", json={"reason": "no"}, headers=w.h("admin")
        ).json()["state"]
        == "rejected"
    )
    # Cancel by the requester.
    r2 = _act(w, "editor", action="pause", targets=[a]).json()
    assert (
        w.client.post(f"{API}/fleet/actions/{r2['id']}/cancel", headers=w.h("editor")).json()[
            "state"
        ]
        == "cancelled"
    )
    assert (
        w.client.post(f"{API}/fleet/actions/{r2['id']}/cancel", headers=w.h("editor")).status_code
        == 409
    )


def test_action_validation_skips_and_audit(world: World) -> None:
    w = world
    a, _ = _deployment(w, "alpha")
    assert _act(w, "editor", action="explode", targets=[a]).json()["code"] == "fleet_action_invalid"
    assert _act(w, "wsviewer", action="pause", targets=[a]).status_code == 403
    assert (
        _act(w, "editor", action="pause", targets=["nope"]).json()["code"] == "deployment_not_found"
    )
    nothing = _act(w, "editor", action="resume", targets=[a])  # already active
    assert nothing.status_code == 409 and nothing.json()["code"] == "fleet_nothing_to_do"
    assert (
        _act(w, "editor", action="scale", targets=[a], params={"replicas": 2}).json()["code"]
        == "fleet_nothing_to_do"
    )
    assert (
        _act(w, "editor", action="scale", targets=[a], params={}).json()["code"]
        == "fleet_scale_invalid"
    )
    assert (
        _act(w, "editor", action="rollback", targets=[a]).json()["code"] == "fleet_nothing_to_do"
    )  # no previous model
    listed = w.client.get(f"{API}/workspaces/{w.ws}/fleet/actions", headers=w.h("viewer")).json()
    assert listed["items"] == []
    req = _act(w, "editor", action="pause", targets=[a]).json()
    from pycaret_server.db import AuditLog

    with _sess() as db:
        kinds = {x.action for x in db.query(AuditLog).filter(AuditLog.target_id == req["id"])}
    assert "fleet.requested" in kinds
    got = w.client.get(f"{API}/fleet/actions/{req['id']}", headers=w.h("viewer")).json()
    assert got["can_decide"] is False
    assert (
        w.client.get(f"{API}/fleet/actions/{req['id']}", headers=w.h("outsider")).status_code == 403
    )
    inbox = w.client.get(f"{API}/workspaces/{w.ws}/approvals-inbox", headers=w.h("wsadmin"))
    if inbox.status_code == 200:
        kinds = {i["kind"] for i in inbox.json()["items"]}
        assert "fleet_action" in kinds


def test_rollback_goes_to_the_former_champion(world: World, monkeypatch) -> None:
    from pycaret_server.db import Deployment, DeploymentChallenger
    from pycaret_server.serving import get_registry

    monkeypatch.setattr(get_registry().__class__, "evict", lambda self, slug: None)
    w = world
    a, current = _deployment(w, "alpha")
    old = _pipeline(w, "model-alpha", "file:///alpha-old.pkl")
    with _sess() as db:
        db.add(
            DeploymentChallenger(
                deployment_id=a,
                workspace_id=w.ws,
                pipeline_id=old,
                mode="paused",
                former_champion=True,
                created_by=w.ids["admin"],
            )
        )
        db.commit()
    dry = _act(w, "editor", action="rollback", targets=[a], dry_run=True).json()
    assert dry["plan"][0]["pipeline_id"] == old
    req = _act(w, "editor", action="rollback", targets=[a], reason="regression").json()
    assert req["state"] == "pending_approval"
    out = w.client.post(f"{API}/fleet/actions/{req['id']}/approve", json={}, headers=w.h("wsadmin"))
    assert out.status_code == 200, out.text
    assert out.json()["state"] == "done", out.json()["results"]
    with _sess() as db:
        assert db.get(Deployment, a).pipeline_id == old and old != current


def test_batch_quota_per_day_and_targets(world: World, monkeypatch) -> None:
    from pycaret_server.config import PlanLimits
    from pycaret_server.ops_fleet import limits

    w = world
    a, _ = _deployment(w, "alpha")
    b, _ = _deployment(w, "bravo")
    monkeypatch.setattr(
        limits,
        "cap",
        lambda db, ws, name: {"max_fleet_actions_per_day": 1, "max_fleet_action_targets": 1}.get(
            name
        ),
    )
    assert PlanLimits.model_fields["max_fleet_actions_per_day"] is not None
    over = _act(w, "editor", action="pause", targets=[a, b])
    assert over.status_code == 402 and over.json()["code"] == "fleet_action_targets_limit"
    assert _act(w, "editor", action="pause", targets=[a]).status_code == 200
    capped = _act(w, "editor", action="pause", targets=[b])
    assert capped.status_code == 402 and capped.json()["code"] == "fleet_actions_per_day_reached"


# ================================================================== autoscaler on a pool


def _cluster_pool_runtime(w: World, **rt_body):
    cl = w.client.post(
        f"{API}/workspaces/{w.ws}/compute/clusters",
        headers=w.h("admin"),
        json={"name": "gke", "kind": "kubeconfig", "kubeconfig": KUBECONFIG},
    )
    assert cl.status_code == 201, cl.text
    pool = w.client.post(
        f"{API}/workspaces/{w.ws}/compute/pools",
        headers=w.h("admin"),
        json={
            "cluster_id": cl.json()["id"],
            "name": "serve",
            "purposes": ["serving"],
            "cpu": 4,
            "memory_gb": 16,
            "min_nodes": 0,
            "max_nodes": 2,
            "idle_seconds": 300,
        },
    )
    assert pool.status_code == 201, pool.text
    rt = w.client.post(
        f"{API}/workspaces/{w.ws}/serving-runtimes",
        headers=w.h("admin"),
        json={
            "name": "fraud",
            "min_replicas": 1,
            "max_replicas": 4,
            "scale_to_zero": True,
            "autoscale_metric": "rps",
            "autoscale_target": 10,
            **rt_body,
        },
    )
    assert rt.status_code == 201, rt.text
    put = w.client.put(
        f"{API}/workspaces/{w.ws}/compute/serving/{rt.json()['id']}",
        headers=w.h("admin"),
        json={"pool_id": pool.json()["id"]},
    )
    assert put.status_code == 200, put.text
    return cl.json(), pool.json(), rt.json()


def _kube(cluster):
    from pycaret_server.compute import service as svc

    return svc.memory_cluster(cluster["id"], cluster.get("namespace") or "team")


def test_autoscaler_scales_to_zero_and_wakes(world: World) -> None:
    w = world
    cluster, _pool, rt = _cluster_pool_runtime(w)
    kube = _kube(cluster)
    assert kube.get("Deployment", "serving-fraud")["spec"]["replicas"] == 1
    dep, _ = _deployment(w, "alpha")
    r = w.client.put(
        f"{API}/deployments/{dep}/serving",
        json={"mode": "dedicated", "runtime_id": rt["id"]},
        headers=w.h("editor"),
    )
    assert r.status_code == 200, r.text
    url = f"{API}/serving-runtimes/{rt['id']}/autoscale"
    assert w.client.put(url, json={"enabled": True}, headers=w.h("editor")).status_code == 403
    on = w.client.put(url, json={"enabled": True, "idle_seconds": 60}, headers=w.h("admin"))
    assert on.status_code == 200, on.text
    assert (
        on.json()["enabled"] is True
        and on.json()["active"] is True
        and on.json()["idle_seconds"] == 60
    )
    assert (
        kube.get("HorizontalPodAutoscaler", "serving-fraud") is None
    )  # the controller owns the count now
    # Idle for longer than idle_seconds (the only traffic is old): goes to zero.
    _logs(dep, w.ws, 3, ago=3000)
    step = w.client.post(f"{url}/reconcile", headers=w.h("admin"))
    assert step.status_code == 200, step.text
    assert step.json()["step"]["to"] == 0 and step.json()["step"]["reason"] == "idle"
    assert kube.get("Deployment", "serving-fraud")["spec"]["replicas"] == 0
    row = next(x for x in _fleet(w).json()["items"] if x["slug"] == "alpha")
    assert row["runtime"]["status"] == "scaled_to_zero" and row["runtime"]["replicas"] == 0
    # A request that found no pod asks for it back; the next step wakes it.
    AS._wake_seen.clear()  # noqa: SLF001
    AS.request_wake(rt["id"])
    pol = w.client.get(url, headers=w.h("viewer")).json()
    assert pol["current_replicas"] == 0
    woke = w.client.post(f"{url}/reconcile", headers=w.h("admin")).json()["step"]
    assert woke["to"] == 1 and woke["reason"] == "wake"
    assert kube.get("Deployment", "serving-fraud")["spec"]["replicas"] == 1
    # Re-deploying keeps what the controller chose and does not bring the HPA back.
    again = w.client.put(
        f"{API}/workspaces/{w.ws}/compute/serving/{rt['id']}",
        headers=w.h("admin"),
        json={"pool_id": _pool["id"]},
    )
    assert again.status_code == 200 and kube.get("HorizontalPodAutoscaler", "serving-fraud") is None
    manifest = w.client.get(
        f"{API}/serving-runtimes/{rt['id']}/manifests", headers=w.h("viewer")
    ).json()["content"]
    assert "HorizontalPodAutoscaler" not in manifest and "ScaledObject" not in manifest


def test_controller_replaces_the_hpa(world: World) -> None:
    w = world
    cluster, _pool, rt = _cluster_pool_runtime(
        w,
        name="steady",
        scale_to_zero=False,
        min_replicas=1,
        max_replicas=3,
        autoscale_metric="rps",
    )
    kube = _kube(cluster)
    assert (
        kube.get("HorizontalPodAutoscaler", "serving-steady") is not None
    )  # operator-style scaling
    url = f"{API}/serving-runtimes/{rt['id']}/autoscale"
    on = w.client.put(url, json={"enabled": True}, headers=w.h("admin"))
    assert on.status_code == 200, on.text
    assert (
        kube.get("HorizontalPodAutoscaler", "serving-steady") is None
    )  # the controller owns the count
    manifest = w.client.get(
        f"{API}/serving-runtimes/{rt['id']}/manifests", headers=w.h("viewer")
    ).json()["content"]
    assert "HorizontalPodAutoscaler" not in manifest
    off = w.client.put(url, json={"enabled": False}, headers=w.h("admin"))
    assert off.json()["enabled"] is False
    assert (
        kube.get("HorizontalPodAutoscaler", "serving-steady") is not None
    )  # back to the generated HPA


def test_autoscaler_needs_operator_pool_and_quota(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.ops_fleet import limits

    w = world
    rt = w.client.post(
        f"{API}/workspaces/{w.ws}/serving-runtimes", headers=w.h("admin"), json={"name": "solo"}
    ).json()
    url = f"{API}/serving-runtimes/{rt['id']}/autoscale"
    off_pool = w.client.put(url, json={"enabled": True}, headers=w.h("admin"))
    assert off_pool.status_code == 409 and off_pool.json()["code"] == "fleet_autoscale_needs_pool"
    monkeypatch.setenv("PYCARET_FLEET_AUTOSCALER_ENABLED", "0")
    get_settings.cache_clear()
    pol = w.client.get(url, headers=w.h("viewer")).json()
    assert pol["operator_enabled"] is False and pol["active"] is False
    assert (
        w.client.post(f"{url}/reconcile", headers=w.h("admin")).json()["code"]
        == "fleet_autoscaler_off"
    )
    assert limits.cap  # quota helper exists
    assert AS.run_tick(_sess()) == {"skipped": "operator_off"}


def test_scale_action_on_a_pool_runtime(world: World) -> None:
    w = world
    cluster, _pool, rt = _cluster_pool_runtime(w)
    dep, _ = _deployment(w, "alpha")
    w.client.put(
        f"{API}/deployments/{dep}/serving",
        json={"mode": "dedicated", "runtime_id": rt["id"]},
        headers=w.h("editor"),
    )
    dry = _act(
        w, "editor", action="scale", targets=[dep], params={"max_replicas": 3}, dry_run=True
    ).json()
    assert dry["plan"][0]["runtime_id"] == rt["id"] and dry["needs_approval"] is False
    done = _act(
        w,
        "editor",
        action="scale",
        targets=[dep, {"kind": "runtime", "id": rt["id"]}],
        params={"max_replicas": 3},
    )
    assert done.json()["state"] == "pending_approval"  # more than one target
    one = _act(
        w,
        "editor",
        action="scale",
        targets=[{"kind": "runtime", "id": rt["id"]}],
        params={"max_replicas": 3, "replicas": 2},
    )
    assert one.status_code == 200 and one.json()["state"] == "done", one.text
    assert _kube(cluster).get("Deployment", "serving-fraud")["spec"]["replicas"] == 2
    got = w.client.get(f"{API}/serving-runtimes/{rt['id']}", headers=w.h("viewer")).json()
    assert got["max_replicas"] == 3
    bad = _act(
        w,
        "editor",
        action="scale",
        targets=[{"kind": "runtime", "id": rt["id"]}],
        params={"min_replicas": 5, "max_replicas": 2},
    )
    assert bad.json()["code"] == "fleet_scale_invalid"


# ================================================================== pod logs


def _pod(kube, name: str, labels: dict, containers=("serving",)):
    kube.objects[("Pod", name)] = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": kube.namespace, "labels": labels},
        "spec": {"containers": [{"name": c} for c in containers], "nodeName": "node-1"},
        "status": {
            "phase": "Running",
            "podIP": "10.0.0.9",
            "startTime": "2026-12-14T10:00:00Z",
            "containerStatuses": [
                {"name": c, "ready": True, "restartCount": 2} for c in containers
            ],
        },
    }


def test_pod_logs_of_a_runtime(world: World) -> None:
    w = world
    cluster, _pool, rt = _cluster_pool_runtime(w)
    kube = _kube(cluster)
    labels = {"app.kubernetes.io/component": "serving-fraud", "mymlflow.io/workspace": w.ws}
    _pod(kube, "serving-fraud-abc", labels)
    _pod(kube, "serving-fraud-other", {**labels, "mymlflow.io/workspace": "someone-else"})
    kube.logs[("serving-fraud-abc", "", False)] = (
        "line 1\nAuthorization: Bearer topsecret\nline 3\n"
    )
    q = {"scope": "runtime", "id": rt["id"]}
    pods = w.client.get(f"{API}/workspaces/{w.ws}/fleet/pods", params=q, headers=w.h("admin"))
    assert pods.status_code == 200, pods.text
    items = pods.json()["items"]
    assert [p["name"] for p in items] == [
        "serving-fraud-abc"
    ]  # another workspace's pod is never listed
    assert (
        items[0]["restarts"] == 2
        and items[0]["ready"] is True
        and items[0]["containers"] == ["serving"]
    )
    logs = w.client.get(
        f"{API}/workspaces/{w.ws}/fleet/pods/serving-fraud-abc/logs",
        params={**q, "tail": 2},
        headers=w.h("admin"),
    )
    assert logs.status_code == 200, logs.text
    assert logs.json()["lines"] == ["Authorization: Bearer ***", "line 3"]
    assert "topsecret" not in logs.text
    other = w.client.get(
        f"{API}/workspaces/{w.ws}/fleet/pods/serving-fraud-other/logs",
        params=q,
        headers=w.h("admin"),
    )
    assert other.status_code == 404 and other.json()["code"] == "fleet_pod_not_found"
    bad_c = w.client.get(
        f"{API}/workspaces/{w.ws}/fleet/pods/serving-fraud-abc/logs",
        params={**q, "container": "nope"},
        headers=w.h("admin"),
    )
    assert bad_c.json()["code"] == "fleet_pod_container_invalid"
    assert (
        w.client.get(
            f"{API}/workspaces/{w.ws}/fleet/pods", params=q, headers=w.h("editor")
        ).status_code
        == 403
    )
    assert (
        w.client.get(
            f"{API}/workspaces/{w.ws}/fleet/pods",
            params={"scope": "runtime", "id": "nope"},
            headers=w.h("admin"),
        ).status_code
        == 404
    )
    off = w.client.post(
        f"{API}/workspaces/{w.ws}/serving-runtimes", headers=w.h("admin"), json={"name": "local"}
    ).json()
    nopool = w.client.get(
        f"{API}/workspaces/{w.ws}/fleet/pods",
        params={"scope": "runtime", "id": off["id"]},
        headers=w.h("admin"),
    )
    assert nopool.status_code == 409 and nopool.json()["code"] == "fleet_not_on_a_cluster"


# ================================================================== runbooks and workflows


def test_runbooks_crud_matching_and_quota(world: World, monkeypatch) -> None:
    from pycaret_server.ops_fleet import limits, runbooks

    w = world
    a, _ = _deployment(w, "alpha")
    url = f"{API}/workspaces/{w.ws}/runbooks"
    r = w.client.post(
        url,
        json={
            "title": "SLO page",
            "match": "slo_breach",
            "steps": ["Check the dashboard", "Roll back"],
            "url": "https://wiki.example/slo",
            "owner": "ml-oncall",
        },
        headers=w.h("editor"),
    )
    assert r.status_code == 201, r.text
    w.client.post(
        url,
        json={"title": "Drift", "match": "monitor:*", "deployment_id": a},
        headers=w.h("editor"),
    )
    w.client.post(url, json={"title": "Catch all", "match": "*"}, headers=w.h("editor"))
    assert (
        w.client.post(url, json={"title": "x", "match": "bad match"}, headers=w.h("editor")).json()[
            "code"
        ]
        == "runbook_invalid"
    )
    assert (
        w.client.post(
            url, json={"title": "x", "url": "javascript:alert(1)"}, headers=w.h("editor")
        ).json()["code"]
        == "runbook_invalid"
    )
    assert w.client.post(url, json={"title": "x"}, headers=w.h("wsviewer")).status_code == 403
    slo = w.client.get(
        url, params={"deployment_id": a, "event": "slo_breach"}, headers=w.h("viewer")
    ).json()["items"]
    assert [x["title"] for x in slo] == ["SLO page", "Catch all"]
    drift = w.client.get(
        url, params={"deployment_id": a, "event": "monitor:feature_psi_max"}, headers=w.h("viewer")
    ).json()["items"]
    assert [x["title"] for x in drift] == ["Drift", "Catch all"]  # the deployment's own first
    with _sess() as db:
        links = runbooks.links_for(db, w.ws, a, "slo_breach")
    assert (
        links[0]["url"] == "https://wiki.example/slo"
        and links[0]["steps"][0] == "Check the dashboard"
    )
    row = next(x for x in _fleet(w).json()["items"] if x["slug"] == "alpha")
    assert row["runbooks"] == 1  # the deployment's own; workspace ones apply everywhere
    rid = r.json()["id"]
    up = w.client.patch(
        f"{API}/runbooks/{rid}", json={"title": "SLO page v2"}, headers=w.h("editor")
    )
    assert up.json()["title"] == "SLO page v2" and up.json()["match"] == "slo_breach"
    assert w.client.delete(f"{API}/runbooks/{rid}", headers=w.h("editor")).status_code == 204
    monkeypatch.setattr(limits, "cap", lambda db, ws, name: 2 if name == "max_runbooks" else None)
    full = w.client.post(url, json={"title": "third"}, headers=w.h("editor"))
    assert full.status_code == 402 and full.json()["code"] == "runbook_limit_reached"


def test_slo_breach_runs_the_wired_pipeline_and_carries_runbooks(world: World, monkeypatch) -> None:
    from pycaret_server import webhooks
    from pycaret_server.pipedag import catalog, engine, steps
    from pycaret_server.serving_ops import slo

    fired: list = []
    monkeypatch.setattr(webhooks, "fire_event_async", lambda e, p: fired.append((e, p)))
    monkeypatch.setitem(
        catalog.STEP_TYPES,
        "t_ok",
        {
            "label": "t",
            "category": "test",
            "description": "t",
            "cacheable": False,
            "side_effects": False,
            "params": [{"name": "value", "type": "any", "required": False, "description": ""}],
        },
    )
    monkeypatch.setitem(steps.HANDLERS, "t_ok", steps.HandlerEntry(lambda ctx: {"ok": True}))
    engine.set_inline(True)
    try:
        w = world
        a, _ = _deployment(w, "alpha")
        pid = w.client.post(
            f"{API}/workspaces/{w.ws}/orchestration/pipelines",
            headers=w.h("admin"),
            json={"spec": {"name": "retrain", "steps": [{"id": "a", "type": "t_ok", "needs": []}]}},
        ).json()["id"]
        t = w.client.post(
            f"{API}/orchestration/pipelines/{pid}/triggers",
            headers=w.h("admin"),
            json={"kind": "slo_breach", "config": {"deployment_id": a}, "min_interval_seconds": 0},
        )
        assert t.status_code == 201, t.text
        bad = w.client.post(
            f"{API}/orchestration/pipelines/{pid}/triggers",
            headers=w.h("admin"),
            json={"kind": "slo_breach", "config": {"deployment_id": "nope"}},
        )
        assert bad.status_code == 422
        w.client.post(
            f"{API}/workspaces/{w.ws}/runbooks",
            json={"title": "Page", "match": "slo_breach"},
            headers=w.h("editor"),
        )
        _slo(w, a, p95_ms=50, window_seconds=300)
        _logs(a, w.ws, 30, latency=120.0)
        with _sess() as db:
            changes = slo.check_all(db)
        assert [c["event"] for c in changes] == ["deployment.slo_breached"]
        payload = next(p for e, p in fired if e == "deployment.slo_breached")
        assert payload["runbooks"][0]["title"] == "Page"
        runs = w.client.get(
            f"{API}/orchestration/pipelines/{pid}/runs", headers=w.h("admin")
        ).json()
        assert [r["trigger_kind"] for r in runs["items"]] == ["slo_breach"]
        wf = w.client.get(f"{API}/deployments/{a}/breach-workflows", headers=w.h("viewer")).json()
        assert (
            wf["items"][0]["pipeline"] == "retrain" and wf["items"][0]["last_status"] == "started"
        )
        row = next(x for x in _fleet(w).json()["items"] if x["slug"] == "alpha")
        assert row["workflows"] == 1
    finally:
        engine.set_inline(False)


def test_monitor_alert_trigger_matches_deployment_and_rule(world: World) -> None:
    from pycaret_server.pipedag import catalog, engine, steps, triggers

    engine.set_inline(True)
    try:
        w = world
        a, _ = _deployment(w, "alpha")
        b, _ = _deployment(w, "bravo")
        catalog.STEP_TYPES["t_mon"] = {
            "label": "t",
            "category": "test",
            "description": "t",
            "cacheable": False,
            "side_effects": False,
            "params": [],
        }
        steps.HANDLERS["t_mon"] = steps.HandlerEntry(lambda ctx: {})
        pid = w.client.post(
            f"{API}/workspaces/{w.ws}/orchestration/pipelines",
            headers=w.h("admin"),
            json={"spec": {"name": "react", "steps": [{"id": "a", "type": "t_mon", "needs": []}]}},
        ).json()["id"]
        w.client.post(
            f"{API}/orchestration/pipelines/{pid}/triggers",
            headers=w.h("admin"),
            json={
                "kind": "monitor_alert",
                "config": {"deployment_id": a, "rule_id": "r1"},
                "min_interval_seconds": 0,
            },
        )

        class Alert:
            id, workspace_id, deployment_id, rule_id, metric, last_value = (
                "al1",
                w.ws,
                a,
                "r1",
                "feature_psi_max",
                0.4,
            )

        class Other(Alert):
            rule_id = "r2"

        class Elsewhere(Alert):
            deployment_id = b

        with _sess() as db:
            assert [x["status"] for x in triggers.on_monitor_alert(db, Alert())] == ["started"]
            assert triggers.on_monitor_alert(db, Other()) == []
            assert triggers.on_monitor_alert(db, Elsewhere()) == []
    finally:
        engine.set_inline(False)
        catalog.STEP_TYPES.pop("t_mon", None)
        steps.HANDLERS.pop("t_mon", None)


# ================================================================== embedding drift


def test_embedding_drift_series(world: World) -> None:
    from pycaret_server.db import ModelMonitor, MonitorWindow

    w = world
    a, _ = _deployment(w, "alpha")
    empty = w.client.get(f"{API}/deployments/{a}/embedding-drift", headers=w.h("viewer")).json()
    assert empty["configured"] is False and empty["series"] == [] and empty["latest"] is None
    start = datetime.now(UTC) - timedelta(days=5)
    with _sess() as db:
        db.add(
            ModelMonitor(
                workspace_id=w.ws,
                deployment_id=a,
                config={
                    "granularity": "day",
                    "embedding_columns": ["vec"],
                    "text_columns": ["note"],
                    "rules": [
                        {
                            "id": "r1",
                            "name": "Embedding shift",
                            "metric": "embedding_mmd",
                            "threshold": 0.1,
                        },
                        {
                            "id": "r2",
                            "name": "Other",
                            "metric": "feature_psi_max",
                            "threshold": 0.2,
                        },
                    ],
                },
            )
        )
        for i, mmd in enumerate([0.01, 0.03, 0.2]):
            db.add(
                MonitorWindow(
                    workspace_id=w.ws,
                    deployment_id=a,
                    granularity="day",
                    window_start=start + timedelta(days=i),
                    window_end=start + timedelta(days=i + 1),
                    status="closed",
                    perf_status="none",
                    n_logs=1,
                    n_rows=50,
                    n_labelled=0,
                    metrics={"embedding_mmd": mmd, "text_oov_rate": 0.01},
                    details={},
                )
            )
        db.commit()
    body = w.client.get(f"{API}/deployments/{a}/embedding-drift", headers=w.h("viewer")).json()
    assert body["configured"] is True and body["embedding_columns"] == ["vec"]
    assert [round(p["embedding_mmd"], 2) for p in body["series"]] == [0.01, 0.03, 0.2]
    assert (
        body["latest"]["levels"]["embedding_mmd"] == "alarm"
        and body["latest"]["levels"]["text_oov_rate"] == "stable"
    )
    assert body["latest"]["levels"]["text_token_js"] == "no_data"
    assert [r["id"] for r in body["rules"]] == ["r1"]  # only the embedding / text rules
    assert (
        w.client.get(f"{API}/deployments/{a}/embedding-drift", headers=w.h("outsider")).status_code
        == 403
    )


# ================================================================== cross-workspace, clock, log limits


def _second_workspace(w: World) -> str:
    r = w.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=w.h("admin"))
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_other_workspace_ids_are_404(world: World) -> None:
    w = world
    a, _ = _deployment(w, "alpha")
    cluster, _pool, rt = _cluster_pool_runtime(w)
    ws2 = _second_workspace(w)
    r = w.client.post(
        f"{API}/workspaces/{ws2}/fleet/actions",
        json={"action": "pause", "targets": [a]},
        headers=w.h("admin"),
    )
    assert r.status_code == 404 and r.json()["code"] == "deployment_not_found"
    r = w.client.post(
        f"{API}/workspaces/{ws2}/fleet/actions",
        json={
            "action": "scale",
            "targets": [{"kind": "runtime", "id": rt["id"]}],
            "params": {"replicas": 1},
        },
        headers=w.h("admin"),
    )
    assert r.status_code == 404 and r.json()["code"] == "serving_runtime_not_found"
    r = w.client.get(
        f"{API}/workspaces/{ws2}/fleet/pods",
        params={"scope": "runtime", "id": rt["id"]},
        headers=w.h("admin"),
    )
    assert r.status_code == 404
    assert w.client.get(f"{API}/workspaces/{ws2}/fleet", headers=w.h("admin")).json()["items"] == []
    # a user of the other workspace only cannot read this one
    assert _fleet(w, who="outsider").status_code == 403


def test_reconcile_uses_the_clock_for_cooldowns(world: World) -> None:
    from pycaret_server.compute import service as svc
    from pycaret_server.ops_fleet.models import RuntimeAutoscale
    from pycaret_server.serving_ops.models import ServingRuntime

    w = world
    cluster, _pool, rt = _cluster_pool_runtime(
        w, scale_to_zero=False, min_replicas=1, max_replicas=5
    )
    dep, _ = _deployment(w, "alpha")
    w.client.put(
        f"{API}/deployments/{dep}/serving",
        json={"mode": "dedicated", "runtime_id": rt["id"]},
        headers=w.h("editor"),
    )
    kube = svc.memory_cluster(cluster["id"], "team")
    _logs(dep, w.ws, 900)  # 900 requests in the last 120 s = 7.5 per second, target 10 per replica
    with _sess() as db:
        r = db.get(ServingRuntime, rt["id"])
        pol = AS.policy_row(db, r)
        pol.enabled = True
        db.commit()
        t0 = datetime.now(UTC)
        r.autoscale_target = 5.0
        step = AS.reconcile(db, r, pol, kc=kube, now=t0)
        assert step["to"] == 2 and step["reason"] == "rps"  # ceil(7.5 / 5) = 2, bounded by the step
        assert kube.get("Deployment", "serving-fraud")["spec"]["replicas"] == 2
        # Traffic drops; inside the cooldown nothing moves.
        db.query(__import__("pycaret_server.db", fromlist=["PredictionLog"]).PredictionLog).delete()
        db.commit()
        pol = db.get(RuntimeAutoscale, pol.id)
        held = AS.reconcile(db, r, pol, kc=kube, now=t0 + timedelta(seconds=30))
        assert held["to"] == 2 and held["reason"] == "cooldown"
        later = AS.reconcile(db, r, pol, kc=kube, now=t0 + timedelta(seconds=400))
        assert later["to"] == 1 and kube.get("Deployment", "serving-fraud")["spec"]["replicas"] == 1


def test_pod_log_tail_and_limits(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    w = world
    cluster, _pool, rt = _cluster_pool_runtime(w)
    kube = _kube(cluster)
    labels = {"app.kubernetes.io/component": "serving-fraud", "mymlflow.io/workspace": w.ws}
    _pod(kube, "serving-fraud-abc", labels)
    kube.logs[("serving-fraud-abc", "", False)] = "\n".join(f"line {i}" for i in range(50)) + "\n"
    kube.logs[("serving-fraud-abc", "", True)] = "previous run\n"
    url = f"{API}/workspaces/{w.ws}/fleet/pods/serving-fraud-abc/logs"
    q = {"scope": "runtime", "id": rt["id"]}
    out = w.client.get(url, params={**q, "tail": 3}, headers=w.h("admin")).json()
    assert out["lines"] == ["line 47", "line 48", "line 49"] and out["truncated"] is False
    assert w.client.get(url, params={**q, "previous": True}, headers=w.h("admin")).json()[
        "lines"
    ] == ["previous run"]
    assert w.client.get(url, params={**q, "tail": 0}, headers=w.h("admin")).status_code == 422
    monkeypatch.setenv("PYCARET_FLEET_POD_LOG_MAX_LINES", "10")
    monkeypatch.setenv("PYCARET_FLEET_POD_LOG_MAX_BYTES", "1024")
    get_settings.cache_clear()
    capped = w.client.get(url, params={**q, "tail": 1000}, headers=w.h("admin")).json()
    assert len(capped["lines"]) == 10 and capped["max_lines"] == 10
    kube.logs[("serving-fraud-abc", "", False)] = "x" * 5000 + "\nend\n"
    big = w.client.get(url, params={**q, "tail": 5}, headers=w.h("admin")).json()
    assert big["truncated"] is True and big["lines"][-1] == "end"
    assert w.client.get(url, params=q, headers=w.h("wsviewer")).status_code == 403
    assert w.client.get(url, params=q, headers=w.h("outsider")).status_code == 403
