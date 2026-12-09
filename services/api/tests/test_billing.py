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
    # The Free / Pro / Team plans are retired: these tests cover the legacy
    # code path an operator can keep with PYCARET_LEGACY_PLANS.
    _set_env(
        monkeypatch,
        PYCARET_LEGACY_PLANS="true",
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


class _FakeOrchestrator:
    """Accepts work without running it, so slots stay held."""

    def __init__(self) -> None:
        self.actions: list = []
        self.jobs: list = []

    def submit_trial_job(self, job_id):
        self.jobs.append(job_id)

    def submit_job(self, job_id, fn=None):
        self.jobs.append(job_id)

    def submit_trial_action(self, spec):
        self.actions.append(spec)

    def cancel(self, run_id):
        return False


@pytest.fixture
def fake_orch(monkeypatch) -> _FakeOrchestrator:
    from pycaret_server.api import runs as runs_api
    from pycaret_server.runs import orchestrator

    fake = _FakeOrchestrator()
    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: fake)
    monkeypatch.setattr(runs_api, "get_orchestrator", lambda: fake)
    return fake


def _submit_create(w: World, exp: str):
    return w.client.post(
        f"/api/v1/experiments/{exp}/runs",
        json={"plan": "create", "model_id": "lr", "sklearn_dataset": "iris"},
        headers=w.h("admin"),
    )


def _active(w: World) -> int:
    body = w.client.get(f"/api/v1/workspaces/{w.ws}/billing", headers=w.h("admin")).json()
    return {u["key"]: u for u in body["usage"]}["concurrent_trials"]["current"]


def test_stale_trials_do_not_hold_slots(billing: World, monkeypatch, fake_orch) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import Trial

    _limits(monkeypatch, max_concurrent_trials=1)
    old = datetime.now(UTC) - timedelta(hours=3)
    with _db() as db:
        t = Trial(workspace_id=billing.ws, model_id="rf", status="running")
        db.add(t)
        db.commit()
        # Stranded by a crash: nothing has touched it for 3 hours.
        db.execute(Trial.__table__.update().where(Trial.id == t.id).values(updated_at=old))
        db.commit()
    assert _active(billing) == 0
    exp = _experiment(billing)
    assert _submit_create(billing, exp).status_code == 202
    assert _active(billing) == 1
    _assert_limit(_submit_create(billing, exp), "concurrent_trials")
    # The bound is a setting; a row touched just now is fresh under any bound.
    _set_env(monkeypatch, PYCARET_PLAN_ACTIVE_TRIAL_MAX_AGE_SECONDS="60")
    assert _active(billing) == 1


def test_cancel_run_and_trial_free_slots(billing: World, monkeypatch, fake_orch) -> None:
    _limits(monkeypatch, max_concurrent_trials=1)
    exp = _experiment(billing)
    r = _submit_create(billing, exp)
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    _assert_limit(_submit_create(billing, exp), "concurrent_trials")

    r = billing.client.post(f"/api/v1/runs/{run_id}/cancel", headers=billing.h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert _active(billing) == 0

    r = _submit_create(billing, exp)
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    [trial] = billing.client.get(
        f"/api/v1/runs/{run_id}/trials", headers=billing.h("admin")
    ).json()["items"]
    r = billing.client.post(
        f"/api/v1/runs/{run_id}/trials/{trial['id']}/cancel", headers=billing.h("editor")
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert _active(billing) == 0
    assert _submit_create(billing, exp).status_code == 202


def test_cancelled_trial_is_never_started(billing: World) -> None:
    from pycaret_server.db import Job, Run, Trial
    from pycaret_server.runs.orchestrator import execute_trial_job

    with _db() as db:
        run = db.get(Run, billing.run)
        t = Trial(
            run_id=run.id,
            experiment_id=billing.experiment,
            workspace_id=billing.ws,
            model_id="rf",
            status="cancelled",
        )
        db.add(t)
        db.flush()
        job = Job(
            kind="trial",
            status="cancelled",
            run_id=run.id,
            payload={"trial_id": t.id, "run_id": run.id},
        )
        db.add(job)
        db.commit()
        job_id, trial_id = job.id, t.id
    execute_trial_job(job_id)
    with _db() as db:
        assert db.get(Trial, trial_id).status == "cancelled"


def _make_actionable(w: World) -> str:
    """Give the world run a snapshot and two scored, stored trials."""
    from pycaret_server.db import Run, Trial

    with _db() as db:
        run = db.get(Run, w.run)
        run.snapshot = {"task": "classification", "target": "target", "sklearn_dataset": "iris"}
        first = db.get(Trial, w.trial)
        first.stored_path = "file:///nowhere/lr.pkl"
        first.metrics = {"Accuracy": 0.9}
        first.kind = "compare"
        second = Trial(
            run_id=run.id,
            experiment_id=w.experiment,
            workspace_id=w.ws,
            name="nb",
            model_id="nb",
            kind="compare",
            status="succeeded",
            stored_path="file:///nowhere/nb.pkl",
            metrics={"Accuracy": 0.8},
        )
        db.add(second)
        db.commit()
        return second.id


def test_tune_and_bag_hold_a_slot_until_they_finish(billing: World, monkeypatch, fake_orch) -> None:
    from pycaret_server.runs.orchestrator import _set_slot_job

    _make_actionable(billing)
    _limits(monkeypatch, max_concurrent_trials=1)
    tune = f"/api/v1/runs/{billing.run}/trials/{billing.trial}/tune"
    bag = f"/api/v1/runs/{billing.run}/trials/{billing.trial}/ensemble"
    admin = billing.h("admin")
    r = billing.client.post(tune, json={}, headers=admin)
    assert r.status_code == 202, r.text
    [spec] = fake_orch.actions
    assert spec.slot_job_id
    assert _active(billing) == 1  # the in-flight tune holds the slot
    _assert_limit(billing.client.post(tune, json={}, headers=admin), "concurrent_trials")
    r = billing.client.post(bag, json={"method": "Bagging"}, headers=admin)
    _assert_limit(r, "concurrent_trials")
    _set_slot_job(spec.slot_job_id, "running")
    assert _active(billing) == 1
    _set_slot_job(spec.slot_job_id, "succeeded")
    assert _active(billing) == 0
    r = billing.client.post(bag, json={"method": "Bagging"}, headers=admin)
    assert r.status_code == 202, r.text


def test_blend_holds_a_slot(billing: World, monkeypatch, fake_orch) -> None:
    second = _make_actionable(billing)
    _limits(monkeypatch, max_concurrent_trials=1)
    url = f"/api/v1/runs/{billing.run}/ensembles"
    body = {"kind": "blend", "trial_ids": [billing.trial, second]}
    r = billing.client.post(url, json=body, headers=billing.h("admin"))
    assert r.status_code == 202, r.text
    assert _active(billing) == 1
    _assert_limit(
        billing.client.post(url, json=body, headers=billing.h("admin")), "concurrent_trials"
    )
    r = billing.client.post(
        f"/api/v1/runs/{billing.run}/trials/{billing.trial}/tune",
        json={},
        headers=billing.h("admin"),
    )
    _assert_limit(r, "concurrent_trials")


def test_search_demand_counts_the_grid(billing: World) -> None:
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment
    from pycaret_server.runs.dispatch import _trial_demand

    with _db() as db:
        exp = db.get(Experiment, billing.experiment)
    payload = RunCreate(
        plan="search",
        sklearn_dataset="iris",
        plan_params={
            "variants": [{}, {"normalize": True}, {"use_gpu": True}],
            "compare_params": {"include": ["lr", "rf"]},
        },
    )
    assert _trial_demand(exp, payload) == (6, True)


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


def test_customer_creation_is_idempotent_and_race_safe(billing: World, monkeypatch) -> None:
    """Mocked stripe: the key is per workspace and a concurrently stored id wins."""
    from types import SimpleNamespace

    from pycaret_server.billing import stripe_gateway as gw

    created: list[dict] = []

    def customer_create(**kw):
        created.append(kw)
        # Another checkout stores its customer while this call is in flight.
        _set_workspace(billing.ws, stripe_customer_id="cus_first")
        return {"id": "cus_second"}

    fake = SimpleNamespace(Customer=SimpleNamespace(create=customer_create))
    monkeypatch.setattr(gw, "_sdk", lambda: fake)
    sessions: list[dict] = []
    monkeypatch.setattr(
        gw, "create_checkout_session", lambda **kw: sessions.append(kw) or "https://c.test/s"
    )
    r = billing.client.post(
        f"/api/v1/workspaces/{billing.ws}/billing/checkout",
        json={"plan": "pro"},
        headers=billing.h("admin"),
    )
    assert r.status_code == 200, r.text
    [kw] = created
    assert kw["idempotency_key"] == f"workspace-{billing.ws}-customer"
    assert kw["api_key"] == SECRET_KEY
    assert "email" not in kw  # params must not vary between replays of the key
    assert _workspace(billing.ws).stripe_customer_id == "cus_first"
    assert sessions[0]["customer_id"] == "cus_first"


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


def _event(
    event_type: str, obj: dict, event_id: str | None = None, created: int | None = None
) -> bytes:
    return json.dumps(
        {
            "id": event_id or f"evt_{uuid.uuid4().hex}",
            "object": "event",
            "type": event_type,
            "created": int(time.time()) if created is None else created,
            "data": {"object": obj},
        }
    ).encode()


def _subscription(customer: str, price: str, status: str = "active", **extra) -> dict:
    return {
        "id": extra.pop("id", "sub_1"),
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


@pytest.fixture
def live_subs(monkeypatch) -> dict:
    """Stripe's current subscriptions, served to the webhook's re-fetch."""
    from pycaret_server.billing import stripe_gateway as gw

    subs: dict = {}
    fetched: list[str] = []

    def retrieve(sub_id: str) -> dict:
        fetched.append(sub_id)
        if sub_id not in subs:
            raise RuntimeError(f"no such subscription {sub_id}")
        return json.loads(json.dumps(subs[sub_id]))

    monkeypatch.setattr(gw, "retrieve_subscription", retrieve)
    subs["_fetched"] = fetched
    return subs


def _checkout_completed(w: World, customer: str, sub_id: str, created: int, **extra) -> bytes:
    return _event(
        "checkout.session.completed",
        {
            "id": f"cs_{uuid.uuid4().hex[:6]}",
            "object": "checkout.session",
            "mode": "subscription",
            "client_reference_id": w.ws,
            "customer": customer,
            "subscription": sub_id,
            **extra,
        },
        created=created,
    )


def test_webhook_checkout_then_subscription(billing: World, stripe_sdk, live_subs) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_9")  # created by our checkout route
    # Never trusted: the plan comes from the price only.
    live_subs["sub_1"] = _subscription("cus_9", PRICE_PRO, metadata={"plan": "team"})
    # subscription.created usually lands before checkout completes: not current yet.
    r = _deliver(billing, _event("customer.subscription.created", live_subs["sub_1"], created=100))
    assert r.status_code == 200, r.text
    assert _workspace(billing.ws).plan == "free"
    payload = _checkout_completed(billing, "cus_9", "sub_1", 101, metadata={"plan": "team"})
    assert _deliver(billing, payload).status_code == 200
    ws = _workspace(billing.ws)
    assert (ws.stripe_subscription_id, ws.plan, ws.plan_status) == ("sub_1", "pro", "active")
    assert ws.billing_event_created == 101
    body = billing.client.get(
        f"/api/v1/workspaces/{billing.ws}/billing", headers=billing.h("admin")
    ).json()
    assert body["plan"] == "pro" and body["has_subscription"] is True


def test_checkout_never_binds_a_customer_from_the_webhook(
    billing: World, stripe_sdk, live_subs
) -> None:
    live_subs["sub_1"] = _subscription("cus_evil", PRICE_TEAM)
    # A payment link can set client_reference_id; the customer is not ours.
    assert (
        _deliver(billing, _checkout_completed(billing, "cus_evil", "sub_1", 100)).status_code == 200
    )
    ws = _workspace(billing.ws)
    assert (ws.stripe_customer_id, ws.stripe_subscription_id, ws.plan) == (None, None, "free")


def test_normal_upgrade_and_cancel(billing: World, stripe_sdk, live_subs) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_1", stripe_subscription_id="sub_1")
    live_subs["sub_1"] = _subscription("cus_1", PRICE_TEAM)
    r = _deliver(billing, _event("customer.subscription.updated", live_subs["sub_1"], created=100))
    assert r.status_code == 200
    assert _workspace(billing.ws).plan == "team"
    # past_due is a grace period: the plan stays.
    live_subs["sub_1"]["status"] = "past_due"
    _deliver(billing, _event("customer.subscription.updated", live_subs["sub_1"], created=110))
    assert (_workspace(billing.ws).plan, _workspace(billing.ws).plan_status) == ("team", "past_due")
    live_subs["sub_1"]["status"] = "canceled"
    _deliver(billing, _event("customer.subscription.deleted", live_subs["sub_1"], created=120))
    ws = _workspace(billing.ws)
    assert (ws.plan, ws.stripe_subscription_id, ws.billing_event_created) == ("free", None, 120)


def test_late_active_after_cancel_is_ignored(billing: World, stripe_sdk, live_subs) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_1", stripe_subscription_id="sub_1")
    live_subs["sub_1"] = _subscription("cus_1", PRICE_TEAM, "canceled")
    _deliver(billing, _event("customer.subscription.deleted", live_subs["sub_1"], created=200))
    assert _workspace(billing.ws).plan == "free"
    # An "active" snapshot from before the cancellation arrives late.
    late = _subscription("cus_1", PRICE_TEAM, "active")
    r = _deliver(billing, _event("customer.subscription.updated", late, created=150))
    assert r.status_code == 200
    ws = _workspace(billing.ws)
    assert (ws.plan, ws.stripe_subscription_id) == ("free", None)


def test_stale_event_for_current_subscription_is_skipped(
    billing: World, stripe_sdk, live_subs
) -> None:
    _set_workspace(
        billing.ws,
        stripe_customer_id="cus_1",
        stripe_subscription_id="sub_1",
        plan="team",
        billing_event_created=300,
    )
    live_subs["sub_1"] = _subscription("cus_1", PRICE_PRO)
    live_subs["_fetched"].clear()
    _deliver(billing, _event("customer.subscription.updated", live_subs["sub_1"], created=250))
    assert _workspace(billing.ws).plan == "team"
    assert live_subs["_fetched"] == []  # skipped before any re-fetch


def test_old_subscription_event_while_newer_is_active(
    billing: World, stripe_sdk, live_subs
) -> None:
    _set_workspace(
        billing.ws, stripe_customer_id="cus_1", stripe_subscription_id="sub_new", plan="team"
    )
    live_subs["sub_new"] = _subscription("cus_1", PRICE_TEAM, id="sub_new")
    old = _subscription("cus_1", PRICE_PRO, "canceled", id="sub_old")
    live_subs["sub_old"] = old
    for kind in ("customer.subscription.updated", "customer.subscription.deleted"):
        r = _deliver(billing, _event(kind, old, created=int(time.time())))
        assert r.status_code == 200
    ws = _workspace(billing.ws)
    assert (ws.plan, ws.stripe_subscription_id) == ("team", "sub_new")


def test_webhook_is_idempotent(billing: World, stripe_sdk, live_subs) -> None:
    _set_workspace(billing.ws, stripe_customer_id="cus_1", stripe_subscription_id="sub_1")
    live_subs["sub_1"] = _subscription("cus_1", PRICE_TEAM)
    payload = _event("customer.subscription.updated", live_subs["sub_1"], event_id="evt_same")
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


def test_webhook_ignores_unknown_prices_and_customers(
    billing: World, stripe_sdk, live_subs
) -> None:
    _set_workspace(
        billing.ws, stripe_customer_id="cus_1", plan="team", stripe_subscription_id="sub_1"
    )
    live_subs["sub_1"] = _subscription("cus_1", "price_x")
    _deliver(billing, _event("customer.subscription.updated", live_subs["sub_1"]))
    assert _workspace(billing.ws).plan == "team"  # unknown price: unchanged
    live_subs["sub_1"] = _subscription("cus_1", PRICE_TEAM, "unpaid")
    _deliver(billing, _event("customer.subscription.updated", live_subs["sub_1"]))
    assert _workspace(billing.ws).plan == "free"
    r = _deliver(
        billing, _event("customer.subscription.updated", _subscription("cus_other", PRICE_TEAM))
    )
    assert r.status_code == 200
    assert _workspace(billing.ws).plan == "free"
    assert _deliver(billing, _event("invoice.paid", {"id": "in_1"})).status_code == 200


def test_webhook_body_is_capped(billing: World, stripe_sdk) -> None:
    big = b"{" + b" " * (1024 * 1024) + b"}"
    r = _deliver(billing, big)
    assert r.status_code == 413


# ------------------------------------------------------------- settings


def test_plan_limits_merge_and_validation(monkeypatch) -> None:
    from pycaret_server.config import Settings

    s = Settings(plan_limits={"free": {"max_members": 9}})
    assert s.plan_limits["free"].max_members == 9
    assert s.plan_limits["free"].max_datasets == 10  # default kept
    # No plan promises a GPU: the hosted server has none.
    assert not any(s.plan_limits[p].gpu for p in ("evaluation", "free", "pro", "team"))
    # An override written for the retired free plan still applies to evaluation accounts.
    assert s.plan_limits["evaluation"].max_members == 9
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


def test_webhook_streamed_body_is_capped(billing: World, stripe_sdk) -> None:
    def chunks():
        for _ in range(1100):
            yield b" " * 1024

    r = billing.client.post(
        "/api/v1/billing/stripe/webhook",
        content=chunks(),
        headers={"Content-Type": "application/json", "Stripe-Signature": "t=1,v1=x"},
    )
    assert r.status_code == 413


def test_stripe_outage_leaves_nothing_applied(
    billing: World, stripe_sdk, monkeypatch, caplog
) -> None:
    from pycaret_server.billing import stripe_gateway as gw
    from pycaret_server.db import BillingEvent

    def down(sub_id):
        raise RuntimeError("stripe unavailable")

    monkeypatch.setattr(gw, "retrieve_subscription", down)
    _set_workspace(billing.ws, stripe_customer_id="cus_9")
    payload = _event(
        "checkout.session.completed",
        {
            "id": "cs_x",
            "object": "checkout.session",
            "mode": "subscription",
            "client_reference_id": billing.ws,
            "customer": "cus_9",
            "subscription": "sub_1",
        },
        event_id="evt_down",
    )
    caplog.set_level(logging.ERROR)
    with pytest.raises(RuntimeError):  # TestClient re-raises; Stripe would see a 500
        _deliver(billing, payload)
    assert "evt_down" in caplog.text
    ws = _workspace(billing.ws)
    assert (ws.stripe_subscription_id, ws.plan) == (None, "free")
    with _db() as db:
        assert db.query(BillingEvent).filter_by(event_id="evt_down").count() == 0
