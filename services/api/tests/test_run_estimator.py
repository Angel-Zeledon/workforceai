from __future__ import annotations

from pycaret_server.runs.estimator import Sample, estimate


def _hist(c=0.001, n=6):
    # seconds = c * models * (rows*cols)**0.9
    return [
        Sample(r, 10, m, c * m * (r * 10) ** 0.9)
        for r, m in [(1000, 1), (5000, 2), (20000, 3), (2000, 5), (50000, 1), (8000, 4)][:n]
    ]


def test_history_basis_recovers_the_ratio():
    e = estimate(n_rows=10_000, n_cols=10, n_models=2, history=_hist())
    assert e.basis == "history" and e.n_samples == 6
    expected = 0.001 * 2 * (100_000) ** 0.9
    assert abs(e.expected - expected) / expected < 0.02
    assert e.low <= e.expected <= e.high


def test_no_history_uses_heuristic():
    e = estimate(n_rows=10_000, n_cols=10, n_models=3)
    assert e.basis == "heuristic" and e.n_samples == 0
    assert 0 < e.low < e.expected < e.high


def test_too_few_samples_fall_back():
    e = estimate(n_rows=1000, n_cols=5, history=_hist(n=2))
    assert e.basis == "heuristic" and e.n_samples == 2


def test_outlier_does_not_move_the_median():
    clean = estimate(n_rows=10_000, n_cols=10, n_models=2, history=_hist())
    dirty = estimate(
        n_rows=10_000,
        n_cols=10,
        n_models=2,
        history=[*_hist(), Sample(1000, 10, 1, 100_000.0), Sample(3000, 10, 1, 0.0001)],
    )
    assert abs(dirty.expected - clean.expected) / clean.expected < 0.1
    assert dirty.high / dirty.low >= clean.high / clean.low


def test_invalid_samples_ignored():
    bad = [Sample(0, 1, 1, 1.0), Sample(1, 1, 1, -1.0), Sample(1, 1, 0, 1.0)]
    assert estimate(n_rows=100, n_cols=3, history=bad).basis == "heuristic"


def test_monotonic_in_rows_and_models():
    for hist in (None, _hist()):
        vals = [estimate(n_rows=r, n_cols=10, n_models=2, history=hist).expected for r in (100, 1000, 10**5, 10**7)]
        assert vals == sorted(vals) and vals[0] < vals[-1]
        assert estimate(n_rows=1000, n_cols=10, n_models=5, history=hist).expected > estimate(
            n_rows=1000, n_cols=10, n_models=1, history=hist
        ).expected


def test_tune_costs_more_than_fit():
    assert (
        estimate(n_rows=10**5, n_cols=20, kinds=["tune"]).expected
        > estimate(n_rows=10**5, n_cols=20, kinds=["fit"]).expected
    )
