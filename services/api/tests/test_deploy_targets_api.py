"""Deploy targets through the API: connections, deploy, revisions, traffic, rollback, gates, caps, GPU pools."""

from __future__ import annotations

import pytest
import _fake_target as fake
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"
TARGETS = API + "/workspaces/{ws}/deploy-targets"
SA_JSON = '{"type": "service_account", "project_id": "p", "client_email": "a@b.iam"}'


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    from pycaret_server.config import get_settings
    from pycaret_server.deploytargets import adapters, service

    monkeypatch.setenv("PYCARET_DEPLOY_TARGET_RUN_INLINE", "true")
    get_settings.cache_clear()
    fake.reset()
    for kind in ("kubernetes", "sagemaker", "azureml", "vertex", "cloudrun"):
        adapters.set_adapter_factory(kind, fake.FakeAdapter)
    w = make_world(client)
    yield w
    for kind in ("kubernetes", "sagemaker", "azureml", "vertex", "cloudrun"):
        adapters.set_adapter_factory(kind, None)
    service.shutdown()
    get_settings.cache_clear()


def k8s_body(name="prod-cluster", **over):
    body = {
        "name": name,
        "kind": "kubernetes",
        "config": {"api_server": "https://k8s.example.com:6443", "namespace": "models", "mode": "deployment"},
        "credentials": {"token": "sa-token-very-secret"},
    }
    body.update(over)
    return body


def connect(w: World, who="admin", **over) -> dict:
    r = w.client.post(TARGETS.format(ws=w.ws), json=k8s_body(**over), headers=w.h(who))
    assert r.status_code == 201, r.text
    return r.json()


def deploy(w: World, target_id: str, who="admin", **over):
    body = {
        "name": "churn",
        "engine": "kit",
        "trial_id": w.trial,
        "image": "registry.example.com/churn:v1",
        "autoscale": {"metric": "cpu", "min_replicas": 1, "max_replicas": 2, "target": 60},
    }
    body.update(over)
    return w.client.post(f"{API}/deploy-targets/{target_id}/deployments", json=body, headers=w.h(who))


def _gate_spy(monkeypatch, *, refuse: set[str] | None = None) -> list[dict]:
    from pycaret_server import validation
    from pycaret_server.errors import ApiError

    seen: list[dict] = []

    def gate(db, **kw):
        seen.append(kw)
        if refuse and kw["action"] in refuse:
            raise ApiError(409, "validation_required", "needs validation")

    monkeypatch.setattr(validation, "require_validated", gate)
    return seen


# ------------------------------------------------------------------ connections


def test_connect_hides_credentials_and_lists(world: World) -> None:
    t = connect(world)
    assert t["credentials"] == "stored" and "token" not in str(t)
    assert t["kit_target"] == "kubernetes" and t["autoscale_metrics"] == ["cpu", "none"]
    assert t["partial_traffic"] is False and t["scale_to_zero"] is False
    r = world.client.get(TARGETS.format(ws=world.ws), headers=world.h("viewer"))
    assert r.status_code == 200
    body = r.json()
    assert [x["name"] for x in body["items"]] == ["prod-cluster"]
    assert "sa-token" not in r.text
    assert {k["kind"] for k in body["kinds"]} == {"kubernetes", "sagemaker", "azureml", "vertex", "cloudrun"}
    # the secret is sealed at rest
    from pycaret_server.db import session as sess_mod
    from pycaret_server.deploytargets.models import DeployTarget

    with sess_mod.session_factory() as db:
        row = db.get(DeployTarget, t["id"])
        assert row.secret and "sa-token" not in row.secret


def test_connect_validation_per_kind(world: World) -> None:
    def post(body):
        return world.client.post(TARGETS.format(ws=world.ws), json=body, headers=world.h("admin"))

    r = post(k8s_body(config={"api_server": "http://k8s.example.com", "namespace": "m"}))
    assert r.status_code == 400 and r.json()["code"] == "deploy_target_url_blocked"
    r = post(k8s_body(credentials={}))
    assert r.json()["code"] == "deploy_target_config_invalid"
    r = post({"name": "x", "kind": "nope", "config": {}, "credentials": {}})
    assert r.json()["code"] == "deploy_target_kind_invalid"
    r = post({"name": "sm", "kind": "sagemaker", "config": {"region": "eu-west-1", "execution_role_arn": "not-an-arn"}, "credentials": {"access_key_id": "AKIA", "secret_access_key": "s"}})
    assert r.json()["code"] == "deploy_target_config_invalid" and r.json()["params"]["field"] == "execution_role_arn"
    r = post({"name": "vx", "kind": "vertex", "config": {"project": "my-proj-1", "region": "us-central1"}, "credentials": {"service_account_json": "{not json"}})
    assert r.json()["code"] == "deploy_target_config_invalid"
    ok = post({"name": "cr", "kind": "cloudrun", "config": {"project": "my-proj-1", "region": "us-central1"}, "credentials": {"service_account_json": SA_JSON}})
    assert ok.status_code == 201 and ok.json()["scale_to_zero"] is True and ok.json()["kit_target"] == "gcp-cloudrun"
    az = post({"name": "az", "kind": "azureml", "config": {"subscription_id": "00000000-0000-4000-8000-000000000000", "resource_group": "rg1", "workspace_name": "ws1"}, "credentials": {"tenant_id": "t", "client_id": "c", "client_secret": "s"}})
    assert az.status_code == 201 and az.json()["kit_target"] == "docker"


def test_ambient_credentials_are_off_unless_the_operator_allows(world: World, monkeypatch) -> None:
    body = {"name": "amb", "kind": "cloudrun", "config": {"project": "my-proj-1", "region": "us-central1"}, "credentials": "ambient"}
    r = world.client.post(TARGETS.format(ws=world.ws), json=body, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "deploy_target_ambient_disabled"
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_DEPLOY_TARGET_AMBIENT_CREDENTIALS", "true")
    get_settings.cache_clear()
    r = world.client.post(TARGETS.format(ws=world.ws), json=body, headers=world.h("admin"))
    assert r.status_code == 201 and r.json()["credentials"] == "ambient"
    assert r.json()["name"] == "amb"


def test_roles(world: World) -> None:
    for who in ("viewer", "editor", "wsviewer", "outsider"):
        r = world.client.post(TARGETS.format(ws=world.ws), json=k8s_body(), headers=world.h(who))
        assert r.status_code == 403, (who, r.text)
    t = connect(world, who="wsadmin")
    assert world.client.get(f"{API}/deploy-targets/{t['id']}", headers=world.h("editor")).status_code == 200
    assert world.client.get(f"{API}/deploy-targets/{t['id']}", headers=world.h("outsider")).status_code == 403
    # members may not deploy, test or delete
    assert deploy(world, t["id"], who="editor").status_code == 403
    assert world.client.post(f"{API}/deploy-targets/{t['id']}/test", headers=world.h("editor")).status_code == 403
    assert world.client.delete(f"{API}/deploy-targets/{t['id']}", headers=world.h("editor")).status_code == 403


def test_test_connection_records_the_result(world: World) -> None:
    t = connect(world)
    r = world.client.post(f"{API}/deploy-targets/{t['id']}/test", headers=world.h("admin"))
    assert r.json() == {"ok": True, "detail": "fake platform", "identity": "tester"}
    assert world.client.get(f"{API}/deploy-targets/{t['id']}", headers=world.h("admin")).json()["status"] == "ok"
    fake.SWITCH["check_fail"] = True
    r = world.client.post(f"{API}/deploy-targets/{t['id']}/test", headers=world.h("admin")).json()
    assert r["ok"] is False and r["code"] == "deploy_target_call_failed" and "AccessDenied" in r["detail"]
    assert world.client.get(f"{API}/deploy-targets/{t['id']}", headers=world.h("admin")).json()["status"] == "error"


def test_patch_keeps_or_replaces_credentials(world: World) -> None:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.deploytargets import service
    from pycaret_server.deploytargets.models import DeployTarget

    t = connect(world)
    r = world.client.patch(f"{API}/deploy-targets/{t['id']}", json={"name": "renamed", "config": {**k8s_body()["config"], "namespace": "other"}}, headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["config"]["namespace"] == "other" and r.json()["name"] == "renamed"
    with sess_mod.session_factory() as db:
        assert service.unseal(db.get(DeployTarget, t["id"]))["token"] == "sa-token-very-secret"
    r = world.client.patch(f"{API}/deploy-targets/{t['id']}", json={"config": k8s_body()["config"], "credentials": {"token": "new-token"}}, headers=world.h("admin"))
    assert r.status_code == 200
    with sess_mod.session_factory() as db:
        assert service.unseal(db.get(DeployTarget, t["id"]))["token"] == "new-token"


def test_evaluation_caps(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    get_settings.cache_clear()
    connect(world)
    r = world.client.post(TARGETS.format(ws=world.ws), json=k8s_body(name="second"), headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "deploy_target_limit_reached" and r.json()["params"]["max"] == 1
    usage = world.client.get(f"{API}/workspaces/{world.ws}/billing", headers=world.h("admin")).json()
    items = {i["key"]: i for i in usage["usage"]}
    assert items["deploy_targets"]["current"] == 1 and items["deploy_targets"]["max"] == 1
    assert items["target_deployments"]["max"] == 2


# ------------------------------------------------------------------ deploy


def test_deploy_applies_and_syncs(world: World, monkeypatch) -> None:
    spy = _gate_spy(monkeypatch)
    t = connect(world)
    r = deploy(world, t["id"])
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["state"] == "ready" and d["endpoint_url"] == "https://churn.fake.example/predict"
    assert [x["percent"] for x in d["revisions"]] == [100] and d["revisions"][0]["image"].endswith("churn:v1")
    assert fake.STORE["churn"]["slots"]["v1"]["percent"] == 100
    assert spy and spy[0]["action"] == "target_deploy" and spy[0]["workspace_id"] == world.ws
    got = world.client.get(f"{API}/target-deployments/{d['id']}", headers=world.h("viewer")).json()
    assert got["observed"]["v1"]["percent"] == 100
    lst = world.client.get(f"{API}/workspaces/{world.ws}/target-deployments", headers=world.h("viewer")).json()
    assert [x["name"] for x in lst["items"]] == ["churn"] and "revisions" not in lst["items"][0]
    # sync reads the target again
    fake.CALLS.clear()
    r = world.client.post(f"{API}/target-deployments/{d['id']}/sync", headers=world.h("editor"))
    assert r.status_code == 200 and ("observe", "churn") in fake.CALLS


def test_deploy_validation_errors(world: World) -> None:
    t = connect(world)
    assert deploy(world, t["id"], name="X!").json()["code"] == "target_deployment_name_invalid"
    assert deploy(world, t["id"], image="bad image").json()["code"] == "target_image_invalid"
    assert deploy(world, t["id"], trial_id=None).json()["code"] == "target_model_required"
    assert deploy(world, t["id"], engine="rocket").json()["code"] == "target_engine_invalid"
    assert deploy(world, t["id"], trial_id="00000000-0000-4000-8000-000000000000").status_code == 404
    assert deploy(world, t["id"], env={"AWS_SECRET_KEY": "x"}).json()["code"] == "target_env_invalid"
    r = deploy(world, t["id"], autoscale={"metric": "rps"})
    assert r.status_code == 409 and r.json()["code"] == "target_autoscale_unsupported" and r.json()["params"]["kind"] == "kubernetes"
    r = deploy(world, t["id"], autoscale={"scale_to_zero": True, "metric": "none"})
    assert r.json()["code"] == "target_autoscale_unsupported"
    assert deploy(world, t["id"], autoscale={"metric": "cpu", "min_replicas": 3, "max_replicas": 2}).json()["code"] == "target_autoscale_invalid"
    assert deploy(world, t["id"]).status_code == 201
    assert deploy(world, t["id"]).json()["code"] == "target_deployment_name_taken"


def test_the_validator_gate_blocks_every_deploy_path(world: World, monkeypatch) -> None:
    spy = _gate_spy(monkeypatch, refuse={"target_deploy"})
    t = connect(world)
    r = deploy(world, t["id"])
    assert r.status_code == 409 and r.json()["code"] == "validation_required"
    assert world.client.get(f"{API}/workspaces/{world.ws}/target-deployments", headers=world.h("admin")).json()["items"] == []
    assert fake.STORE == {}
    spy.clear()
    monkeypatch.undo()
    spy = _gate_spy(monkeypatch)
    d = deploy(world, t["id"]).json()
    r = world.client.post(f"{API}/target-deployments/{d['id']}/revisions", json={"trial_id": world.trial, "image": "registry.example.com/churn:v2"}, headers=world.h("admin"))
    assert r.status_code == 201
    seq2 = r.json()["revisions"][0]["id"]
    world.client.put(f"{API}/target-deployments/{d['id']}/traffic", json={"traffic": {seq2: 100}}, headers=world.h("admin"))
    world.client.post(f"{API}/target-deployments/{d['id']}/rollback", headers=world.h("admin"))
    actions = [kw["action"] for kw in spy]
    assert actions[:2] == ["target_deploy", "target_revision"] and "target_rollback" in actions
    assert next(kw for kw in spy if kw["action"] == "target_rollback")["rollback"] is True


def test_override_is_passed_to_the_gate(world: World, monkeypatch) -> None:
    spy = _gate_spy(monkeypatch)
    t = connect(world)
    deploy(world, t["id"], emergency_override={"reason": "outage, fix is urgent"})
    assert spy[0]["override"] == {"reason": "outage, fix is urgent"}


def test_approvals_block_traffic_for_an_unapproved_model(world: World, monkeypatch) -> None:
    from pycaret_server import model_approvals

    _gate_spy(monkeypatch)
    monkeypatch.setattr(model_approvals, "is_required", lambda db, ws: True)
    monkeypatch.setattr(model_approvals, "model_is_approved", lambda db, ws, pid: False)
    t = connect(world)
    # the trial has no pipeline: nothing to approve, so the deploy passes
    assert deploy(world, t["id"]).status_code == 201
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        tr = db.get(Trial, world.trial)
        from pycaret_server.db import Pipeline

        p = Pipeline(workspace_id=world.ws, name="p", version=1, stored_path="file:///x.pkl", created_by=world.ids["admin"])
        db.add(p)
        db.flush()
        tr.fitted_pipeline_id = p.id
        db.commit()
    r = deploy(world, t["id"], name="second")
    assert r.status_code == 409 and r.json()["code"] == "target_model_not_approved"


def test_adapter_failure_is_stored_and_shown(world: World) -> None:
    t = connect(world)
    fake.SWITCH["fail"] = "deploy_target_call_failed"
    d = deploy(world, t["id"]).json()
    assert d["state"] == "failed" and "Quota exceeded" in d["state_detail"]
    # a later sync does not hide it, rolling forward re-applies
    world.client.post(f"{API}/target-deployments/{d['id']}/revisions", json={"trial_id": world.trial, "image": "registry.example.com/churn:v2"}, headers=world.h("admin"))
    got = world.client.get(f"{API}/target-deployments/{d['id']}", headers=world.h("admin")).json()
    assert got["state"] == "ready"


def test_deploying_state_follows_the_target(world: World) -> None:
    t = connect(world)
    fake.SWITCH["state"] = "deploying"
    d = deploy(world, t["id"]).json()
    assert d["state"] == "deploying"
    fake.SWITCH["state"] = "ready"
    got = world.client.post(f"{API}/target-deployments/{d['id']}/sync", headers=world.h("admin")).json()
    assert got["state"] == "ready"
    fake.SWITCH["state"] = "failed"
    got = world.client.post(f"{API}/target-deployments/{d['id']}/sync", headers=world.h("admin")).json()
    assert got["state"] == "failed"


def test_missing_resource_is_reported(world: World) -> None:
    t = connect(world)
    d = deploy(world, t["id"]).json()
    fake.STORE.clear()
    got = world.client.post(f"{API}/target-deployments/{d['id']}/sync", headers=world.h("admin")).json()
    assert got["state"] == "failed" and "gone" in got["state_detail"]


# ------------------------------------------------------------------ revisions, traffic, rollback


def _kserve(world: World) -> dict:
    return connect(world, name="kserve", config={**k8s_body()["config"], "mode": "kserve"})


def test_canary_traffic_and_rollback_on_a_target_that_splits(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = _kserve(world)
    assert t["partial_traffic"] is True and t["scale_to_zero"] is True
    d = deploy(world, t["id"], autoscale={"metric": "rps", "min_replicas": 1, "max_replicas": 3, "target": 30}).json()
    assert d["state"] == "ready"
    r = world.client.post(f"{API}/target-deployments/{d['id']}/revisions", json={"trial_id": world.trial, "image": "registry.example.com/churn:v2", "traffic_percent": 10}, headers=world.h("admin"))
    assert r.status_code == 201
    revs = {x["seq"]: x for x in r.json()["revisions"]}
    assert revs[2]["percent"] == 10 and revs[1]["percent"] == 90
    assert fake.STORE["churn"]["slots"] == {"v1": {"percent": 90, "image": "registry.example.com/churn:v1", "args": [], "gpu": 0}, "v2": {"percent": 10, "image": "registry.example.com/churn:v2", "args": [], "gpu": 0}}
    # promote
    r = world.client.put(f"{API}/target-deployments/{d['id']}/traffic", json={"traffic": {revs[2]["id"]: 100}}, headers=world.h("admin"))
    assert r.status_code == 200
    assert {s: v["percent"] for s, v in fake.STORE["churn"]["slots"].items()} == {"v1": 0, "v2": 100}
    # bad traffic bodies
    for body in ({"traffic": {revs[2]["id"]: 60}}, {"traffic": {}}, {"traffic": {revs[2]["id"]: 50.5, revs[1]["id"]: 49.5}}, {"traffic": {"nope": 100}}):
        r = world.client.put(f"{API}/target-deployments/{d['id']}/traffic", json=body, headers=world.h("admin"))
        assert r.status_code in (400, 404), body
    # rollback goes to revision 1 at 100 %
    r = world.client.post(f"{API}/target-deployments/{d['id']}/rollback", headers=world.h("editor"))
    assert r.status_code == 200
    out = {x["seq"]: x["percent"] for x in r.json()["revisions"]}
    assert out == {1: 100, 2: 0}
    assert r.json()["current_revision_id"] == revs[1]["id"]
    assert fake.STORE["churn"]["slots"]["v1"]["percent"] == 100
    # nothing earlier than revision 1
    r = world.client.post(f"{API}/target-deployments/{d['id']}/rollback", headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "target_nothing_to_roll_back"


def test_plain_kubernetes_refuses_partial_traffic(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = connect(world)
    d = deploy(world, t["id"]).json()
    r = world.client.post(f"{API}/target-deployments/{d['id']}/revisions", json={"trial_id": world.trial, "image": "registry.example.com/churn:v2", "traffic_percent": 10}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "deploy_target_split_unsupported"
    r = world.client.post(f"{API}/target-deployments/{d['id']}/revisions", json={"trial_id": world.trial, "image": "registry.example.com/churn:v2"}, headers=world.h("admin"))
    assert r.status_code == 201
    revs = {x["seq"]: x for x in r.json()["revisions"]}
    r = world.client.put(f"{API}/target-deployments/{d['id']}/traffic", json={"traffic": {revs[1]["id"]: 50, revs[2]["id"]: 50}}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "deploy_target_split_unsupported"


def test_at_most_two_revisions_stay_live(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = _kserve(world)
    d = deploy(world, t["id"]).json()
    for i in range(2, 5):
        r = world.client.post(f"{API}/target-deployments/{d['id']}/revisions", json={"trial_id": world.trial, "image": f"registry.example.com/churn:v{i}"}, headers=world.h("admin"))
        assert r.status_code == 201
    states = {x["seq"]: (x["state"], x["percent"]) for x in r.json()["revisions"]}
    assert states == {1: ("retired", 0), 2: ("retired", 0), 3: ("live", 0), 4: ("live", 100)}
    assert set(fake.STORE["churn"]["slots"]) == {"v3", "v4"}
    # rolling back to a retired revision brings its stored spec back and retires the oldest standby
    rid = next(x["id"] for x in r.json()["revisions"] if x["seq"] == 1)
    r = world.client.post(f"{API}/target-deployments/{d['id']}/rollback", json={"to_revision_id": rid}, headers=world.h("admin"))
    assert r.status_code == 200
    assert fake.STORE["churn"]["slots"]["v1"]["image"].endswith("churn:v1") and fake.STORE["churn"]["slots"]["v1"]["percent"] == 100
    assert sum(1 for x in r.json()["revisions"] if x["state"] == "live") == 2


def test_revision_of_an_image_engine_keeps_its_model_optional(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = connect(world)
    d = deploy(world, t["id"], engine="image", trial_id=None, image="registry.example.com/other:1").json()
    assert d["state"] == "ready" and d["revisions"][0]["trial_id"] is None


def test_scaling_is_applied_to_the_target(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = connect(world)
    d = deploy(world, t["id"]).json()
    r = world.client.patch(f"{API}/target-deployments/{d['id']}/scaling", json={"autoscale": {"max_replicas": 5, "target": 50}, "resources": {"cpu": 2, "memory_mb": 4096}}, headers=world.h("admin"))
    assert r.status_code == 200, r.text
    assert fake.STORE["churn"]["autoscale"]["max_replicas"] == 5 and fake.STORE["churn"]["autoscale"]["target"] == 50
    assert r.json()["resources"]["cpu"] == 2.0
    r = world.client.patch(f"{API}/target-deployments/{d['id']}/scaling", json={"autoscale": {"metric": "gpu"}}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "target_autoscale_unsupported"
    r = world.client.patch(f"{API}/target-deployments/{d['id']}/scaling", json={"resources": {"cpu": 0}}, headers=world.h("editor"))
    assert r.status_code == 403


def test_replica_cap_in_evaluation(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    get_settings.cache_clear()
    _gate_spy(monkeypatch)
    t = connect(world)
    r = deploy(world, t["id"], autoscale={"metric": "cpu", "min_replicas": 1, "max_replicas": 5})
    assert r.status_code == 402 and r.json()["code"] == "target_replicas_limit" and r.json()["params"]["max"] == 2
    assert deploy(world, t["id"]).status_code == 201
    assert deploy(world, t["id"], name="second").status_code == 201
    r = deploy(world, t["id"], name="third")
    assert r.status_code == 402 and r.json()["code"] == "target_deployment_limit_reached"


def test_delete_tears_down_and_target_in_use(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = connect(world)
    d = deploy(world, t["id"]).json()
    r = world.client.delete(f"{API}/deploy-targets/{t['id']}", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "deploy_target_in_use"
    assert world.client.delete(f"{API}/target-deployments/{d['id']}", headers=world.h("editor")).status_code == 403
    assert world.client.delete(f"{API}/target-deployments/{d['id']}", headers=world.h("admin")).status_code == 204
    assert "churn" not in fake.STORE and ("teardown", "churn") in fake.CALLS
    assert world.client.get(f"{API}/target-deployments/{d['id']}", headers=world.h("admin")).status_code == 404
    assert world.client.delete(f"{API}/deploy-targets/{t['id']}", headers=world.h("admin")).status_code == 204


def test_forget_leaves_the_target_alone(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = connect(world)
    d = deploy(world, t["id"]).json()
    assert world.client.delete(f"{API}/target-deployments/{d['id']}?forget=true", headers=world.h("admin")).status_code == 204
    assert "churn" in fake.STORE


def test_events_are_audited_without_secrets(world: World, monkeypatch) -> None:
    from sqlalchemy import select

    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    _gate_spy(monkeypatch)
    t = connect(world)
    deploy(world, t["id"])
    with sess_mod.session_factory() as db:
        rows = [r for r in db.scalars(select(AuditLog)) if r.action.startswith("deploy_target.")]
    assert {r.action for r in rows} >= {"deploy_target.create", "deploy_target.deploy"}
    assert "sa-token" not in str([r.payload for r in rows])


def test_monitoring_registration_returns_the_key_once(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = connect(world)
    r = deploy(world, t["id"], monitor=True)
    assert r.status_code == 201
    mon = r.json()["monitor"]
    assert mon["key"].startswith("pcm_")
    ext = world.client.get(f"{API}/external-deployments/{mon['id']}", headers=world.h("admin")).json()
    assert ext["platform"] == "kubernetes" and ext["trial_id"] == world.trial and ext["url"] == "https://churn.fake.example/predict" or ext["url"] is None
    assert "key" not in ext


# ------------------------------------------------------------------ vLLM and GPU pools


def test_vllm_deployment_on_a_gpu_pool(world: World, monkeypatch) -> None:
    _gate_spy(monkeypatch)
    t = _kserve(world)
    pool = world.client.post(f"{API}/workspaces/{world.ws}/gpu-pools", json={"name": "a100", "accelerator": "nvidia-a100", "gpu_capacity": 4, "node_selector": {"gpu": "a100"}}, headers=world.h("admin"))
    assert pool.status_code == 201 and pool.json()["gpus_free"] == 4
    pid = pool.json()["id"]
    body = {"name": "llama", "engine": "vllm", "trial_id": None, "image": None, "gpu_pool_id": pid, "resources": {"gpu_count": 2, "memory_mb": 65536}, "autoscale": {"metric": "none", "min_replicas": 1, "max_replicas": 1}, "vllm": {"model": "meta-llama/Llama-3.1-8B-Instruct", "max_model_len": 8192, "dtype": "bfloat16"}}
    r = deploy(world, t["id"], **body)
    assert r.status_code == 201, r.text
    slot = fake.STORE["llama"]["slots"]["v1"]
    assert slot["image"].startswith("vllm/vllm-openai") and slot["gpu"] == 2
    assert slot["args"][:2] == ["--model", "meta-llama/Llama-3.1-8B-Instruct"] and "--max-model-len" in slot["args"] and "bfloat16" in slot["args"]
    assert world.client.get(f"{API}/workspaces/{world.ws}/gpu-pools", headers=world.h("viewer")).json()["items"][0]["gpus_used"] == 2
    # the pool has room for one more, not two
    r = deploy(world, t["id"], **{**body, "name": "llama2", "resources": {"gpu_count": 2}, "autoscale": {"metric": "none", "min_replicas": 1, "max_replicas": 2}})
    assert r.status_code == 409 and r.json()["code"] == "gpu_pool_exhausted" and r.json()["params"]["free"] == 2
    # vLLM needs a model and sane options
    assert deploy(world, t["id"], **{**body, "name": "bad1", "vllm": {}}).json()["code"] == "target_vllm_model_invalid"
    assert deploy(world, t["id"], **{**body, "name": "bad2", "vllm": {"model": "m/x", "dtype": "fp4"}}).json()["code"] == "target_vllm_option_invalid"
    assert deploy(world, t["id"], **{**body, "name": "bad3", "vllm": {"model": "../etc/passwd"}}).json()["code"] == "target_vllm_model_invalid"
    # pool in use cannot be deleted
    r = world.client.delete(f"{API}/gpu-pools/{pid}", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "gpu_pool_in_use"


def test_gpu_pool_crud_and_caps(world: World, monkeypatch) -> None:
    base = f"{API}/workspaces/{world.ws}/gpu-pools"
    assert world.client.post(base, json={"name": "BAD", "accelerator": "x", "gpu_capacity": 1}, headers=world.h("admin")).json()["code"] == "gpu_pool_name_invalid"
    assert world.client.post(base, json={"name": "p", "accelerator": "x", "gpu_capacity": 0}, headers=world.h("admin")).json()["code"] == "gpu_pool_invalid"
    assert world.client.post(base, json={"name": "p", "accelerator": "x", "gpu_capacity": 1}, headers=world.h("editor")).status_code == 403
    p = world.client.post(base, json={"name": "p", "accelerator": "nvidia-t4", "gpu_capacity": 2}, headers=world.h("admin")).json()
    assert world.client.post(base, json={"name": "p", "accelerator": "x", "gpu_capacity": 1}, headers=world.h("admin")).json()["code"] == "gpu_pool_name_taken"
    r = world.client.patch(f"{API}/gpu-pools/{p['id']}", json={"gpu_capacity": 8}, headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["gpu_capacity"] == 8
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    get_settings.cache_clear()
    r = world.client.patch(f"{API}/gpu-pools/{p['id']}", json={"gpu_capacity": 8}, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "gpu_pool_limit_reached" and r.json()["params"]["max"] == 2
    assert world.client.delete(f"{API}/gpu-pools/{p['id']}", headers=world.h("admin")).status_code == 204
    assert world.client.get(base, headers=world.h("viewer")).json()["items"] == []


# ------------------------------------------------------------------ sync tick


def test_the_tick_syncs_and_resumes(world: World, monkeypatch) -> None:
    from pycaret_server.deploytargets.models import TargetDeployment
    from pycaret_server.db import session as sess_mod
    from pycaret_server.deploytargets import service
    from pycaret_server.serving_ops import tick

    _gate_spy(monkeypatch)
    t = connect(world)
    fake.SWITCH["state"] = "deploying"
    d = deploy(world, t["id"]).json()
    assert d["state"] == "deploying"
    fake.SWITCH["state"] = "ready"
    monkeypatch.setenv("PYCARET_DEPLOY_TARGET_SYNC_SECONDS", "5")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    with sess_mod.session_factory() as db:
        row = db.get(TargetDeployment, d["id"])
        row.last_sync_at = None
        db.commit()
    out = tick.run_tick(sess_mod.session_factory, probe_runtimes=False)
    assert out["deploy_targets"]["synced"] == 1
    assert world.client.get(f"{API}/target-deployments/{d['id']}", headers=world.h("admin")).json()["state"] == "ready"
    assert service.is_active(d["id"]) is False
