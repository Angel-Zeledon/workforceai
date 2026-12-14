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
    assert sum(int(item[1:]) < 10 for item, _ in sim) >= 3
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


# ------------------------------------------------------- business rules (BA-P8)


def _repeat_orders(n_users: int = 120, seed: int = 3) -> pd.DataFrame:
    """Consumables: every customer buys their few staples again and again (several rows per pair)."""
    rng = np.random.default_rng(seed)
    rows = []
    for u in range(n_users):
        g = u % 3
        staples = [f"P{g * 10 + j}" for j in rng.choice(10, size=3, replace=False)]
        for visit in range(4):
            for p in staples:
                rows.append({"customer": f"C{u}", "product": p, "qty": 1, "day": f"2026-0{visit + 1}-01"})
    return pd.DataFrame(rows)


def test_buy_again_is_detected_from_the_data():
    assert E.prepare(_orders(), "customer", "product", "qty").repeat["detected"] is False
    rep = E.prepare(_repeat_orders(), "customer", "product", "qty").repeat
    assert rep["detected"] is True and rep["pair_rate"] == 1.0
    _, metrics = E.build(E.prepare(_repeat_orders(), "customer", "product"), method="svd", k=5, factors=8)
    assert metrics["repeat"]["detected"] is True


def test_repeat_suggestions_can_include_what_was_bought():
    p = E.prepare(_repeat_orders(), "customer", "product")
    model, _ = E.build(p, method="als", k=3, factors=8, seconds=60)
    u = model.user_index("C0")
    bought = {model.items[j] for j in model.seen.indices[model.seen.indptr[u] : model.seen.indptr[u + 1]]}
    _, again = model.suggest("C0", 3, exclude_seen=False)
    assert bought & {i for i, _, _ in again}
    _, fresh = model.suggest("C0", 3, exclude_seen=True)
    assert not bought & {i for i, _, _ in fresh}


def _catalog_for(model: E.Model, off=(), new=()):
    rows = [(i, i not in off, False, f"g{int(i[1:]) // 10}", 1.0) for i in model.items]
    rows += [(i, True, False, c, m) for i, c, m in new]
    for i in off:
        rows = [(a, False if a == i else b, c, d, e) for a, b, c, d, e in rows]
    return E.Catalog.from_rows(rows)


def test_unavailable_and_discontinued_are_never_suggested():
    p = E.prepare(_orders(), "customer", "product", "qty")
    model, _ = E.build(p, method="als", k=5, factors=8, seconds=60)
    plain = [i for i, _, _ in model.suggest("C0", 30, True)[1]]
    hide = set(plain[:3])
    rows = [(i, i not in hide, False, None, None) for i in model.items]
    rows[0] = (rows[0][0], rows[0][1], True, None, None)  # discontinued
    hide.add(rows[0][0])
    cat = E.Catalog.from_rows(rows)
    for user in ("C0", "C1", "C2", "never-seen"):
        got = {i for i, _, _ in model.suggest(user, 30, True, cat)[1]}
        assert not got & hide
    sim = {i for i, _ in model.similar("P5", 29, cat.blocked_indices(model)) or []}
    assert not sim & hide


def test_new_products_take_a_few_slots_ranked_by_category_and_margin():
    p = E.prepare(_orders(), "customer", "product", "qty")
    model, _ = E.build(p, method="als", k=5, factors=8, seconds=60)
    # C0 is in taste group 0: its categories are g0. N_g0 should lead N_g2 despite a lower margin.
    cat = _catalog_for(model, new=[("N_g2", "g2", 9.0), ("N_g0", "g0", 1.0), ("N_g0b", "g0", 5.0)])
    known, items = model.suggest("C0", 10, True, cat)
    new = [(i, src) for i, _, src in items if src == "new"]
    assert known and len(items) == 10
    assert [i for i, _ in new] == ["N_g0b", "N_g0"][: len(new)] and 1 <= len(new) <= 2
    _, none = model.suggest("C0", 10, True, cat, include_new=False)
    assert all(src != "new" for _, _, src in none)
    # a customer we do not know still gets new products after the best sellers
    known, items = model.suggest("never-seen", 10, True, cat)
    assert not known and any(src == "new" for _, _, src in items)
    assert all(model.item_index(i) is None for i, _, src in items if src == "new")
