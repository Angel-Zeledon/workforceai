"""Model approvals: the gate between a model and live traffic."""

from __future__ import annotations

import pytest
from _project_world import World, add_user, client  # noqa: F401
from test_challengers import (  # noqa: F401
    CHALL,
    CHAMP,
    FakeModels,
    _add,
    _deployment,
    _pipeline,
    _session,
    fake,
    world,
)

SETTINGS = "/api/v1/workspaces/{ws}/approval-settings"
INBOX = "/api/v1/workspaces/{ws}/model-approvals"


def _require(w: World, on: bool = True, ids: list[str] | None = None):
    body: dict = {"required": on}
    if ids is not None:
        body["approver_ids"] = ids
    return w.client.put(SETTINGS.format(ws=w.ws), json=body, headers=w.h("wsadmin"))


def _deploy(w: World, slug: str, who: str = "editor"):
    pid = _pipeline(w, f"m-{slug}", CHAMP)
    return w.client.post(
        f"/api/v1/pipelines/{pid}/deployments",
        json={"endpoint_slug": slug},
        headers=w.h(who),
    )


def _decide(w: World, aid: str, verb: str, who: str, **body):
    return w.client.post(f"/api/v1/model-approvals/{aid}/{verb}", json=body, headers=w.h(who))


def test_settings_roles_and_validation(world: World) -> None:
    r = world.client.get(SETTINGS.format(ws=world.ws), headers=world.h("viewer"))
    assert r.status_code == 200 and r.json()["required"] is False and r.json()["plan_allows"]
    assert _require(world).json()["required"] is True
    r = world.client.put(
        SETTINGS.format(ws=world.ws), json={"required": False}, headers=world.h("editor")
    )
    assert r.status_code == 403
    r = _require(world, True, [world.ids["wsviewer"]])
    assert r.status_code == 400 and r.json()["code"] == "approver_must_be_member"
    r = _require(world, True, [world.ids["editor"]])
    assert r.status_code == 200
    kinds = {a["id"]: a["kind"] for a in r.json()["approvers"]}
    assert kinds[world.ids["editor"]] == "designated"
    assert kinds[world.ids["wsadmin"]] == "admin"


def test_plan_gate(world: World, monkeypatch) -> None:
    from pycaret_server import model_approvals

    monkeypatch.setattr(model_approvals, "plan_allows", lambda db, ws: False)
    r = _require(world)
    assert r.status_code == 402 and r.json()["code"] == "model_approvals_not_in_plan"
    assert _require(world, False).status_code == 200  # switching off is always allowed


def test_without_the_setting_nothing_changes(world: World, fake: FakeModels) -> None:
    r = _deploy(world, "plain-dep")
    assert r.status_code == 201 and r.json()["status"] == "active" and "approval" not in r.json()
    assert world.client.get(INBOX.format(ws=world.ws), headers=world.h("admin")).json() == []


def test_new_deployment_waits_then_goes_live(world: World, fake: FakeModels) -> None:
    _require(world)
    r = _deploy(world, "gated-dep")
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending_approval"
    aid = r.json()["approval"]["id"]
    pred = world.client.post(
        "/api/v1/deployments/gated-dep/predict", json={"rows": [{"x": 1}]}, headers=world.h("editor")
    )
    assert pred.status_code == 409
    # the requester is not an approver
    assert _decide(world, aid, "approve", "editor").json()["code"] == "not_an_approver"
    r = _decide(world, aid, "approve", "wsadmin", reason="looks fine")
    assert r.status_code == 200 and r.json()["state"] == "approved"
    dep = r.json()["deployment_id"]
    got = world.client.get(f"/api/v1/deployments/{dep}", headers=world.h("editor")).json()
    assert got["status"] == "active"
    pred = world.client.post(
        "/api/v1/deployments/gated-dep/predict", json={"rows": [{"x": 1}]}, headers=world.h("editor")
    )
    assert pred.status_code == 200, pred.text
    assert _decide(world, aid, "approve", "wsadmin").json()["code"] == "model_approval_not_pending"
    hist = world.client.get(f"/api/v1/deployments/{dep}/model-approvals", headers=world.h("viewer"))
    assert [h["state"] for h in hist.json()] == ["approved"]
    from pycaret_server.db import AuditLog

    with _session() as db:
        actions = {a.action for a in db.query(AuditLog).all()}
    assert {"approval.requested", "approval.approved", "approval_settings.changed"} <= actions


def test_reject_needs_a_reason_and_can_be_resubmitted(world: World, fake: FakeModels) -> None:
    _require(world)
    aid = _deploy(world, "rej-dep").json()["approval"]["id"]
    r = _decide(world, aid, "reject", "wsadmin")
    assert r.status_code == 400 and r.json()["code"] == "approval_reason_required"
    r = _decide(world, aid, "reject", "wsadmin", reason="wrong dataset")
    assert r.json()["state"] == "rejected" and r.json()["decision_reason"] == "wrong dataset"
    dep = r.json()["deployment_id"]
    assert world.client.get(f"/api/v1/deployments/{dep}", headers=world.h("editor")).json()[
        "status"
    ] == "rejected"
    r = world.client.post(
        f"/api/v1/deployments/{dep}/approval-requests", json={"note": "fixed"}, headers=world.h("editor")
    )
    assert r.status_code == 201 and r.json()["state"] == "pending"
    again = world.client.post(
        f"/api/v1/deployments/{dep}/approval-requests", json={}, headers=world.h("editor")
    )
    assert again.json()["code"] == "deployment_not_rejected"
    assert _decide(world, r.json()["id"], "approve", "wsadmin").json()["state"] == "approved"


def test_nobody_signs_their_own_request(world: World, fake: FakeModels) -> None:
    _require(world)
    aid = _deploy(world, "own-dep", who="wsadmin").json()["approval"]["id"]
    r = _decide(world, aid, "approve", "wsadmin")
    assert r.status_code == 403 and r.json()["code"] == "cannot_decide_own_request"
    assert _decide(world, aid, "approve", "admin").status_code == 200


def test_designated_approver_can_sign(world: World, fake: FakeModels) -> None:
    _require(world, True, [world.ids["owner"]])
    aid = _deploy(world, "des-dep").json()["approval"]["id"]
    inbox = world.client.get(INBOX.format(ws=world.ws) + "?state=pending", headers=world.h("owner"))
    assert inbox.json()[0]["can_decide"] is True
    inbox = world.client.get(INBOX.format(ws=world.ws), headers=world.h("viewer"))
    assert inbox.json()[0]["can_decide"] is False
    assert _decide(world, aid, "approve", "owner").status_code == 200


def test_challenger_promotion_needs_approval_when_required(world: World, fake: FakeModels) -> None:
    dep, champ = _deployment(world)
    r, chall = _add(world, dep, CHALL)
    assert r.status_code == 201
    cid = r.json()["id"]
    _require(world)
    r = world.client.post(
        f"/api/v1/deployments/{dep}/challengers/{cid}/promote", json={}, headers=world.h("wsadmin")
    )
    assert r.status_code == 200 and r.json()["promoted"] is False
    aid = r.json()["approval"]["id"]
    now = world.client.get(f"/api/v1/deployments/{dep}", headers=world.h("admin")).json()
    assert now["pipeline_id"] == champ
    assert _decide(world, aid, "approve", "wsadmin").json()["code"] == "cannot_decide_own_request"
    assert _decide(world, aid, "approve", "admin").status_code == 200
    now = world.client.get(f"/api/v1/deployments/{dep}", headers=world.h("admin")).json()
    assert now["pipeline_id"] == chall


def test_rollback_is_admin_only_while_required(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    _require(world)
    r = world.client.post(
        f"/api/v1/deployments/{dep}/rollback", json={"pipeline_id": "x"}, headers=world.h("editor")
    )
    assert r.status_code == 403


def test_unapproved_challenger_cannot_take_live_traffic(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    r, _chall = _add(world, dep, CHALL)
    cid = r.json()["id"]
    _require(world)
    url = f"/api/v1/deployments/{dep}/challengers/{cid}"
    # shadow is harmless, a share of live traffic is not
    r = world.client.patch(url, json={"mode": "split", "split_percent": 20}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "challenger_not_approved"
    r = world.client.patch(url, json={"mode": "paused"}, headers=world.h("editor"))
    assert r.status_code == 200
    # a new challenger added straight into a split is refused too
    other = _pipeline(world, "other-model", CHALL)
    r = world.client.post(
        f"/api/v1/deployments/{dep}/challengers",
        json={"pipeline_id": other, "mode": "split", "split_percent": 10},
        headers=world.h("editor"),
    )
    assert r.status_code in (409, 422)
    if r.status_code == 409:
        assert r.json()["code"] in ("challenger_not_approved", "challenger_schema_mismatch")
