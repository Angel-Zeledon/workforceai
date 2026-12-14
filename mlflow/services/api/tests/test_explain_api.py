"""Explanations: ``explain`` on predict, POST /deployments/{id}/explain, daily cap, production sampling."""

from __future__ import annotations

import json

import pytest
from _monitor_kit import (
    base_cfg,
    make_deployment,
    mixed_rows,
    predict,
    predict_ok,
    put_monitor,
    set_auth_mode,
    train,
)
from _project_world import World, client, make_world  # noqa: F401
from sqlalchemy import select

SLUG = "mon-dep"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return train(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _explain_url(dep: str) -> str:
    return f"/api/v1/deployments/{dep}/explain"


def _post_explain(w: World, dep: str, body: dict, who: str = "admin"):
    return w.client.post(_explain_url(dep), json=body, headers=w.h(who))


def _additive(e: dict, tol: float = 1e-6) -> None:
    total = e["base_value"] + sum(c["contribution"] for c in e["contributions"])
    assert abs(total - e["value"]) < tol, (total, e["value"])


# ----------------------------------------------------------------- on predict


def test_predict_with_explain_returns_additive_explanations(world: World) -> None:
    make_deployment(world, SLUG)
    rows = mixed_rows(1, 2)
    body = predict_ok(world, SLUG, rows, explain=True)
    assert len(body["predictions"]) == 3
    for p in body["predictions"]:
        e = p["explanation"]
        assert e["method"] == "kernel" and e["exact"] is True
        assert e["class"] == p["prediction"]
        feats = [c["feature"] for c in e["contributions"]]
        assert sorted(feats) == ["age", "debt", "income", "region"]
        assert all({"feature", "value", "contribution"} <= set(c) for c in e["contributions"])
        _additive(e)
        assert abs(e["value"] - p["probabilities"][e["class"]]) < 1e-3
        assert abs(e["additivity_gap"]) < 1e-6
    # Income and debt decide the answer, not the noise inputs.
    top = {c["feature"] for c in body["predictions"][0]["explanation"]["contributions"][:2]}
    assert top == {"income", "debt"}
    info = body["explanation_info"]
    assert info["rows_explained"] == 3 and info["rows"] == 3 and info["truncated"] is False
    assert info["method"] == "kernel" and info["max_rows"] == 10 and info["background_rows"] == 30
    assert "explanation_error" not in body
    plain = predict_ok(world, SLUG, rows)
    assert "explanation_info" not in plain
    assert all("explanation" not in p for p in plain["predictions"])


def test_explain_flag_forms_class_and_truncation(world: World) -> None:
    from pycaret_server.config import get_settings

    make_deployment(world, SLUG)
    rows = mixed_rows(1, 1)
    q = predict_ok(world, SLUG, rows, query="?explain=true")
    assert all("explanation" in p for p in q["predictions"])
    s = predict_ok(world, SLUG, rows, explain="true")
    assert all("explanation" in p for p in s["predictions"])
    off = predict_ok(world, SLUG, rows, explain=False, query="?explain=no")
    assert "explanation_info" not in off
    cls = predict_ok(world, SLUG, rows, explain=True, explain_class="no")
    for p in cls["predictions"]:
        assert p["explanation"]["class"] == "no"
        assert abs(p["explanation"]["value"] - p["probabilities"]["no"]) < 1e-3
    bad = predict_ok(world, SLUG, rows, explain=True, explain_class="maybe")
    assert bad["explanation_error"]["code"] == "explain_bad_class"
    assert all("explanation" not in p for p in bad["predictions"])

    get_settings().explain_max_rows = 2
    body = predict_ok(world, SLUG, mixed_rows(2, 2), explain=True)
    info = body["explanation_info"]
    assert info["rows_explained"] == 2 and info["rows"] == 4 and info["truncated"] is True
    assert info["max_rows"] == 2
    got = ["explanation" in p for p in body["predictions"]]
    assert got == [True, True, False, False]


def test_public_deployment_answers_strangers_without_explanations(world: World) -> None:
    from pycaret_server.db import PredictionLog

    dep = make_deployment(world, SLUG, auth_mode="public")
    rows = mixed_rows(1, 1)
    r = predict(world, SLUG, rows, who=None, explain=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["predictions"]) == 2
    assert all(p["prediction"] in ("yes", "no") and "explanation" not in p for p in body["predictions"])
    assert body["explanation_error"]["code"] == "explain_not_for_public"
    assert "explanation_info" not in body
    with _session() as db:
        assert db.query(PredictionLog).count() == 0
    # A member of the workspace still gets the explanation on the same public endpoint.
    member = predict_ok(world, SLUG, rows, explain=True)
    assert all("explanation" in p for p in member["predictions"])
    set_auth_mode(dep, "workspace")
    assert predict(world, SLUG, rows, who=None, explain=True).status_code == 401


def test_explanation_is_not_stored_in_the_prediction_log(world: World) -> None:
    from pycaret_server.db import PredictionExplanation, PredictionLog

    make_deployment(world, SLUG)
    predict_ok(world, SLUG, mixed_rows(1, 1), explain=True)
    with _session() as db:
        (log,) = db.scalars(select(PredictionLog)).all()
        stored = json.dumps([log.request_sample, log.response_sample, log.meta])
        assert "explanation" not in stored and "contribution" not in stored
        assert log.n_rows == 2 and log.response_sample[0]["prediction"] in ("yes", "no")
        assert db.query(PredictionExplanation).count() == 0


# ------------------------------------------------------------------ daily cap


def test_claim_explained_rows_counts_per_day(client, monkeypatch) -> None:  # noqa: F811
    from pycaret_server.billing import account_limits as AL
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits
    from pycaret_server.errors import ApiError

    assert DEFAULT_PLAN_LIMITS["evaluation"]["max_explained_rows_per_day"] == 2000
    assert PlanLimits().max_explained_rows_per_day is None
    with pytest.raises(ValueError):
        PlanLimits(max_explained_rows_per_day=-1)
    w = make_world(client)
    with _session() as db:
        # Self-hosted (no billing): never limited.
        assert AL.claim_explained_rows(db, w.ws, 10**6) is True
    monkeypatch.setattr(
        "pycaret_server.billing.plans._workspace_limits",
        lambda db, ws: ("evaluation", PlanLimits(max_explained_rows_per_day=3)),
    )
    with _session() as db:
        assert AL.claim_explained_rows(db, w.ws, 0) is True
        assert AL.claim_explained_rows(db, w.ws, 2) is True
        db.commit()
        assert AL.claim_explained_rows(db, w.ws, 2) is False  # 2 + 2 > 3
        assert AL.claim_explained_rows(db, w.ws, 4) is False
        assert AL.claim_explained_rows(db, w.ws, 1) is True
        db.commit()
        with pytest.raises(ApiError) as exc:
            AL.require_explained_rows(db, w.ws, 1)
        assert exc.value.status_code == 429 and exc.value.code == "explain_daily_limit"


def test_daily_cap_blocks_explanations_but_not_predictions(world: World, monkeypatch) -> None:
    from pycaret_server.config import PlanLimits
    from pycaret_server.db import UserDailyUsage

    dep = make_deployment(world, SLUG)
    monkeypatch.setattr(
        "pycaret_server.billing.plans._workspace_limits",
        lambda db, ws: ("evaluation", PlanLimits(max_explained_rows_per_day=3)),
    )
    two = mixed_rows(1, 1)
    first = predict_ok(world, SLUG, two, explain=True)
    assert all("explanation" in p for p in first["predictions"])
    second = predict_ok(world, SLUG, two, explain=True)  # would be the 4th row of 3
    assert second["explanation_error"]["code"] == "explain_daily_limit"
    assert [p["prediction"] for p in second["predictions"]] == [
        p["prediction"] for p in first["predictions"]
    ]
    assert all("explanation" not in p for p in second["predictions"])
    third = predict_ok(world, SLUG, two[:1], explain=True)  # the 3rd row still fits
    assert "explanation" in third["predictions"][0]
    fourth = predict_ok(world, SLUG, two[:1], explain=True)
    assert fourth["explanation_error"]["code"] == "explain_daily_limit"
    r = _post_explain(world, dep, {"rows": two[:1]})
    assert r.status_code == 429 and r.json()["code"] == "explain_daily_limit"
    with _session() as db:
        ledger = db.scalars(
            select(UserDailyUsage).where(UserDailyUsage.bucket == "explain:evaluation")
        ).all()
        assert [u.used for u in ledger] == [3]


def test_patched_claim_gives_the_limit_codes(world: World, monkeypatch) -> None:
    dep = make_deployment(world, SLUG)
    monkeypatch.setattr(
        "pycaret_server.billing.account_limits.claim_explained_rows", lambda db, ws, n: False
    )
    body = predict_ok(world, SLUG, mixed_rows(1, 0), explain=True)
    assert body["explanation_error"]["code"] == "explain_daily_limit"
    assert body["predictions"][0]["prediction"] == "yes"
    r = _post_explain(world, dep, {"rows": mixed_rows(1, 0)})
    assert r.status_code == 429 and r.json()["code"] == "explain_daily_limit"


# ------------------------------------------------------------ POST /explain


def test_explain_route_explains_rows_and_logs_nothing(world: World) -> None:
    from pycaret_server.db import Deployment, PredictionLog

    dep = make_deployment(world, SLUG)
    rows = mixed_rows(1, 1)
    r = _post_explain(world, dep, {"rows": rows, "method": "kernel"}, "viewer")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["task"] == "classification" and sorted(body["features"]) == ["age", "debt", "income", "region"]
    first, second = body["explanations"]
    assert first["class"] == "yes" and second["class"] == "no"
    assert (first["index"], second["index"]) == (0, 1)
    for e in body["explanations"]:
        assert e["method"] == "kernel" and "_raw" not in e
        _additive(e)
    r = _post_explain(world, dep, {"rows": rows, "class": "yes", "top": 2})
    for e in r.json()["explanations"]:
        assert e["class"] == "yes" and len(e["contributions"]) == 3
        assert e["contributions"][-1]["feature"] == "(other)" and e["contributions"][-1]["features"] == 2
        _additive(e)
    # Unknown keys are dropped, missing inputs take a typical value.
    r = _post_explain(world, dep, {"rows": [{"income": 90, "zzz": 1}]})
    assert r.status_code == 200 and len(r.json()["explanations"]) == 1
    with _session() as db:
        assert db.query(PredictionLog).count() == 0
        assert db.get(Deployment, dep).inference_count == 0


def test_explain_route_refuses_bad_requests_and_strangers(world: World) -> None:
    from pycaret_server.config import get_settings

    dep = make_deployment(world, SLUG)
    one = mixed_rows(1, 0)

    def code(body, who="admin", status=422):
        r = _post_explain(world, dep, body, who)
        assert r.status_code == status, (body, r.status_code, r.text)
        return r.json()["code"]

    assert code({}) == "explain_rows_required"
    assert code({"rows": []}) == "explain_rows_required"
    assert code({"rows": "x"}) == "explain_rows_required"
    assert code({"rows": [1]}) == "explain_rows_required"
    assert code({"rows": one, "class": "maybe"}) == "explain_bad_class"
    assert code({"rows": one, "method": "magic"}) == "explain_bad_method"
    assert code({"rows": mixed_rows(11, 0)}) == "explain_too_many_rows"
    get_settings().explain_max_rows = 3
    r = _post_explain(world, dep, {"rows": mixed_rows(4, 0)})
    assert r.status_code == 422 and r.json()["code"] == "explain_too_many_rows"
    assert r.json()["params"]["max"] == 3
    assert _post_explain(world, dep, {"rows": mixed_rows(3, 0)}).status_code == 200
    for who in ("outsider",):
        assert _post_explain(world, dep, {"rows": one}, who).status_code == 403
    assert world.client.post(_explain_url(dep), json={"rows": one}).status_code == 401
    r = world.client.post(_explain_url("nope"), json={"rows": one}, headers=world.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "deployment_not_found"


def test_explain_route_is_rate_limited_per_user(world: World) -> None:
    from pycaret_server.config import get_settings

    dep = make_deployment(world, SLUG)
    s = get_settings()
    s.rate_limit_explain = 1
    assert s.rate_limit_explain_demo < 60
    one = mixed_rows(1, 0)
    assert _post_explain(world, dep, {"rows": one}).status_code == 200
    assert _post_explain(world, dep, {"rows": one}).status_code == 429
    assert _post_explain(world, dep, {"rows": one}, "viewer").status_code == 200


# ----------------------------------------------------------- production sample


def test_chosen_is_deterministic_and_proportional() -> None:
    from pycaret_server.xai.service import chosen

    ids = [f"req-{i}:{i % 50}" for i in range(5000)]
    assert [chosen(i, 0.2) for i in ids] == [chosen(i, 0.2) for i in ids]
    share = sum(chosen(i, 0.2) for i in ids) / len(ids)
    assert abs(share - 0.2) < 0.02, share
    low = sum(chosen(i, 0.05) for i in ids) / len(ids)
    assert abs(low - 0.05) < 0.02, low
    assert all(chosen(i, 0.2) for i in ids if chosen(i, 0.05))  # a higher rate keeps the same rows
    assert not any(chosen(i, 0.0) for i in ids[:200]) and not any(chosen(i, -1) for i in ids[:200])


def test_run_sample_stores_explanations_within_the_day_cap(world: World) -> None:
    from pycaret_server.db import PredictionExplanation
    from pycaret_server.xai import service as XS

    dep = make_deployment(world, SLUG)
    c = world.client
    assert put_monitor(world, dep, base_cfg(explain_sample_rate=0.2, explain_max_per_day=4)).status_code == 200
    picked = [(f"pid-{i}", row) for i, row in enumerate(mixed_rows(3, 3))]
    with _session() as db:
        assert XS.run_sample(dep, picked, 4, db=db) == 4
        assert XS.run_sample(dep, picked, 4, db=db) == 0  # today's room is used up
        assert XS.run_sample("no-such-deployment", picked, 4, db=db) == 0
        rows = db.scalars(select(PredictionExplanation).order_by(PredictionExplanation.prediction_id)).all()
    assert [r.prediction_id for r in rows] == ["pid-0", "pid-1", "pid-2", "pid-3"]
    for r in rows:
        assert r.method == "kernel" and r.explained_class in ("yes", "no")
        assert sorted(r.contributions) == ["age", "debt", "income", "region"]
        assert abs(r.base_value + sum(r.contributions.values()) - r.value) < 1e-5

    body = c.get(f"/api/v1/deployments/{dep}/explanations", headers=world.h("viewer")).json()
    assert len(body["items"]) == 4
    assert {i["prediction_id"] for i in body["items"]} == {"pid-0", "pid-1", "pid-2", "pid-3"}
    item = body["items"][0]
    assert {"id", "method", "class", "base_value", "value", "contributions", "created_at"} <= set(item)
    mean = body["mean_abs"]
    assert [m["mean_abs"] for m in mean] == sorted((m["mean_abs"] for m in mean), reverse=True)
    assert {mean[0]["feature"], mean[1]["feature"]} == {"income", "debt"}
    two = c.get(f"/api/v1/deployments/{dep}/explanations?limit=2", headers=world.h("viewer")).json()
    assert len(two["items"]) == 2
    assert c.get(f"/api/v1/deployments/{dep}/explanations?limit=0", headers=world.h("viewer")).status_code == 422
    assert c.get(f"/api/v1/deployments/{dep}/explanations", headers=world.h("outsider")).status_code == 403
    assert c.get(f"/api/v1/deployments/{dep}/explanations").status_code == 401


def test_run_sample_skips_unusable_rows_and_a_spent_budget(world: World, monkeypatch) -> None:
    from pycaret_server.db import PredictionExplanation
    from pycaret_server.xai import service as XS

    dep = make_deployment(world, SLUG)
    with _session() as db:
        assert XS.run_sample(dep, [("a", "not-a-row"), ("b", {"income": "lots"})], 5, db=db) == 0
        assert XS.run_sample(dep, [("a", mixed_rows(1, 0)[0])], 0, db=db) == 0
        monkeypatch.setattr("pycaret_server.billing.account_limits.claim_explained_rows", lambda *a: False)
        assert XS.run_sample(dep, [("a", mixed_rows(1, 0)[0])], 5, db=db) == 0
        assert db.query(PredictionExplanation).count() == 0


def test_maybe_sample_queues_the_chosen_rows(world: World, monkeypatch) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.xai import service as XS

    dep = make_deployment(world, SLUG)
    queued: list[tuple] = []

    class FakeExecutor:
        def submit(self, fn, *args):
            queued.append(args)

    monkeypatch.setattr(XS, "_get_executor", lambda: FakeExecutor())
    monkeypatch.setattr(XS, "_pending", 0)
    rows = [mixed_rows(1, 0)[0]] * 50
    ids = [f"cust-{i}" if i < 10 else None for i in range(50)]

    def sample() -> int:
        with _session() as db:
            return XS.maybe_sample(db, db.get(Deployment, dep), "req-1", rows, ids)

    assert sample() == 0  # no settings saved yet
    assert put_monitor(world, dep, base_cfg(enabled=False, explain_sample_rate=0.2)).status_code == 200
    assert sample() == 0  # monitoring switched off
    assert put_monitor(world, dep, base_cfg(explain_sample_rate=0.0)).status_code == 200
    assert sample() == 0  # nothing sampled at rate 0
    assert put_monitor(world, dep, base_cfg(explain_sample_rate=0.2, explain_max_per_day=50)).status_code == 200
    expected = [
        (ids[i] if ids[i] is not None else f"req-1:{i}")
        for i in range(50)
        if XS.chosen(f"req-1:{i}", 0.2)
    ]
    assert expected
    assert sample() == len(expected)
    (args,) = queued
    assert args[0] == dep and args[2] == 50
    assert [pid for pid, _ in args[1]] == expected
    assert sample() == len(expected) and len(queued) == 2


def test_new_settings_have_the_documented_defaults(client) -> None:  # noqa: F811
    from pycaret_server.config import get_settings

    s = get_settings()
    assert (s.explain_max_rows, s.explain_background_rows, s.explain_top_features) == (10, 30, 20)
    assert s.rate_limit_explain == 60 and s.rate_limit_explain_demo < s.rate_limit_explain
    assert s.rate_limit_rai == 20 and s.rate_limit_rai_demo < s.rate_limit_rai
    assert s.rate_limit_rai_window_seconds == 60
    assert s.rate_limit_monitor_run == 6 and s.ground_truth_max_per_call == 5000
