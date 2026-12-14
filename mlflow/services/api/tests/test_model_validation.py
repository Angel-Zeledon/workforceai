"""Independent model validation: gate, findings, decisions, override, immutability."""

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

SETTINGS = "/api/v1/workspaces/{ws}/validation-settings"
LIST = "/api/v1/workspaces/{ws}/validations"


def _setup(w: World, validators=("wsviewer", "viewer"), on: bool = True, **extra):
    body = {"required": on, "validator_ids": [w.ids[v] for v in validators], **extra}
    r = w.client.put(SETTINGS.format(ws=w.ws), json=body, headers=w.h("wsadmin"))
    assert r.status_code == 200, r.text
    return r


def _deploy(w: World, slug: str, pid: str | None = None, who: str = "editor", **body):
    pid = pid or _pipeline(w, f"m-{slug}", CHAMP)
    r = w.client.post(
        f"/api/v1/pipelines/{pid}/deployments",
        json={"endpoint_slug": slug, **body},
        headers=w.h(who),
    )
    return r, pid


def _request(w: World, pid: str, who: str = "editor"):
    return w.client.post(
        LIST.format(ws=w.ws), json={"pipeline_id": pid, "note": "please"}, headers=w.h(who)
    )


def _decide(w: World, vid: str, decision: str, who: str = "wsviewer", why: str = "reviewed in full"):
    return w.client.post(
        f"/api/v1/validations/{vid}/decision",
        json={"decision": decision, "rationale": why},
        headers=w.h(who),
    )


def _finding(w: World, vid: str, sev: str = "high", who: str = "wsviewer", **extra):
    return w.client.post(
        f"/api/v1/validations/{vid}/findings",
        json={"severity": sev, "text": "PSI above 0.25 on income", **extra},
        headers=w.h(who),
    )


def _validated(w: World, slug: str = "ok-dep") -> tuple[str, str]:
    """A pipeline with an approved validation: (pipeline id, validation id)."""
    pid = _pipeline(w, f"m-{slug}", CHAMP)
    vid = _request(w, pid).json()["id"]
    assert _decide(w, vid, "approve").status_code == 200
    return pid, vid


def test_settings_roles_and_validation(world: World) -> None:
    r = world.client.get(SETTINGS.format(ws=world.ws), headers=world.h("viewer"))
    assert r.status_code == 200 and r.json()["required"] is False
    r = world.client.put(
        SETTINGS.format(ws=world.ws), json={"required": True}, headers=world.h("editor")
    )
    assert r.status_code == 403
    r = world.client.put(
        SETTINGS.format(ws=world.ws),
        json={"validator_ids": [world.ids["outsider"]]},
        headers=world.h("wsadmin"),
    )
    assert r.status_code == 400 and r.json()["code"] == "validator_must_be_member"
    r = _setup(world)
    assert [v["id"] for v in r.json()["validators"]] and r.json()["required"] is True


def test_without_the_setting_nothing_changes(world: World, fake: FakeModels) -> None:
    r, _ = _deploy(world, "plain-v")
    assert r.status_code == 201 and r.json()["validation_override"] is None


def test_deploy_needs_a_validation(world: World, fake: FakeModels) -> None:
    _setup(world)
    r, pid = _deploy(world, "gated-v")
    assert r.status_code == 409 and r.json()["code"] == "validation_required"
    assert r.json()["params"]["state"] == "none"
    vid = _request(world, pid).json()["id"]
    r, _ = _deploy(world, "gated-v", pid)
    assert r.status_code == 409 and r.json()["params"]["state"] == "open"
    assert _request(world, pid).json()["code"] == "validation_already_open"
    assert _decide(world, vid, "approve").status_code == 200
    r, _ = _deploy(world, "gated-v", pid)
    assert r.status_code == 201, r.text


def test_independence_rules(world: World, fake: FakeModels) -> None:
    pid = _pipeline(world, "m-ind", CHAMP)  # built by admin
    _setup(world, validators=("wsviewer", "admin", "editor"))
    vid = _request(world, pid).json()["id"]
    assert _decide(world, vid, "approve", who="admin").json()["code"] == "validator_not_independent"
    assert _finding(world, vid, who="editor").json()["code"] == "validator_not_independent"  # asked for it
    assert _finding(world, vid, who="viewer").json()["code"] == "not_a_validator"
    assert _decide(world, vid, "approve", who="wsadmin").json()["code"] == "not_a_validator"
    assert _decide(world, vid, "approve").status_code == 200


def test_the_validator_cannot_also_promote(world: World, fake: FakeModels) -> None:
    _setup(world, validators=("wsviewer", "viewer"))
    pid = _pipeline(world, "m-self", CHAMP)
    vid = _request(world, pid).json()["id"]
    assert _decide(world, vid, "approve", who="viewer").status_code == 200  # a writer who validates
    r, _ = _deploy(world, "self-v", pid, who="viewer")
    assert r.status_code == 403 and r.json()["code"] == "validator_cannot_promote"
    r, _ = _deploy(world, "self-v", pid, who="editor")
    assert r.status_code == 201


def test_findings_flow_and_blocking(world: World, fake: FakeModels) -> None:
    _setup(world)
    pid = _pipeline(world, "m-find", CHAMP)
    vid = _request(world, pid).json()["id"]
    f = _finding(world, vid, "high", due_date="2027-02-01", owner_user_id=world.ids["admin"])
    assert f.status_code == 201 and f.json()["severity"] == "high" and f.json()["seq"] == 1
    fid = f.json()["id"]
    assert _finding(world, vid, "bogus").status_code == 422
    r = _decide(world, vid, "approve")
    assert r.status_code == 409 and r.json()["code"] == "validation_high_findings_open"
    r = _decide(world, vid, "approve_with_conditions")
    assert r.json()["code"] == "validation_high_findings_open"
    # Only the builder (or finding owner) answers; the validator cannot.
    url = f"/api/v1/validation-findings/{fid}"
    assert world.client.post(f"{url}/respond", json={"response": "retrained"}, headers=world.h("wsviewer")).status_code == 403
    r = world.client.post(f"{url}/respond", json={"response": "retrained without income"}, headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["status"] == "responded"
    # Still unresolved until the validator re-checks.
    assert _decide(world, vid, "approve").json()["code"] == "validation_high_findings_open"
    r = world.client.post(f"{url}/recheck", json={"outcome": "reopen"}, headers=world.h("wsviewer"))
    assert r.status_code == 400 and r.json()["code"] == "validation_text_required"
    r = world.client.post(f"{url}/recheck", json={"outcome": "reopen", "note": "still drifting"}, headers=world.h("wsviewer"))
    assert r.json()["status"] == "open"
    world.client.post(f"{url}/respond", json={"response": "removed column and retrained"}, headers=world.h("admin"))
    r = world.client.post(f"{url}/recheck", json={"outcome": "close", "note": "verified"}, headers=world.h("wsviewer"))
    assert r.json()["status"] == "closed"
    _finding(world, vid, "medium")
    r = _decide(world, vid, "approve")
    assert r.json()["code"] == "validation_open_findings"
    r = _decide(world, vid, "approve_with_conditions", why="medium finding accepted with a plan")
    assert r.status_code == 200 and r.json()["state"] == "approved_conditions"
    assert [c["severity"] for c in r.json()["conditions"]] == ["medium"]
    assert r.json()["chain_ok"] is True
    # Frozen after the decision.
    assert _decide(world, vid, "reject").json()["code"] == "validation_not_open"
    assert _finding(world, vid).json()["code"] == "validation_not_open"
    r, _ = _deploy(world, "find-v", pid)
    assert r.status_code == 201


def test_reject_keeps_the_gate_closed(world: World, fake: FakeModels) -> None:
    _setup(world)
    pid = _pipeline(world, "m-rej", CHAMP)
    vid = _request(world, pid).json()["id"]
    assert _decide(world, vid, "reject", why="x").json()["code"] == "validation_text_required"
    r = _decide(world, vid, "reject", why="unstable across vintages")
    assert r.json()["state"] == "rejected" and r.json()["rationale"].startswith("unstable")
    r, _ = _deploy(world, "rej-v", pid)
    assert r.status_code == 409 and r.json()["params"]["state"] == "rejected"
    assert _request(world, pid).status_code == 201  # a new round


def test_records_are_immutable_and_chained(world: World, fake: FakeModels) -> None:
    from sqlalchemy import update

    from pycaret_server import validation
    from pycaret_server.db import ModelValidation, ValidationEvent, ValidationFinding
    from pycaret_server.errors import ApiError

    _setup(world)
    pid = _pipeline(world, "m-imm", CHAMP)
    vid = _request(world, pid).json()["id"]
    fid = _finding(world, vid).json()["id"]
    _decide(world, vid, "reject", why="not good enough")
    with _session() as db:
        v = db.get(ModelValidation, vid)
        v.rationale = "edited"
        with pytest.raises(ApiError):
            db.flush()
        db.rollback()
        f = db.get(ValidationFinding, fid)
        f.text = "edited"
        with pytest.raises(ApiError):
            db.flush()
        db.rollback()
        ev = db.query(ValidationEvent).first()
        db.delete(ev)
        with pytest.raises(ApiError):
            db.flush()
        db.rollback()
        assert validation.chain_ok(db, world.ws)
        db.execute(update(ValidationEvent).values(payload={"tampered": True}))
        db.commit()
        assert not validation.chain_ok(db, world.ws)
    kinds = [e["kind"] for e in world.client.get(f"/api/v1/validations/{vid}", headers=world.h("viewer")).json()["events"]]
    assert kinds == ["requested", "finding_added", "decided"]


def test_validation_events_are_anchored_in_the_audit_chain(world: World, fake: FakeModels) -> None:
    """INT21b: one chain. Each event's audit row carries its hash and sits in the
    workspace's audit-log hash chain (the one evidence packs verify)."""
    from sqlalchemy import select, update

    from pycaret_server import validation
    from pycaret_server.db import AuditLog, ValidationEvent, audit_chain

    _setup(world)
    pid = _pipeline(world, "m-anchor", CHAMP)
    vid = _request(world, pid).json()["id"]
    _decide(world, vid, "reject", why="not good enough")
    with _session() as db:
        assert validation.chain_ok(db, world.ws)
        assert audit_chain.verify_scope(db, world.ws)["status"] == "ok"
        ev = db.scalars(select(ValidationEvent).where(ValidationEvent.validation_id == vid)).first()
        row = db.scalars(select(AuditLog).where(AuditLog.action == f"validation.{ev.kind}")).first()
        assert row.payload["hash"] == ev.hash and row.chain_seq is not None
        # Editing the anchor breaks both the audit chain and the validation chain.
        db.execute(update(AuditLog).where(AuditLog.id == row.id).values(target_id="edited"))
        db.commit()
        assert audit_chain.verify_scope(db, world.ws)["status"] == "broken"
        assert not validation.chain_ok(db, world.ws)
    r = world.client.get(f"/api/v1/validations/{vid}", headers=world.h("viewer"))
    assert r.json()["chain_ok"] is False


def test_emergency_override(world: World, fake: FakeModels) -> None:
    from pycaret_server.db import AuditLog

    _setup(world)
    uid, hdr = add_user(world.ws, "boss@example.com", "owner")
    world.headers["boss"], world.ids["boss"] = hdr, uid
    pid = _pipeline(world, "m-emerg", CHAMP)
    body = {"emergency_override": {"reason": "fraud spike, old model blind"}}
    r, _ = _deploy(world, "emerg-v", pid, who="wsadmin", **body)
    assert r.json()["code"] == "validation_override_owner_only"
    r, _ = _deploy(world, "emerg-v", pid, who="boss", emergency_override={"reason": "short"})
    assert r.json()["code"] == "validation_override_reason_required"
    r, _ = _deploy(world, "emerg-v", pid, who="boss")
    assert r.json()["code"] == "validation_required"
    r, _ = _deploy(world, "emerg-v", pid, who="boss", **body)
    assert r.status_code == 201, r.text
    assert r.json()["validation_override"]["reason"] == "fraud spike, old model blind"
    dep = r.json()["id"]
    s = world.client.get(f"/api/v1/deployments/{dep}/validation", headers=world.h("viewer")).json()
    assert s["required"] and s["status"] == "none" and s["override"]["by"]["id"] == uid
    ov = world.client.get(f"/api/v1/workspaces/{world.ws}/validation-overrides", headers=world.h("viewer")).json()
    assert len(ov) == 1 and ov[0]["slug"] == "emerg-v"
    with _session() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "validation.override").count() == 1
    # A later approval of that model clears the flag.
    vid = _request(world, pid).json()["id"]
    _decide(world, vid, "approve")
    r = world.client.get(f"/api/v1/deployments/{dep}", headers=world.h("viewer"))
    assert r.json().get("validation_override") is None
    s = world.client.get(f"/api/v1/deployments/{dep}/validation", headers=world.h("viewer")).json()
    assert s["status"] == "approved" and s["override"] is None


def test_challenger_promotion_and_rollback(world: World, fake: FakeModels) -> None:
    dep, champ = _deployment(world)
    _setup(world)
    r, chall = _add(world, dep, CHALL)
    assert r.status_code == 201
    cid = r.json()["id"]
    url = f"/api/v1/deployments/{dep}/challengers/{cid}/promote"
    r = world.client.post(url, json={}, headers=world.h("wsadmin"))
    assert r.status_code == 409 and r.json()["code"] == "validation_required"
    vid = _request(world, chall).json()["id"]
    assert _decide(world, vid, "approve").status_code == 200
    r = world.client.post(url, json={}, headers=world.h("wsadmin"))
    assert r.status_code == 200 and r.json()["promoted"] is True
    # Rolling back to the former champion (never validated) needs the override or a validation...
    rb = f"/api/v1/deployments/{dep}/rollback"
    r = world.client.post(rb, json={"pipeline_id": champ}, headers=world.h("wsadmin"))
    assert r.status_code == 409 and r.json()["code"] == "validation_required"
    # ... but a model validated at any time may come back with no new validation.
    vid2 = _request(world, champ).json()["id"]
    assert _decide(world, vid2, "approve").status_code == 200
    r = world.client.post(rb, json={"pipeline_id": champ}, headers=world.h("wsadmin"))
    assert r.status_code == 200, r.text


def test_split_traffic_is_gated(world: World, fake: FakeModels) -> None:
    dep, _ = _deployment(world)
    _setup(world)
    r, _ = _add(world, dep, CHALL, mode="split", split_percent=10)
    assert r.status_code == 409 and r.json()["code"] == "validation_required"
    r, _ = _add(world, dep, CHALL)  # shadow does not answer requests
    assert r.status_code == 201


def test_project_scope(world: World, fake: FakeModels) -> None:
    other = world.client.post(
        f"/api/v1/workspaces/{world.ws}/projects", json={"name": "Other"}, headers=world.h("admin")
    ).json()["id"]
    _setup(world, project_ids=[other])
    r, _ = _deploy(world, "scope-v")  # pipeline not in the scoped project
    assert r.status_code == 201


def test_model_approval_apply_rechecks_validation(world: World, fake: FakeModels) -> None:
    world.client.put(
        f"/api/v1/workspaces/{world.ws}/approval-settings",
        json={"required": True},
        headers=world.h("wsadmin"),
    )
    _setup(world)
    pid = _pipeline(world, "m-both", CHAMP)
    vid = _request(world, pid).json()["id"]
    _decide(world, vid, "approve")
    r, _ = _deploy(world, "both-v", pid)
    assert r.status_code == 201 and r.json()["status"] == "pending_approval"
    r = world.client.post(
        f"/api/v1/model-approvals/{r.json()['approval']['id']}/approve",
        json={},
        headers=world.h("wsadmin"),
    )
    assert r.status_code == 200 and r.json()["state"] == "approved"


def test_validation_summary_and_card(world: World, fake: FakeModels) -> None:
    dep, champ = _deployment(world)
    _setup(world)
    s = world.client.get(f"/api/v1/deployments/{dep}/validation", headers=world.h("wsviewer")).json()
    assert s["required"] and s["status"] == "none" and s["is_validator"] is True
    vid = _request(world, champ).json()["id"]
    _decide(world, vid, "approve")
    s = world.client.get(f"/api/v1/deployments/{dep}/validation", headers=world.h("viewer")).json()
    assert s["status"] == "approved" and s["validation"]["decided_by"]["email"] == "wsviewer@example.com"
    inbox = world.client.get(LIST.format(ws=world.ws) + "?state=approved", headers=world.h("viewer")).json()
    assert [i["id"] for i in inbox] == [vid]
    from pycaret_server.compliance import card
    from pycaret_server.db import Deployment

    with _session() as db:
        d = db.get(Deployment, dep)
        out = card._validation(db, d)  # noqa: SLF001
    assert out["status"] == "approved" and out["validated_by"]["name"]
