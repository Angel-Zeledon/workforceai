"""Semantic models: spec validation, joins, fan-out guard, governed metrics, time helpers (pure, no DB)."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from pycaret_server.ask_data import executor
from pycaret_server.metrics.compute import Resolved
from pycaret_server.semantic import formula
from pycaret_server.semantic.query import resolve_query
from pycaret_server.semantic.spec import SemanticError, normalise_spec

ORDERS = pd.DataFrame(
    {
        "order_id": ["o1", "o2", "o3", "o4", "o5", "o6", "o7"],
        "customer_id": ["c1", "c2", "c1", "c3", "c1", "c2", "c4"],
        "date": ["2024-01-15", "2024-02-10", "2024-02-20", "2024-04-05", "2025-01-12", "2025-02-03", "2025-04-09"],
        "amount": [100.0, 200.0, 50.0, 300.0, 120.0, 220.0, 400.0],
        "status": ["paid", "paid", "cancelled", "paid", "paid", "paid", "paid"],
    }
)
CUSTOMERS = pd.DataFrame({"id": ["c1", "c2", "c3", "c4"], "country": ["ES", "ES", "FR", "DE"]})
RETURNS = pd.DataFrame({"return_id": ["r1", "r2", "r3"], "order_id": ["o1", "o4", "o7"], "refund": [30.0, 100.0, 40.0]})
FRAMES = {"orders": ORDERS, "customers": CUSTOMERS, "returns": RETURNS}


def _prepared(frames=None):
    out = {}
    for k, df in (frames or FRAMES).items():
        p = executor.prepare(df.copy())
        out[k] = (p.df, {c.name: c.kind for c in p.columns}, False)
    return out


def _spec(extra_measures=(), frames=None, rels=None):
    prep = _prepared(frames)
    schemas = {k: [executor.Column(c, kd) for c, kd in v[1].items()] for k, v in prep.items()}
    spec = normalise_spec(
        {
            "entities": [{"key": k, "data_source_id": k} for k in prep],
            "relationships": rels
            if rels is not None
            else [
                {"id": "o_c", "from_entity": "orders", "from_column": "customer_id", "to_entity": "customers", "to_column": "id", "cardinality": "many_to_one"},
                {"id": "r_o", "from_entity": "returns", "from_column": "order_id", "to_entity": "orders", "to_column": "order_id", "cardinality": "many_to_one"},
            ],
            "measures": [
                {"key": "revenue", "kind": "aggregate", "entity": "orders", "agg": "sum", "expression": "amount"},
                {"key": "refunds", "kind": "aggregate", "entity": "returns", "agg": "sum", "expression": "refund"},
                {"key": "n_customers", "kind": "aggregate", "entity": "customers", "agg": "count", "unit": "count"},
                {"key": "orders_n", "kind": "aggregate", "entity": "orders", "agg": "count_distinct", "column": "order_id"},
                {"key": "prev", "kind": "formula", "formula": "prev_period(revenue)"},
                {"key": "ytd", "kind": "formula", "formula": "ytd(revenue)"},
                {"key": "roll3", "kind": "formula", "formula": "rolling(revenue, 3)"},
                {"key": "avg3", "kind": "formula", "formula": "rolling_avg(revenue, 3)"},
                {"key": "yoy", "kind": "formula", "formula": "yoy(revenue)"},
                {"key": "yoyg", "kind": "formula", "formula": "yoy_growth(revenue)"},
                {"key": "net", "kind": "formula", "formula": "revenue - refunds"},
                *extra_measures,
            ],
        },
        schemas,
    )
    return spec, prep


def _run(spec, prep, request, catalogs=None, **kw):
    return resolve_query(spec, request, lambda k: prep[k], catalogs=catalogs, **kw)


def _table(res):
    keys = [c["key"] for c in res["columns"]]
    return [dict(zip(keys, r)) for r in res["rows"]]


def test_measure_by_dimension_of_another_entity():
    spec, prep = _spec()
    res = _run(spec, prep, {"measures": ["revenue"], "dimensions": [{"entity": "customers", "column": "country"}]})
    got = {r["customers.country"]: r["revenue"] for r in _table(res)}
    assert got == {"ES": 690, "FR": 300, "DE": 400}
    assert res["explain"]["paths"]["orders"]["customers"] == ["o_c"]


def test_two_facts_never_multiply_each_other():
    spec, prep = _spec()
    res = _run(spec, prep, {"measures": ["revenue", "refunds", "net"], "dimensions": [{"entity": "customers", "column": "country"}]})
    got = {r["customers.country"]: (r["revenue"], r["refunds"], r["net"]) for r in _table(res)}
    assert got == {"ES": (690, 30, 660), "FR": (300, 100, 200), "DE": (400, 40, 360)}


def test_no_dimension_gives_one_row_and_filters_travel_along_the_path():
    spec, prep = _spec()
    res = _run(spec, prep, {"measures": ["revenue", "orders_n"], "filters": [{"entity": "customers", "column": "country", "op": "eq", "value": "ES"}]})
    assert _table(res) == [{"revenue": 690, "orders_n": 5}]


def test_fan_out_is_refused():
    spec, prep = _spec()
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["n_customers"], "dimensions": [{"entity": "orders", "column": "status"}]})
    assert e.value.kind == "fanout_refused"
    # returns -> orders is many-to-one, so a filter on orders is fine for the refunds
    ok = _run(spec, prep, {"measures": ["refunds"], "dimensions": [{"entity": "customers", "column": "country"}], "filters": [{"entity": "orders", "column": "status", "op": "eq", "value": "paid"}]})
    assert {r["customers.country"]: r["refunds"] for r in _table(ok)} == {"ES": 30, "FR": 100, "DE": 40}
    unrelated = _spec(frames={**FRAMES, "other": pd.DataFrame({"x": ["a"]})}, rels=[])
    with pytest.raises(SemanticError) as e:
        _run(*unrelated, {"measures": ["revenue"], "dimensions": [{"entity": "other", "column": "x"}]})
    assert e.value.kind == "dimension_unreachable"


def test_duplicate_key_on_the_one_side_is_refused_with_the_count():
    dup = pd.concat([CUSTOMERS, CUSTOMERS.iloc[[0]]], ignore_index=True)
    spec, prep = _spec(frames={**FRAMES, "customers": dup})
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["revenue"], "dimensions": [{"entity": "customers", "column": "country"}]})
    assert e.value.kind == "key_not_unique" and e.value.params["duplicates"] == 1


def test_time_helpers_on_a_monthly_axis_with_empty_periods():
    spec, prep = _spec()
    req = {
        "measures": ["revenue", "prev", "ytd", "roll3", "avg3", "yoy", "yoyg"],
        "dimensions": [{"entity": "orders", "column": "date", "level": "month"}],
        "limit": 1000,
    }
    res = _run(spec, prep, req)
    t = {r["orders.date@month"]: r for r in _table(res)}
    assert len(t) == 16 and "2024-03" in t and t["2024-03"]["revenue"] == 0  # empty periods appear
    assert t["2024-02"]["revenue"] == 250 and t["2024-02"]["prev"] == 100
    assert t["2024-01"]["prev"] is None  # nothing before the data starts
    assert t["2024-04"]["ytd"] == 650 and t["2025-02"]["ytd"] == 340 and t["2025-04"]["ytd"] == 740
    assert t["2024-04"]["roll3"] == 550 and t["2024-01"]["roll3"] == 100
    assert t["2024-04"]["avg3"] == pytest.approx(550 / 3)
    assert t["2025-02"]["yoy"] == 250 and t["2024-01"]["yoy"] is None
    assert t["2025-02"]["yoyg"] == pytest.approx(220 / 250 - 1)
    assert t["2025-03"]["yoyg"] is None  # 0 / 0 is missing, not an error
    assert res["explain"]["time_axis"] == "orders.date@month"
    assert [r["orders.date@month"] for r in _table(res)][:3] == ["2024-01", "2024-02", "2024-03"]


def test_time_helpers_per_group_and_whole_period_filter_after_calculation():
    spec, prep = _spec()
    req = {
        "measures": ["revenue", "yoyg"],
        "dimensions": [{"entity": "customers", "column": "country"}, {"entity": "orders", "column": "date", "level": "year"}],
        "filters": [{"entity": "orders", "column": "date", "op": "gte", "value": "2025-01-01"}],
    }
    t = _table(_run(spec, prep, req))
    es = [r for r in t if r["customers.country"] == "ES"]
    assert [r["orders.date@year"] for r in es] == ["2025"]  # 2024 filtered out AFTER the calculation
    assert es[0]["revenue"] == 340 and es[0]["yoyg"] == pytest.approx(340 / 350 - 1)


def test_time_helper_without_a_date_axis_or_on_a_wrong_grain_is_refused():
    spec, prep = _spec()
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["ytd"], "dimensions": [{"entity": "customers", "column": "country"}]})
    assert e.value.kind == "time_axis_required"
    spec, prep = _spec([{"key": "m2d", "kind": "formula", "formula": "mtd(revenue)"}])
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["m2d"], "dimensions": [{"entity": "orders", "column": "date", "level": "month"}]})
    assert e.value.kind == "grain_unsupported"
    day = _table(_run(spec, prep, {"measures": ["m2d"], "dimensions": [{"entity": "orders", "column": "date", "level": "day"}], "limit": 1000}))
    assert next(r for r in day if r["orders.date@day"] == "2024-02-20")["m2d"] == 250


def _paid(spec_over=None):
    s = {"aggregation": "sum", "expression": "amount", "filters": [{"column": "status", "op": "eq", "value": "paid"}], "unit": "money", "currency": None}
    return Resolved(id="m1", slug="paid_rev", name="Paid revenue", version=2, spec={**s, **(spec_over or {})}, approved_by="Ana")


def test_a_measure_can_use_an_approved_governed_metric_and_time_helpers_apply_to_it():
    cnt = Resolved(id="m2", slug="rows", name="Rows", version=1, spec={"aggregation": "count", "expression": None, "column": None, "filters": [], "unit": "count"})
    ratio = Resolved(
        id="m3", slug="avg_paid", name="Average paid", version=1,
        spec={"aggregation": "ratio", "numerator": "paid_rev", "denominator": "rows", "filters": [], "unit": "money"},
        components={"paid_rev": _paid(), "rows": cnt},
    )
    cat = {"orders": {"paid_rev": _paid(), "avg_paid": ratio}}
    prep = _prepared()
    schemas = {k: [executor.Column(c, kd) for c, kd in v[1].items()] for k, v in prep.items()}
    spec = normalise_spec(
        {
            "entities": [{"key": "orders", "data_source_id": "orders"}],
            "measures": [
                {"key": "paid", "kind": "metric", "entity": "orders", "metric": "paid_rev"},
                {"key": "avg_paid", "kind": "metric", "entity": "orders", "metric": "avg_paid"},
                {"key": "paid_ytd", "kind": "formula", "formula": "ytd(paid)"},
            ],
        },
        {"orders": schemas["orders"]},
        cat,
    )
    res = _run(spec, prep, {"measures": ["paid", "avg_paid"]}, catalogs=cat)
    row = _table(res)[0]
    assert row["paid"] == 1340 and row["avg_paid"] == pytest.approx(1340 / 7)
    assert [m["slug"] for m in res["explain"]["metrics"]] == ["paid_rev", "avg_paid"] or {m["slug"] for m in res["explain"]["metrics"]} == {"paid_rev", "avg_paid"}
    res = _run(spec, prep, {"measures": ["paid_ytd"], "dimensions": [{"entity": "orders", "column": "date", "level": "year"}]}, catalogs=cat)
    assert {r["orders.date@year"]: r["paid_ytd"] for r in _table(res)} == {"2024": 600, "2025": 740}
    # An unapproved / unknown metric is refused when saving, and when it is withdrawn later.
    with pytest.raises(SemanticError) as e:
        normalise_spec({"entities": [{"key": "orders", "data_source_id": "orders"}], "measures": [{"key": "x", "kind": "metric", "entity": "orders", "metric": "nope"}]}, {"orders": schemas["orders"]}, cat)
    assert e.value.kind == "metric_not_approved"
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["paid"]}, catalogs={"orders": {}})
    assert e.value.kind == "metric_unavailable"


def test_count_distinct_over_a_rolling_window():
    spec, prep = _spec([{"key": "cust_roll", "kind": "formula", "formula": "rolling(buyers, 12)"}, {"key": "buyers", "kind": "aggregate", "entity": "orders", "agg": "count_distinct", "column": "customer_id"}])
    res = _run(spec, prep, {"measures": ["cust_roll"], "dimensions": [{"entity": "orders", "column": "date", "level": "month"}], "limit": 1000})
    t = {r["orders.date@month"]: r["cust_roll"] for r in _table(res)}
    assert t["2024-02"] == 2 and t["2024-04"] == 3 and t["2025-01"] == 3  # not a sum of monthly distincts


def test_spec_validation_is_strict_and_coded():
    prep = _prepared()
    schemas = {k: [executor.Column(c, kd) for c, kd in v[1].items()] for k, v in prep.items()}

    def kind(raw):
        with pytest.raises(SemanticError) as e:
            normalise_spec(raw, schemas)
        return e.value.kind

    ents = [{"key": k, "data_source_id": k} for k in prep]
    rel = lambda i, a, ac, b, bc, card="many_to_one", **x: {"id": i, "from_entity": a, "from_column": ac, "to_entity": b, "to_column": bc, "cardinality": card, **x}  # noqa: E731
    assert kind({"entities": ents, "bogus": 1}) == "invalid"
    assert kind({"entities": [{"key": "orders", "data_source_id": "nope"}]}) == "data_source_unknown"
    assert kind({"entities": [{"key": "orders", "data_source_id": "orders", "columns": [{"name": "status", "role": "measure"}]}]}) == "role_mismatch"
    assert kind({"entities": ents, "relationships": [rel("a", "orders", "customer_id", "customers", "nope")]}) == "column_unknown"
    assert kind({"entities": ents, "relationships": [rel("a", "orders", "amount", "customers", "id")]}) == "relationship_invalid"
    two = [rel("a", "orders", "customer_id", "customers", "id"), rel("b", "orders", "status", "customers", "country")]
    assert kind({"entities": ents, "relationships": two}) == "ambiguous_path"
    cyc = [rel("a", "orders", "order_id", "returns", "order_id"), rel("b", "returns", "return_id", "customers", "id"), rel("c", "customers", "id", "orders", "customer_id")]
    assert kind({"entities": ents, "relationships": cyc}) == "cycle"
    m = lambda f: {"entities": ents, "measures": [{"key": "a", "kind": "formula", "formula": f}, {"key": "b", "kind": "formula", "formula": "a + 1"}]}  # noqa: E731
    assert kind(m("b * 2")) == "measure_cycle"
    assert kind(m("zzz + 1")) == "formula_invalid"
    assert kind(m("__import__('os')")) == "formula_invalid"
    bad_agg = {"entities": ents, "measures": [{"key": "a", "kind": "aggregate", "entity": "orders", "agg": "sum", "expression": "status"}]}
    assert kind(bad_agg) == "formula_invalid"
    assert kind({"entities": ents, "measures": [{"key": "a", "kind": "aggregate", "entity": "orders", "agg": "sum", "expression": "nope"}]}) == "column_unknown"


def test_formula_grammar_is_safe():
    assert formula.refs_of(formula.parse("a / (b + [c]) - abs(d)")) == ["a", "b", "c", "d"]
    assert formula.uses_time(formula.parse("1 + yoy(x)")) and not formula.uses_time(formula.parse("1 + x"))
    for bad in ["", "a +", "a b", "foo(1)", "rolling(x)", "rolling(x, 1)", "rolling(x, y)", "x.y", "a;b", "x" * 500, "((((((((((((x))))))))))))", "round(x, 9)"]:
        with pytest.raises(formula.MeasureFormulaError):
            formula.parse(bad)


def test_row_and_request_caps_and_bad_requests():
    spec, prep = _spec()
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["revenue"], "dimensions": [{"entity": "customers", "column": "country"}]}, max_touched=5)
    assert e.value.kind == "too_large"
    for bad in [
        {"measures": []},
        {"measures": ["nope"]},
        {"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "date"}]},
        {"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "status", "level": "month"}]},
        {"measures": ["revenue"], "limit": 0},
        {"measures": ["revenue"], "extra": 1},
        {"measures": ["revenue"], "order": [{"by": "zzz"}]},
        {"measures": ["revenue"], "use_relationships": ["zzz"]},
    ]:
        with pytest.raises(SemanticError):
            _run(spec, prep, bad)
    res = _run(spec, prep, {"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "status"}], "order": [{"by": "revenue", "direction": "asc"}], "limit": 1})
    assert res["row_count"] == 2 and res["truncated"] and _table(res)[0]["orders.status"] == "cancelled"


def test_inactive_relationship_is_used_only_when_asked():
    rels = [
        {"id": "o_c", "from_entity": "orders", "from_column": "customer_id", "to_entity": "customers", "to_column": "id", "cardinality": "many_to_one", "active": False},
    ]
    spec, prep = _spec(rels=rels)
    with pytest.raises(SemanticError) as e:
        _run(spec, prep, {"measures": ["revenue"], "dimensions": [{"entity": "customers", "column": "country"}]})
    assert e.value.kind == "dimension_unreachable"
    res = _run(spec, prep, {"measures": ["revenue"], "dimensions": [{"entity": "customers", "column": "country"}], "use_relationships": ["o_c"]})
    assert len(res["rows"]) == 3
    assert not math.isnan(sum(r[1] for r in res["rows"]))
