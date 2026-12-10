"""AutoML daily budget of evaluation accounts, small-data sampling and class-aware sampling."""

from __future__ import annotations

import json

import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.automl import search
from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits, Settings
from pycaret_server.errors import ApiError


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def hosted(world: World, monkeypatch) -> World:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_LEGACY_PLANS", "true")
    monkeypatch.setenv("PYCARET_ONVO_SECRET_KEY", "onvo_test_secret_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PUBLISHABLE_KEY", "onvo_test_publishable_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PRICE_ID_PRO", "cmpricepro0001")
    get_settings.cache_clear()
    return world


def _limits(monkeypatch, **limits) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PLAN_LIMITS", json.dumps({"free": limits}))
    get_settings.cache_clear()


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


# --------------------------------------------------------------- defaults


def test_evaluation_defaults_match_the_owner_decision() -> None:
    lim = PlanLimits(**DEFAULT_PLAN_LIMITS["evaluation"])
    assert lim.max_automl_models == 30 and lim.max_automl_minutes == 60
    assert lim.max_automl_runs_per_day == 5 and lim.max_automl_minutes_per_day == 120


def test_full_data_threshold_setting_and_alias(monkeypatch) -> None:
    assert Settings().automl_full_data_below_rows == 10_000
    monkeypatch.setenv("PYCARET_AUTOML_FULL_DATA_BELOW_ROWS", "2500")
    assert Settings().automl_full_data_below_rows == 2500


# ----------------------------------------------------------- daily budget


def test_daily_runs_cap(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.account_limits import claim_automl_day

    _limits(monkeypatch, max_automl_runs_per_day=2)
    user = hosted.ids["editor"]
    with _db() as db:
        for _ in range(2):
            claim_automl_day(db, hosted.ws, user, 10)
        with pytest.raises(ApiError) as err:
            claim_automl_day(db, hosted.ws, user, 10)
    assert err.value.code == "automl_daily_runs_reached"
    assert err.value.status_code == 429


def test_daily_minutes_cap_and_usage(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.account_limits import automl_used_today, claim_automl_day

    _limits(monkeypatch, max_automl_minutes_per_day=100)
    user = hosted.ids["editor"]
    with _db() as db:
        claim_automl_day(db, hosted.ws, user, 60)
        assert automl_used_today(db, hosted.ws)[1] == 60
        with pytest.raises(ApiError) as err:
            claim_automl_day(db, hosted.ws, user, 60)
    assert err.value.code == "automl_daily_minutes_reached"


def test_daily_budget_is_shared_by_the_whole_workspace(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.account_limits import automl_used_today, claim_automl_day

    _limits(monkeypatch, max_automl_runs_per_day=2)
    with _db() as db:
        claim_automl_day(db, hosted.ws, hosted.ids["editor"], 10)
        claim_automl_day(db, hosted.ws, hosted.ids["owner"], 10)
        assert automl_used_today(db, hosted.ws)[0] == 2
        with pytest.raises(ApiError) as err:
            claim_automl_day(db, hosted.ws, hosted.ids["wsadmin"], 10)
    assert err.value.code == "automl_daily_runs_reached"


def test_no_daily_cap_when_billing_is_off(world: World) -> None:
    from pycaret_server.billing.account_limits import claim_automl_day

    with _db() as db:
        for _ in range(20):
            claim_automl_day(db, world.ws, world.ids["editor"], 1000)


# --------------------------------------------------------------- sampling


def _frame(counts: dict[str, int]) -> pd.DataFrame:
    rows = [{"x": i, "y": label} for label, n in counts.items() for i in range(n)]
    return pd.DataFrame(rows)


def test_small_data_is_never_sampled() -> None:
    df = _frame({"a": 3000, "b": 3000})
    out = search.sample_rows(df, "y", "classification", 0.32, min_rows=1000, full_below=10_000)
    assert len(out) == len(df)


def test_large_data_is_sampled_and_stratified() -> None:
    df = _frame({"a": 9000, "b": 3000})
    out = search.sample_rows(df, "y", "classification", 0.32, min_rows=1000, full_below=10_000)
    assert 0.3 * len(df) < len(out) < 0.36 * len(df)
    share = (out["y"] == "b").mean()
    assert abs(share - 0.25) < 0.02


def test_rare_classes_are_kept_whole_and_min_per_class_holds() -> None:
    df = _frame({"a": 20_000, "b": 400, "rare": 30})
    out = search.sample_rows(
        df, "y", "classification", 0.1, min_rows=1000, full_below=1000, min_per_class=50
    )
    counts = out["y"].value_counts()
    assert counts["rare"] == 30
    assert counts["b"] >= 50
    assert len(out) < len(df)


def test_sampling_is_reproducible() -> None:
    df = _frame({"a": 9000, "b": 3000})
    kw = dict(min_rows=1000, full_below=0, seed=3)
    a = search.sample_rows(df, "y", "classification", 0.32, **kw)
    b = search.sample_rows(df, "y", "classification", 0.32, **kw)
    assert a.equals(b)


def test_trial_record_reports_no_sample_when_all_rows_were_used() -> None:
    payload = {"automl": {"mode": "autopilot", "sample": 0.32}, "_automl_rows": [500, 500]}
    assert search.record(payload)["sample"] is None
    payload["_automl_rows"] = [320, 1000]
    assert search.record(payload)["sample"] == 0.32
