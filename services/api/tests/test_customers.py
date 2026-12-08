"""Customer pack: mapping, cleaning, RFM / ABC / cohorts, leak-free tables, API."""

from __future__ import annotations

from collections.abc import Generator

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.customers import analysis, features, service
from pycaret_server.customers.example import example_orders
from pycaret_server.customers.mapping import check_mapping, detect_mapping
from pycaret_server.customers.orders import OrdersError, clean_orders, parse_amounts

CAPS = {"max_rows": 500_000, "max_customers": 200_000}


@pytest.fixture(scope="module")
def shop() -> pd.DataFrame:
    return example_orders(customers=600, seed=3)


# ------------------------------------------------------------------ mapping


def test_detects_english_and_spanish_names():
    m = detect_mapping(["id_cliente", "fecha_pedido", "importe", "producto", "canal", "pedido"])
    assert m["customer"] == "id_cliente" and m["date"] == "fecha_pedido" and m["amount"] == "importe"
    assert m["order_id"] == "pedido" and m["product"] == "producto" and m["channel"] == "canal"
    m = detect_mapping(["Customer ID", "Order Date", "Total", "Order ID"])
    assert (m["customer"], m["date"], m["amount"], m["order_id"]) == (
        "Customer ID",
        "Order Date",
        "Total",
        "Order ID",
    )


def test_check_mapping_reports_problems():
    cols = ["a", "b", "c"]
    assert check_mapping({"customer": "a", "date": "b", "amount": "c"}, cols) == []
    assert check_mapping({"customer": "a", "date": "a", "amount": "c"}, cols) == ["duplicate:a"]
    assert "missing:amount" in check_mapping({"customer": "a", "date": "b"}, cols)
    assert "unknown:date" in check_mapping({"customer": "a", "date": "zz", "amount": "c"}, cols)


# ----------------------------------------------------------------- cleaning


def test_amounts_in_both_decimal_styles():
    s = pd.Series(["1,234.56", "1.234,56", "EUR 12,50", "$9", "x", "7"])
    out = parse_amounts(s).tolist()
    assert out[:5] == [1234.56, 1234.56, 12.5, 9.0, out[4]] and pd.isna(out[4]) and out[5] == 7.0


def test_cleaning_counts_what_it_drops_and_merges_lines():
    df = pd.DataFrame(
        {
            "c": ["a", "a", "b", None, "c", "d"],
            "d": ["2026-01-01", "2026-01-01", "2026-01-05", "2026-01-06", "nope", "2026-02-01"],
            "v": [10, 5, 20, 1, 3, -4],
            "o": ["o1", "o1", "o2", "o3", "o4", "o5"],
        }
    )
    orders, stats = clean_orders(df, {"customer": "c", "date": "d", "amount": "v", "order_id": "o"}, **CAPS)
    # The row without a customer is a guest order (counted apart), not merged or silently lost.
    assert stats["guest_orders"] == 1 and stats["dropped_date"] == 1 and stats["refunds"] == 1
    assert stats["merged_lines"] == 1
    assert len(orders) == 2 and orders.loc[orders.customer == "a", "amount"].iloc[0] == 15


def test_caps_are_coded():
    df = pd.DataFrame({"c": list("abc"), "d": ["2026-01-01"] * 3, "v": [1, 2, 3]})
    m = {"customer": "c", "date": "d", "amount": "v"}
    with pytest.raises(OrdersError) as e:
        clean_orders(df, m, max_rows=2, max_customers=10)
    assert e.value.code == "customers_too_many_rows"
    with pytest.raises(OrdersError) as e:
        clean_orders(df, m, max_rows=10, max_customers=2)
    assert e.value.code == "customers_too_many_customers"
    with pytest.raises(OrdersError) as e:
        clean_orders(df.assign(v=-1), m, **CAPS)
    assert e.value.code == "customers_no_valid_orders"


# ----------------------------------------------------------------- analysis


def test_rfm_abc_cohorts_on_the_example(shop):
    a = service.analyse(shop, None, **CAPS)
    r = a.result
    assert r["mapping"]["customer"] == "customer_id" and r["mapping"]["order_id"] == "order_id"
    k = r["kpis"]
    assert k["customers"] == 600 and 0 < k["repeat_rate"] < 1 and k["history_days"] > 365
    assert sum(s["customers"] for s in r["segments"]) == 600
    assert abs(sum(s["share_revenue"] for s in r["segments"]) - 1) < 0.01
    cust = {c["class"]: c for c in r["abc"]["customers"]["classes"]}
    assert cust["A"]["share_revenue"] >= 0.8
    assert r["abc"]["products"] is not None
    first = r["cohorts"]["rows"][0]
    assert first["retention"][0] == 1.0 and len(first["retention"]) == 12
    assert set(a.summary["segment"]) <= set(analysis.SEGMENTS)
    for w in r["watch_list"]:
        assert w["lapse_ratio"] > 2 and w["orders"] >= 2


def test_ties_share_a_score():
    s = pd.Series([1, 1, 1, 1, 5, 9])
    sc = analysis._score(s)  # noqa: SLF001
    assert sc[:4].nunique() == 1 and sc.iloc[-1] == 5 and sc.iloc[0] == 1


def test_segment_rules_cover_the_grid():
    for r in range(1, 6):
        for f in range(1, 6):
            assert analysis.segment_of(r, f) in analysis.SEGMENTS
    assert analysis.segment_of(5, 5) == "champions" and analysis.segment_of(1, 1) == "lost"


def test_short_history_is_a_blocker():
    df = pd.DataFrame(
        {
            "customer": [f"c{i % 80}" for i in range(200)],
            "date": pd.date_range("2026-01-01", periods=200, freq="h").astype(str),
            "amount": 10.0,
        }
    )
    a = service.analyse(df, None, **CAPS)
    assert any(f["code"] == "short_history_blocker" for f in a.result["findings"])
    with pytest.raises(OrdersError) as e:
        service.training_tables(a)
    assert e.value.code == "customers_history_too_short"


def test_missing_columns_and_bad_windows_are_coded():
    with pytest.raises(OrdersError) as e:
        service.analyse(pd.DataFrame({"x": [1], "y": [2]}), None, **CAPS)
    assert e.value.code == "customers_columns_missing"
    with pytest.raises(OrdersError) as e:
        service.analyse(pd.DataFrame({"x": [1]}), None, churn_days=5, **CAPS)
    assert e.value.code == "customers_window_invalid"


# ----------------------------------------------------------- no future leaks


def test_features_ignore_orders_after_the_cutoff(shop):
    a = service.analyse(shop, None, **CAPS)
    cutoff = a.orders["date"].max() - pd.Timedelta(days=200)
    full = features.customer_table(a.orders, cutoff)
    truncated = features.customer_table(a.orders[a.orders["date"] <= cutoff], cutoff)
    pd.testing.assert_frame_equal(full, truncated)
    assert full["recency_days"].min() >= 0


def test_labels_look_only_forward():
    d = pd.to_datetime(["2026-01-01", "2026-02-01", "2026-04-20", "2026-05-01"])
    orders = pd.DataFrame({"customer": ["a", "b", "a", "b"], "date": d, "amount": [10.0, 5.0, 7.0, 3.0]})
    cutoff = pd.Timestamp("2026-04-01")
    lab = features.labels(orders, cutoff, pd.Index(["a", "b"]), churn_days=20, value_days=60)
    assert lab.loc["a", "churned"] == 0 and lab.loc["b", "churned"] == 1
    assert lab.loc["a", "value_next"] == 7.0 and lab.loc["b", "value_next"] == 3.0


def test_training_tables_for_the_example(shop):
    a = service.analyse(shop, None, **CAPS)
    t = service.training_tables(a)
    assert {"churned"} <= set(t["churn"].columns) and "spend_next" in t["value"].columns
    assert "churned" not in t["value"].columns and "spend_next" not in t["churn"].columns
    assert list(t["scoring"].columns) == ["customer_id", "snapshot_date", *features.FEATURES]
    assert 0 < t["churn_rate"] < 1 and 0 < len(t["scoring"]) <= 600
    assert len(t["scoring"]) + t["inactive_not_scored"] == 600
    assert "spend_next" in t["value"].columns
    assert pd.Timestamp(t["cutoff"]) < a.orders["date"].max()


def test_value_window_shrinks_when_history_is_short():
    assert features.plan_windows(800, 90, 365) == (90, 365, 435)
    c, v, train = features.plan_windows(200, 90, 365)
    assert v < 365 and train >= 30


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


def test_example_analyze_export_and_build(env):
    c, h, ws = env
    r = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h)
    assert r.status_code == 201, r.text
    src = r.json()
    base = f"/api/v1/data-sources/{src['id']}/customers"

    a = c.post(f"{base}/analyze", json={}, headers=h)
    assert a.status_code == 200, a.text
    body = a.json()
    assert body["kpis"]["customers"] > 1000 and body["segments"] and body["cohorts"]["rows"]

    e = c.post(f"{base}/export", json={"kind": "segments"}, headers=h)
    assert e.status_code == 200 and e.headers["content-type"].startswith("text/csv")
    assert e.text.lstrip("﻿").splitlines()[0].startswith("customer_id,recency_days,frequency")
    w = c.post(f"{base}/export", json={"kind": "watch_list"}, headers=h)
    assert w.status_code == 200 and "lapse_ratio" in w.text.splitlines()[0]

    b = c.post(f"{base}/build", json={"lang": "es"}, headers=h)
    assert b.status_code == 201, b.text
    out = b.json()
    assert out["training_rows"] > 100 and out["scoring_rows"] > 50
    assert len(out["cutoffs"]) >= 2 and out["value_target"] == "spend_next"
    spec = c.get(f"/api/v1/pipeline-specs/{out['churn_pipeline_spec_id']}", headers=h)
    assert spec.status_code == 200 and spec.json()["name"] == "Riesgo de abandono"
    names = [d["name"] for d in c.get(f"/api/v1/workspaces/{ws}/data-sources", headers=h).json()]
    assert any(n.endswith("clientes hoy") for n in names)


def test_coded_errors_over_http(env):
    c, h, ws = env
    r = c.post(
        f"/api/v1/data-sources/00000000-0000-4000-8000-000000000000/customers/analyze", json={}, headers=h
    )
    assert r.status_code == 404
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    bad = c.post(
        f"/api/v1/data-sources/{src['id']}/customers/analyze",
        json={"mapping": {"customer": "nope", "date": "order_date", "amount": "amount"}},
        headers=h,
    )
    assert bad.status_code == 422 and bad.json()["code"] == "customers_mapping_invalid"
    win = c.post(f"/api/v1/data-sources/{src['id']}/customers/analyze", json={"churn_days": 3}, headers=h)
    assert win.status_code == 422 and win.json()["code"] == "customers_window_invalid"


# ------------------------------------------------- review fixes (security)


def test_exports_neutralise_formulas_in_every_text_cell():
    orders = pd.DataFrame(
        {
            "customer": ["=cmd|' /C calc'!A0", "+1", "@x", "-2", "ok"] * 3,
            "date": pd.to_datetime(["2026-01-01", "2026-02-01", "2026-03-01"]).repeat(5),
            "amount": 10.0,
        }
    )
    a = service.analyse(orders.assign(date=orders["date"].astype(str)), None, **CAPS)
    for watch in (False, True):
        text = service.segments_csv(a.summary, watch_only=watch)
        for line in text.splitlines()[1:]:
            first = line.split(",")[0]
            assert not first.startswith(("=", "+", "-", "@")), line
    assert "'=cmd" in service.segments_csv(a.summary)


def test_channels_are_capped_and_the_main_one_is_the_most_frequent():
    rows = []
    for i in range(40):
        rows.append(("a", f"2026-01-{i % 28 + 1:02d}", 5.0, f"ch{i}"))
    rows += [("b", "2026-01-02", 5.0, "email"), ("b", "2026-01-03", 5.0, "email"), ("b", "2026-01-04", 5.0, "ads")]
    df = pd.DataFrame(rows, columns=["customer", "date", "amount", "channel"])
    df["date"] = pd.to_datetime(df["date"])
    t = features.customer_table(df, pd.Timestamp("2026-02-01"))
    assert t.loc["b", "main_channel"] == "email"
    assert t["main_channel"].nunique() <= features.MAX_CHANNELS + 1
    assert t.loc["a", "main_channel"] in {"other"} | {f"ch{i}" for i in range(40)}


def _csv_count(c, h, ws) -> int:
    return len(c.get(f"/api/v1/workspaces/{ws}/data-sources", headers=h).json())


def test_build_checks_room_for_three_datasets_upfront(env, monkeypatch):
    from pycaret_server.api import customers as api_customers

    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    before = _csv_count(c, h, ws)
    seen = {}

    def refuse(db, ws_id, adding=1):
        seen["adding"] = adding
        raise ApiError(402, "plan_limit", "full")

    from pycaret_server.errors import ApiError

    monkeypatch.setattr(api_customers, "check_dataset_count", refuse)
    r = c.post(f"/api/v1/data-sources/{src['id']}/customers/build", json={}, headers=h)
    assert r.status_code == 402 and seen["adding"] == 3
    assert _csv_count(c, h, ws) == before


def test_build_removes_what_it_created_when_it_fails_midway(env, monkeypatch):
    from pycaret_server.api import customers as api_customers
    from pycaret_server.errors import ApiError

    c, h, ws = env
    src = c.post(f"/api/v1/workspaces/{ws}/customers/example", headers=h).json()
    before = _csv_count(c, h, ws)
    real = api_customers.register_received
    calls = {"n": 0}

    async def flaky(**kw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise ApiError(402, "plan_limit", "full")
        return await real(**kw)

    monkeypatch.setattr(api_customers, "register_received", flaky)
    r = c.post(f"/api/v1/data-sources/{src['id']}/customers/build", json={}, headers=h)
    assert r.status_code == 402 and calls["n"] == 3
    assert _csv_count(c, h, ws) == before
