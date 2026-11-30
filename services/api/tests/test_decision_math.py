"""Decision optimizer math: profit per outcome, best threshold, capacity, validation."""

from __future__ import annotations

import numpy as np
import pytest

from pycaret_server.runs import decision as dec
from pycaret_server.runs import impact as agg


def _scores(n=1000, n_pos=100, seed=0):
    rng = np.random.RandomState(seed)
    is_pos = np.zeros(n, dtype=bool)
    is_pos[:n_pos] = True
    score = np.where(is_pos, rng.beta(5, 2, n), rng.beta(2, 5, n))
    return is_pos, score


def _counts(is_pos, score):
    out = agg.threshold_counts(is_pos, score)
    out["rank"] = dec.rank_counts(is_pos, score)
    return out


def test_net_value_by_hand():
    v = dec.Values(cases=1000, value=100, act_cost=5, miss_cost=20, tn_value=1)
    # 80 caught (+95 each), 180 false alarms (-5), 20 missed (-20), 720 correct passes (+1).
    assert dec.net_value(v, 0.1, 0.8, 0.2) == pytest.approx(80 * 95 - 180 * 5 - 20 * 20 + 720)
    # Success rate scales only the benefit of a catch.
    v = dec.Values(cases=1000, value=100, act_cost=5, success=0.5)
    assert dec.net_value(v, 0.1, 1.0, 0.0) == pytest.approx(100 * (50 - 5))
    # Do nothing: misses and correct passes only.
    v = dec.Values(cases=1000, miss_cost=20, tn_value=1)
    assert dec.net_value(v, 0.1, 0.0, 0.0) == pytest.approx(-100 * 20 + 900)


def test_zero_values_price_everything_at_zero():
    is_pos, score = _scores()
    best = dec.recommend(_counts(is_pos, score), dec.Values(cases=1000))
    assert best["net"] == 0
    assert best["threshold"] == 0.0  # tie: the lower threshold (acts on more) is kept


def test_best_threshold_beats_nothing_and_everyone():
    is_pos, score = _scores()
    v = dec.Values(cases=10_000, value=100, act_cost=10, miss_cost=0)
    c = _counts(is_pos, score)
    best = dec.recommend(c, v)
    p = 0.1
    assert best["net"] > dec.net_value(v, p, 0.0, 0.0)
    assert best["net"] > dec.net_value(v, p, 1.0, 1.0)
    # No candidate does better.
    for t, tp, fp in dec.candidates(c):
        pt = dec._point(v, c["n_pos"], c["n_neg"], t, tp, fp)
        assert pt["net"] <= best["net"] + 1e-6


def test_capacity_caps_how_many_cases_are_acted_on():
    is_pos, score = _scores()
    c = _counts(is_pos, score)
    free = dec.Values(cases=1000, value=100, act_cost=5)
    capped = dec.Values(cases=1000, value=100, act_cost=5, capacity=50)
    a, b = dec.recommend(c, free), dec.recommend(c, capped)
    assert a["contacts"] > 50  # unconstrained acts on more than the limit
    assert b["contacts"] <= 50 + 1e-9
    assert b["threshold"] > a["threshold"]
    assert b["net"] <= a["net"]
    # The cap is used, not wasted: the top-5% step is on the table.
    assert b["contacts"] > 40


def test_capacity_smaller_than_any_candidate_means_act_on_nobody():
    # An over-confident model scores everyone 1.0: every cut-off acts on all cases.
    is_pos, _ = _scores()
    c = _counts(is_pos, np.ones(len(is_pos)))
    b = dec.recommend(c, dec.Values(cases=1000, value=100, capacity=50))
    assert b["threshold"] == dec.NOBODY and b["contacts"] == 0
    # With scores that spread, a tiny capacity is met by a high cut-off acting on no one.
    is_pos, score = _scores()
    b = dec.recommend(_counts(is_pos, score), dec.Values(cases=1_000_000, value=100, capacity=1))
    assert b["contacts"] == 0


def test_rank_counts_are_exact_at_their_threshold():
    is_pos, score = _scores()
    r = dec.rank_counts(is_pos, score)
    assert r["pct"][0] == 1 and r["pct"][-1] == 100
    for t, tp, fp in zip(r["thresholds"], r["tp"], r["fp"], strict=True):
        assert dec.counts_at(is_pos, score, t) == (tp, fp)
    # Top 5% of 1000 rows: about 50 rows.
    k = r["pct"].index(5)
    assert 50 <= r["tp"][k] + r["fp"][k] <= 52


def test_rank_counts_with_ties_and_tiny_input():
    is_pos = np.array([True, False, False, True])
    r = dec.rank_counts(is_pos, np.array([0.5, 0.5, 0.5, 0.5]))
    assert r["thresholds"] == [0.5] and r["tp"] == [2] and r["fp"] == [2]
    assert dec.rank_counts(np.array([], dtype=bool), np.array([]))["pct"] == []


def test_summarize_in_people_and_plain_numbers():
    is_pos, score = _scores()
    c = _counts(is_pos, score)
    v = dec.Values(cases=1000, value=100, act_cost=5, miss_cost=10, capacity=80)
    best = dec.recommend(c, v)
    tp, fp = dec.counts_at(is_pos, score, best["threshold"])
    s = dec.summarize(c["n_pos"], c["n_neg"], tp, fp, best["threshold"], v, best)
    assert s["net"] == pytest.approx(best["net"])
    assert sum(s["people"].values()) == pytest.approx(1000)
    assert s["of_100_contacted_real"] == pytest.approx(100 * tp / (tp + fp))
    assert s["nothing"] == pytest.approx(-100 * 10)
    assert s["everyone_fits_capacity"] is False
    assert s["recommended"]["threshold"] == best["threshold"]


def test_clean_values_validation():
    v = dec.clean_values({"cases": 200, "value": 50, "success_pct": 40, "capacity": 0})
    assert v.success == 0.4 and v.capacity is None and v.tn_value == 0
    for bad in (
        {"cases": 0},
        {"cases": -1},
        {"cases": 5, "value": -1},
        {"cases": 5, "value": "x"},
        {"cases": 5, "value": float("inf")},
        {"cases": 5, "success_pct": 101},
        {"cases": 5, "act_cost": True},
        {"cases": 5, "value": 1e13},
    ):
        with pytest.raises(ValueError):
            dec.clean_values(bad)
