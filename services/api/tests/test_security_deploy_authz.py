"""Security fixes AZ-2 / AZ-4: deployment serving modes and registry promotion.

AZ-2: deployments in ``api-key`` or ``public`` mode used to serve any
authenticated user of the installation. Now ``api-key`` mode needs workspace
membership plus, when the caller authenticates with an API key bound to a
workspace, that the key's workspace is the deployment's; unknown modes are
treated as ``workspace``; ``public`` is opt-in by a workspace admin and calls
from outside the workspace are rate limited, never logged as
``PredictionLog`` rows and never see upstream error text.

AZ-4: moving a registry version to production directly (status flip or
rollback) is reserved to workspace admins; everyone else goes through the
approval workflow, whose minimum signature count comes from the workspace.
"""

from __future__ import annotations

import hashlib

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _deployment(w: World, slug: str, auth_mode: str, *, model_name: str | None = None) -> str:
    """Insert a Pipeline + Deployment (+ optional registry alias) directly."""
    from pycaret_server.db import (
        Deployment,
        Pipeline,
        RegisteredModel,
        RegisteredModelVersion,
    )

    with _session() as db:
        p = Pipeline(
            workspace_id=w.ws,
            name=slug,
            stored_path="file:///nonexistent.pkl",
            created_by=w.ids["admin"],
        )
        db.add(p)
        db.flush()
        rm_id = rmv_id = None
        if model_name:
            rm = RegisteredModel(workspace_id=w.ws, name=model_name, created_by=w.ids["admin"])
            db.add(rm)
            db.flush()
            rmv = RegisteredModelVersion(
                registered_model_id=rm.id,
                version=1,
                stored_path="file:///nonexistent.pkl",
                status="production",
            )
            db.add(rmv)
            db.flush()
            rm.current_version_id = rmv.id
            rm_id, rmv_id = rm.id, rmv.id
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            registered_model_id=rm_id,
            registered_model_version_id=rmv_id,
            endpoint_slug=slug,
            status="active",
            auth_mode=auth_mode,
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id


def _api_key(user_id: str, workspace_id: str | None, plaintext: str) -> dict[str, str]:
    from pycaret_server.db import ApiKey

    with _session() as db:
        db.add(
            ApiKey(
                name="k",
                token_hash=hashlib.sha256(plaintext.encode()).hexdigest(),
                prefix=plaintext[:8],
                user_id=user_id,
                workspace_id=workspace_id,
                scopes=["predict"],
            )
        )
        db.commit()
    return {"X-PyCaret-Key": plaintext}


def _set_scopes(plaintext: str, scopes: list[str]) -> None:
    from pycaret_server.db import ApiKey

    digest = hashlib.sha256(plaintext.encode()).hexdigest()
    with _session() as db:
        db.query(ApiKey).filter_by(token_hash=digest).one().scopes = scopes
        db.commit()


@pytest.fixture
def fake_predict(monkeypatch):
    """Serve fixed predictions without loading a pickle."""
    from pycaret_server import serving

    calls: list[int] = []

    def predict(self, slug, stored_path, rows):  # noqa: ARG001
        calls.append(len(rows))
        return [0 for _ in rows], 1.0

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", predict)
    return calls


def _logs(deployment_id: str) -> list:
    from pycaret_server.db import PredictionLog

    with _session() as db:
        return list(
            db.query(PredictionLog).filter(PredictionLog.deployment_id == deployment_id).all()
        )


ROWS = {"rows": [{"x": 1}]}


# ------------------------------------------------------------------ AZ-2


def test_api_key_mode_refuses_outsiders(world: World, fake_predict) -> None:
    _deployment(world, "ak-dep", "api-key")
    r = world.client.post(
        "/api/v1/deployments/ak-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    assert r.status_code in (403, 404), r.text
    assert fake_predict == []


def test_api_key_mode_serves_members(world: World, fake_predict) -> None:
    _deployment(world, "ak-dep", "api-key")
    r = world.client.post(
        "/api/v1/deployments/ak-dep/predict", json=ROWS, headers=world.h("editor")
    )
    assert r.status_code == 200, r.text


def test_api_key_mode_checks_the_keys_workspace(world: World, fake_predict) -> None:
    _deployment(world, "ak-dep", "api-key")
    # The editor also owns another workspace and holds a key bound to it.
    r = world.client.post("/api/v1/workspaces", json={"name": "Other"}, headers=world.h("editor"))
    assert r.status_code == 201, r.text
    other = r.json()["id"]
    wrong = _api_key(world.ids["editor"], other, "pck_wrong_workspace_key_0001")
    _set_scopes("pck_wrong_workspace_key_0001", ["predict"])
    r = world.client.post("/api/v1/deployments/ak-dep/predict", json=ROWS, headers=wrong)
    # Not a member as far as a key bound elsewhere is concerned.
    assert r.status_code == 404, r.text
    assert fake_predict == []
    right = _api_key(world.ids["editor"], world.ws, "pck_right_workspace_key_0001")
    _set_scopes("pck_right_workspace_key_0001", ["predict"])
    r = world.client.post("/api/v1/deployments/ak-dep/predict", json=ROWS, headers=right)
    assert r.status_code == 200, r.text
    fake_predict.clear()
    personal = _api_key(world.ids["editor"], None, "pck_personal_unbound_key_0001")
    _set_scopes("pck_personal_unbound_key_0001", ["predict"])
    r = world.client.post("/api/v1/deployments/ak-dep/predict", json=ROWS, headers=personal)
    assert r.status_code == 200, r.text
    assert len(fake_predict) == 1


def test_unknown_auth_mode_is_treated_as_workspace(world: World, fake_predict) -> None:
    _deployment(world, "odd-dep", "something-else")
    r = world.client.post(
        "/api/v1/deployments/odd-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    assert r.status_code in (403, 404), r.text
    assert fake_predict == []


def test_public_mode_does_not_log_outsider_calls(world: World, fake_predict) -> None:
    dep_id = _deployment(world, "pub-dep", "public")
    r = world.client.post(
        "/api/v1/deployments/pub-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    assert r.status_code == 200, r.text
    assert _logs(dep_id) == []
    # Members' calls are still logged for monitoring.
    r = world.client.post(
        "/api/v1/deployments/pub-dep/predict", json=ROWS, headers=world.h("editor")
    )
    assert r.status_code == 200, r.text
    assert len(_logs(dep_id)) == 1


def test_public_mode_hides_error_text_from_outsiders(world: World, monkeypatch) -> None:
    from pycaret_server import serving

    def boom(self, slug, stored_path, rows):  # noqa: ARG001
        raise ValueError("secret column layout of tenant A")

    monkeypatch.setattr(serving.DeploymentRegistry, "predict", boom)
    dep_id = _deployment(world, "pub-dep", "public")
    r = world.client.post(
        "/api/v1/deployments/pub-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    assert r.status_code == 400
    assert "secret column" not in r.text
    assert _logs(dep_id) == []


def test_public_mode_rate_limits_outsiders(world: World, fake_predict, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_RATE_LIMIT_PUBLIC_PREDICT_IP", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    _deployment(world, "pub-dep", "public")
    codes = [
        world.client.post(
            "/api/v1/deployments/pub-dep/predict", json=ROWS, headers=world.h("outsider")
        ).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]


def test_alias_route_does_not_reveal_other_workspaces(world: World, fake_predict) -> None:
    _deployment(world, "ws-dep", "workspace", model_name="churn")
    r = world.client.post(
        f"/api/v1/inference/{world.ws}/churn/predict", json=ROWS, headers=world.h("outsider")
    )
    assert r.status_code in (403, 404), r.text
    assert fake_predict == []
    missing = world.client.post(
        f"/api/v1/inference/{world.ws}/nope/predict", json=ROWS, headers=world.h("outsider")
    )
    # Same answer for an existing and a missing model.
    assert (missing.status_code, missing.json()) == (r.status_code, r.json())
    ok = world.client.post(
        f"/api/v1/inference/{world.ws}/churn/predict", json=ROWS, headers=world.h("editor")
    )
    assert ok.status_code == 200, ok.text


def _pipeline(world: World) -> str:
    from pycaret_server.db import Pipeline

    with _session() as db:
        p = Pipeline(
            workspace_id=world.ws,
            name="p",
            stored_path="file:///nonexistent.pkl",
            created_by=world.ids["admin"],
        )
        db.add(p)
        db.commit()
        return p.id


def test_public_mode_needs_a_workspace_admin(world: World) -> None:
    pid = _pipeline(world)
    r = world.client.post(
        f"/api/v1/pipelines/{pid}/deployments",
        json={"endpoint_slug": "pub-one", "auth_mode": "public"},
        headers=world.h("editor"),
    )
    assert r.status_code == 403, r.text
    r = world.client.post(
        f"/api/v1/pipelines/{pid}/deployments",
        json={"endpoint_slug": "pub-one", "auth_mode": "public"},
        headers=world.h("wsadmin"),
    )
    assert r.status_code == 201, r.text
    r = world.client.post(
        f"/api/v1/pipelines/{pid}/deployments",
        json={"endpoint_slug": "ak-one", "auth_mode": "api-key"},
        headers=world.h("editor"),
    )
    assert r.status_code == 201, r.text


# ------------------------------------------------------------------ AZ-4


def _version(world: World, status: str = "staging") -> tuple[str, str]:
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion

    with _session() as db:
        rm = RegisteredModel(workspace_id=world.ws, name="m", created_by=world.ids["admin"])
        db.add(rm)
        db.flush()
        v = RegisteredModelVersion(
            registered_model_id=rm.id, version=1, stored_path="file:///x.pkl", status=status
        )
        db.add(v)
        db.commit()
        return rm.id, v.id


def test_direct_production_promotion_needs_admin(world: World) -> None:
    mid, vid = _version(world)
    url = f"/api/v1/registered-models/{mid}/versions/{vid}/promote"
    r = world.client.post(url, json={"status": "production"}, headers=world.h("editor"))
    assert r.status_code == 403, r.text
    # Non-production moves stay open to writers.
    r = world.client.post(url, json={"status": "archived"}, headers=world.h("editor"))
    assert r.status_code == 200, r.text
    r = world.client.post(url, json={"status": "production"}, headers=world.h("wsadmin"))
    assert r.status_code == 200, r.text


def test_registry_rollback_needs_admin(world: World) -> None:
    mid, vid = _version(world)
    url = f"/api/v1/registered-models/{mid}/versions/{vid}/rollback"
    assert world.client.post(url, headers=world.h("editor")).status_code == 403
    assert world.client.post(url, headers=world.h("wsadmin")).status_code == 200


def _set_min_approvals(world: World, n: int) -> None:
    from pycaret_server.db import Workspace

    with _session() as db:
        ws = db.get(Workspace, world.ws)
        ws.config = {**(ws.config or {}), "min_production_approvals": n}
        db.commit()


def test_promotion_request_enforces_workspace_minimum(world: World) -> None:
    _set_min_approvals(world, 2)
    mid, vid = _version(world)
    r = world.client.post(
        f"/api/v1/registered-models/{mid}/versions/{vid}/request-promotion",
        json={"required_approvals": 1},
        headers=world.h("editor"),
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["required_approvals"] == 2
    assert body["status"] == "pending"
    # The generic approvals route applies the same floor to promotions.
    r = world.client.post(
        f"/api/v1/workspaces/{world.ws}/approvals",
        json={
            "target_kind": "registered_model_version",
            "target_id": vid,
            "action": "promote_to_production",
            "required_approvals": 1,
        },
        headers=world.h("editor"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["required_approvals"] == 2


def test_approval_cannot_promote_another_workspaces_version(world: World) -> None:
    from datetime import UTC, datetime

    from pycaret_server.db import ApprovalWorkflow

    mid, vid = _version(world)
    # The outsider owns a workspace of their own and targets our version.
    r = world.client.post("/api/v1/workspaces", json={"name": "Evil"}, headers=world.h("outsider"))
    other = r.json()["id"]
    r = world.client.post(
        f"/api/v1/workspaces/{other}/approvals",
        json={
            "target_kind": "registered_model_version",
            "target_id": vid,
            "action": "promote_to_production",
        },
        headers=world.h("outsider"),
    )
    assert r.status_code == 404, r.text
    # Defence in depth: a row that already points across workspaces (and is
    # validly self-approved by the outsider, sole admin of their workspace)
    # is still refused at execute time.
    with _session() as db:
        w = ApprovalWorkflow(
            workspace_id=other,
            target_kind="registered_model_version",
            target_id=vid,
            action="promote_to_production",
            status="approved",
            required_approvals=1,
            approvals=[
                {"user_id": world.ids["outsider"], "approved_at": datetime.now(UTC).isoformat()}
            ],
            requested_by=world.ids["outsider"],
        )
        db.add(w)
        db.commit()
        aid = w.id
    r = world.client.post(f"/api/v1/approvals/{aid}/execute", headers=world.h("outsider"))
    assert r.status_code == 404, r.text
    assert _status(vid) == "staging"


def _status(vid: str) -> str:
    from pycaret_server.db import RegisteredModelVersion

    with _session() as db:
        return db.get(RegisteredModelVersion, vid).status


def _request(world: World, who: str, mid: str, vid: str) -> dict:
    r = world.client.post(
        f"/api/v1/registered-models/{mid}/versions/{vid}/request-promotion",
        json={},
        headers=world.h(who),
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_editor_cannot_self_approve_a_promotion(world: World) -> None:
    mid, vid = _version(world)
    body = _request(world, "editor", mid, vid)
    # Never auto-signed, so never approved on creation.
    assert body["status"] == "pending"
    assert body["approvals"] == []
    aid = body["id"]
    c = world.client
    assert c.post(f"/api/v1/approvals/{aid}/execute", headers=world.h("editor")).status_code == 400
    # Only a workspace admin may sign a promotion.
    r = c.post(f"/api/v1/approvals/{aid}/approve", json={}, headers=world.h("editor"))
    assert r.status_code == 403, r.text
    assert _status(vid) == "staging"


def test_admin_cannot_self_approve_when_other_admins_exist(world: World) -> None:
    mid, vid = _version(world)
    aid = _request(world, "wsadmin", mid, vid)["id"]
    r = world.client.post(f"/api/v1/approvals/{aid}/approve", json={}, headers=world.h("wsadmin"))
    assert r.status_code == 403, r.text
    assert _status(vid) == "staging"


def test_admin_approval_lets_the_requester_execute(world: World) -> None:
    mid, vid = _version(world)
    aid = _request(world, "editor", mid, vid)["id"]
    c = world.client
    r = c.post(f"/api/v1/approvals/{aid}/approve", json={}, headers=world.h("wsadmin"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    r = c.post(f"/api/v1/approvals/{aid}/execute", headers=world.h("editor"))
    assert r.status_code == 200, r.text
    assert _status(vid) == "production"


def test_single_owner_may_approve_their_own_request_explicitly(world: World) -> None:
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion

    # The outsider is the only admin of a workspace of their own.
    c, h = world.client, world.h("outsider")
    solo = c.post("/api/v1/workspaces", json={"name": "Solo"}, headers=h).json()["id"]
    with _session() as db:
        rm = RegisteredModel(workspace_id=solo, name="m", created_by=world.ids["outsider"])
        db.add(rm)
        db.flush()
        v = RegisteredModelVersion(
            registered_model_id=rm.id, version=1, stored_path="file:///x.pkl"
        )
        db.add(v)
        db.commit()
        mid, vid = rm.id, v.id
    body = _request(world, "outsider", mid, vid)
    assert body["status"] == "pending" and body["approvals"] == []
    aid = body["id"]
    assert c.post(f"/api/v1/approvals/{aid}/execute", headers=h).status_code == 400
    r = c.post(f"/api/v1/approvals/{aid}/approve", json={}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    assert c.post(f"/api/v1/approvals/{aid}/execute", headers=h).status_code == 200
    assert _status(vid) == "production"


def test_legacy_self_signed_promotion_cannot_be_executed(world: World) -> None:
    """Rows approved under the old auto-sign rule do not pass execute."""
    from datetime import UTC, datetime

    from pycaret_server.db import ApprovalWorkflow

    mid, vid = _version(world)
    with _session() as db:
        w = ApprovalWorkflow(
            workspace_id=world.ws,
            target_kind="registered_model_version",
            target_id=vid,
            action="promote_to_production",
            status="approved",
            required_approvals=1,
            approvals=[
                {"user_id": world.ids["editor"], "approved_at": datetime.now(UTC).isoformat()}
            ],
            requested_by=world.ids["editor"],
        )
        db.add(w)
        db.commit()
        aid = w.id
    r = world.client.post(f"/api/v1/approvals/{aid}/execute", headers=world.h("editor"))
    assert r.status_code == 409, r.text
    assert _status(vid) == "staging"


@pytest.mark.parametrize("bad", ["abc", 0, -1, 1.5, True])
def test_required_approvals_is_validated(world: World, bad) -> None:
    mid, vid = _version(world)
    r = world.client.post(
        f"/api/v1/registered-models/{mid}/versions/{vid}/request-promotion",
        json={"required_approvals": bad},
        headers=world.h("editor"),
    )
    assert r.status_code == 400, (bad, r.text)


def test_public_outsider_calls_leave_counters_alone(world: World, fake_predict) -> None:
    from pycaret_server.db import Deployment

    dep_id = _deployment(world, "pub-dep", "public")
    r = world.client.post(
        "/api/v1/deployments/pub-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    assert r.status_code == 200, r.text
    with _session() as db:
        d = db.get(Deployment, dep_id)
        assert (d.inference_count or 0, d.error_count or 0, d.last_inference_at) == (0, 0, None)


def test_outsider_cannot_tell_a_paused_deployment_from_a_missing_one(world: World) -> None:
    from pycaret_server.db import Deployment

    dep_id = _deployment(world, "paused-dep", "workspace")
    with _session() as db:
        db.get(Deployment, dep_id).status = "paused"
        db.commit()
    paused = world.client.post(
        "/api/v1/deployments/paused-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    missing = world.client.post(
        "/api/v1/deployments/nope-dep/predict", json=ROWS, headers=world.h("outsider")
    )
    assert paused.status_code == missing.status_code == 404
