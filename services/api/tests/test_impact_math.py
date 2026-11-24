"""Impact aggregates, checked against counts worked out by hand."""

from __future__ import annotations

import numpy as np
import pytest

from pycaret_server.runs import impact as agg


def test_threshold_counts_by_hand():
    # Scores .9 .8 .4 .1 ; truth yes yes no yes -> 3 positives, 1 negative.
    c = agg.threshold_counts([1, 1, 0, 1], [0.9, 0.8, 0.4, 0.1])
    t = c["thresholds"]
    assert len(t) == agg.N_THRESHOLDS and t[0] == 0.0 and t[-1] == 1.0
    assert (c["n_pos"], c["n_neg"]) == (3, 1)
    at = lambda x: t.index(x)  # noqa: E731
    assert (c["tp"][at(0.0)], c["fp"][at(0.0)]) == (3, 1)  # act on everyone
    assert (c["tp"][at(0.1)], c["fp"][at(0.1)]) == (3, 1)  # 0.1 >= 0.1: inclusive
    assert (c["tp"][at(0.5)], c["fp"][at(0.5)]) == (2, 0)
    assert (c["tp"][at(0.85)], c["fp"][at(0.85)]) == (1, 0)
    assert (c["tp"][at(1.0)], c["fp"][at(1.0)]) == (0, 0)  # nobody


def test_threshold_counts_never_increase_and_clean_nan():
    rng = np.random.default_rng(1)
    s = rng.random(500)
    s[0] = np.nan
    c = agg.threshold_counts(rng.random(500) > 0.7, s)
    assert all(a >= b for a, b in zip(c["tp"], c["tp"][1:], strict=False))
    assert all(a >= b for a, b in zip(c["fp"], c["fp"][1:], strict=False))
    assert c["tp"][0] == c["n_pos"] and c["fp"][0] == c["n_neg"]


def test_threshold_counts_length_mismatch():
    with pytest.raises(ValueError):
        agg.threshold_counts([1, 0], [0.5])


def test_acted_counts():
    assert agg.acted_counts([1, 1, 0, 0], [1, 0, 1, 0]) == {"tp": 1, "fp": 1}


def test_error_sums_by_hand():
    # errors (pred - actual): +2, -3, 0, +1  -> over 2,1 ; under 3
    s = agg.error_sums([10, 10, 5, 4], [12, 7, 5, 5])
    assert s["n"] == 4
    assert s["sum_over"] == 3 and s["sum_over_sq"] == 5
    assert s["sum_under"] == 3 and s["sum_under_sq"] == 9
    assert (s["n_over"], s["n_under"]) == (2, 1)


def test_error_sums_skips_non_finite():
    assert agg.error_sums([1, np.nan], [2, 3])["n"] == 1


def test_sample_indices_bounded_and_stable():
    assert len(agg.sample_indices(10)) == 10
    a = agg.sample_indices(agg.MAX_ROWS + 5)
    assert len(a) == agg.MAX_ROWS and (a == agg.sample_indices(agg.MAX_ROWS + 5)).all()
