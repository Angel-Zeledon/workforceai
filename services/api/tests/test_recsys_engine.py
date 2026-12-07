"""Recommender engine: preparation, ALS / SVD, offline evaluation, serving helpers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret_server.recsys import engine as E


def _orders(n_users: int = 240, seed: int = 1, with_time: bool = False) -> pd.DataFrame:
    """Three taste groups of 10 products; customers buy mostly inside their group."""
    rng = np.random.default_rng(seed)
    rows = []
    for u in range(n_users):
        g = u % 3
        own = [f"P{g * 10 + j}" for j in range(10)]
        picks = list(rng.choice(own, size=7, replace=False))
        if rng.random() < 0.3:
            picks.append(f"P{rng.integers(0, 30)}")
        for n, p in enumerate(picks):
            rows.append(
                {
                    "customer": f"C{u}",
                    "product": p,
                    "qty": int(rng.integers(1, 4)),
                    "day": f"2026-01-{1 + n:02d}" if with_time else None,
                }
            )
    return pd.DataFrame(rows)


def test_prepare_aggregates_and_indexes():
    df = _orders()
    df = pd.concat([df, df.iloc[:5]])  # duplicates collapse
    p = E.prepare(df, "customer", "product", "qty")
    assert p.shape == (240, 30)
    assert len(p.u) == len(set(zip(p.u.tolist(), p.i.tolist())))
    assert p.v.min() > 0


def test_prepare_drops_bad_rows_and_refuses_tiny_tables():
    df = pd.DataFrame({"c": ["a", None, "b", " "], "p": ["x", "y", None, "z"], "q": [1, 2, 3, -1]})
    with pytest.raises(E.DataError) as exc:
        E.prepare(df, "c", "p", "q")
    assert exc.value.code == "recsys_too_few_interactions"


def test_caps_sample_and_say_so():
    df = _orders()
    p = E.prepare(df, "customer", "product", caps=E.Caps(interactions=500, users=100, items=20))
    assert len(p.items) <= 20 and len(p.users) <= 100 and len(p.u) <= 500
    assert "items_sampled" in p.notes and "users_sampled" in p.notes
    assert p.sampling["before"]["users"] == 240


def test_split_holds_out_latest_per_customer():
    p = E.prepare(_orders(with_time=True), "customer", "product", time_col="day")
    assert p.t is not None
    mask = E.split(p)
    assert mask.any() and not mask.all()
    for u in range(5):
        sel = p.u == u
        if mask[sel].any():
            assert p.t[sel][mask[sel]].min() >= p.t[sel][~mask[sel]].max()


@pytest.mark.parametrize("method", ["als", "svd"])
def test_model_beats_popularity_and_recommends_own_group(method):
    p = E.prepare(_orders(), "customer", "product", "qty")
    model, metrics = E.build(p, method=method, k=5, factors=8, seconds=60)
    ev = metrics["evaluation"]
    assert ev["split"] == "random"
    assert ev["beats_popularity"], ev
    assert ev["model"]["precision"] > ev["popularity"]["precision"]
    known, recs = model.recommend("C0", 3)
    assert known and len(recs) == 3
    bought = {p.items[i] for i in p.i[p.u == model.user_index("C0")]}
    assert all(item not in bought for item, _ in recs)
    group0 = {f"P{j}" for j in range(10)}
    assert sum(item in group0 for item, _ in recs) >= 2


def test_auto_compares_both_and_picks_one():
    p = E.prepare(_orders(), "customer", "product")
    _, metrics = E.build(p, method="auto", k=5, factors=8, seconds=60)
    assert set(metrics["compared"]) == {"als", "svd"}
    assert metrics["method"] in ("als", "svd")


def test_cold_start_falls_back_to_popular():
    p = E.prepare(_orders(), "customer", "product")
    model, _ = E.build(p, method="svd", k=5, factors=8, seconds=60)
    known, recs = model.recommend("nobody-knows-me", 4)
    assert known is False and len(recs) == 4
    top_pop = model.items[int(np.argmax(model.popularity))]
    assert recs[0][0] == top_pop


def test_similar_items_share_the_group():
    p = E.prepare(_orders(), "customer", "product", "qty")
    model, _ = E.build(p, method="als", k=5, factors=8, seconds=60)
    sim = model.similar("P0", 5)
    assert sim is not None and len(sim) == 5
    assert sum(int(item[1:]) < 10 for item, _ in sim) >= 4
    assert model.similar("nope", 3) is None


def test_roundtrip_bytes_without_pickle():
    p = E.prepare(_orders(), "customer", "product")
    model, _ = E.build(p, method="svd", k=5, factors=8, seconds=60)
    blob = model.to_bytes()
    back = E.Model.from_bytes(blob)
    assert back.recommend("C1", 5) == model.recommend("C1", 5)
    assert back.method == "svd"
    assert len(blob) < 1_000_000


def test_time_budget_raises():
    p = E.prepare(_orders(), "customer", "product")
    with pytest.raises(E.TimeBudgetExceeded):
        E.build(p, method="als", k=5, factors=8, seconds=-1)


def test_unknown_method_refused():
    p = E.prepare(_orders(), "customer", "product")
    with pytest.raises(ValueError):
        E.build(p, method="magic")
