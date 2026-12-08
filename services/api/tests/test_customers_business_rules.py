"""Customer pack business rules (audit BA-P1, BA-P3, BA-P4, BA-P5, BA-P9, H2, H3).

Every test builds a small synthetic orders table that shows one rule: what counts as a
sale, who a customer is, who is still active, how windows and scores are cut, and that the
built tables follow the orders when they change.
"""

from __future__ import annotations

from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.customers import analysis, features, service
from pycaret_server.customers.example import example_orders
from pycaret_server.customers.mapping import amount_basis, detect_mapping
from pycaret_server.customers.orders import OrdersError, clean_orders

CAPS = {"max_rows": 500_000, "max_customers": 200_000}


# ------------------------------------------------------------- BA-P1: revenue


def test_net_amount_is_preferred_and_gross_totals_lose_tax_and_shipping():
    cols = [
        "Name",
        "Email",
        "Created at",
        "Subtotal",
        "Shipping",
        "Taxes",
        "Total",
        "Financial Status",
    ]
    m = detect_mapping(cols)
    assert (
        m["amount"] == "Subtotal" and m["status"] == "Financial Status" and m["customer"] == "Email"
    )
    assert m["tax"] == "Taxes" and m["shipping"] == "Shipping"
    assert amount_basis("Total") == "gross" and amount_basis("Subtotal") == "net"

    df = pd.DataFrame(
        {
            "customer": ["a", "b"],
            "date": ["2026-01-01", "2026-01-02"],
            "total": [121.0 + 5.0, 60.5],
            "tax": [21.0, 10.5],
            "shipping": [5.0, 0.0],
        }
    )
    orders, stats = clean_orders(
        df,
        {
            "customer": "customer",
            "date": "date",
            "amount": "total",
            "tax": "tax",
            "shipping": "shipping",
        },
        **CAPS,
    )
    assert stats["amount_basis"] == "net_computed"
    assert orders.set_index("customer")["amount"].to_dict() == {"a": 100.0, "b": 50.0}
    # Without tax and shipping columns a gross total is used as it is and flagged.
    _o, gross = clean_orders(
        df, {"customer": "customer", "date": "date", "amount": "total"}, **CAPS
    )
    assert gross["amount_basis"] == "gross"
    a = service.analyse(
        df,
        {"customer": "customer", "date": "date", "amount": "total", "tax": None, "shipping": None},
        **CAPS,
    )
    assert any(f["code"] == "amount_gross" for f in a.result["findings"])


def test_prices_including_tax_are_made_net_by_rate_or_tax_column():
    """An uploaded file from a shop whose prices include VAT: opt-in, off by default."""
    df = pd.DataFrame(
        {
            "customer": ["a", "b", "b"],
            "date": ["2026-01-01", "2026-01-02", "2026-02-02"],
            "subtotal": [121.0, 60.5, 242.0],
            "vat": [21.0, 10.5, 42.0],
        }
    )
    base = {"customer": "customer", "date": "date", "amount": "subtotal"}
    # Off: the amounts are used as given.
    plain, stats = clean_orders(df, {**base, "tax": None}, **CAPS)
    assert plain["amount"].sum() == 423.5 and "tax_removed" not in stats
    # On, with a rate: divided by 1.21.
    by_rate, stats = clean_orders(
        df, {**base, "tax": None}, prices_include_tax=True, vat_rate=21, **CAPS
    )
    assert by_rate["amount"].round(2).tolist() == [100.0, 50.0, 200.0]
    assert stats["tax_removed"] == {"rate": 21.0}
    # On, with the tax column: subtracted (the column wins over a rate).
    by_col, stats = clean_orders(
        df, {**base, "tax": "vat"}, prices_include_tax=True, vat_rate=10, **CAPS
    )
    assert by_col["amount"].tolist() == [100.0, 50.0, 200.0]
    assert stats["tax_removed"] == {"column": "vat"}
    # On, with neither: a coded error.
    with pytest.raises(OrdersError) as e:
        clean_orders(df, {**base, "tax": None}, prices_include_tax=True, **CAPS)
    assert e.value.code == "customers_vat_rate_needed"
    # The finding says what was done, and a rebuild repeats it from the recipe.
    a = service.analyse(df, {**base, "tax": None}, prices_include_tax=True, vat_rate=21, **CAPS)
    assert any(f["code"] == "amount_tax_removed_rate" for f in a.result["findings"])
    recipe = service.recipe_of(a, None, "scoring", "src")
    assert recipe["prices_include_tax"] is True and recipe["vat_rate"] == 21


def test_small_shops_get_a_value_warning_not_a_block():
    small = example_orders(customers=150, seed=3)
    a = service.analyse(small, None, **CAPS)
    assert not any(f["severity"] == "blocker" for f in a.result["findings"])
    warn = a.result["value_warnings"]
    assert [w["code"] for w in warn] == ["value_model_small"]
    assert warn[0]["params"]["repeat"] < 200 and warn[0]["params"]["min_days"] == 180
    big = service.analyse(example_orders(customers=1500, seed=3), None, **CAPS)
    assert big.result["value_warnings"] == []


def test_cancelled_pending_and_test_orders_are_not_sales():
    df = pd.DataFrame(
        {
            "customer": ["a", "a", "b", "c", "d", "e"],
            "date": ["2026-01-01"] * 6,
            "amount": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
            "status": ["completed", "cancelled", "Pending", "processing", "checkout-draft", "paid"],
            "test": ["false", "false", "false", "false", "false", "true"],
        }
    )
    m = {
        "customer": "customer",
        "date": "date",
        "amount": "amount",
        "status": "status",
        "test": "test",
    }
    orders, stats = clean_orders(df, m, **CAPS)
    assert sorted(orders["amount"]) == [10.0, 40.0]
    assert stats["excluded_orders"] == 3 and stats["test_orders"] == 1
    # A "cancelled at" column excludes any order that has a date in it.
    df2 = pd.DataFrame(
        {
            "customer": ["a", "b"],
            "date": ["2026-01-01"] * 2,
            "amount": [5.0, 7.0],
            "Cancelled at": ["", "2026-01-03"],
        }
    )
    o2, s2 = clean_orders(
        df2,
        {"customer": "customer", "date": "date", "amount": "amount", "status": "Cancelled at"},
        **CAPS,
    )
    assert list(o2["customer"]) == ["a"] and s2["excluded_orders"] == 1


def test_refund_lines_are_netted_against_their_order():
    df = pd.DataFrame(
        {
            "customer": ["a", "a", "b", "b", "c", "d"],
            "order": ["o1", "o1", "o2", "o2", "o3", "o4"],
            "date": [
                "2026-01-01",
                "2026-01-09",
                "2026-01-02",
                "2026-01-05",
                "2026-01-03",
                "2026-01-04",
            ],
            "amount": [100.0, -30.0, 40.0, -40.0, 25.0, -12.0],
            "refunded": [0, 0, 0, 0, 5.0, 0],
        }
    )
    m = {
        "customer": "customer",
        "date": "date",
        "amount": "amount",
        "order_id": "order",
        "refund": "refunded",
    }
    orders, stats = clean_orders(df, m, **CAPS)
    by = orders.set_index("customer")["amount"].to_dict()
    assert by == {"a": 70.0, "c": 20.0}  # o1 net of its return, o3 net of the refund column
    assert stats["refunds_netted"] == 2  # the two negative lines with a sale
    assert stats["refunded_orders"] == 1  # o2 came back in full: not a sale
    assert stats["refunds"] == 1  # o4 is a refund with no sale to net against
    # The order date stays the purchase date, not the return date.
    assert orders.set_index("customer").loc["a", "date"] == pd.Timestamp("2026-01-01")


def test_shopify_csv_extra_lines_keep_their_order_and_products():
    df = pd.DataFrame(
        {
            "Name": ["#1001", "#1001", "#1002"],
            "Email": ["ana@x.com", "ana@x.com", "bo@x.com"],
            "Created at": ["2026-01-01", None, "2026-01-02"],
            "Subtotal": [50.0, None, 20.0],
            "Financial Status": ["paid", None, "voided"],
            "Lineitem name": ["Mug", "Tea", "Mug"],
        }
    )
    # Shopify calls the order number "Name"; the other roles are detected.
    a = service.analyse(df, {"order_id": "Name"}, **CAPS)
    assert a.mapping["customer"] == "Email" and a.mapping["product"] == "Lineitem name"
    assert len(a.orders) == 1 and a.orders["amount"].iloc[0] == 50.0
    assert a.stats["merged_lines"] == 1 and a.stats["excluded_orders"] == 1
    assert a.stats["dropped_amount"] == 0  # the blank-total line is part of its order


def test_store_connector_tables_are_read_with_their_sales_meaning():
    """The Shopify / WooCommerce connector's ``orders`` and ``order_lines`` tables."""
    orders_table = pd.DataFrame(
        {
            "order_id": ["1", "2", "3", "4"],
            "order_number": ["#1", "#2", "#3", "#4"],
            "created_at": [
                "2026-01-01T10:00:00Z",
                "2026-01-02T10:00:00Z",
                "2026-01-03T10:00:00Z",
                "2026-01-04T10:00:00Z",
            ],
            "customer_key": ["ana@x.com", "ana@x.com", None, "77"],
            "customer_id": [None, None, None, "77"],
            "email": ["ana@x.com", "ana@x.com", None, None],
            "currency": ["EUR"] * 4,
            "financial_status": ["paid", "partially_refunded", "paid", "voided"],
            "cancelled": [False, False, False, True],
            "counts_as_sale": [True, True, True, False],
            "gross_sales": [100.0, 50.0, 30.0, 80.0],
            "discounts": [0.0, 0.0, 0.0, 0.0],
            "returns": [0.0, 20.0, 0.0, 0.0],
            "net_sales": [100.0, 30.0, 30.0, 80.0],
            "taxes": [21.0, 10.5, 6.3, 16.8],
            "shipping": [5.0, 5.0, 5.0, 5.0],
            "refunded_amount": [0.0, 24.2, 0.0, 0.0],
            "total_price": [126.0, 65.5, 41.3, 101.8],
        }
    )
    m = detect_mapping(list(orders_table.columns))
    assert (m["customer"], m["amount"], m["status"]) == (
        "customer_key",
        "net_sales",
        "counts_as_sale",
    )
    assert m["refund"] is None  # net_sales already has the returns taken off
    a = service.analyse(orders_table, None, **CAPS)
    assert a.summary.loc["ana@x.com", "monetary"] == 130.0  # net of the return, no tax or shipping
    assert "77" not in a.summary.index  # its only order was cancelled
    assert a.stats["excluded_orders"] == 1 and a.result["kpis"]["guest_orders"] == 1
    assert a.result["kpis"]["revenue_basis"] == "net"

    lines = pd.DataFrame(
        {
            "order_id": ["1", "1", "2"],
            "created_at": ["2026-01-01", "2026-01-01", "2026-01-02"],
            "customer_key": ["ana@x.com", "ana@x.com", "bo@y.com"],
            "product": ["Mug", "Tea", "Mug"],
            "net_sales": [60.0, 40.0, 30.0],
            "counts_as_sale": [True, True, True],
        }
    )
    b = service.analyse(lines, None, **CAPS)
    assert b.mapping["order_id"] == "order_id" and b.mapping["product"] == "product"
    assert len(b.orders) == 2 and b.summary.loc["ana@x.com", "monetary"] == 100.0


def test_mixed_currencies_are_refused():
    df = pd.DataFrame(
        {
            "customer": ["a", "b"],
            "date": ["2026-01-01"] * 2,
            "amount": [1.0, 2.0],
            "currency": ["EUR", "MXN"],
        }
    )
    with pytest.raises(OrdersError) as e:
        clean_orders(
            df,
            {"customer": "customer", "date": "date", "amount": "amount", "currency": "currency"},
            **CAPS,
        )
    assert e.value.code == "customers_mixed_currencies" and "EUR" in e.value.params["currencies"]


# ------------------------------------------------------- BA-P1: who is who


def test_guest_checkouts_are_not_one_customer():
    # WooCommerce: every guest has customer_id 0.
    df = pd.DataFrame(
        {
            "customer_id": ["0", "0", "0", "0", "17", "17"],
            "billing_email": ["Ana@X.com ", "ana@x.com", "bo@y.com", None, "c@z.com", "c@z.com"],
            "date_created": [
                "2026-01-01",
                "2026-02-01",
                "2026-01-05",
                "2026-01-07",
                "2026-01-02",
                "2026-03-02",
            ],
            "total": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        }
    )
    a = service.analyse(df, None, **CAPS)
    assert a.mapping["email"] == "billing_email"
    ids = set(a.summary.index)
    assert "0" not in ids
    assert ids == {"ana@x.com", "bo@y.com", "17"}
    assert a.summary.loc["ana@x.com", "frequency"] == 2  # same e-mail, different case and spaces
    assert a.result["kpis"]["guest_orders"] == 1 and a.result["kpis"]["guest_revenue"] == 40.0
    assert any(f["code"] == "guest_orders" for f in a.result["findings"])


def test_without_an_email_a_guest_order_is_left_out_and_counted():
    df = pd.DataFrame(
        {
            "customer": ["guest", "", "x1", None],
            "date": ["2026-01-01"] * 4,
            "amount": [5.0, 6.0, 7.0, 8.0],
        }
    )
    orders, stats = clean_orders(
        df, {"customer": "customer", "date": "date", "amount": "amount"}, **CAPS
    )
    assert (
        list(orders["customer"]) == ["x1"]
        and stats["guest_orders"] == 3
        and stats["guest_revenue"] == 19.0
    )


# ------------------------------------------------------------------- BA-P9


def _one_timers(n_once: int = 70, n_twice: int = 20, n_many: int = 10) -> pd.DataFrame:
    rows = []
    for i in range(n_once):
        rows.append((f"o{i}", "2026-03-01", 20.0))
    for i in range(n_twice):
        rows += [(f"t{i}", "2026-01-01", 15.0), (f"t{i}", "2026-03-01", 15.0)]
    for i in range(n_many):
        for k in range(7):
            rows.append((f"m{i}", f"2026-0{1 + k % 3}-{1 + k:02d}", 50.0))
    return pd.DataFrame(rows, columns=["customer", "date", "amount"])


def test_frequency_uses_bands_when_most_customers_ordered_once():
    a = service.analyse(_one_timers(), None, **CAPS)
    s = a.summary
    assert a.result["rfm_cuts"]["frequency_mode"] == "bands"
    assert a.result["rfm_cuts"]["frequency_bands"] == ["1", "2", "3", "4-5", "6+"]
    assert (s.loc[s["frequency"] == 2, "f_score"] == 2).all()  # not 4 as with percentiles
    assert (s.loc[s["frequency"] == 1, "f_score"] == 1).all()
    assert (s.loc[s["frequency"] >= 6, "f_score"] == 5).all()
    # Two recent orders of 15 are not "best customers".
    assert not (s.loc[s["frequency"] == 2, "segment"] == "champions").any()


def test_money_score_splits_champions_and_cant_lose():
    assert analysis.segment_of(5, 5, 5) == "champions"
    assert analysis.segment_of(5, 5, 1) == "loyal"
    assert analysis.segment_of(1, 5, 5) == "cant_lose"
    assert analysis.segment_of(1, 5, 2) == "at_risk"


# --------------------------------------------------- BA-P4 + H2: who churns


def _rhythm_orders() -> pd.DataFrame:
    rows = []
    start = pd.Timestamp("2025-01-01")
    # 80 customers every 20 days, 20 customers every 100 days, over ~2 years.
    for i in range(80):
        for k in range(0, 700, 20):
            rows.append((f"f{i}", start + pd.Timedelta(days=k + i % 5), 30.0))
    for i in range(20):
        for k in range(0, 700, 100):
            rows.append((f"s{i}", start + pd.Timedelta(days=k + i % 7), 90.0))
    # Stopped: every 20 days until day 400, then nothing.
    for i in range(20):
        for k in range(0, 400, 20):
            rows.append((f"q{i}", start + pd.Timedelta(days=k + i % 3), 30.0))
    # Long gone: one order at the very start.
    for i in range(30):
        rows.append((f"g{i}", start, 40.0))
    return pd.DataFrame(rows, columns=["customer", "date", "amount"])


def test_store_window_comes_from_how_returning_customers_reorder():
    o = _rhythm_orders()
    days, gaps = features.store_window(o)
    raw = o.sort_values(["customer", "date"]).groupby("customer")["date"].diff().dt.days.dropna()
    raw = raw[raw > 0]
    expected = min(max(int(np.ceil(raw.quantile(0.8))), features.WINDOW_MIN), features.WINDOW_MAX)
    assert gaps == len(raw) and days == expected
    a = service.analyse(o.assign(date=o["date"].astype(str)), None, **CAPS)
    assert a.result["churn_window"]["source"] == "derived" and a.churn_days == days
    # The person can still choose: a typed window wins and the derived one stays as a hint.
    b = service.analyse(o.assign(date=o["date"].astype(str)), None, churn_days=120, **CAPS)
    assert b.result["churn_window"] == {
        "days": 120,
        "source": "user",
        "suggested": days,
        "repeat_gaps": gaps,
    }


def test_each_repeat_customer_gets_their_own_rhythm():
    o = _rhythm_orders()
    cutoff = pd.Timestamp("2026-06-01")
    t = features.customer_table(o, cutoff)
    w = features.customer_windows(t, 90)
    assert w.loc["f0"] == 40 and w.loc["s0"] == 200 and w.loc["g0"] == 90
    assert (features.customer_windows(t, 90, mode="fixed") == 90).all()
    # The same 40-day silence is "lost" for a 20-day buyer but not for a 100-day buyer.
    after = pd.DataFrame(
        {
            "customer": ["f0", "s0"],
            "date": [cutoff + pd.Timedelta(days=45)] * 2,
            "amount": [1.0, 1.0],
        }
    )
    lab = features.labels(
        pd.concat([o[o["date"] <= cutoff], after]),
        cutoff,
        pd.Index(["f0", "s0"]),
        90,
        365,
        windows=w,
    )
    assert lab.loc["f0", "churned"] == 1 and lab.loc["s0", "churned"] == 0


def test_only_plausibly_active_customers_are_trained_on_and_scored():
    o = _rhythm_orders()
    a = service.analyse(o.assign(date=o["date"].astype(str)), None, **CAPS)
    t = service.training_tables(a)
    assert not t["churn"]["customer_id"].str.startswith("g").any()
    # Customers who stopped are rows while still plausibly active (some of them churn) ...
    assert t["churn"].loc[t["churn"]["customer_id"].str.startswith("q"), "churned"].max() == 1
    # ... and are not scored today: long gone and stopped customers are counted apart.
    assert not t["scoring"]["customer_id"].str.startswith(("g", "q")).any()
    assert t["inactive_not_scored"] == 50


def test_training_stacks_several_cutoffs_and_drops_incomplete_windows():
    o = _rhythm_orders()
    a = service.analyse(o.assign(date=o["date"].astype(str)), None, **CAPS)
    t = service.training_tables(a)
    assert t["churn"]["snapshot_date"].nunique() == len(t["cutoffs"]) >= 2
    last = a.orders["date"].max()
    for snap, part in t["churn"].groupby("snapshot_date"):
        cut = pd.Timestamp(snap)
        win = features.customer_windows(features.customer_table(a.orders, cut), a.churn_days).loc[
            part["customer_id"]
        ]
        assert (cut + pd.to_timedelta(win.to_numpy(), unit="D") <= last).all()
    cuts = sorted(pd.to_datetime(t["cutoffs"]))
    assert all(
        (b - a_).days == features.SNAPSHOT_STEP_DAYS for a_, b in zip(cuts, cuts[1:], strict=False)
    )


# ------------------------------------------------------------------- BA-P5


def test_value_uses_margin_when_cost_is_known():
    shop = example_orders(customers=400, seed=5)
    shop["cost"] = (shop["amount"] * 0.6).round(2)
    a = service.analyse(shop, None, **CAPS)
    assert a.mapping["cost"] == "cost" and a.result["kpis"]["has_margin"]
    t = service.training_tables(a)
    assert t["value_target"] == "margin_next" and "margin_next" in t["value"].columns
    assert a.result["value_outlook"]["basis"] == "margin"


def test_value_outlook_is_per_segment_and_decile_not_per_person():
    a = service.analyse(example_orders(customers=500, seed=11), None, **CAPS)
    out = a.result["value_outlook"]
    assert out["basis"] == "revenue" and out["segments"] and len(out["deciles"]) == 10
    top, bottom = out["deciles"][0], out["deciles"][-1]
    assert top["avg_next"] >= bottom["avg_next"]
    assert abs(sum(d["share_next"] for d in out["deciles"]) - 1) < 0.01
    assert all("customer" not in row for row in out["segments"])


# ------------------------------------------------------------------- BA-P3


def test_control_group_is_reproducible_and_about_the_share_asked():
    ids = pd.Index([f"c{i}" for i in range(4000)])
    g1 = service.control_groups(ids, 10, "src-1")
    g2 = service.control_groups(ids, 10, "src-1")
    assert g1.equals(g2)
    share = float((g1 == "control").mean())
    assert 0.08 < share < 0.12
    a = service.analyse(example_orders(customers=300, seed=2), None, **CAPS)
    text = service.segments_csv(a.summary, control_percent=20, salt="s")
    assert text.splitlines()[0].endswith(",group")
    assert "control" in text and "contact" in text
    assert "group" not in service.segments_csv(a.summary).splitlines()[0]


# ---------------------------------------------------------------------- API


@pytest.fixture
def env(tmp_path, monkeypatch) -> Generator[tuple[TestClient, dict, str]]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        r = c.post(
            "/api/v1/setup/bootstrap",
            json={
                "email": "admin@example.com",
                "password": "supersecret",
                "display_name": "Admin",
                "workspace_name": "Default",
            },
        )
        assert r.status_code == 201, r.text
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        ws = c.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
        yield c, headers, ws
    get_settings.cache_clear()


def test_pipelines_rank_value_by_r2_and_keep_each_customer_in_one_fold(env):
    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    out = c.post(
        f"/api/v1/data-sources/{src['id']}/customers/build", json={"lang": "en"}, headers=h
    ).json()
    churn = c.get(f"/api/v1/pipeline-specs/{out['churn_pipeline_spec_id']}", headers=h).json()
    value = c.get(f"/api/v1/pipeline-specs/{out['value_pipeline_spec_id']}", headers=h).json()
    sel_c, sel_v = churn["model_selection"], value["model_selection"]
    assert sel_c["validation"]["fold_groups"] == "customer_id"
    assert sel_c["validation"]["fold_strategy"] == "stratifiedgroupkfold"
    assert sel_v["validation"]["fold_strategy"] == "groupkfold" and sel_v["sort"] == "R2"
    assert out["auto_refresh"] is False  # a plain upload has no new orders to pull
    assert out["inactive_not_scored"] > 0


def test_export_with_a_control_group_over_http(env):
    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    base = f"/api/v1/data-sources/{src['id']}/customers"
    r = c.post(f"{base}/export", json={"kind": "segments", "control_percent": 10}, headers=h)
    assert r.status_code == 200 and r.text.lstrip("﻿").splitlines()[0].endswith(",group")
    again = c.post(f"{base}/export", json={"kind": "segments", "control_percent": 10}, headers=h)
    assert again.text == r.text
    bad = c.post(f"{base}/export", json={"kind": "segments", "control_percent": 80}, headers=h)
    assert bad.status_code == 422


def test_pack_control_group_is_the_same_draw_as_model_lists():
    """INT20b: one control group. The pack's download and a model's list with the same
    scope (the orders data source) hold out exactly the same customers."""
    from pycaret_server.action_monitor import control_mask

    ids = pd.Index([f"c{i}" for i in range(2000)])
    pack = service.control_groups(ids, 10, "orders-1") == "control"
    model = control_mask(
        "orders-1", pd.Series(ids), pd.Series(True, index=range(len(ids))), 10, seed="run-7"
    )
    assert list(pack) == list(model)
    assert 0.07 < float(pack.mean()) < 0.13


def test_export_leaves_out_customers_on_the_opt_out_list(env):
    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    base = f"/api/v1/data-sources/{src['id']}/customers"
    bom = chr(0xFEFF)

    def ids(kind: str) -> list[str]:
        r = c.post(f"{base}/export", json={"kind": kind}, headers=h)
        assert r.status_code == 200, r.text
        return [line.split(",")[0] for line in r.text.lstrip(bom).splitlines()[1:]]

    before = ids("segments")
    gone = before[0]
    r = c.post(f"/api/v1/workspaces/{ws}/opt-outs", json={"values": [gone]}, headers=h)
    assert r.status_code == 200, r.text
    after = ids("segments")
    assert gone not in after and len(after) == len(before) - 1
    assert gone not in ids("watch_list")


def test_tax_option_over_http_and_value_warnings_in_the_build(env):
    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    base = f"/api/v1/data-sources/{src['id']}/customers"
    r = c.post(f"{base}/analyze", json={"prices_include_tax": True, "vat_rate": 21}, headers=h)
    assert r.status_code == 200, r.text
    assert any(f["code"] == "amount_tax_removed_rate" for f in r.json()["findings"])
    missing = c.post(
        f"{base}/analyze", json={"prices_include_tax": True, "mapping": {"tax": None}}, headers=h
    )
    assert missing.status_code == 422 and missing.json()["code"] == "customers_vat_rate_needed"
    assert (
        c.post(
            f"{base}/analyze", json={"prices_include_tax": True, "vat_rate": 0}, headers=h
        ).status_code
        == 422
    )
    out = c.post(
        f"{base}/build", json={"prices_include_tax": True, "vat_rate": 21}, headers=h
    ).json()
    assert isinstance(out["value_warnings"], list)


# ----------------------------------------------------------------------- H3


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _append_orders(db, ds_id: str, days_later: int) -> None:
    """New orders arrive: rewrite the stored orders file with extra rows after the last date."""
    from pycaret_server.datasources.uploads import local_file, upload_uri
    from pycaret_server.db import DataSource

    ds = db.get(DataSource, ds_id)
    path = local_file(upload_uri(ds.config))
    df = pd.read_csv(path)
    last = pd.to_datetime(df["order_date"]).max()
    recent = df[pd.to_datetime(df["order_date"]) >= last - pd.Timedelta(days=60)].copy()
    recent["order_date"] = (
        pd.to_datetime(recent["order_date"]) + pd.Timedelta(days=days_later)
    ).dt.strftime("%Y-%m-%d")
    recent["order_id"] = recent["order_id"].astype(str) + "-n"
    pd.concat([df, recent]).to_csv(path, index=False)


def test_built_tables_are_remade_when_the_orders_change(env):
    from pycaret_server import data_refresh
    from pycaret_server.db import DataSource

    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    out = c.post(
        f"/api/v1/data-sources/{src['id']}/customers/build", json={"lang": "en"}, headers=h
    ).json()
    db = _session()
    try:
        now = db.get(DataSource, out["scoring_data_source_id"])
        recipe = now.config["customers_recipe"]
        assert recipe["orders_source_id"] == src["id"] and recipe["role"] == "scoring"
        assert data_refresh.refreshable(now) == (True, None)

        # Same orders: nothing new (no version churn every week).
        same = data_refresh.refresh_data_source(db, now, trigger="manual")
        assert same.status == "unchanged"

        # New orders arrive: the list moves (later snapshot date, a new version).
        _append_orders(db, src["id"], days_later=14)
        moved = data_refresh.refresh_data_source(db, now, trigger="schedule")
        assert moved.status == "updated" and moved.dataset.version == 2
        from pycaret_server.datasources.uploads import local_file

        table = pd.read_csv(local_file(db.get(DataSource, now.id).config["path"]))
        assert table["snapshot_date"].iloc[0] > out["data_until"]

        # The training tables follow the orders through the cascade.
        orders = db.get(DataSource, src["id"])
        done = data_refresh.refresh_dependents(
            db, orders, user_id=orders.created_by, trigger="manual"
        )
        by = {d["data_source_id"]: d["status"] for d in done}
        assert by[out["churn_data_source_id"]] == "updated"
        assert by[out["value_data_source_id"]] == "updated"
        assert by[out["scoring_data_source_id"]] == "unchanged"
    finally:
        db.close()


def test_a_table_whose_orders_are_gone_fails_with_a_code(env):
    from pycaret_server import data_refresh
    from pycaret_server.db import DataSource

    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    out = c.post(f"/api/v1/data-sources/{src['id']}/customers/build", json={}, headers=h).json()
    db = _session()
    try:
        now = db.get(DataSource, out["scoring_data_source_id"])
        cfg = dict(now.config)
        cfg["customers_recipe"] = {**cfg["customers_recipe"], "orders_source_id": "missing"}
        now.config = cfg
        db.commit()
        with pytest.raises(data_refresh.RefreshFailed) as e:
            data_refresh.refresh_data_source(db, now)
        assert e.value.code == "customers_orders_missing"
    finally:
        db.close()


def test_pipelines_of_the_orders_rerun_on_the_remade_pack_tables(env, monkeypatch):
    """ "Re-run pipelines on change" of the orders trains on the pack tables, not the raw orders."""
    from pycaret_server import data_refresh
    from pycaret_server.db import DataSource
    from pycaret_server.runs import dispatch

    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    out = c.post(
        f"/api/v1/data-sources/{src['id']}/customers/build", json={"lang": "en"}, headers=h
    ).json()
    churn_spec, value_spec = out["churn_pipeline_spec_id"], out["value_pipeline_spec_id"]
    trained_on: dict[str, str] = {}

    class _Run:
        id = "run-1"

    def fake_dispatch(db, exp, body, **kw):
        trained_on[kw["pipeline_spec"].id] = body.data_source_id
        return _Run()

    monkeypatch.setattr(dispatch, "dispatch_run", fake_dispatch)
    db = _session()
    try:
        orders = db.get(DataSource, src["id"])
        linked = {p["id"]: p["data_source_id"] for p in data_refresh.linked_pipelines(db, orders)}
        assert linked == {
            churn_spec: out["churn_data_source_id"],
            value_spec: out["value_data_source_id"],
        }

        result = data_refresh.RefreshResult(
            data_source_id=orders.id,
            status="updated",
            dataset=None,
            dependents=[
                {"data_source_id": out["churn_data_source_id"], "status": "updated"},
                {
                    "data_source_id": out["value_data_source_id"],
                    "status": "failed",
                    "reason": "customers_orders_missing",
                },
            ],
        )
        spec = {"notify": False, "on_change": {"rerun_pipeline_ids": [churn_spec, value_spec]}}
        done = data_refresh.run_after_refresh(db, orders, result, spec, orders.created_by)
        by = {r["pipeline_id"]: r for r in done["rerun"]}
        assert by[churn_spec]["status"] == "started"
        assert trained_on == {churn_spec: out["churn_data_source_id"]}
        # A table that could not be remade keeps the old orders: no pointless re-run on it.
        assert by[value_spec]["status"] == "skipped"
        assert by[value_spec]["reason"] == "customers_orders_missing"
    finally:
        db.close()
