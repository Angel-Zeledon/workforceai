"""Plans, quotas and Stripe billing (Studio v2 Task 28).

Billing is off unless both Stripe secrets are set; then every workspace is
``self_hosted`` and nothing is enforced. With billing on, limits come from
``PYCARET_PLAN_LIMITS`` (overridden small here) and refusals are HTTP 402
with a structured ``plan_limit`` detail.

Webhook tests sign payloads in-test with Stripe's scheme (``t=..,v1=HMAC``)
and go through the real ``stripe.Webhook.construct_event``; they skip when
the ``billing`` extra is not installed. Checkout / portal tests replace the
gateway calls so no network is used.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import uuid

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

SECRET_KEY = "sk_test_not_a_real_key_0123456789"
WEBHOOK_SECRET = "whsec_test_not_a_real_secret_0123456789"
PRICE_PRO = "price_test_pro"
PRICE_TEAM = "price_test_team"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _set_env(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


def _limits(monkeypatch, **free: int | bool | None) -> None:
    _set_env(monkeypatch, PYCARET_PLAN_LIMITS=json.dumps({"free": free}))


@pytest.fixture
def billing(world: World, monkeypatch) -> World:
    _set_env(
        monkeypatch,
        PYCARET_STRIPE_SECRET_KEY=SECRET_KEY,
        PYCARET_STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET,
        PYCARET_STRIPE_PRICE_ID_PRO=PRICE_PRO,
        PYCARET_STRIPE_PRICE_ID_TEAM=PRICE_TEAM,
    )
    return world


def _upload(w: World, name: str, body: bytes = b"a,y\n1,0\n2,1\n", who: str = "admin"):
    return w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        files={"file": (f"{name}.csv", body, "text/csv")},
        data={"name": name},
        headers=w.h(who),
    )


def _assert_limit(r, limit: str, plan: str = "free") -> dict:
    assert r.status_code == 402, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "plan_limit"
    assert detail["limit"] == limit
    assert detail["plan"] == plan
    assert detail["message"].startswith("Limit reached")
    assert {"current", "max"} <= set(detail)
    return detail


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _workspace(ws_id: str):
    from pycaret_server.db import Workspace

    with _db() as db:
        return db.get(Workspace, ws_id)


def _set_workspace(ws_id: str, **cols) -> None:
    from pycaret_server.db import Workspace

    with _db() as db:
        ws = db.get(Workspace, ws_id)
        for k, v in cols.items():
            setattr(ws, k, v)
        db.commit()


# ------------------------------------------------------------- self-hosted


def test_self_hosted_is_default_and_unlimited(world: World, monkeypatch) -> None:
    # Even absurd limits are ignored while billing is off.
    _limits(monkeypatch, max_datasets=0, max_members=0, max_concurrent_trials=0)
    r = world.client.get(f"/api/v1/workspaces/{world.ws}/billing", headers=world.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan"] == "self_hosted"
    assert body["plan_label"] == "Self-hosted"
    assert body["billing_enabled"] is False
    assert body["can_manage"] is False
    assert body["plans"] == []
    assert body["limits"] is None
    usage = {u["key"]: u for u in body["usage"]}
    assert usage["members"]["current"] == 6
    assert all(u["max"] is None for u in body["usage"])

    assert _upload(world, "free-for-all").status_code == 201
    add_user(None, "newbie@example.com", None)
    r = world.client.post(
        f"/api/v1/workspaces/{world.ws}/members",
        json={"email": "newbie@example.com", "role": "member"},
        headers=world.h("admin"),
    )
    assert r.status_code == 201, r.text


def test_billing_routes_404_when_disabled(world: World) -> None:
    for path in ("checkout", "portal"):
        r = world.client.post(
            f"/api/v1/workspaces/{world.ws}/billing/{path}",
            json={"plan": "pro"},
            headers=world.h("admin"),
        )
        assert r.status_code == 404, (path, r.text)
    r = world.client.post("/api/v1/billing/stripe/webhook", content=b"{}")
    assert r.status_code == 404


def test_usage_counts_are_real(billing: World) -> None:
    from pycaret_server.db import Trial

    assert _upload(billing, "d1", b"a,y\n" + b"1,0\n" * 10).status_code == 201
    with _db() as db:
        db.add(
            Trial(
                workspace_id=billing.ws,
                run_id=billing.run,
                experiment_id=billing.experiment,
                model_id="rf",
                status="running",
                size_bytes=1000,
            )
        )
        db.commit()
    body = billing.client.get(
        f"/api/v1/workspaces/{billing.ws}/billing", headers=billing.h("editor")
    ).json()
    usage = {u["key"]: u for u in body["usage"]}
    assert body["plan"] == "free"
    assert usage["datasets"]["current"] == 1
    assert usage["concurrent_trials"]["current"] == 1
    assert usage["members"]["current"] == 6
    assert body["dataset_bytes"] == len(b"a,y\n" + b"1,0\n" * 10)
    assert body["artifact_bytes"] == 1000
    assert usage["storage"]["current"] == body["dataset_bytes"] + 1000
    assert usage["members"]["max"] == 3  # default free placeholder
    assert [p["id"] for p in body["plans"]] == ["free", "pro", "team"]
    assert [p["purchasable"] for p in body["plans"]] == [False, True, True]
    assert body["can_manage"] is False  # editor is a plain workspace member


def test_secrets_never_returned(billing: World) -> None:
    r = billing.client.get(f"/api/v1/workspaces/{billing.ws}/billing", headers=billing.h("admin"))
    assert r.status_code == 200
    assert SECRET_KEY not in r.text and WEBHOOK_SECRET not in r.text
    from pycaret_server.config import get_settings

    assert SECRET_KEY not in repr(get_settings())


# ------------------------------------------------------------- enforcement


def test_dataset_count_limit(billing: World, monkeypatch) -> None:
    _limits(monkeypatch, max_datasets=1)
    assert _upload(billing, "first").status_code == 201
    detail = _assert_limit(_upload(billing, "second"), "datasets")
    assert (detail["current"], detail["max"]) == (1, 1)
    r = billing.client.post(
        f"/api/v1/workspaces/{billing.ws}/data-sources",
        json={"name": "pg", "kind": "postgres", "config": {}},
        headers=billing.h("admin"),
    )
    _assert_limit(r, "datasets")


def test_dataset_size_limit_stores_nothing(billing: World, monkeypatch) -> None:
    _limits(monkeypatch, max_dataset_bytes=10)
    detail = _assert_limit(_upload(billing, "big", b"a,y\n" + b"1,0\n" * 20), "dataset_size")
    assert detail["max"] == 10
    from pycaret_server.db import DataSource

    with _db() as db:
        assert db.query(DataSource).count() == 0


def test_storage_limit(billing: World, monkeypatch) -> None:
    _limits(monkeypatch, max_storage_bytes=60)
    assert _upload(billing, "a", b"a,y\n" + b"1,0\n" * 10).status_code == 201  # 44 bytes
    detail = _assert_limit(_upload(billing, "b", b"a,y\n" + b"1,0\n" * 10), "storage")
    assert (detail["current"], detail["max"]) == (44, 60)


def test_member_invite_limit(billing: World) -> None:
    # Default free plan: 3 seats; the world already has 6 members.
    add_user(None, "newbie@example.com", None)
    r = billing.client.post(
        f"/api/v1/workspaces/{billing.ws}/members",
        json={"email": "newbie@example.com", "role": "member"},
        headers=billing.h("admin"),
    )
    detail = _assert_limit(r, "members")
    assert (detail["current"], detail["max"]) == (6, 3)


def test_project_invite_refused_only_when_over_cap(billing: World, monkeypatch) -> None:
    grant = {"user_id": billing.ids["editor"], "role": "viewer"}
    url = f"/api/v1/projects/{billing.project}/members"
    _limits(monkeypatch, max_members=5)  # 6 members: over the cap
    _assert_limit(billing.client.post(url, json=grant, headers=billing.h("admin")), "members")
    _limits(monkeypatch, max_members=6)  # at the cap: grants to members still work
    r = billing.client.post(url, json=grant, headers=billing.h("admin"))
    assert r.status_code == 201, r.text


def _experiment(w: World, setup_params: dict | None = None) -> str:
    r = w.client.post(
        f"/api/v1/projects/{w.project}/experiments",
        json={
            "name": f"E-{uuid.uuid4().hex[:6]}",
            "task": "classification",
            "target": "y",
            "setup_params": setup_params or {},
        },
        headers=w.h("admin"),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _run_count() -> int:
    from pycaret_server.db import Run

    with _db() as db:
        return db.query(Run).count()


def test_concurrent_trials_limit(billing: World, monkeypatch) -> None:
    _limits(monkeypatch, max_concurrent_trials=0)
    exp = _experiment(billing)
    before = _run_count()
    r = billing.client.post(
        f"/api/v1/experiments/{exp}/runs",
        json={"plan": "create", "model_id": "lr", "sklearn_dataset": "iris"},
        headers=billing.h("admin"),
    )
    detail = _assert_limit(r, "concurrent_trials")
    assert (detail["current"], detail["max"]) == (0, 0)
    assert _run_count() == before  # refused before any Run row exists


def test_compare_counts_every_trial(billing: World, monkeypatch) -> None:
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment
    from pycaret_server.runs.decompose import model_ids_for_compare
    from pycaret_server.runs.dispatch import _trial_demand

    with _db() as db:
        exp = db.get(Experiment, billing.experiment)
    n, gpu = _trial_demand(exp, RunCreate(plan="compare", sklearn_dataset="iris"))
    assert n == len(model_ids_for_compare("classification")) + 1  # + baseline
    assert gpu is False
    _limits(monkeypatch, max_concurrent_trials=n - 1)
    r = billing.client.post(
        f"/api/v1/experiments/{billing.experiment}/runs",
        json={"plan": "compare", "sklearn_dataset": "iris"},
        headers=billing.h("admin"),
    )
    _assert_limit(r, "concurrent_trials")


def test_gpu_needs_a_plan_with_gpu(billing: World) -> None:
    exp = _experiment(billing, {"use_gpu": True})
    r = billing.client.post(
        f"/api/v1/experiments/{exp}/runs",
        json={"plan": "create", "model_id": "lr", "sklearn_dataset": "iris"},
        headers=billing.h("admin"),
    )
    _assert_limit(r, "gpu")


def test_trial_actions_and_ensembles_are_counted(billing: World, monkeypatch) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded, check_trial_dispatch

    _limits(monkeypatch, max_concurrent_trials=1)
    with _db() as db:
        check_trial_dispatch(db, billing.ws, requested=1)  # 0 active + 1 fits
        from pycaret_server.db import Trial

        db.add(Trial(workspace_id=billing.ws, model_id="lr", status="queued"))
        db.commit()
        with pytest.raises(PlanLimitExceeded) as exc:
            check_trial_dispatch(db, billing.ws, requested=1)
        assert exc.value.status_code == 402
        assert exc.value.detail["current"] == 1


def test_paid_plan_lifts_limits(billing: World, monkeypatch) -> None:
    _limits(monkeypatch, max_datasets=0)
    _assert_limit(_upload(billing, "x"), "datasets")
    _set_workspace(billing.ws, plan="pro")
    assert _upload(billing, "x").status_code == 201


# ------------------------------------------------------------- checkout / portal


@pytest.fixture
def fake_gateway(monkeypatch) -> dict:
    from pycaret_server.billing import stripe_gateway as gw

    calls: dict = {"customers": [], "checkout": [], "portal": []}

    def create_customer(**kw):
        calls["customers"].append(kw)
        return "cus_test_1"

    def create_checkout_session(**kw):
        calls["checkout"].append(kw)
        return "https://checkout.stripe.test/s/1"

    def create_portal_session(**kw):
        calls["portal"].append(kw)
        return "https://billing.stripe.test/p/1"

    monkeypatch.setattr(gw, "create_customer", create_customer)
    monkeypatch.setattr(gw, "create_checkout_session", create_checkout_session)
    monkeypatch.setattr(gw, "create_portal_session", create_portal_session)
    return calls


def test_checkout_creates_customer_and_session(billing: World, fake_gateway: dict) -> None:
    r = billing.client.post(
        f"/api/v1/workspaces/{billing.ws}/billing/checkout",
        json={"plan": "team"},
        headers=billing.h("wsadmin"),
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"url": "https://checkout.stripe.test/s/1"}
    [call] = fake_gateway["checkout"]
    assert call["price_id"] == PRICE_TEAM
    assert call["customer_id"] == "cus_test_1"
    assert call["workspace_id"] == billing.ws
    assert call["success_url"].endswith(f"/workspaces/{billing.ws}/billing?checkout=success")
    assert _workspace(billing.ws).stripe_customer_id == "cus_test_1"
    # Checkout alone never changes the plan; only the signed webhook does.
    assert _workspace(billing.ws).plan == "free"
    # Second checkout reuses the customer.
    billing.client.post(
        f"/api/v1/workspaces/{billing.ws}/billing/checkout",
        json={"plan": "pro"},
        headers=billing.h("admin"),
    )
    assert len(fake_gateway["customers"]) == 1


def test_checkout_validation_and_roles(billing: World, fake_gateway: dict, monkeypatch) -> None:
    url = f"/api/v1/workspaces/{billing.ws}/billing/checkout"
    r = billing.client.post(url, json={"plan": "enterprise"}, headers=billing.h("admin"))
    assert r.status_code == 422
    r = billing.client.post(url, json={"plan": "free"}, headers=billing.h("admin"))
    assert r.status_code == 422
    for who in ("owner", "editor", "viewer", "wsviewer"):
        r = billing.client.post(url, json={"plan": "pro"}, headers=billing.h(who))
        assert r.status_code == 403, who
    r = billing.client.post(url, json={"plan": "pro"}, headers=billing.h("outsider"))
    assert r.status_code == 403
    _set_env(monkeypatch, PYCARET_STRIPE_PRICE_ID_PRO="")
    r = billing.client.post(url, json={"plan": "pro"}, headers=billing.h("admin"))
    assert r.status_code == 503
    assert fake_gateway["checkout"] == []


def test_checkout_refused_with_live_subscription(billing: World, fake_gateway: dict) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_x", stripe_subscription_id="sub_x")
    r = billing.client.post(
        f"/api/v1/workspaces/{billing.ws}/billing/checkout",
        json={"plan": "team"},
        headers=billing.h("admin"),
    )
    assert r.status_code == 409


def test_portal(billing: World, fake_gateway: dict) -> None:
    url = f"/api/v1/workspaces/{billing.ws}/billing/portal"
    assert billing.client.post(url, headers=billing.h("admin")).status_code == 409
    _set_workspace(billing.ws, stripe_customer_id="cus_x")
    assert billing.client.post(url, headers=billing.h("editor")).status_code == 403
    r = billing.client.post(url, headers=billing.h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "https://billing.stripe.test/p/1"
    assert fake_gateway["portal"][0]["customer_id"] == "cus_x"


# ------------------------------------------------------------- webhook


def _sign(payload: bytes, secret: str = WEBHOOK_SECRET, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def _event(event_type: str, obj: dict, event_id: str | None = None) -> bytes:
    return json.dumps(
        {
            "id": event_id or f"evt_{uuid.uuid4().hex}",
            "object": "event",
            "type": event_type,
            "data": {"object": obj},
        }
    ).encode()


def _subscription(customer: str, price: str, status: str = "active", **extra) -> dict:
    return {
        "id": "sub_1",
        "object": "subscription",
        "customer": customer,
        "status": status,
        "items": {"data": [{"price": {"id": price}}]},
        **extra,
    }


def _deliver(w: World, payload: bytes, signature: str | None = "auto"):
    headers = {"Content-Type": "application/json"}
    if signature == "auto":
        signature = _sign(payload)
    if signature is not None:
        headers["Stripe-Signature"] = signature
    return w.client.post("/api/v1/billing/stripe/webhook", content=payload, headers=headers)


@pytest.fixture
def stripe_sdk():
    return pytest.importorskip("stripe")


def test_webhook_rejects_bad_signatures(billing: World, stripe_sdk, caplog) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_1")
    payload = _event("customer.subscription.updated", _subscription("cus_1", PRICE_TEAM))
    caplog.set_level(logging.DEBUG)
    assert _deliver(billing, payload, signature=None).status_code == 400
    assert _deliver(billing, payload, _sign(payload, secret="whsec_wrong")).status_code == 400
    stale = _sign(payload, ts=int(time.time()) - 3600)
    assert _deliver(billing, payload, stale).status_code == 400
    tampered = payload.replace(PRICE_TEAM.encode(), PRICE_PRO.encode())
    assert _deliver(billing, tampered, _sign(payload)).status_code == 400
    assert _workspace(billing.ws).plan == "free"
    assert WEBHOOK_SECRET not in caplog.text and SECRET_KEY not in caplog.text


def test_webhook_checkout_then_subscription(billing: World, stripe_sdk) -> None:
    payload = _event(
        "checkout.session.completed",
        {
            "id": "cs_1",
            "object": "checkout.session",
            "client_reference_id": billing.ws,
            "customer": "cus_9",
            "subscription": "sub_1",
            # Never trusted: the plan comes from the price only.
            "metadata": {"workspace_id": billing.ws, "plan": "team"},
        },
    )
    r = _deliver(billing, payload)
    assert r.status_code == 200, r.text
    ws = _workspace(billing.ws)
    assert (ws.stripe_customer_id, ws.stripe_subscription_id, ws.plan) == (
        "cus_9",
        "sub_1",
        "free",
    )

    sub = _subscription("cus_9", PRICE_PRO, metadata={"plan": "team"})
    r = _deliver(billing, _event("customer.subscription.created", sub))
    assert r.status_code == 200, r.text
    ws = _workspace(billing.ws)
    assert (ws.plan, ws.plan_status) == ("pro", "active")
    body = billing.client.get(
        f"/api/v1/workspaces/{billing.ws}/billing", headers=billing.h("admin")
    ).json()
    assert body["plan"] == "pro" and body["has_subscription"] is True


def test_webhook_is_idempotent(billing: World, stripe_sdk) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_1")
    payload = _event(
        "customer.subscription.updated", _subscription("cus_1", PRICE_TEAM), event_id="evt_same"
    )
    r = _deliver(billing, payload)
    assert r.json() == {"received": True, "duplicate": False}
    assert _workspace(billing.ws).plan == "team"
    _set_workspace(billing.ws, plan="free")
    r = _deliver(billing, payload)
    assert r.status_code == 200
    assert r.json() == {"received": True, "duplicate": True}
    assert _workspace(billing.ws).plan == "free"  # not re-applied
    from pycaret_server.db import BillingEvent

    with _db() as db:
        assert db.query(BillingEvent).filter_by(event_id="evt_same").count() == 1


def test_webhook_downgrades_and_ignores_unknown(billing: World, stripe_sdk) -> None:
    _set_workspace(
        billing.ws, stripe_customer_id="cus_1", plan="team", stripe_subscription_id="sub_1"
    )
    # Unknown price: no plan change.
    _deliver(billing, _event("customer.subscription.updated", _subscription("cus_1", "price_x")))
    assert _workspace(billing.ws).plan == "team"
    # Unpaid subscription: back to free.
    _deliver(
        billing,
        _event("customer.subscription.updated", _subscription("cus_1", PRICE_TEAM, "unpaid")),
    )
    assert _workspace(billing.ws).plan == "free"
    _set_workspace(billing.ws, plan="team")
    r = _deliver(
        billing,
        _event("customer.subscription.deleted", _subscription("cus_1", PRICE_TEAM, "canceled")),
    )
    assert r.status_code == 200
    ws = _workspace(billing.ws)
    assert (ws.plan, ws.stripe_subscription_id) == ("free", None)
    # A customer we never created maps to no workspace.
    r = _deliver(
        billing, _event("customer.subscription.updated", _subscription("cus_other", PRICE_TEAM))
    )
    assert r.status_code == 200
    assert _workspace(billing.ws).plan == "free"
    # Irrelevant event types are acknowledged.
    assert _deliver(billing, _event("invoice.paid", {"id": "in_1"})).status_code == 200


# ------------------------------------------------------------- settings


def test_plan_limits_merge_and_validation(monkeypatch) -> None:
    from pycaret_server.config import Settings

    s = Settings(plan_limits={"free": {"max_members": 9}})
    assert s.plan_limits["free"].max_members == 9
    assert s.plan_limits["free"].max_datasets == 10  # default kept
    assert s.plan_limits["team"].gpu is True
    with pytest.raises(ValueError):
        Settings(plan_limits={"enterprise": {}})
    with pytest.raises(ValueError):
        Settings(plan_limits={"free": {"max_seats": 1}})
    assert Settings().billing_enabled is False
    assert Settings(stripe_secret_key="sk", stripe_webhook_secret="wh").billing_enabled is True


def test_prod_refuses_half_configured_stripe(monkeypatch) -> None:
    from pycaret_server.config import Settings

    with pytest.raises(ValueError, match="STRIPE"):
        Settings(
            environment="prod",
            jwt_secret="x" * 64,
            secrets_key="k",
            stripe_secret_key="sk_live_x",
        )
