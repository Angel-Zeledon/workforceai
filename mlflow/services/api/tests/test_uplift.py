"""Uplift: curve math by hand, then the API on a synthetic experiment and its refusals."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.uplift import engine as E


def test_qini_by_hand():
    # 8 people ranked by predicted uplift; treated = T, control = C.
    t = np.array([True, False, True, False, True, False, True, False])
    y = np.array([1.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 1.0])
    up = np.arange(8, 0, -1, dtype=float)
    c = E.curves(up, t, y, 5)  # fractions 0, .25, .5, .75, 1
    # top 2: treated 1 (y=1), control 1 (y=0): qini = 1 - 0 * 1 = 1
    # top 4: treated 2 (y=2), control 2 (y=0): 2
    # top 6: treated 3 (y=2), control 3 (y=1): 2 - 1 * 1 = 1
    # all 8: treated 4 (y=2), control 4 (y=2): 0
    assert list(c["fraction"]) == [0, 0.25, 0.5, 0.75, 1]
    assert list(c["qini"]) == [0, 1, 2, 1, 0]
    assert list(c["random"]) == [0, 0, 0, 0, 0]
    assert list(c["uplift"]) == pytest.approx([0, 2, 4, 2, 0])
    # area between the curve and the random line: trapezoids .25 * (0+1)/2 + ... = 0.25*(0.5+1.5+1.5+0.5) = 1; per person 1/8
    assert E.qini_coefficient(c, 8) == pytest.approx(1 / 8)


def test_diff_in_means_and_deciles_by_hand():
    t = np.array([True] * 50 + [False] * 50)
    y = np.array([1.0] * 30 + [0.0] * 20 + [1.0] * 10 + [0.0] * 40)
    d = E.diff_in_means(t, y)
    assert d["effect"] == pytest.approx(0.6 - 0.2)
    assert d["se"] == pytest.approx(np.sqrt(0.6 * 0.4 * 50 / 49 / 50 + 0.2 * 0.8 * 50 / 49 / 50))
    rows = E.deciles(np.linspace(1, 0, 100), t, y)
    assert len(rows) == 10 and sum(r["n"] for r in rows) == 100
    assert rows[0]["observed_uplift"] is None  # only 10 per arm in a decile: not enough to report


def test_economics_prefers_contacting_only_who_pays():
    rng = np.random.RandomState(0)
    n = 4000
    x = rng.rand(n)
    t = rng.rand(n) < 0.5
    y = (rng.rand(n) < 0.1 + 0.4 * t * (x > 0.7)).astype(float)
    e = E.economics(x, t, y, value=10.0, cost=1.0)
    assert 0.1 < e["best_fraction"] < 0.6
    assert e["best_profit_per_1000"] > e["contact_all_profit_per_1000"]


def _fifty_fifty():
    """1000 people, 50/50 test: 6 % buy when treated, 3 % in control (+30 extra purchases)."""
    t = np.array([True] * 500 + [False] * 500)
    y = np.zeros(1000)
    y[:30] = 1.0  # treated buyers
    y[500:515] = 1.0  # control buyers
    return np.zeros(1000), t, y


def test_profit_of_a_50_50_test_is_not_halved():
    # 30 extra purchases * 40 EUR - 1000 contacts * 1 EUR = +200 (the old math said -400)
    up, t, y = _fifty_fifty()
    e = E.economics(up, t, y, value=40.0, cost=1.0)
    assert e["contact_all_profit_per_1000"] == pytest.approx(200.0)
    assert e["best_profit_per_1000"] >= 200.0


def test_discount_cost_is_paid_to_those_who_would_have_bought_anyway():
    up, t, y = _fifty_fifty()
    # 10 EUR discount redeemed by every treated buyer (6 % of 1000 = 60): 1200 - 600 = +600
    e = E.economics(up, t, y, value=40.0, cost=0.0, redemption_cost=10.0)
    assert e["contact_all_profit_per_1000"] == pytest.approx(600.0)
    # with a 15 EUR margin per extra purchase the same campaign loses money: 450 - 600
    e = E.economics(up, t, y, value=15.0, cost=0.0, redemption_cost=10.0)
    assert e["contact_all_profit_per_1000"] == pytest.approx(-150.0)
    assert e["best_profit_per_1000"] >= e["contact_all_profit_per_1000"]


def test_profit_has_an_interval_that_matches_the_standard_error():
    up, t, y = _fifty_fifty()
    e = E.economics(up, t, y, value=40.0, cost=1.0)
    se = E.diff_in_means(t, y)["se"]
    half = 1.96 * se * 1000  # extra purchases, interval half-width
    lo, hi = e["contact_all_interval"]["profit_low"], e["contact_all_interval"]["profit_high"]
    assert lo == pytest.approx(200.0 - 40.0 * half)
    assert hi == pytest.approx(200.0 + 40.0 * half)
    assert lo < 0 < hi  # +30 +/- ~25 purchases: the profit is not proven


def test_power_reports_minimum_detectable_effect_and_rows_needed():
    _, t, y = _fifty_fifty()
    pw = E.power(t, y)
    se = E.diff_in_means(t, y)["se"]
    assert pw["mde"] == pytest.approx(2.8 * se)
    # rows needed keep the 50/50 ratio and shrink the standard error to effect / 2.8
    assert pw["needed_control"] == pw["needed_treated"] and pw["needed_control"] > 500


# ---------------------------------------------------------------- API


def _frame(n: int = 3000, seed: int = 1) -> pd.DataFrame:
    rng = np.random.RandomState(seed)
    x1, x2 = rng.normal(size=n), rng.normal(size=n)
    seg = rng.choice(["a", "b", "c"], n)
    t = rng.rand(n) < 0.5
    p = 0.12 + 0.30 * (t & (x1 > 0.3)) - 0.08 * (t & (x2 > 1.0))
    y = np.where(rng.rand(n) < p, "yes", "no")
    return pd.DataFrame(
        {"x1": x1, "x2": x2, "seg": seg, "discount": np.where(t, "yes", "no"), "bought": y}
    )


def _setup(w: World, df: pd.DataFrame, task: str = "classification") -> None:
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": task,
            "target": "bought",
            "setup_params": {"fold": 5, "train_size": 0.7, "session_id": 1},
            "data_inline": df.to_dict(orient="records"),
            "data_inline_rows": len(df),
        }
        db.commit()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _url(w: World) -> str:
    return f"/api/v1/runs/{w.run}/uplift"


def _post(w: World, body: dict, who: str = "editor"):
    return w.client.post(_url(w), json=body, headers=w.h(who))


def test_options_list_two_valued_columns(world: World) -> None:
    _setup(world, _frame())
    r = world.client.get(_url(world), headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert [c["column"] for c in j["candidates"]] == ["discount"]
    assert j["candidates"][0]["suggested_treated"] == "yes"
    assert j["classes"] == ["no", "yes"] and j["limits"]["min_group_rows"] == 100


@pytest.mark.parametrize("method", ["t_learner", "s_learner"])
def test_finds_who_the_discount_helps(world: World, method: str) -> None:
    _setup(world, _frame())
    r = _post(world, {"treatment": "discount", "positive_class": "yes", "method": method,
                      "value_per_outcome": 20, "cost_per_contact": 2})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["treatment"]["treated_value"] == "yes" and b["rows_used"] == 3000
    assert b["balance"]["verdict"] == "ok"
    ate = b["average_effect"]
    assert 0.0 < ate["effect"] < 0.2 and ate["significant"] is True
    # the people the model puts first really respond more than the average person
    assert b["targeting"]["observed_uplift"] > ate["effect"] + 0.08
    assert b["verdict"] in ("clear", "weak") and b["qini_coefficient"] > 0
    dec = b["deciles"]
    assert dec[0]["predicted_uplift"] > dec[-1]["predicted_uplift"]
    assert len(b["curves"]["qini"]) == 21 and b["curves"]["qini"][0] == 0
    assert b["targeting"]["selected"] == 300 and len(b["targeting"]["rows"]) == 200
    assert b["economics"]["best_fraction"] < 1.0
    assert sum(b["segments"].values()) == pytest.approx(1.0, abs=0.01)


def test_numeric_outcome(world: World) -> None:
    df = _frame()
    df["bought"] = (df["bought"] == "yes").astype(float) * 30 + np.random.RandomState(2).normal(size=len(df))
    _setup(world, df, "regression")
    r = _post(world, {"treatment": "discount", "treated_value": "yes"})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"]["kind"] == "numeric"


def _code(r) -> str:
    assert r.status_code in (400, 422), r.text
    return r.json()["code"]


def test_refuses_without_an_experiment(world: World) -> None:
    df = _frame()
    _setup(world, df)
    assert _code(_post(world, {"treatment": "seg"})) == "uplift_treatment_not_two_groups"
    assert _code(_post(world, {"treatment": "nope"})) == "unknown_column_column"
    assert _code(_post(world, {"treatment": "bought"})) == "uplift_treatment_cannot_be_the_target"
    assert _code(_post(world, {"treatment": "discount", "treated_value": "maybe"})) == "uplift_unknown_treated_value"
    assert _code(_post(world, {"treatment": "discount", "positive_class": "x"})) == "uplift_unknown_class"
    assert _code(_post(world, {"treatment": "discount", "method": "s_learner", "model": "linear"})) == (
        "uplift_method_needs_another_model"
    )
    one = df.assign(discount="yes")  # nobody in control
    _setup(world, one)
    assert _code(_post(world, {"treatment": "discount"})) == "uplift_treatment_not_two_groups"


def test_refuses_small_or_lopsided_groups(world: World) -> None:
    df = _frame()
    _setup(world, df.assign(discount=np.where(np.arange(len(df)) < 60, "yes", "no")))
    assert _code(_post(world, {"treatment": "discount"})) == "uplift_group_too_small"
    df = _frame(6000)
    _setup(world, df.assign(discount=np.where(np.arange(len(df)) < 150, "yes", "no")))  # 2.5 %
    assert _code(_post(world, {"treatment": "discount"})) == "uplift_groups_unbalanced"
    rare = df.copy()
    rare["bought"] = np.where(rare["discount"] == "yes", np.where(np.arange(len(df)) % 100 == 0, "yes", "no"), "no")
    _setup(world, rare)
    assert _code(_post(world, {"treatment": "discount", "positive_class": "yes"})) == "uplift_outcome_too_rare"


def test_accepts_a_95_5_test_with_a_power_warning(world: World) -> None:
    df = _frame(4000)
    _setup(world, df.assign(discount=np.where(np.arange(len(df)) < 200, "yes", "no")))  # 5 % -> no warning
    r = _post(world, {"treatment": "discount", "positive_class": "yes"})
    assert r.status_code == 200, r.text
    assert "small_control_group" not in [w["kind"] for w in r.json()["warnings"]]
    _setup(world, df.assign(discount=np.where(np.arange(len(df)) < 160, "yes", "no")))  # 4 %
    r = _post(world, {"treatment": "discount", "positive_class": "yes", "value_per_outcome": 40,
                      "cost_per_contact": 1, "cost_per_redemption": 10})
    assert r.status_code == 200, r.text
    b = r.json()
    w = [x for x in b["warnings"] if x["kind"].startswith("small_control_group")]
    assert len(w) == 1 and w[0]["params"]["rows"] == 160 and w[0]["params"]["share_pct"] == 4.0
    assert b["average_effect"]["min_detectable_effect"] > 0
    assert b["economics"]["cost_per_redemption"] == 10
    iv = b["economics"]["best_interval"]
    if iv["profit_low"] is not None:  # None only when the interval cannot be computed
        assert iv["profit_low"] <= b["economics"]["best_profit_per_1000"]
    if iv["profit_high"] is not None:
        assert b["economics"]["best_profit_per_1000"] <= iv["profit_high"]


def test_refuses_when_treatment_is_not_random(world: World) -> None:
    df = _frame()
    df["discount"] = np.where(df["x1"] > 0, "yes", "no")  # decided by a column: not an experiment
    _setup(world, df)
    assert _code(_post(world, {"treatment": "discount"})) == "uplift_treatment_not_random"


def test_warns_when_treatment_is_somewhat_predictable(world: World) -> None:
    df = _frame()
    rng = np.random.RandomState(5)
    df["discount"] = np.where(rng.rand(len(df)) < 1 / (1 + np.exp(-1.0 * df["x2"])), "yes", "no")
    _setup(world, df)
    r = _post(world, {"treatment": "discount", "positive_class": "yes"})
    assert r.status_code == 200, r.text
    assert r.json()["balance"]["verdict"] in ("review", "risk")
    assert "treatment_not_random" in [w["kind"] for w in r.json()["warnings"]]


def test_permissions_and_rate_limit(world: World, monkeypatch) -> None:
    _setup(world, _frame(800))
    assert _post(world, {"treatment": "discount"}, who="viewer").status_code == 403
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_UPLIFT", "1")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    body = {"treatment": "discount", "positive_class": "yes"}
    codes = [_post(world, body).status_code for _ in range(3)]
    get_settings.cache_clear()
    assert codes[0] == 200 and 429 in codes


def test_one_fit_at_a_time_per_workspace(world: World) -> None:
    from pycaret_server.api import uplift as U

    _setup(world, _frame(800))
    U._busy.add("busy-ws")
    try:
        with pytest.raises(Exception) as e:
            U._enter("busy-ws")
        assert getattr(e.value, "code", None) == "uplift_busy"
    finally:
        U._busy.discard("busy-ws")
    from pycaret_server.runs.orchestrator import _run_workspace_id

    ws = str(_run_workspace_id(world.run))
    U._busy.add(ws)
    try:
        r = _post(world, {"treatment": "discount", "positive_class": "yes"})
        assert r.status_code == 429 and r.json()["code"] == "uplift_busy"
    finally:
        U._busy.discard(ws)
    assert _post(world, {"treatment": "discount", "positive_class": "yes"}).status_code == 200


def test_a_slow_fit_gets_a_coded_408_and_keeps_the_workspace_busy(world: World, monkeypatch) -> None:
    import threading

    from pycaret_server.api import uplift as U
    from pycaret_server.runs.orchestrator import _run_workspace_id

    _setup(world, _frame())
    gate = threading.Event()
    real = U.get_settings()

    class Quick:
        uplift_fit_seconds = 1

        def __getattr__(self, name):
            return getattr(real, name)

    monkeypatch.setattr(U, "get_settings", lambda: Quick())
    monkeypatch.setattr(U, "analyze", lambda *a, **k: gate.wait(20) and {})
    ws = str(_run_workspace_id(world.run) or world.run)
    try:
        r = _post(world, {"treatment": "discount", "positive_class": "yes"})
        assert r.status_code == 408 and r.json()["code"] == "uplift_time_budget", r.text
        # The fit is still running: a second request waits its turn instead of piling up.
        assert ws in U._busy
        again = _post(world, {"treatment": "discount", "positive_class": "yes"})
        assert again.status_code == 429 and again.json()["code"] == "uplift_busy"
    finally:
        gate.set()
    for _ in range(100):
        if ws not in U._busy:
            break
        threading.Event().wait(0.05)
    assert ws not in U._busy
