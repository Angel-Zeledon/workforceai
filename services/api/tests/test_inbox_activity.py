"""Inbox, activity feed, watches, unified approvals, routes to chat / paging, retention (inbox-activity)."""

from __future__ import annotations

import inspect
import time
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, add_user, client  # noqa: F401
from test_challengers import CHAMP, FakeModels, _pipeline, _session, fake, world  # noqa: F401

API = "/api/v1"


def _emit(w: World, verb: str = "run.failed", **kw):
    from pycaret_server import activity

    kw.setdefault("workspace_id", w.ws)
    return activity.emit(verb, **kw)


def _inbox(w: World, who: str, **params):
    r = w.client.get(f"{API}/me/inbox", params=params, headers=w.h(who))
    assert r.status_code == 200, r.text
    return r.json()


def _wait(fn, seconds: float = 6.0):
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.1)
    return fn()


# ------------------------------------------------------------------ emit


def test_emit_has_a_stable_signature():
    from pycaret_server import activity

    params = list(inspect.signature(activity.emit).parameters)
    assert params == [
        "verb", "workspace_id", "entity_kind", "entity_id", "entity_name", "actor_id", "actor_label",
        "project_id", "summary", "severity", "category", "payload", "notify", "notify_category",
        "owners", "link",
    ]  # fmt: skip


def test_emit_never_raises_and_ignores_unknown_workspaces(world: World) -> None:
    from pycaret_server import activity

    assert activity.emit("run.failed", workspace_id=None) is None
    assert activity.emit("run.failed", workspace_id="nope") is None
    assert activity.emit("", workspace_id=world.ws) is None


def test_owner_and_watchers_hear_but_never_the_actor(world: World) -> None:
    # The run was created by the admin: they own it. The editor follows it; the viewer does not.
    r = world.client.put(
        f"{API}/me/watches",
        json={"workspace_id": world.ws, "entity_kind": "run", "entity_id": world.run},
        headers=world.h("editor"),
    )
    assert r.status_code == 200, r.text
    eid = _emit(world, "run.failed", entity_kind="run", entity_id=world.run, actor_id=world.ids["editor"])
    assert eid
    assert [i["event_id"] for i in _inbox(world, "admin")["items"]] == [eid]  # owner by default
    assert _inbox(world, "editor")["items"] == []  # the actor is never told about their own act
    assert _inbox(world, "viewer")["items"] == []
    item = _inbox(world, "admin")["items"][0]
    assert item["category"] == "failure" and item["severity"] == "error" and item["reason"] == "owner"
    assert item["link"] == f"/runs/{world.run}" and item["read"] is False
    # an event by someone else reaches the watcher too
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run, actor_id=world.ids["admin"])
    assert len(_inbox(world, "editor")["items"]) == 1


def test_mute_silences_the_owner_default_and_failures_level_filters(world: World) -> None:
    h = world.h("admin")
    world.client.put(
        f"{API}/me/watches",
        json={"workspace_id": world.ws, "entity_kind": "run", "entity_id": world.run, "level": "mute"},
        headers=h,
    )
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    assert _inbox(world, "admin")["items"] == []
    world.client.put(
        f"{API}/me/watches",
        json={"workspace_id": world.ws, "entity_kind": "run", "entity_id": world.run, "level": "failures"},
        headers=h,
    )
    _emit(world, "run.succeeded", entity_kind="run", entity_id=world.run, severity="info")
    assert _inbox(world, "admin")["items"] == []
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    assert len(_inbox(world, "admin")["items"]) == 1


def test_explicit_notify_uses_its_own_category_and_skips_non_members(world: World) -> None:
    eid = _emit(
        world,
        "comment.created",
        entity_kind="run",
        entity_id=world.run,
        notify=[world.ids["viewer"], world.ids["outsider"]],
        notify_category="mention",
        summary="Look at this",
    )
    got = _inbox(world, "viewer")["items"]
    assert [(i["event_id"], i["category"], i["reason"]) for i in got] == [(eid, "mention", "mention")]
    assert _inbox(world, "outsider")["items"] == []


def test_read_state_unread_count_and_mark_all(world: World) -> None:
    for _ in range(3):
        _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    h = world.h("admin")
    assert world.client.get(f"{API}/me/inbox/unread-count", headers=h).json() == {"unread": 3}
    items = _inbox(world, "admin")["items"]
    r = world.client.post(f"{API}/me/inbox/read", json={"ids": [items[0]["id"]]}, headers=h)
    assert r.json() == {"changed": 1, "unread": 2}
    assert len(_inbox(world, "admin", unread="true")["items"]) == 2
    r = world.client.post(f"{API}/me/inbox/read", json={"all": True}, headers=h)
    assert r.json()["unread"] == 0
    r = world.client.post(f"{API}/me/inbox/read", json={"ids": [items[0]["id"]], "read": False}, headers=h)
    assert r.json()["unread"] == 1
    r = world.client.post(f"{API}/me/inbox/read", json={}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "inbox_nothing_selected"
    # another person cannot touch my items
    r = world.client.post(f"{API}/me/inbox/read", json={"ids": [items[1]["id"]]}, headers=world.h("editor"))
    assert r.json()["changed"] == 0


def test_inbox_pagination_and_category_filter(world: World) -> None:
    for i in range(5):
        _emit(world, "run.failed", entity_kind="run", entity_id=world.run, summary=f"n{i}")
    page = _inbox(world, "admin", limit=3)
    assert len(page["items"]) == 3 and page["next_before"]
    rest = _inbox(world, "admin", limit=3, before=page["next_before"])
    assert {i["id"] for i in rest["items"]}.isdisjoint({i["id"] for i in page["items"]})
    assert _inbox(world, "admin", category="mention")["items"] == []
    bad = world.client.get(f"{API}/me/inbox", params={"before": "yesterday"}, headers=world.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "inbox_cursor_invalid"


def test_leaving_the_workspace_hides_its_items(world: World) -> None:
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    from pycaret_server.db import WorkspaceMember

    with _session() as db:
        db.query(WorkspaceMember).filter(WorkspaceMember.user_id == world.ids["admin"]).delete()
        db.commit()
    assert world.client.get(f"{API}/me/inbox/unread-count", headers=world.h("admin")).json() == {"unread": 0}


# ----------------------------------------------------------- preferences


def test_preferences_defaults_switch_off_and_validate(world: World) -> None:
    h = world.h("admin")
    r = world.client.get(f"{API}/me/inbox/preferences", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["digest"] == "off" and set(body["categories"]) == set(body["channels"])
    assert body["channels"]["failure"] == {"in_app": True, "email": True}
    r = world.client.put(
        f"{API}/me/inbox/preferences", json={"channels": {"failure": {"in_app": False, "email": False}}}, headers=h
    )
    assert r.json()["channels"]["failure"] == {"in_app": False, "email": False}
    assert r.json()["channels"]["mention"]["in_app"] is True  # untouched
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    assert _inbox(world, "admin")["items"] == []  # the category is off in the app
    r = world.client.put(f"{API}/me/inbox/preferences", json={"channels": {"bogus": {"in_app": True}}}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "inbox_category_unknown"
    r = world.client.put(f"{API}/me/inbox/preferences", json={"digest": "hourly"}, headers=h)
    assert r.status_code == 422


def test_daily_digest_batches_and_instant_sends_at_once(world: World, monkeypatch) -> None:
    from pycaret_server import notifications
    from pycaret_server.activity import digest

    sent: list[tuple[str, str, list[str]]] = []

    def fake_send(user, heading, lines, link_path):
        sent.append((user.email, heading, lines))
        return True

    monkeypatch.setattr(notifications, "send_inbox_email", fake_send)
    h = world.h("admin")
    world.client.put(f"{API}/me/inbox/preferences", json={"digest": "daily"}, headers=h)
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run, summary="one")
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run, summary="two")
    assert sent == []  # daily: nothing yet
    assert digest.run_daily() == 1
    assert len(sent) == 1 and sent[0][0] == "admin@example.com" and len(sent[0][2]) == 2
    assert digest.run_daily() == 0  # nothing pending, and not due again for 20 hours
    world.client.put(f"{API}/me/inbox/preferences", json={"digest": "instant"}, headers=h)
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run, summary="three")
    assert len(sent) == 2 and "three" in sent[1][1]


# ------------------------------------------------------------------ feeds


def test_feeds_filter_by_what_the_caller_can_read(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")  # projects are private to explicit members
    get_settings.cache_clear()
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)  # in the project
    _emit(world, "workspace.note", severity="info", summary="workspace level")  # no project
    ws_feed = lambda who: world.client.get(f"{API}/workspaces/{world.ws}/activity", headers=world.h(who))  # noqa: E731
    admin = ws_feed("admin").json()["items"]
    assert {e["verb"] for e in admin} == {"run.failed", "workspace.note"}
    viewer = ws_feed("viewer").json()["items"]  # explicit viewer on the project
    assert {e["verb"] for e in viewer} == {"run.failed", "workspace.note"}
    editor = ws_feed("editor").json()["items"]  # no explicit role: the project is private
    assert {e["verb"] for e in editor} == {"workspace.note"}
    assert ws_feed("outsider").status_code == 403
    proj = world.client.get(f"{API}/projects/{world.project}/activity", headers=world.h("viewer"))
    assert proj.status_code == 200 and [e["verb"] for e in proj.json()["items"]] == ["run.failed"]
    assert world.client.get(f"{API}/projects/{world.project}/activity", headers=world.h("editor")).status_code == 404


def test_entity_feed_and_watch_state(world: World) -> None:
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run, actor_id=world.ids["editor"])
    url = f"{API}/activity/entities/run/{world.run}"
    r = world.client.get(url, headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    assert [e["verb"] for e in r.json()["items"]] == ["run.failed"]
    assert r.json()["items"][0]["actor"]["name"]
    assert r.json()["watch"] == {"watching": False, "level": None, "implicit": False}
    # the owner follows by default
    assert world.client.get(url, headers=world.h("admin")).json()["watch"] == {
        "watching": True, "level": "all", "implicit": True,
    }  # fmt: skip
    assert world.client.get(f"{API}/activity/entities/run/nope", headers=world.h("viewer")).status_code == 404
    assert world.client.get(url, headers=world.h("outsider")).status_code == 403


def test_watch_roundtrip_list_and_unwatch(world: World) -> None:
    h = world.h("viewer")
    body = {"workspace_id": world.ws, "entity_kind": "experiment", "entity_id": world.experiment}
    r = world.client.put(f"{API}/me/watches", json=body, headers=h)
    assert r.status_code == 200 and r.json()["entity_name"] == "E" and r.json()["level"] == "all"
    r = world.client.put(f"{API}/me/watches", json={**body, "level": "failures"}, headers=h)
    assert r.json()["level"] == "failures"
    mine = world.client.get(f"{API}/me/watches", headers=h).json()
    assert [w["entity_id"] for w in mine] == [world.experiment]
    assert world.client.delete(f"{API}/me/watches/experiment/{world.experiment}", headers=h).status_code == 204
    assert world.client.get(f"{API}/me/watches", headers=h).json() == []
    # an outsider cannot follow what they cannot read; a made-up id is a 404
    r = world.client.put(f"{API}/me/watches", json=body, headers=world.h("outsider"))
    assert r.status_code == 403
    r = world.client.put(f"{API}/me/watches", json={**body, "entity_kind": "Bad Kind"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "watch_kind_invalid"
    # an entity of another workspace is refused
    other = world.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=world.h("admin")).json()["id"]
    r = world.client.put(f"{API}/me/watches", json={**body, "workspace_id": other}, headers=world.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "watch_entity_not_found"


def test_watch_cap_is_a_coded_402(world: World, monkeypatch) -> None:
    from pycaret_server.activity import limits

    monkeypatch.setattr(limits, "cap", lambda db, ws, attr: 1 if attr == "max_watches" else None)
    h = world.h("viewer")
    ok = world.client.put(
        f"{API}/me/watches",
        json={"workspace_id": world.ws, "entity_kind": "experiment", "entity_id": world.experiment},
        headers=h,
    )
    assert ok.status_code == 200
    r = world.client.put(
        f"{API}/me/watches",
        json={"workspace_id": world.ws, "entity_kind": "run", "entity_id": world.run},
        headers=h,
    )
    assert r.status_code == 402 and r.json()["code"] == "watches_limit_reached"
    assert r.json()["params"] == {"used": 1, "cap": 1}
    assert "upgrade" not in r.json()["detail"].lower() and "plan" not in r.json()["detail"].lower()


# --------------------------------------------------------- the event hooks


def test_webhook_events_become_activity(world: World) -> None:
    from pycaret_server import webhooks
    from pycaret_server.activity import hooks

    webhooks.fire_event("run.failed", {"workspace_id": world.ws, "run_id": world.run, "error": "boom"})
    hooks.drain()
    feed = world.client.get(f"{API}/workspaces/{world.ws}/activity", headers=world.h("admin")).json()["items"]
    assert [e["verb"] for e in feed] == ["run.failed"]
    assert feed[0]["entity_kind"] == "run" and feed[0]["severity"] == "error"
    assert [i["event_id"] for i in _inbox(world, "admin")["items"]] == [feed[0]["id"]]
    # noisy events stay out of the feed
    webhooks.fire_event("prediction.completed", {"workspace_id": world.ws, "deployment_id": "x"})
    hooks.drain()
    assert len(world.client.get(f"{API}/workspaces/{world.ws}/activity", headers=world.h("admin")).json()["items"]) == 1


def test_comment_mentions_land_in_the_inbox(world: World) -> None:
    r = world.client.post(
        f"{API}/experiments/{world.experiment}/comments",
        json={"body": "please look, @viewer"},
        headers=world.h("editor"),
    )
    assert r.status_code in (200, 201), r.text
    got = _inbox(world, "viewer")["items"]
    assert [(i["category"], i["verb"]) for i in got] == [("mention", "comment.created")]
    assert _inbox(world, "editor")["items"] == []  # the author
    # editing to add a new mention tells only the newly mentioned
    cid = r.json()["id"]
    r = world.client.patch(
        f"{API}/comments/{cid}", json={"body": "please look, @viewer and @wsadmin"}, headers=world.h("editor")
    )
    assert r.status_code == 200, r.text
    assert len(_inbox(world, "wsadmin")["items"]) == 1
    assert len(_inbox(world, "viewer")["items"]) == 1


# ------------------------------------------------------- approvals inbox


def _require_approvals(w: World) -> None:
    r = w.client.put(f"{API}/workspaces/{w.ws}/approval-settings", json={"required": True}, headers=w.h("wsadmin"))
    assert r.status_code == 200, r.text


def _go_live(w: World, slug: str) -> str:
    pid = _pipeline(w, f"m-{slug}", CHAMP)
    r = w.client.post(f"{API}/pipelines/{pid}/deployments", json={"endpoint_slug": slug}, headers=w.h("editor"))
    assert r.status_code == 201, r.text
    return r.json()["approval"]["id"]


def test_approvals_inbox_lists_a_go_live_and_the_decision_goes_through_its_own_route(
    world: World, fake: FakeModels
) -> None:
    _require_approvals(world)
    aid = _go_live(world, "inbox-dep")
    url = f"{API}/workspaces/{world.ws}/approvals-inbox"
    admin = world.client.get(url, headers=world.h("wsadmin")).json()
    assert admin["errors"] == [] and admin["counts"]["model_go_live"] == 1 and admin["to_decide"] == 1
    item = admin["items"][0]
    assert item["id"] == f"model_go_live:{aid}" and item["can_decide"] is True and item["mine"] is False
    assert [a["action"] for a in item["actions"]] == ["approve", "reject"]
    assert item["actions"][0]["path"] == f"/model-approvals/{aid}/approve"
    # the requester sees it, cannot decide, and it is flagged as theirs
    mine = world.client.get(url, headers=world.h("editor")).json()["items"][0]
    assert mine["can_decide"] is False and mine["mine"] is True
    # the approvers hear about it (webhook hook -> inbox, category approval)
    got = _wait(lambda: [i for i in _inbox(world, "wsadmin")["items"] if i["category"] == "approval"])
    assert got and got[0]["verb"] == "approval.requested"
    # deciding uses the existing route; the item leaves the list
    a = item["actions"][0]
    r = world.client.post(f"{API}{a['path']}", json={}, headers=world.h("wsadmin"))
    assert r.status_code == 200, r.text
    assert world.client.get(url, headers=world.h("wsadmin")).json()["items"] == []
    # and the requester is told the outcome
    told = _wait(lambda: [i for i in _inbox(world, "editor")["items"] if i["verb"] == "approval.approved"])
    assert told and told[0]["category"] == "request"


def test_approvals_inbox_needs_workspace_membership_and_filters_by_kind(world: World, fake: FakeModels) -> None:
    _require_approvals(world)
    _go_live(world, "kind-dep")
    url = f"{API}/workspaces/{world.ws}/approvals-inbox"
    assert world.client.get(url, headers=world.h("outsider")).status_code == 403
    assert world.client.get(f"{API}/workspaces/nope/approvals-inbox", headers=world.h("admin")).status_code == 404
    only = world.client.get(url, params={"kind": "model_validation"}, headers=world.h("admin")).json()
    assert only["items"] == [] and "model_go_live" in only["kinds"]
    assert {"model_validation", "registry_promotion", "ownership_transfer", "llm_consultation"} <= set(only["kinds"])


def test_approvals_inbox_covers_validation_registry_transfer_and_llm(world: World) -> None:
    from pycaret_server.db import (
        ApprovalWorkflow,
        LLMConsultation,
        ModelValidation,
        WorkspaceOwnershipTransfer,
    )

    pid = _pipeline(world, "vp", CHAMP)
    with _session() as db:
        db.add(ModelValidation(workspace_id=world.ws, pipeline_id=pid, model_label="vp", requested_by=world.ids["editor"], builder_ids=[]))
        db.add(ApprovalWorkflow(workspace_id=world.ws, target_kind="project_delete", action="delete", status="pending", requested_by=world.ids["editor"]))
        db.add(
            WorkspaceOwnershipTransfer(
                workspace_id=world.ws,
                from_user_id=world.ids["admin"],
                to_user_id=world.ids["wsadmin"],
                to_email="wsadmin@example.com",
                expires_at=datetime.now(UTC) + timedelta(days=3),
            )
        )
        db.add(
            LLMConsultation(
                workspace_id=world.ws,
                type="pipeline_recommendation",
                provider="x",
                model_name="m",
                prompt="p",
                response_json={"reasoning_summary": "try a gradient boosting model"},
                created_by=world.ids["editor"],
            )
        )
        db.commit()
    url = f"{API}/workspaces/{world.ws}/approvals-inbox"
    admin = world.client.get(url, headers=world.h("wsadmin")).json()
    kinds = {i["kind"]: i for i in admin["items"]}
    assert set(kinds) == {"model_validation", "registry_promotion", "ownership_transfer"}  # the LLM one is the editor's
    assert kinds["ownership_transfer"]["can_decide"] is True  # the recipient
    assert [a["path"].rsplit("/", 1)[-1] for a in kinds["ownership_transfer"]["actions"]] == ["accept", "decline"]
    assert kinds["registry_promotion"]["can_decide"] is True  # a workspace admin may sign a non-promotion
    # a transfer is only for its two people
    editor = world.client.get(url, headers=world.h("editor")).json()
    assert "ownership_transfer" not in {i["kind"] for i in editor["items"]}
    assert editor["counts"].get("llm_consultation") == 1
    llm = next(i for i in editor["items"] if i["kind"] == "llm_consultation")
    assert llm["actions"][0]["body"] == {"decision": "accepted"} and llm["mine"] is True
    assert llm["detail"] == "try a gradient boosting model"


def test_a_broken_provider_does_not_empty_the_list(world: World) -> None:
    from pycaret_server.activity import approvals

    def boom(db, user, ws):
        raise RuntimeError("nope")

    approvals.register_provider("zz_broken", boom)
    approvals.register_provider(
        "zz_ok", lambda db, user, ws: [approvals._item("zz_ok", "1", title="from another package", can_decide=True)]  # noqa: SLF001
    )
    try:
        out = world.client.get(f"{API}/workspaces/{world.ws}/approvals-inbox", headers=world.h("admin")).json()
    finally:
        approvals._PROVIDERS.pop("zz_broken", None)  # noqa: SLF001
        approvals._PROVIDERS.pop("zz_ok", None)  # noqa: SLF001
    assert out["errors"] == ["zz_broken"]
    assert [i["id"] for i in out["items"]] == ["zz_ok:1"] and out["to_decide"] == 1


# ------------------------------------------------------- chat / paging routes


def _destination(w: World, kind: str, **body):
    r = w.client.post(
        f"{API}/workspaces/{w.ws}/action-destinations", json={"name": f"d-{kind}", "kind": kind, **body}, headers=w.h("admin")
    )
    return r


def test_teams_and_pagerduty_destinations_are_validated(world: World) -> None:
    r = _destination(world, "teams", url="https://example.com/hook")
    assert r.status_code == 422 and r.json()["code"] == "action_destination_host_not_allowed"
    r = _destination(world, "teams", url="http://acme.webhook.office.com/x")
    assert r.status_code == 422 and r.json()["code"] == "action_destination_url_invalid"
    r = _destination(world, "pagerduty", routing_key="short")
    assert r.status_code == 422 and r.json()["code"] == "action_pagerduty_key_invalid"
    ok = _destination(world, "pagerduty", routing_key="a" * 32)
    assert ok.status_code == 201, ok.text
    assert ok.json()["kind"] == "pagerduty" and ok.json()["hint"] == "events.pagerduty.com"
    assert "a" * 32 not in ok.text  # the key is never shown


def test_payload_shapes_for_teams_and_pagerduty() -> None:
    from pycaret_server.actions import senders

    card = senders.teams_payload("body text", "Subject")
    assert card["type"] == "message" and card["attachments"][0]["contentType"].endswith("adaptive")
    assert card["attachments"][0]["content"]["body"][0]["text"] == "Subject"
    pd = senders.pagerduty_payload(
        "k" * 32, "Run failed", "Run failed: E", {"event": "run.failed", "entity_kind": "run", "entity_id": "r1", "severity": "error", "link": "https://x/runs/r1"}, "d1"
    )
    assert pd["event_action"] == "trigger" and pd["routing_key"] == "k" * 32
    assert pd["dedup_key"] == "run.failed:run:r1" and pd["payload"]["severity"] == "error"
    assert pd["links"][0]["href"] == "https://x/runs/r1"


def test_routes_crud_roles_and_delivery(world: World, monkeypatch) -> None:
    from pycaret_server.actions import senders
    from pycaret_server.activity import channels

    posted: list[tuple[str, bytes]] = []

    class _Resp:
        status_code = 200
        is_success = True

    monkeypatch.setattr(senders, "_post", lambda url, *, body, headers: (posted.append((url, body)), _Resp())[1])
    dest = _destination(world, "pagerduty", routing_key="b" * 32).json()
    url = f"{API}/workspaces/{world.ws}/inbox-routes"
    body = {"name": "Pager", "destination_id": dest["id"], "min_severity": "error", "categories": ["failure", "bogus"]}
    assert world.client.post(url, json=body, headers=world.h("editor")).status_code == 403  # admins only
    assert world.client.get(url, headers=world.h("editor")).status_code == 403
    r = world.client.post(url, json=body, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    route = r.json()
    assert route["categories"] == ["failure"] and route["destination"]["kind"] == "pagerduty"
    bad = world.client.post(url, json={**body, "destination_id": "nope"}, headers=world.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "inbox_route_destination_invalid"
    # an event at or above the severity goes out, a quieter one does not
    monkeypatch.setattr(channels, "dispatch_async", lambda event_id: channels.dispatch(event_id))
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run, summary="Run failed: E")
    _emit(world, "run.note", severity="info", summary="quiet")
    _emit(world, "comment.created", severity="error", category="mention", summary="wrong category")
    assert len(posted) == 1 and posted[0][0] == senders.PAGERDUTY_API and b"Run failed" in posted[0][1]
    got = world.client.get(url, headers=world.h("admin")).json()[0]
    assert got["sent_count"] == 1 and got["last_status"] == "sent" and got["last_error"] is None
    # test message, patch, delete
    t = world.client.post(f"{API}/inbox-routes/{route['id']}/test", headers=world.h("admin"))
    assert t.status_code == 200 and t.json() == {"status": "sent", "error_code": None}
    p = world.client.patch(f"{API}/inbox-routes/{route['id']}", json={"enabled": False}, headers=world.h("admin"))
    assert p.json()["enabled"] is False
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    assert len(posted) == 2  # only the test message: the route is off
    assert world.client.delete(f"{API}/inbox-routes/{route['id']}", headers=world.h("admin")).status_code == 204
    assert world.client.delete(f"{API}/inbox-routes/{route['id']}", headers=world.h("admin")).status_code == 404


def test_route_cap_and_failed_delivery_is_recorded(world: World, monkeypatch) -> None:
    from pycaret_server.actions import senders
    from pycaret_server.actions.errors import ActionError
    from pycaret_server.activity import channels, limits

    dest = _destination(world, "pagerduty", routing_key="c" * 32).json()
    url = f"{API}/workspaces/{world.ws}/inbox-routes"
    monkeypatch.setattr(limits, "cap", lambda db, ws, attr: 1 if attr == "max_inbox_routes" else None)
    assert world.client.post(url, json={"name": "a", "destination_id": dest["id"]}, headers=world.h("admin")).status_code == 201
    r = world.client.post(url, json={"name": "b", "destination_id": dest["id"]}, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "inbox_routes_limit_reached"

    def refuse(url, *, body, headers):  # noqa: ARG001
        raise ActionError("no", code="action_unreachable", retryable=False)

    monkeypatch.setattr(senders, "_post", refuse)
    monkeypatch.setattr(channels, "dispatch_async", lambda event_id: channels.dispatch(event_id))
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    route = world.client.get(url, headers=world.h("admin")).json()[0]
    assert route["last_status"] == "failed" and route["sent_count"] == 0


# ------------------------------------------------------- retention / usage


def test_retention_and_event_cap_prune_the_oldest(world: World, monkeypatch) -> None:
    from pycaret_server.activity import limits, service
    from pycaret_server.activity.models import ActivityEvent, InboxItem

    for i in range(4):
        _emit(world, "run.failed", entity_kind="run", entity_id=world.run, summary=f"e{i}")
    with _session() as db:
        old = db.query(ActivityEvent).order_by(ActivityEvent.created_at).first()
        old.created_at = datetime.now(UTC) - timedelta(days=400)
        db.commit()
        out = service.prune(db)
        assert out == {"expired": 1, "over_cap": 0}
        assert db.query(ActivityEvent).count() == 3
        assert db.query(InboxItem).count() == 3  # the item of the removed event went too
    monkeypatch.setattr(limits, "cap", lambda db, ws, attr: 2 if attr == "max_activity_events" else None)
    with _session() as db:
        out = service.prune(db)
        assert out == {"expired": 0, "over_cap": 1}
        assert limits.event_count(db, world.ws) == 2


def test_the_evaluation_caps_are_read_and_in_the_usage_rows(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_EVALUATION_MODE", "true")
    get_settings.cache_clear()
    _emit(world, "run.failed", entity_kind="run", entity_id=world.run)
    r = world.client.get(f"{API}/workspaces/{world.ws}/billing", headers=world.h("admin"))
    assert r.status_code == 200, r.text
    keys = {u["key"]: u for u in r.json()["usage"]}
    assert {"activity_events", "inbox_routes", "watches"} <= set(keys)
    assert keys["activity_events"]["current"] == 1
    from pycaret_server.billing import plans

    ev = plans.limits_for("evaluation")
    assert (ev.max_activity_retention_days, ev.max_activity_events, ev.max_inbox_routes, ev.max_watches) == (30, 20_000, 3, 500)
    assert {"max_activity_retention_days", "max_activity_events", "max_inbox_routes", "max_watches"} <= set(
        r.json()["limits"]
    )


def test_routes_are_classified_in_the_rbac_matrix() -> None:
    from pycaret_server import authz

    assert authz.classify("GET", f"{API}/me/inbox", ["inbox"])[0] is None  # your own account
    assert authz.classify("PUT", f"{API}/me/watches", ["inbox"])[0] is None
    assert authz.classify("POST", f"{API}/workspaces/{{workspace_id}}/inbox-routes", ["inbox"]) == ("connection.manage", "path")
    assert authz.classify("DELETE", f"{API}/inbox-routes/{{route_id}}", ["inbox"]) == ("connection.manage", "path")
    assert authz.classify("GET", f"{API}/workspaces/{{workspace_id}}/activity", ["activity"])[0] == "workspace.read"
    assert authz.classify("GET", f"{API}/workspaces/{{workspace_id}}/approvals-inbox", ["approvals-inbox"])[0] == "workspace.read"


def test_openapi_tags_are_registered(client) -> None:  # noqa: F811
    tags = {t["name"] for t in client.get("/api/v1/openapi.json").json()["tags"]}
    assert {"inbox", "activity", "approvals-inbox"} <= tags
