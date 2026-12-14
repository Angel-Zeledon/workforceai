"""The one hosted account type: evaluation. All features on, volume limits only.

Covers the owner decision (no subscription plans, a license is sold instead):
the limits and usage the app shows, the new volume limits (deployments, endpoint
predictions and training minutes per month, agency clients), self-hosted being
unlimited, and old Free / Pro / Team workspaces behaving as evaluation accounts.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.billing import account_limits
from pycaret_server.errors import ApiError


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _settings_env(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def evaluation(world: World, monkeypatch) -> World:
    _settings_env(monkeypatch, PYCARET_EVALUATION_MODE="true")
    return world


def _overview(w: World) -> dict:
    r = w.client.get(f"/api/v1/workspaces/{w.ws}/billing", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    return r.json()


def _deployment(w: World, slug: str, status: str = "active") -> str:
    from pycaret_server.db import Deployment

    with _db() as db:
        d = Deployment(
            workspace_id=w.ws,
            endpoint_slug=slug,
            status=status,
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id


# ------------------------------------------------------------------ overview


def test_evaluation_overview_lists_every_limit_and_sells_nothing(evaluation: World) -> None:
    body = _overview(evaluation)
    assert body["plan"] == "evaluation" and body["plan_label"] == "Evaluation"
    assert body["evaluation"] is True
    assert body["billing_enabled"] is False  # nothing to buy in the app
    assert body["plans"] == [] and body["can_manage"] is False
    assert body["sales_email"] == "sales@mlflow.es" and body["license_url"].startswith("https://")
    assert body["limits"]["gpu"] is False  # no GPU promise anywhere
    usage = {u["key"]: u for u in body["usage"]}
    assert {
        "datasets",
        "storage",
        "concurrent_trials",
        "members",
        "projects",
        "deployments",
        "training_minutes",
        "endpoint_predictions",
        "agency_clients",
        "online_evals",
    } <= set(usage)
    assert all(u["max"] is not None for u in usage.values())
    assert usage["online_evals"]["max"] == 200 and usage["online_evals"]["period"] == "day"
    assert usage["training_minutes"]["period"] == "month" and usage["datasets"]["period"] is None


def test_every_feature_is_on_for_an_evaluation_account(evaluation: World) -> None:
    from pycaret_server.config import get_settings

    limits = get_settings().plan_limits["evaluation"]
    assert limits.agency is True and limits.gpu is False
    with _db() as db:
        assert account_limits.plans._workspace_limits(db, evaluation.ws)[0] == "evaluation"
        from pycaret_server.agency.core import agency_allowed

        assert agency_allowed(db, evaluation.ws)


def test_checkout_routes_are_closed(evaluation: World, monkeypatch) -> None:
    # Even with payment keys present, a license is bought from sales, not in the app.
    _settings_env(
        monkeypatch,
        PYCARET_STRIPE_SECRET_KEY="sk_test_not_a_real_key_0123456789",
        PYCARET_STRIPE_WEBHOOK_SECRET="whsec_test_not_a_real_secret_0123",
        PYCARET_STRIPE_PRICE_ID_PRO="price_pro",
    )
    for path in ("checkout", "portal"):
        r = evaluation.client.post(
            f"/api/v1/workspaces/{evaluation.ws}/billing/{path}",
            json={"plan": "pro"},
            headers=evaluation.h("admin"),
        )
        assert r.status_code == 404, r.text
    body = _overview(evaluation)
    assert body["plans"] == [] and body["billing_enabled"] is False
    assert body["plan"] == "evaluation"


def test_self_hosted_default_has_no_limits(world: World) -> None:
    body = _overview(world)
    assert body["plan"] == "self_hosted" and body["evaluation"] is False
    assert body["limits"] is None
    with _db() as db:
        account_limits.check_deployment_create(db, world.ws)
        account_limits.check_endpoint_predictions(db, world.ws, 10**9)


def test_evaluation_mode_false_lifts_the_limits_even_with_payment_keys(
    world: World, monkeypatch
) -> None:
    _settings_env(
        monkeypatch,
        PYCARET_ONVO_SECRET_KEY="onvo_test_secret_key_x",
        PYCARET_ONVO_PUBLISHABLE_KEY="onvo_test_publishable_key_x",
        PYCARET_ONVO_PRICE_ID_PRO="cmpricepro0001",
        PYCARET_EVALUATION_MODE="false",
    )
    assert _overview(world)["plan"] == "self_hosted"


def test_a_licensed_install_raises_the_limits(evaluation: World, monkeypatch) -> None:
    _settings_env(
        monkeypatch,
        PYCARET_PLAN_LIMITS=json.dumps(
            {"evaluation": {"max_deployments": None, "max_projects": 500}}
        ),
    )
    body = _overview(evaluation)
    assert body["limits"]["max_deployments"] is None and body["limits"]["max_projects"] == 500
    assert _overview(evaluation)["limits"]["gpu"] is False


def test_old_plans_become_evaluation_accounts(evaluation: World) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.db import Workspace

    with _db() as db:
        ws = db.get(Workspace, evaluation.ws)
        for old in ("free", "pro", "team", None):
            ws.plan = old
            assert plans.effective_plan(ws) == "evaluation"
        assert account_limits.user_plan(db, evaluation.ids["admin"]) == "evaluation"
    # Reversible: only the reading changes, the stored column is never rewritten.
    with _db() as db:
        ws = db.get(Workspace, evaluation.ws)
        ws.plan = "team"
        db.commit()
    with _db() as db:
        assert db.get(Workspace, evaluation.ws).plan == "team"


def test_legacy_plans_flag_brings_back_the_stored_plan(evaluation: World, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.db import Workspace

    _settings_env(monkeypatch, PYCARET_LEGACY_PLANS="true")
    with _db() as db:
        ws = db.get(Workspace, evaluation.ws)
        ws.plan = "pro"
        assert plans.effective_plan(ws) == "pro"
    assert _overview(evaluation)["billing_enabled"] is False  # no provider keys: still closed


def test_limit_message_points_to_a_license_not_an_upgrade() -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded

    message = PlanLimitExceeded(
        limit="datasets", current=10, max_=10, plan="evaluation"
    ).detail["message"]
    assert message.startswith("Limit reached") and "Evaluation" in message
    assert "sales@mlflow.es" in message and "pgrade" not in message
    gpu = PlanLimitExceeded(limit="gpu", current=1, max_=0, plan="evaluation").detail["message"]
    assert "not available" in gpu


# ------------------------------------------------------------ new volume limits


def test_deployment_limit_counts_live_deployments_only(evaluation: World, monkeypatch) -> None:
    _settings_env(monkeypatch, PYCARET_PLAN_LIMITS=json.dumps({"evaluation": {"max_deployments": 2}}))
    _deployment(evaluation, "dep-one")
    _deployment(evaluation, "dep-two", status="archived")  # does not count
    with _db() as db:
        account_limits.check_deployment_create(db, evaluation.ws)  # 1 of 2
    _deployment(evaluation, "dep-three")
    with _db() as db:
        with pytest.raises(ApiError) as err:
            account_limits.check_deployment_create(db, evaluation.ws)
    assert err.value.status_code == 402 and err.value.code == "deployment_limit_reached"
    usage = {u["key"]: u for u in _overview(evaluation)["usage"]}
    assert usage["deployments"]["current"] == 2 and usage["deployments"]["max"] == 2


def test_endpoint_predictions_are_capped_per_month(evaluation: World, monkeypatch) -> None:
    from pycaret_server.db import PredictionLog

    _settings_env(
        monkeypatch,
        PYCARET_PLAN_LIMITS=json.dumps({"evaluation": {"max_endpoint_predictions_per_month": 100}}),
    )
    dep = _deployment(evaluation, "dep-pred")
    now = datetime.now(UTC)
    with _db() as db:
        db.add(PredictionLog(deployment_id=dep, workspace_id=evaluation.ws, request_id="a", n_rows=60))
        # Last month's rows never count.
        old = PredictionLog(deployment_id=dep, workspace_id=evaluation.ws, request_id="b", n_rows=500)
        old.created_at = now - timedelta(days=40)
        db.add(old)
        db.commit()
        account_limits.check_endpoint_predictions(db, evaluation.ws, 40)  # exactly 100
        with pytest.raises(ApiError) as err:
            account_limits.check_endpoint_predictions(db, evaluation.ws, 41)
    assert err.value.status_code == 429 and err.value.code == "monthly_prediction_limit_reached"
    assert int(err.value.headers["Retry-After"]) > 0
    usage = {u["key"]: u for u in _overview(evaluation)["usage"]}
    assert usage["endpoint_predictions"]["current"] == 60


def test_the_predict_route_refuses_past_the_monthly_limit(evaluation: World, monkeypatch) -> None:
    from pycaret_server.db import PredictionLog

    _settings_env(
        monkeypatch,
        PYCARET_PLAN_LIMITS=json.dumps({"evaluation": {"max_endpoint_predictions_per_month": 5}}),
    )
    dep = _deployment(evaluation, "dep-route")
    with _db() as db:
        db.add(PredictionLog(deployment_id=dep, workspace_id=evaluation.ws, request_id="a", n_rows=5))
        db.commit()
    r = evaluation.client.post(
        "/api/v1/deployments/dep-route/predict",
        json={"rows": [{"x": 1}]},
        headers=evaluation.h("admin"),
    )
    assert r.status_code == 429, r.text
    assert r.json()["code"] == "monthly_prediction_limit_reached"


def test_training_minutes_are_capped_per_month(evaluation: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import Trial

    _settings_env(
        monkeypatch,
        PYCARET_PLAN_LIMITS=json.dumps({"evaluation": {"max_training_cpu_minutes_per_month": 10}}),
    )
    now = datetime.now(UTC)
    with _db() as db:
        db.add(
            Trial(
                workspace_id=evaluation.ws, model_id="lr", status="succeeded",
                started_at=now, duration_ms=9 * 60_000.0,
            )
        )
        db.add(  # last month: free again
            Trial(
                workspace_id=evaluation.ws, model_id="lr", status="succeeded",
                started_at=now - timedelta(days=40), duration_ms=500 * 60_000.0,
            )
        )
        db.commit()
        limits = get_settings().plan_limits["evaluation"]
        account_limits.check_training_minutes(db, evaluation.ws, limits)  # 9 of 10
        db.add(
            Trial(
                workspace_id=evaluation.ws, model_id="rf", status="succeeded",
                started_at=now, duration_ms=2 * 60_000.0,
            )
        )
        db.commit()
        with pytest.raises(ApiError) as err:
            account_limits.check_training_minutes(db, evaluation.ws, limits)
    assert err.value.status_code == 429 and err.value.code == "training_minutes_limit_reached"
    usage = {u["key"]: u for u in _overview(evaluation)["usage"]}
    assert usage["training_minutes"]["current"] == 11


def test_agency_clients_are_capped_by_the_evaluation(evaluation: World, monkeypatch) -> None:
    _settings_env(
        monkeypatch, PYCARET_PLAN_LIMITS=json.dumps({"evaluation": {"max_agency_clients": 1}})
    )
    url = f"/api/v1/workspaces/{evaluation.ws}/clients"
    assert evaluation.client.post(url, json={"name": "A"}, headers=evaluation.h("admin")).status_code == 201
    r = evaluation.client.post(url, json={"name": "B"}, headers=evaluation.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "client_limit_reached"
    assert r.json()["params"]["max"] == 1


# ------------------------------------------------- features of later branches


def test_evaluation_has_every_feature_of_later_branches(evaluation: World) -> None:
    """Approvals, SSO/audit export, actions and forecasting are features, not plan tiers:
    the evaluation account has them, with volume caps only."""
    from pycaret_server import model_approvals
    from pycaret_server.billing import plans
    from pycaret_server.config import get_settings
    from pycaret_server.llm_eval import service as llm_eval

    lim = get_settings().plan_limits["evaluation"]
    assert lim.model_approvals is True and lim.agency is True
    assert lim.max_action_rules and lim.max_action_destinations and lim.max_forecast_series
    with _db() as db:
        assert model_approvals.plan_allows(db, evaluation.ws) is True
        plans.require_team_feature(db, evaluation.ws, "Single sign-on")  # no 402
        assert llm_eval.is_free(db, evaluation.ws) is True  # evaluation volume caps apply
    r = evaluation.client.put(
        f"/api/v1/workspaces/{evaluation.ws}/approval-settings",
        json={"required": True},
        headers=evaluation.h("wsadmin"),
    )
    assert r.status_code == 200, r.text
