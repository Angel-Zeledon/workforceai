"""ONVO Pay as a payment provider (ported from StockAI's ONVO tests).

ONVO is mocked at ``onvo_api._request`` by an in-memory fake that holds
customers and subscriptions the way ONVO's API answers them; no network is
used. The webhook's shared secret, idempotency (``billing_events`` and
``billing_payments``), ordering by ``updatedAt``, plan changes, emails and
audit rows are exercised through the real routes.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from _project_world import World, client, make_world  # noqa: F401

SECRET = "onvo_test_secret_key_not_a_real_key_0123"
PUBLIC = "onvo_test_publishable_key_not_a_real_key_0123"
HOOK = "webhook_secret_not_a_real_one_0123"
PRICE_PRO = "cmpricepro0001"
PRICE_TEAM = "cmpriceteam001"
FOREIGN_PRICE = "cmpriceother01"


def _set_env(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_LEGACY_PLANS", "true")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


class FakeOnvo:
    """ONVO's API as far as billing uses it."""

    def __init__(self) -> None:
        self.customers: list[dict[str, Any]] = []
        self.subs: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str]] = []
        self.down = False
        self._tick = 0

    def _stamp(self) -> str:
        self._tick += 1
        return (datetime(2026, 11, 22, tzinfo=UTC) + timedelta(seconds=self._tick)).isoformat()

    def __call__(
        self, method: str, path: str, operation: str, *, json_body: dict | None = None
    ) -> dict:
        from pycaret_server.billing.onvo_api import OnvoError

        self.calls.append((method, path))
        if self.down:
            raise OnvoError(operation, kind="unreachable")
        if (method, path) == ("POST", "/v1/customers"):
            cid = f"cmcustomer{len(self.customers):04d}"
            self.customers.append({"id": cid, **(json_body or {})})
            return {"id": cid}
        if (method, path) == ("POST", "/v1/subscriptions"):
            assert json_body is not None
            sid = f"cmsubscription{len(self.subs):04d}"
            self.subs[sid] = {
                "id": sid,
                "customerId": json_body["customerId"],
                "status": "incomplete",
                "items": [{"priceId": json_body["items"][0]["priceId"], "quantity": 1}],
                "metadata": json_body["metadata"],
                "currentPeriodEnd": None,
                "cancelAtPeriodEnd": None,
                "updatedAt": self._stamp(),
            }
            return dict(self.subs[sid])
        if path.startswith("/v1/subscriptions/"):
            sid = path.rsplit("/", 1)[1]
            if sid not in self.subs:
                raise OnvoError(operation, 404)
            if method == "POST":
                self.subs[sid]["cancelAtPeriodEnd"] = bool((json_body or {})["cancelAtPeriodEnd"])
                self.subs[sid]["updatedAt"] = self._stamp()
            return dict(self.subs[sid])
        if path.startswith("/v1/prices/"):
            return {"id": path.rsplit("/", 1)[1], "unitAmount": 4900, "currency": "usd"}
        raise AssertionError(f"unexpected ONVO call {method} {path}")

    def set_state(self, sid: str, status: str, period_end: str | None = None) -> None:
        self.subs[sid]["status"] = status
        if period_end is not None:
            self.subs[sid]["currentPeriodEnd"] = period_end
        self.subs[sid]["updatedAt"] = self._stamp()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def fake(monkeypatch) -> FakeOnvo:
    from pycaret_server.billing import onvo_api

    f = FakeOnvo()
    monkeypatch.setattr(onvo_api, "_request", f)
    return f


@pytest.fixture
def mails(monkeypatch) -> list[tuple[str, str, str]]:
    from pycaret_server.billing import onvo

    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(onvo.mailer, "email_enabled", lambda: True)
    monkeypatch.setattr(
        onvo.mailer, "send_async", lambda to, subject, text, html: sent.append((to, subject, text))
    )
    return sent


@pytest.fixture
def onvo(world: World, monkeypatch, fake: FakeOnvo, mails) -> World:
    _set_env(
        monkeypatch,
        PYCARET_ONVO_MODE="test",
        PYCARET_ONVO_SECRET_KEY=SECRET,
        PYCARET_ONVO_PUBLISHABLE_KEY=PUBLIC,
        PYCARET_ONVO_WEBHOOK_SECRET=HOOK,
        PYCARET_ONVO_PRICE_ID_PRO=PRICE_PRO,
        PYCARET_ONVO_PRICE_ID_TEAM=PRICE_TEAM,
    )
    return world


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _ws(ws_id: str):
    from pycaret_server.db import Workspace

    with _db() as db:
        return db.get(Workspace, ws_id)


def _checkout(w: World, plan: str = "pro", who: str = "wsadmin"):
    return w.client.post(
        f"/api/v1/workspaces/{w.ws}/billing/onvo/checkout", json={"plan": plan}, headers=w.h(who)
    )


def _confirm(w: World, sid: str, who: str = "wsadmin"):
    return w.client.post(
        f"/api/v1/workspaces/{w.ws}/billing/onvo/confirm",
        json={"subscription_id": sid},
        headers=w.h(who),
    )


def _hook(w: World, event: dict, secret: str | None = HOOK):
    headers = {"Content-Type": "application/json"}
    if secret is not None:
        headers["X-Webhook-Secret"] = secret
    return w.client.post(
        "/api/v1/billing/onvo/webhook", content=json.dumps(event).encode(), headers=headers
    )


def _payments(w: World, who: str = "wsadmin"):
    return w.client.get(f"/api/v1/workspaces/{w.ws}/billing/payments", headers=w.h(who))


def _audit_actions(ws_id: str) -> list[str]:
    from sqlalchemy import select

    from pycaret_server.db import AuditLog

    with _db() as db:
        return list(
            db.scalars(
                select(AuditLog.action).where(
                    AuditLog.workspace_id == ws_id, AuditLog.method == "SYSTEM"
                )
            ).all()
        )


def _paid(w: World, fake: FakeOnvo, period_end: str = "2026-12-22T00:00:00Z") -> str:
    sid = _checkout(w).json()["subscription_id"]
    fake.set_state(sid, "active", period_end)
    r = _confirm(w, sid)
    assert r.status_code == 200, r.text
    return sid


# ------------------------------------------------------------------ settings


def test_settings_enable_onvo_only_when_consistent() -> None:
    from pycaret_server.config import Settings

    assert Settings().onvo_enabled is False
    assert Settings().onvo_problems() == []
    ok = Settings(onvo_secret_key=SECRET, onvo_publishable_key=PUBLIC, onvo_price_id_pro=PRICE_PRO)
    assert ok.onvo_enabled is True and ok.billing_enabled is True and ok.stripe_enabled is False
    # Live keys while the mode says test: refused, not silently mixed.
    live = Settings(
        onvo_secret_key="onvo_live_secret_key_x",
        onvo_publishable_key="onvo_live_publishable_key_x",
        onvo_price_id_pro=PRICE_PRO,
    )
    assert live.onvo_enabled is False
    assert any("onvo_test_secret_key_" in p for p in live.onvo_problems())
    no_price = Settings(onvo_secret_key=SECRET, onvo_publishable_key=PUBLIC)
    assert no_price.onvo_enabled is False


def test_prod_refuses_half_configured_onvo() -> None:
    from pycaret_server.config import Settings

    with pytest.raises(ValueError, match="ONVO"):
        Settings(environment="prod", jwt_secret="x" * 64, secrets_key="k", onvo_secret_key=SECRET)


def test_mlflow_aliases_cover_onvo_settings() -> None:
    from pycaret_server.config import apply_env_aliases

    env = {
        "MLFLOW_ONVO_SECRET_KEY": SECRET,
        "MLFLOW_ONVO_PUBLISHABLE_KEY": PUBLIC,
        "MLFLOW_ONVO_WEBHOOK_SECRET": HOOK,
        "MLFLOW_ONVO_MODE": "test",
    }
    apply_env_aliases(env)
    assert env["PYCARET_ONVO_SECRET_KEY"] == SECRET
    assert env["PYCARET_ONVO_PUBLISHABLE_KEY"] == PUBLIC
    assert env["PYCARET_ONVO_WEBHOOK_SECRET"] == HOOK
    assert env["PYCARET_ONVO_MODE"] == "test"


def test_onvo_routes_404_when_off(world: World) -> None:
    assert _checkout(world).status_code == 404
    assert _hook(world, {"type": "payment-intent.succeeded"}).status_code == 404


# ------------------------------------------------------------------ overview / checkout


def test_overview_offers_onvo_and_hides_secrets(onvo: World) -> None:
    r = onvo.client.get(f"/api/v1/workspaces/{onvo.ws}/billing", headers=onvo.h("wsadmin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["billing_enabled"] is True
    assert body["providers"] == ["onvo"]
    assert body["onvo_mode"] == "test"
    assert body["subscription_provider"] is None
    plans = {p["id"]: p for p in body["plans"]}
    assert plans["pro"]["providers"] == ["onvo"] and plans["pro"]["purchasable"] is True
    assert plans["free"]["providers"] == []
    assert SECRET not in r.text and HOOK not in r.text
    # Stripe routes stay off while only ONVO is configured.
    r = onvo.client.post(
        f"/api/v1/workspaces/{onvo.ws}/billing/checkout",
        json={"plan": "pro"},
        headers=onvo.h("wsadmin"),
    )
    assert r.status_code == 404


def test_only_owners_and_admins_can_pay(onvo: World) -> None:
    for who in ("editor", "viewer", "wsviewer"):
        assert _checkout(onvo, who=who).status_code == 403, who
        assert _payments(onvo, who=who).status_code == 403, who
    assert _checkout(onvo, who="outsider").status_code == 403


def test_checkout_opens_incomplete_subscription_without_granting(
    onvo: World, fake: FakeOnvo
) -> None:
    r = _checkout(onvo, "team")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["public_key"] == PUBLIC
    assert body["sdk_url"] == "https://sdk.onvopay.com/sdk.js"
    assert body["mode"] == "test"
    assert body["customer_id"] == fake.customers[0]["id"]
    assert fake.customers[0]["metadata"] == {"workspace_id": onvo.ws}
    sub = fake.subs[body["subscription_id"]]
    assert sub["items"][0]["priceId"] == PRICE_TEAM
    assert sub["metadata"] == {"workspace_id": onvo.ws}
    assert SECRET not in r.text
    ws = _ws(onvo.ws)
    assert ws.plan == "free"
    assert ws.onvo_subscription_status == "incomplete"


def test_second_click_pays_the_same_subscription(onvo: World, fake: FakeOnvo) -> None:
    first = _checkout(onvo).json()["subscription_id"]
    second = _checkout(onvo).json()["subscription_id"]
    assert first == second
    assert len(fake.customers) == 1 and len(fake.subs) == 1
    # A different plan opens a new one for the same customer.
    third = _checkout(onvo, "team").json()["subscription_id"]
    assert third != first and len(fake.customers) == 1


def test_confirm_applies_only_what_onvo_says(onvo: World, fake: FakeOnvo, mails) -> None:
    sid = _checkout(onvo).json()["subscription_id"]
    # The browser says it paid; ONVO still says incomplete: nothing granted.
    r = _confirm(onvo, sid)
    assert r.status_code == 200, r.text
    assert r.json()["plan"] == "free"
    assert _payments(onvo).json() == []

    fake.set_state(sid, "active", "2026-12-22T00:00:00Z")
    r = _confirm(onvo, sid)
    assert r.json()["plan"] == "pro" and r.json()["plan_status"] == "active"
    payments = _payments(onvo).json()
    assert len(payments) == 1
    assert payments[0]["amount_minor"] == 4900 and payments[0]["currency"] == "USD"
    assert payments[0]["plan"] == "pro" and payments[0]["provider"] == "onvo"
    assert {"billing.plan_changed", "billing.payment_received"} <= set(_audit_actions(onvo.ws))
    assert mails and all("Payment received" in m[1] for m in mails)
    recipients = {m[0] for m in mails}
    assert "wsadmin@example.com" in recipients
    assert not recipients & {"editor@example.com", "viewer@example.com"}

    overview = onvo.client.get(
        f"/api/v1/workspaces/{onvo.ws}/billing", headers=onvo.h("editor")
    ).json()
    assert overview["plan"] == "pro"
    assert overview["subscription_provider"] == "onvo"
    assert overview["has_subscription"] is True
    assert overview["period_end"].startswith("2026-12-22")

    # Confirming again changes nothing and sends no second email.
    sent = len(mails)
    assert _confirm(onvo, sid).json()["outcome"] == "unchanged"
    assert len(_payments(onvo).json()) == 1 and len(mails) == sent


def test_confirm_refuses_a_foreign_subscription(onvo: World, fake: FakeOnvo) -> None:
    _checkout(onvo)
    assert _confirm(onvo, "cmsomeoneelse01").status_code == 404


def test_live_subscription_blocks_another_checkout(onvo: World, fake: FakeOnvo) -> None:
    _paid(onvo, fake)
    assert _checkout(onvo, "team").status_code == 409


def test_pending_paid_meanwhile_is_applied_on_next_click(onvo: World, fake: FakeOnvo) -> None:
    sid = _checkout(onvo).json()["subscription_id"]
    fake.set_state(sid, "active", "2026-12-22T00:00:00Z")
    # The webhook was lost; the second click learns from ONVO it is paid.
    assert _checkout(onvo).status_code == 409
    assert _ws(onvo.ws).plan == "pro"


def test_foreign_price_and_customer_are_ignored(onvo: World, fake: FakeOnvo) -> None:
    sid = _checkout(onvo).json()["subscription_id"]
    fake.subs[sid]["items"][0]["priceId"] = FOREIGN_PRICE
    fake.set_state(sid, "active", "2026-12-22T00:00:00Z")
    assert _confirm(onvo, sid).json()["outcome"] == "ignored_foreign_price"
    fake.subs[sid]["items"][0]["priceId"] = PRICE_PRO
    fake.subs[sid]["customerId"] = "cmsomeothercust"
    assert _confirm(onvo, sid).json()["outcome"] == "ignored_foreign_customer"
    assert _ws(onvo.ws).plan == "free"


def test_older_state_is_skipped(onvo: World, fake: FakeOnvo) -> None:
    from pycaret_server.db import Workspace

    sid = _paid(onvo, fake)
    with _db() as db:
        ws = db.get(Workspace, onvo.ws)
        ws.onvo_subscription_updated_at = datetime(2030, 1, 1, tzinfo=UTC)
        db.commit()
    fake.set_state(sid, "canceled")
    assert _confirm(onvo, sid).json()["outcome"] == "stale"
    assert _ws(onvo.ws).plan == "pro"


def test_onvo_outage_changes_nothing(onvo: World, fake: FakeOnvo) -> None:
    fake.down = True
    assert _checkout(onvo).status_code == 502
    assert _ws(onvo.ws).onvo_subscription_id is None


# ------------------------------------------------------------------ webhook


def test_webhook_requires_the_shared_secret(onvo: World, fake: FakeOnvo, caplog) -> None:
    event = {"type": "payment-intent.succeeded", "data": {"id": "cmpi0001"}}
    assert _hook(onvo, event, secret=None).status_code == 401
    assert _hook(onvo, event, secret="wrong").status_code == 401
    assert _hook(onvo, event).status_code == 200
    assert HOOK not in caplog.text


def test_webhook_needs_a_configured_secret(onvo: World, monkeypatch) -> None:
    _set_env(monkeypatch, PYCARET_ONVO_WEBHOOK_SECRET="")
    r = _hook(onvo, {"type": "payment-intent.succeeded"}, secret="")
    assert r.status_code == 503


def test_webhook_rejects_malformed_bodies(onvo: World) -> None:
    r = onvo.client.post(
        "/api/v1/billing/onvo/webhook", content=b"not json", headers={"X-Webhook-Secret": HOOK}
    )
    assert r.status_code == 400


def test_webhook_rereads_onvo_and_is_idempotent(onvo: World, fake: FakeOnvo, mails) -> None:
    sid = _checkout(onvo).json()["subscription_id"]
    customer = fake.subs[sid]["customerId"]
    fake.set_state(sid, "active", "2026-12-22T00:00:00Z")
    # The payload's own claims are ignored: only the ids are used.
    event = {
        "type": "payment-intent.succeeded",
        "data": {"id": "cmpi0001", "customerId": customer, "status": "team-for-free"},
    }
    r = _hook(onvo, event)
    assert r.status_code == 200, r.text
    assert r.json() == {"received": True, "duplicate": False, "outcome": "applied"}
    assert _ws(onvo.ws).plan == "pro"
    sent = len(mails)
    r = _hook(onvo, event)
    assert r.json()["duplicate"] is True
    assert len(_payments(onvo).json()) == 1 and len(mails) == sent


def test_renewals_and_cancellation_via_webhook(onvo: World, fake: FakeOnvo) -> None:
    sid = _paid(onvo, fake)
    fake.set_state(sid, "active", "2027-01-22T00:00:00Z")
    event = {
        "type": "subscription.renewal.succeeded",
        "data": {"id": "cminv0002", "subscriptionId": sid},
    }
    assert _hook(onvo, event).json()["outcome"] == "applied"
    assert len(_payments(onvo).json()) == 2

    fake.set_state(sid, "past_due")
    failed = {
        "type": "subscription.renewal.failed",
        "data": {"id": "cminv0003", "subscriptionId": sid},
    }
    _hook(onvo, failed)
    assert _ws(onvo.ws).plan == "pro"  # ONVO retries the charge: grace period

    fake.set_state(sid, "canceled")
    gone = {
        "type": "subscription.renewal.failed",
        "data": {"id": "cminv0004", "subscriptionId": sid},
    }
    _hook(onvo, gone)
    ws = _ws(onvo.ws)
    assert ws.plan == "free" and ws.plan_status == "canceled"
    assert len(_payments(onvo).json()) == 2
    # Ended: a new checkout is allowed again.
    assert _checkout(onvo).status_code == 200


def test_unknown_events_are_recorded_and_ignored(onvo: World) -> None:
    r = _hook(onvo, {"type": "customer.updated", "data": {"id": "cmcust0009"}})
    assert r.json()["outcome"] == "ignored_unhandled_type"
    assert _hook(onvo, {"type": "customer.updated", "data": {"id": "cmcust0009"}}).json()[
        "duplicate"
    ]


def test_webhook_during_onvo_outage_is_retried(onvo: World, fake: FakeOnvo) -> None:
    sid = _checkout(onvo).json()["subscription_id"]
    fake.set_state(sid, "active", "2026-12-22T00:00:00Z")
    fake.down = True
    event = {
        "type": "subscription.renewal.succeeded",
        "data": {"id": "cminv1", "subscriptionId": sid},
    }
    assert _hook(onvo, event).status_code == 502
    fake.down = False
    # Not recorded as processed, so ONVO's retry applies it.
    assert _hook(onvo, event).json() == {"received": True, "duplicate": False, "outcome": "applied"}


# ------------------------------------------------------------------ cancel / sweep


def test_cancel_at_period_end_and_resume(onvo: World, fake: FakeOnvo) -> None:
    sid = _paid(onvo, fake)
    url = f"/api/v1/workspaces/{onvo.ws}/billing/onvo/cancel"
    assert (
        onvo.client.post(url, json={"cancel_at_period_end": True}, headers=onvo.h("editor"))
    ).status_code == 403
    r = onvo.client.post(url, json={"cancel_at_period_end": True}, headers=onvo.h("wsadmin"))
    assert r.status_code == 200, r.text
    assert r.json()["cancel_at_period_end"] is True and r.json()["plan"] == "pro"
    assert fake.subs[sid]["cancelAtPeriodEnd"] is True
    r = onvo.client.post(url, json={"cancel_at_period_end": False}, headers=onvo.h("wsadmin"))
    assert r.json()["cancel_at_period_end"] is False


def test_cancel_without_subscription_is_refused(onvo: World) -> None:
    r = onvo.client.post(
        f"/api/v1/workspaces/{onvo.ws}/billing/onvo/cancel",
        json={"cancel_at_period_end": True},
        headers=onvo.h("wsadmin"),
    )
    assert r.status_code == 409


def test_sweep_applies_renewals_without_webhooks(onvo: World, fake: FakeOnvo) -> None:
    from pycaret_server.billing.onvo import sweep

    sid = _paid(onvo, fake)
    fake.set_state(sid, "active", "2027-01-22T00:00:00Z")
    assert sweep() == 1
    assert len(_payments(onvo).json()) == 2
    assert sweep() == 0


# ------------------------------------------------- test mode in production


@pytest.fixture
def prod(onvo: World, monkeypatch) -> World:
    """The same server with ``environment=prod`` (ONVO still in test mode)."""
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "environment", "prod")
    return onvo


def _own_ws(w: World, who: str, name: str) -> str:
    """A workspace ``who`` created, with the billing rows a checkout would leave."""
    from pycaret_server.db import Workspace, WorkspaceMember

    with _db() as db:
        ws = Workspace(name=name, created_by=w.ids[who])
        db.add(ws)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=w.ids[who], role="admin"))
        db.commit()
        return ws.id


def _overview(w: World, who: str, ws_id: str | None = None) -> dict:
    r = w.client.get(f"/api/v1/workspaces/{ws_id or w.ws}/billing", headers=w.h(who))
    assert r.status_code == 200, r.text
    return r.json()


def test_prod_test_mode_public_sees_payments_open_soon(prod: World, fake: FakeOnvo) -> None:
    body = _overview(prod, "wsadmin")
    assert body["payments_open"] is False
    assert body["sales_email"] == "sales@mlflow.es"
    plans = {p["id"]: p for p in body["plans"]}
    assert set(plans) == {"free", "pro", "team"}  # the plans stay visible
    assert all(p["purchasable"] is False and p["providers"] == [] for p in plans.values())
    r = _checkout(prod, who="wsadmin")
    assert r.status_code == 403 and r.json()["code"] == "payments_open_soon"
    assert r.json()["params"] == {"sales": "sales@mlflow.es"}
    assert fake.calls == []  # nothing was opened at ONVO


def test_prod_test_mode_superuser_can_still_buy(prod: World, fake: FakeOnvo) -> None:
    body = _overview(prod, "admin")
    assert body["payments_open"] is True
    assert {p["id"] for p in body["plans"] if p["purchasable"]} == {"pro", "team"}
    sid = _checkout(prod, who="admin").json()["subscription_id"]
    fake.set_state(sid, "active", "2026-12-22T00:00:00Z")
    # The workspace admin cannot confirm it, the superuser can.
    assert _confirm(prod, sid, who="wsadmin").json()["code"] == "payments_open_soon"
    assert _ws(prod.ws).plan == "free"
    assert _confirm(prod, sid, who="admin").json()["plan"] == "pro"


def test_prod_test_mode_superuser_cannot_upgrade_someone_elses_workspace(
    prod: World, fake: FakeOnvo
) -> None:
    ws = _own_ws(prod, "wsadmin", "Public")
    r = prod.client.post(
        f"/api/v1/workspaces/{ws}/billing/onvo/checkout",
        json={"plan": "pro"},
        headers=prod.h("admin"),
    )
    assert r.status_code == 403 and r.json()["code"] == "test_payment_workspace_not_allowed"
    assert fake.calls == []


def _pending_public(w: World, fake: FakeOnvo) -> tuple[str, str]:
    """A public workspace whose test subscription was opened before the rule."""
    from pycaret_server.db import Workspace

    ws_id = _own_ws(w, "wsadmin", "Public")
    fake.subs["cmsubscriptionpub1"] = {
        "id": "cmsubscriptionpub1",
        "customerId": "cmcustomerpub1",
        "status": "active",
        "items": [{"priceId": PRICE_PRO, "quantity": 1}],
        "metadata": {},
        "currentPeriodEnd": "2026-12-22T00:00:00Z",
        "cancelAtPeriodEnd": None,
        "updatedAt": fake._stamp(),
    }
    with _db() as db:
        ws = db.get(Workspace, ws_id)
        ws.onvo_customer_id = "cmcustomerpub1"
        ws.onvo_subscription_id = "cmsubscriptionpub1"
        ws.onvo_subscription_status = "incomplete"
        ws.onvo_checkout_created_at = datetime.now(UTC)
        db.commit()
    return ws_id, "cmsubscriptionpub1"


def test_prod_test_mode_confirm_webhook_and_sweep_never_upgrade(
    prod: World, fake: FakeOnvo, mails
) -> None:
    from pycaret_server.billing import onvo as onvo_mod

    ws_id, sid = _pending_public(prod, fake)
    r = prod.client.post(
        f"/api/v1/workspaces/{ws_id}/billing/onvo/confirm",
        json={"subscription_id": sid},
        headers=prod.h("wsadmin"),
    )
    assert r.status_code == 403
    r = _hook(
        prod,
        {
            "type": "payment-intent.succeeded",
            "data": {"id": "cmpi0001", "subscriptionId": sid, "customerId": "cmcustomerpub1"},
        },
    )
    assert r.status_code == 200 and r.json()["outcome"] == "ignored_test_mode"
    assert onvo_mod.sweep() == 0
    ws = _ws(ws_id)
    assert (ws.plan, ws.plan_status) == ("free", None)
    assert mails == [] and _audit_actions(ws_id) == []


def test_prod_test_mode_takes_back_an_earlier_test_upgrade(prod: World, fake: FakeOnvo) -> None:
    from pycaret_server.billing import onvo as onvo_mod
    from pycaret_server.db import Workspace

    ws_id, _ = _pending_public(prod, fake)
    with _db() as db:
        ws = db.get(Workspace, ws_id)
        ws.plan, ws.plan_status, ws.onvo_subscription_status = "pro", "active", "active"
        db.commit()
    onvo_mod.sweep()
    ws = _ws(ws_id)
    assert (ws.plan, ws.plan_status) == ("free", None)
    assert _audit_actions(ws_id) == ["billing.plan_changed"]
    body = _overview(prod, "wsadmin", ws_id)
    assert body["has_subscription"] is False


def test_prod_test_mode_keeps_a_plan_sales_granted(prod: World, fake: FakeOnvo) -> None:
    from pycaret_server.billing import onvo as onvo_mod
    from pycaret_server.db import Workspace

    ws_id, _ = _pending_public(prod, fake)
    with _db() as db:
        db.get(Workspace, ws_id).plan = "pro"  # set by the operator, not by a payment
        db.commit()
    onvo_mod.sweep()
    assert _ws(ws_id).plan == "pro"


def test_prod_stripe_test_key_is_gated_too(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    _set_env(
        monkeypatch,
        PYCARET_STRIPE_SECRET_KEY="sk_test_x",
        PYCARET_STRIPE_WEBHOOK_SECRET="whsec_x",
        PYCARET_STRIPE_PRICE_ID_PRO="price_pro",
    )
    monkeypatch.setattr(get_settings(), "environment", "prod")
    for path, body in (("checkout", {"plan": "pro"}), ("portal", {})):
        r = world.client.post(
            f"/api/v1/workspaces/{world.ws}/billing/{path}", json=body, headers=world.h("wsadmin")
        )
        assert r.status_code == 403 and r.json()["code"] == "payments_open_soon", path
    from pycaret_server.billing import payment_mode

    monkeypatch.setattr(get_settings(), "environment", "staging")
    assert payment_mode.is_test_provider("stripe") is False


def test_live_mode_in_prod_is_open(onvo: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "environment", "prod")
    monkeypatch.setattr(s, "onvo_mode", "live")
    from pycaret_server.billing import payment_mode

    assert payment_mode.is_test_provider("onvo") is False
