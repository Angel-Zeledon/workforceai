"""Every Prepare-data operation on plain pandas tables, plus caps and warnings."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import pytest

from pycaret_server.dataprep import engine
from pycaret_server.dataprep.errors import DataPrepError
from pycaret_server.dataprep.recipe import MAX_STEPS, validate_recipe


def run(steps, tables, *, target=None, limits=None, **lim):
    recipe = {
        "version": 1,
        "target": target,
        "inputs": [{"alias": a, "data_source_id": a} for a in tables],
        "steps": steps,
    }
    lm = limits or engine.Limits(**lim)
    return engine.run(recipe, lambda a: tables[a].copy(), lm)


def ok(steps, tables, **kw) -> pd.DataFrame:
    res = run(steps, tables, **kw)
    assert res.error is None, res.error
    assert res.frame is not None
    return res.frame


def codes(res) -> list[str]:
    return [w["code"] for w in res.warnings]


@pytest.fixture
def orders():
    return pd.DataFrame(
        {
            "order_id": [1, 2, 3, 4, 5],
            "cust": [10, 10, 20, 30, None],
            "amount": [5.0, 7.5, 3.0, 9.0, 1.0],
            "day": ["2024-01-01", "2024-01-05", "2024-01-09", "2024-02-01", "2024-02-02"],
        }
    )


@pytest.fixture
def custs():
    return pd.DataFrame({"id": [10, 20, 40], "name": ["Ann", "Bob", "Dee"], "amount": [1, 2, 3]})


def join(how="left", **extra):
    return [
        {
            "id": "j",
            "op": "join",
            "source": "orders",
            "with": "custs",
            "how": how,
            "keys": [{"left": "cust", "right": "id"}],
            **extra,
        }
    ]


# -------------------------------------------------------------------- joins


def test_left_join_keeps_every_left_row_in_order(orders, custs):
    out = ok(join("left"), {"orders": orders, "custs": custs})
    assert out["order_id"].tolist() == [1, 2, 3, 4, 5]
    assert out["name"].tolist()[:3] == ["Ann", "Ann", "Bob"]
    assert pd.isna(out["name"][3]) and pd.isna(out["name"][4])
    assert "id" not in out.columns  # the right key lives on as "cust"
    assert out["amount_right"].tolist()[:3] == [1, 1, 2]  # clashing name gets the suffix
    assert "amount" in out.columns


def test_inner_join_drops_unmatched(orders, custs):
    out = ok(join("inner"), {"orders": orders, "custs": custs})
    assert out["order_id"].tolist() == [1, 2, 3]


def test_right_join_adds_unmatched_right_rows_with_their_key(orders, custs):
    out = ok(join("right"), {"orders": orders, "custs": custs})
    assert len(out) == 4  # 3 matches + Dee
    dee = out[out["name"] == "Dee"].iloc[0]
    assert dee["cust"] == 40 and pd.isna(dee["order_id"])


def test_outer_join_has_both_sides(orders, custs):
    out = ok(join("outer"), {"orders": orders, "custs": custs})
    assert len(out) == 6  # 3 matches + 2 left only (30, null) + Dee
    assert set(out["order_id"].dropna()) == {1, 2, 3, 4, 5}
    assert "Dee" in set(out["name"])


def test_empty_keys_never_match(orders):
    other = pd.DataFrame({"id": [None, 10.0], "tag": ["null-row", "ten"]})
    res = run(join("inner"), {"orders": orders, "custs": other.rename(columns={})})
    assert res.error is None
    assert res.frame["order_id"].tolist() == [1, 2]
    assert "join_null_keys" in codes(res)


def test_multi_key_join():
    a = pd.DataFrame({"k1": [1, 1, 2], "k2": ["x", "y", "x"], "v": [1, 2, 3]})
    b = pd.DataFrame({"j1": [1, 2], "j2": ["y", "x"], "w": [10, 20]})
    steps = [
        {
            "id": "j",
            "op": "join",
            "source": "a",
            "with": "b",
            "how": "inner",
            "keys": [{"left": "k1", "right": "j1"}, {"left": "k2", "right": "j2"}],
        }
    ]
    out = ok(steps, {"a": a, "b": b})
    assert out[["v", "w"]].values.tolist() == [[2, 10], [3, 20]]


def test_key_type_mismatch_is_refused(orders):
    text_ids = pd.DataFrame({"id": ["10", "20"], "name": ["a", "b"]})
    res = run(join(), {"orders": orders, "custs": text_ids})
    assert res.error["code"] == "dataprep_join_key_type_mismatch"
    assert (
        res.error["params"]["left_type"] == "number" and res.error["params"]["right_type"] == "text"
    )
    assert res.error["step"] == "j"


def test_coerce_keys_matches_as_text_and_warns(orders):
    text_ids = pd.DataFrame({"id": ["10", "20"], "name": ["a", "b"]})
    res = run(join(coerce_keys=True), {"orders": orders, "custs": text_ids})
    assert res.error is None
    assert res.frame["name"].tolist()[:3] == ["a", "a", "b"]
    assert "join_coerced_keys" in codes(res)


def test_int_and_float_keys_match(orders):
    f = pd.DataFrame({"id": [10.0, 20.0], "n": ["a", "b"]})
    out = ok(join("inner"), {"orders": orders, "custs": f})
    assert len(out) == 3


def test_duplicate_right_keys_warn_and_multiply_rows(orders):
    dup = pd.DataFrame({"id": [20, 20, 10], "tag": ["a", "b", "c"]})
    res = run(join("left"), {"orders": orders, "custs": dup})
    assert res.error is None
    assert len(res.frame) == 6  # order 3 appears twice
    assert "join_duplicate_keys" in codes(res) and "join_rows_multiplied" in codes(res)
    assert "join_repeated_both_sides" not in codes(res)
    mult = next(w for w in res.warnings if w["code"] == "join_rows_multiplied")
    assert mult["params"] == {"rows_in": 5, "rows_out": 6}


def test_many_to_many_is_named(orders):
    dup = pd.DataFrame({"id": [10, 10], "tag": ["a", "b"]})
    res = run(join("inner"), {"orders": orders, "custs": dup})
    assert "join_repeated_both_sides" in codes(res)
    assert len(res.frame) == 4


def test_no_match_warns(orders):
    other = pd.DataFrame({"id": [99], "tag": ["z"]})
    res = run(join("inner"), {"orders": orders, "custs": other})
    assert "join_no_match" in codes(res)


def test_join_size_is_counted_before_merging():
    a = pd.DataFrame({"k": [1] * 1000, "x": range(1000)})
    b = pd.DataFrame({"k": [1] * 1000, "y": range(1000)})
    steps = [
        {
            "id": "j",
            "op": "join",
            "source": "a",
            "with": "b",
            "how": "inner",
            "keys": [{"left": "k", "right": "k"}],
        }
    ]
    res = run(steps, {"a": a, "b": b}, max_rows=100_000)
    assert res.error["code"] == "dataprep_rows_over_cap"
    assert res.error["params"]["rows"] == 1_000_000 and res.error["step"] == "j"


def test_join_unknown_key_columns(orders, custs):
    steps = join()
    steps[0]["keys"] = [{"left": "nope", "right": "id"}]
    assert run(steps, {"orders": orders, "custs": custs}).error["code"] == "dataprep_unknown_column"
    steps[0]["keys"] = [{"left": "cust", "right": "nope"}]
    assert run(steps, {"orders": orders, "custs": custs}).error["code"] == "dataprep_unknown_column"


def test_join_that_would_duplicate_column_names_is_refused(orders):
    clash = pd.DataFrame({"id": [10], "amount": [1], "amount_right": [2]})
    res = run(join(), {"orders": orders, "custs": clash})
    assert res.error["code"] == "dataprep_duplicate_column"


# ----------------------------------------------------------------- as-of join


def events():
    return pd.DataFrame(
        {"cust": [1, 1, 2], "when": ["2024-03-10", "2024-01-05", "2024-03-01"], "id": [1, 2, 3]}
    )


def prices():
    return pd.DataFrame(
        {
            "cust": [1, 1, 2],
            "since": ["2024-01-01", "2024-03-01", "2024-02-01"],
            "plan": ["basic", "pro", "team"],
        }
    )


def asof(direction="backward", **extra):
    return [
        {
            "id": "j",
            "op": "join",
            "source": "events",
            "with": "prices",
            "how": "left",
            "keys": [{"left": "cust", "right": "cust"}],
            "as_of": {"left": "when", "right": "since", "direction": direction, **extra},
        }
    ]


def test_as_of_join_takes_the_latest_row_at_or_before_each_date():
    out = ok(asof(), {"events": events(), "prices": prices()})
    assert out["id"].tolist() == [1, 2, 3]  # left order kept
    assert out["plan"].tolist() == ["pro", "basic", "team"]


def test_as_of_join_forward_warns_about_the_future():
    res = run(asof("forward"), {"events": events(), "prices": prices()})
    assert "leak_future_as_of" in codes(res)
    assert res.frame["plan"].tolist()[1] == "pro"  # next price after 2024-01-05


def test_as_of_tolerance_limits_how_old_a_match_may_be():
    out = ok(asof(tolerance_days=10), {"events": events(), "prices": prices()})
    assert out["plan"].tolist()[:2] == ["pro", "basic"]
    assert out["plan"].isna().tolist() == [False, False, True]  # customer 2's price is 29 days old


def test_as_of_tolerance_exact():
    out = ok(asof(tolerance_days=40), {"events": events(), "prices": prices()})
    assert out["plan"].tolist() == ["pro", "basic", "team"]


def test_as_of_inner_drops_rows_without_a_match():
    ev = events()
    ev.loc[1, "when"] = "2023-12-01"  # before any price of customer 1
    steps = asof()
    steps[0]["how"] = "inner"
    out = ok(steps, {"events": ev, "prices": prices()})
    assert out["id"].tolist() == [1, 3]


def test_as_of_needs_dates_or_numbers():
    ev = events()
    ev["when"] = ["not a date", "x", "y"]
    res = run(asof(), {"events": ev, "prices": prices()})
    assert res.error["code"] == "dataprep_asof_key_type"


def test_as_of_numeric_keys():
    a = pd.DataFrame({"t": [5, 15], "v": [1, 2]})
    b = pd.DataFrame({"t": [0, 10], "w": ["x", "y"]})
    steps = [
        {
            "id": "j",
            "op": "join",
            "source": "a",
            "with": "b",
            "how": "left",
            "keys": [],
            "as_of": {"left": "t", "right": "t", "direction": "backward"},
        }
    ]
    assert ok(steps, {"a": a, "b": b})["w"].tolist() == ["x", "y"]


# -------------------------------------------------------------------- union


def test_union_stacks_and_aligns_by_name():
    a = pd.DataFrame({"x": [1], "y": ["a"]})
    b = pd.DataFrame({"y": ["b"], "z": [9]})
    res = run([{"id": "u", "op": "union", "source": "a", "with": "b"}], {"a": a, "b": b})
    assert res.frame.columns.tolist() == ["x", "y", "z"]
    assert res.frame["y"].tolist() == ["a", "b"]
    assert "union_columns_differ" in codes(res)


def test_union_origin_column():
    a = pd.DataFrame({"x": [1]})
    b = pd.DataFrame({"x": [2]})
    out = ok(
        [{"id": "u", "op": "union", "source": "a", "with": "b", "origin_column": "from"}],
        {"a": a, "b": b},
    )
    assert out["from"].tolist() == ["a", "b"]


def test_union_with_nothing_in_common_is_refused():
    res = run(
        [{"id": "u", "op": "union", "source": "a", "with": "b"}],
        {"a": pd.DataFrame({"x": [1]}), "b": pd.DataFrame({"y": [1]})},
    )
    assert res.error["code"] == "dataprep_union_no_common_columns"


def test_union_row_cap():
    a = pd.DataFrame({"x": range(60)})
    res = run([{"id": "u", "op": "union", "source": "a", "with": "a"}], {"a": a}, max_rows=100)
    assert res.error["code"] == "dataprep_rows_over_cap"


# ------------------------------------------------------------------- filter


def flt(*conds, mode="all"):
    return [
        {"id": "f", "op": "filter", "source": "orders", "mode": mode, "conditions": list(conds)}
    ]


def c(column, operator, value=None):
    d = {"column": column, "operator": operator}
    if value is not None:
        d["value"] = value
    return d


def test_filter_numbers(orders):
    assert ok(flt(c("amount", "gt", 5)), {"orders": orders})["order_id"].tolist() == [2, 4]
    assert ok(flt(c("amount", "gte", 5)), {"orders": orders})["order_id"].tolist() == [1, 2, 4]
    assert ok(flt(c("amount", "lt", 3)), {"orders": orders})["order_id"].tolist() == [5]
    assert ok(flt(c("amount", "eq", "7.5")), {"orders": orders})["order_id"].tolist() == [2]
    assert ok(flt(c("amount", "ne", 5)), {"orders": orders})["order_id"].tolist() == [2, 3, 4, 5]


def test_filter_nulls_and_in(orders):
    assert ok(flt(c("cust", "is_null")), {"orders": orders})["order_id"].tolist() == [5]
    assert ok(flt(c("cust", "not_null")), {"orders": orders})["order_id"].tolist() == [1, 2, 3, 4]
    assert ok(flt(c("cust", "in", [10, 30])), {"orders": orders})["order_id"].tolist() == [1, 2, 4]
    assert ok(flt(c("cust", "not_in", [10, 30])), {"orders": orders})["order_id"].tolist() == [3, 5]


def test_filter_text(orders):
    names = pd.DataFrame({"n": ["Ann Lee", "bob", None], "orders": [1, 2, 3]})
    f = lambda col, op, v: [
        {"id": "f", "op": "filter", "source": "t", "conditions": [c(col, op, v)]}
    ]  # noqa: E731
    t = {"t": names}
    assert ok(f("n", "contains", "Lee"), t)["orders"].tolist() == [1]
    assert ok(f("n", "not_contains", "Lee"), t)["orders"].tolist() == [2]
    assert ok(f("n", "startswith", "b"), t)["orders"].tolist() == [2]
    assert ok(f("n", "endswith", "ob"), t)["orders"].tolist() == [2]
    assert ok(f("n", "eq", "bob"), t)["orders"].tolist() == [2]
    assert ok(f("n", "ne", "bob"), t)["orders"].tolist() == [1]  # an empty value is not "different"


def test_filter_dates_in_text_columns_compare_as_dates(orders):
    out = ok(flt(c("day", "gte", "2024-01-09")), {"orders": orders})
    assert out["order_id"].tolist() == [3, 4, 5]


def test_filter_any_and_all(orders):
    both = flt(c("amount", "gt", 4), c("cust", "eq", 10))
    assert ok(both, {"orders": orders})["order_id"].tolist() == [1, 2]
    anyof = flt(c("amount", "gt", 8), c("cust", "eq", 20), mode="any")
    assert ok(anyof, {"orders": orders})["order_id"].tolist() == [3, 4]


def test_filter_bad_value_and_unknown_column(orders):
    assert (
        run(flt(c("amount", "gt", "abc")), {"orders": orders}).error["code"]
        == "dataprep_filter_bad_value"
    )
    assert (
        run(flt(c("zzz", "gt", 1)), {"orders": orders}).error["code"] == "dataprep_unknown_column"
    )


def test_filter_that_removes_everything_warns(orders):
    res = run(flt(c("amount", "gt", 1000)), {"orders": orders})
    assert res.error is None and len(res.frame) == 0 and "filter_empty" in codes(res)


# ------------------------------------------------------------ select / rename


def test_select_keep_and_drop(orders):
    keep = ok(
        [{"id": "s", "op": "select", "source": "orders", "columns": ["amount", "order_id"]}],
        {"orders": orders},
    )
    assert keep.columns.tolist() == ["amount", "order_id"]
    drop = ok(
        [{"id": "s", "op": "select", "source": "orders", "mode": "drop", "columns": ["day"]}],
        {"orders": orders},
    )
    assert "day" not in drop.columns
    everything = run(
        [
            {
                "id": "s",
                "op": "select",
                "source": "orders",
                "mode": "drop",
                "columns": list(orders.columns),
            }
        ],
        {"orders": orders},
    )
    assert everything.error["code"] == "dataprep_no_columns"
    assert (
        run(
            [{"id": "s", "op": "select", "source": "orders", "columns": ["nope"]}],
            {"orders": orders},
        ).error["code"]
        == "dataprep_unknown_column"
    )


def test_rename(orders):
    out = ok(
        [
            {
                "id": "r",
                "op": "rename",
                "source": "orders",
                "renames": [{"from": "amount", "to": "total"}],
            }
        ],
        {"orders": orders},
    )
    assert "total" in out.columns and "amount" not in out.columns
    res = run(
        [
            {
                "id": "r",
                "op": "rename",
                "source": "orders",
                "renames": [{"from": "amount", "to": "day"}],
            }
        ],
        {"orders": orders},
    )
    assert res.error["code"] == "dataprep_duplicate_column"


# ----------------------------------------------------------------- group by


def test_group_by_all_aggregations(orders):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [
                {"fn": "count", "column": "*"},
                {"fn": "sum", "column": "amount", "as": "total"},
                {"fn": "mean", "column": "amount"},
                {"fn": "min", "column": "amount"},
                {"fn": "max", "column": "amount"},
                {"fn": "median", "column": "amount"},
                {"fn": "nunique", "column": "day"},
                {"fn": "first", "column": "day"},
                {"fn": "last", "column": "day"},
            ],
        }
    ]
    out = ok(steps, {"orders": orders}).set_index("cust")
    assert out.loc[10, "row_count"] == 2 and out.loc[10, "total"] == 12.5
    assert out.loc[10, "mean_amount"] == 6.25 and out.loc[10, "min_amount"] == 5
    assert out.loc[10, "max_amount"] == 7.5 and out.loc[10, "median_amount"] == 6.25
    assert out.loc[10, "nunique_day"] == 2
    assert out.loc[10, "first_day"] == "2024-01-01" and out.loc[10, "last_day"] == "2024-01-05"
    assert len(out) == 4  # 10, 20, 30 and the empty customer


def test_group_by_without_keys_summarises_everything(orders):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": [],
            "aggregations": [
                {"fn": "count", "column": "*", "as": "n"},
                {"fn": "sum", "column": "amount", "as": "s"},
                {"fn": "first", "column": "day", "as": "f"},
                {"fn": "last", "column": "day", "as": "l"},
            ],
        }
    ]
    out = ok(steps, {"orders": orders})
    assert out.iloc[0].tolist() == [5, 25.5, "2024-01-01", "2024-02-02"]


def test_sum_of_text_is_refused(orders):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [{"fn": "sum", "column": "day"}],
        }
    ]
    res = run(steps, {"orders": orders})
    assert res.error["code"] == "dataprep_group_bad_agg"


def test_group_by_names_must_not_collide(orders):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [{"fn": "sum", "column": "amount", "as": "cust"}],
        }
    ]
    assert run(steps, {"orders": orders}).error["code"] == "dataprep_duplicate_column"


def test_group_by_flags_empty_keys(orders):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [{"fn": "count", "column": "*"}],
        }
    ]
    assert "group_null_keys" in codes(run(steps, {"orders": orders}))


# ------------------------------------------------------------------- pivot


def test_pivot_and_unpivot_round_trip():
    long = pd.DataFrame(
        {"id": [1, 1, 2, 2], "metric": ["a", "b", "a", "b"], "val": [1.0, 2.0, 3.0, 4.0]}
    )
    wide = ok(
        [
            {
                "id": "p",
                "op": "pivot",
                "source": "long",
                "index": ["id"],
                "columns": "metric",
                "values": "val",
                "agg": "sum",
            }
        ],
        {"long": long},
    )
    assert wide.columns.tolist() == ["id", "a", "b"]
    assert wide.values.tolist() == [[1, 1, 2], [2, 3, 4]]
    back = ok(
        [
            {
                "id": "p",
                "op": "pivot",
                "source": "long",
                "index": ["id"],
                "columns": "metric",
                "values": "val",
            },
            {
                "id": "u",
                "op": "unpivot",
                "id_columns": ["id"],
                "value_columns": ["a", "b"],
                "name_column": "metric",
                "value_column": "val",
            },
        ],
        {"long": long},
    )
    assert len(back) == 4 and back.columns.tolist() == ["id", "metric", "val"]


def test_pivot_aggregates_duplicates():
    long = pd.DataFrame({"id": [1, 1], "m": ["a", "a"], "v": [2.0, 4.0]})
    mean = ok(
        [
            {
                "id": "p",
                "op": "pivot",
                "source": "long",
                "index": ["id"],
                "columns": "m",
                "values": "v",
                "agg": "mean",
            }
        ],
        {"long": long},
    )
    assert mean["a"].tolist() == [3.0]


def test_pivot_width_cap():
    df = pd.DataFrame({"id": range(50), "m": [f"c{i}" for i in range(50)], "v": 1.0})
    res = run(
        [
            {
                "id": "p",
                "op": "pivot",
                "source": "df",
                "index": ["id"],
                "columns": "m",
                "values": "v",
            }
        ],
        {"df": df},
        max_pivot_columns=10,
    )
    assert res.error["code"] == "dataprep_pivot_too_wide" and res.error["params"]["count"] == 50


def test_pivot_text_values_with_sum_refused():
    df = pd.DataFrame({"id": [1], "m": ["a"], "v": ["x"]})
    res = run(
        [
            {
                "id": "p",
                "op": "pivot",
                "source": "df",
                "index": ["id"],
                "columns": "m",
                "values": "v",
                "agg": "sum",
            }
        ],
        {"df": df},
    )
    assert res.error["code"] == "dataprep_group_bad_agg"


def test_unpivot_row_cap_and_mixed_types():
    df = pd.DataFrame({"id": range(100), "a": 1, "b": "x"})
    step = {
        "id": "u",
        "op": "unpivot",
        "source": "df",
        "id_columns": ["id"],
        "value_columns": ["a", "b"],
    }
    res = run([step], {"df": df})
    assert "unpivot_mixed_types" in codes(res) and len(res.frame) == 200
    res = run([step], {"df": df}, max_rows=150)
    assert res.error["code"] == "dataprep_rows_over_cap"


# ------------------------------------------------------------------ compute


def test_compute_adds_a_column(orders):
    steps = [
        {
            "id": "c",
            "op": "compute",
            "source": "orders",
            "name": "big",
            "expression": "if(amount > 4, 'yes', 'no')",
        }
    ]
    out = ok(steps, {"orders": orders})
    assert out["big"].tolist() == ["yes", "yes", "no", "yes", "no"]


def test_compute_refuses_an_existing_name_unless_overwrite(orders):
    step = {
        "id": "c",
        "op": "compute",
        "source": "orders",
        "name": "amount",
        "expression": "amount * 2",
    }
    assert run([step], {"orders": orders}).error["code"] == "dataprep_duplicate_column"
    out = ok([{**step, "overwrite": True}], {"orders": orders})
    assert out["amount"].tolist() == [10, 15, 6, 18, 2]


def test_compute_reports_formula_errors_on_the_step(orders):
    steps = [
        {"id": "c1", "op": "compute", "source": "orders", "name": "x", "expression": "amount + 1"},
        {"id": "c2", "op": "compute", "name": "y", "expression": "__import__('os')"},
    ]
    res = run(steps, {"orders": orders})
    assert res.error["code"] == "dataprep_expr_forbidden" and res.error["step"] == "c2"
    assert [s.id for s in res.steps] == ["c1", "c2"] and res.steps[0].error is None


def test_compute_mostly_empty_warns(orders):
    steps = [
        {
            "id": "c",
            "op": "compute",
            "source": "orders",
            "name": "x",
            "expression": "to_number(day)",
        }
    ]
    assert "compute_mostly_empty" in codes(run(steps, {"orders": orders}))


# --------------------------------------------------- sort / dedupe / sample


def test_sort_is_stable_and_puts_empty_last(orders):
    out = ok(
        [
            {
                "id": "s",
                "op": "sort",
                "source": "orders",
                "by": [{"column": "cust", "ascending": False}],
            }
        ],
        {"orders": orders},
    )
    assert out["order_id"].tolist() == [4, 3, 1, 2, 5]
    out = ok(
        [
            {
                "id": "s",
                "op": "sort",
                "source": "orders",
                "by": [{"column": "cust"}, {"column": "amount", "ascending": False}],
            }
        ],
        {"orders": orders},
    )
    assert out["order_id"].tolist() == [2, 1, 3, 4, 5]


def test_dedupe(orders):
    d = lambda **k: ok([{"id": "d", "op": "dedupe", "source": "orders", **k}], {"orders": orders})[
        "order_id"
    ].tolist()  # noqa: E731
    assert d(columns=["cust"]) == [1, 3, 4, 5]
    assert d(columns=["cust"], keep="last") == [2, 3, 4, 5]
    assert d(columns=["cust"], keep="none") == [3, 4, 5]
    assert d() == [1, 2, 3, 4, 5]


def test_sample_is_deterministic(orders):
    s = lambda **k: ok([{"id": "s", "op": "sample", "source": "orders", **k}], {"orders": orders})[
        "order_id"
    ].tolist()  # noqa: E731
    assert s(n=2, seed=1) == s(n=2, seed=1) and len(s(n=2, seed=1)) == 2
    assert len(s(fraction=0.4, seed=3)) == 2
    res = run([{"id": "s", "op": "sample", "source": "orders", "n": 50}], {"orders": orders})
    assert len(res.frame) == 5 and "sample_all" in codes(res)


# ------------------------------------------------------------- the step list


def test_steps_chain_and_report_rows_and_previews(orders, custs):
    steps = [
        {"id": "f", "op": "filter", "source": "orders", "conditions": [c("amount", "gt", 2)]},
        {
            "id": "j",
            "op": "join",
            "with": "custs",
            "how": "left",
            "keys": [{"left": "cust", "right": "id"}],
        },
        {"id": "s", "op": "select", "columns": ["order_id", "name"]},
    ]
    res = run(steps, {"orders": orders, "custs": custs}, preview_rows=2)
    assert res.error is None
    assert [(s.id, s.rows_in, s.rows_out) for s in res.steps] == [
        ("f", 5, 4),
        ("j", 4, 4),
        ("s", 4, 4),
    ]
    assert len(res.steps[0].preview) == 2 and res.steps[2].columns == [
        {"name": "order_id", "type": "number"},
        {"name": "name", "type": "text"},
    ]
    assert res.frame.columns.tolist() == ["order_id", "name"]


def test_a_failing_step_stops_the_run_after_the_good_ones(orders):
    steps = [
        {"id": "f", "op": "filter", "source": "orders", "conditions": [c("amount", "gt", 2)]},
        {"id": "s", "op": "select", "columns": ["nope"]},
        {"id": "r", "op": "sort", "by": [{"column": "amount"}]},
    ]
    res = run(steps, {"orders": orders})
    assert res.frame is None and res.error["step"] == "s"
    assert [s.id for s in res.steps] == ["f", "s"]


def test_summarise_then_join_back(orders, custs):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [{"fn": "sum", "column": "amount", "as": "spent"}],
        },
        {
            "id": "j",
            "op": "join",
            "source": "custs",
            "with": "g",
            "how": "left",
            "keys": [{"left": "id", "right": "cust"}],
        },
    ]
    out = ok(steps, {"orders": orders, "custs": custs})
    assert out[["id", "spent"]].values.tolist()[:2] == [[10, 12.5], [20, 3.0]]
    assert pd.isna(out["spent"][2])


def test_steps_nothing_reads_are_not_run(orders):
    steps = [
        {"id": "a", "op": "sort", "source": "orders", "by": [{"column": "amount"}]},
        {"id": "b", "op": "select", "source": "orders", "columns": ["nope"]},
        {"id": "c", "op": "sample", "source": "a", "n": 2},
    ]
    recipe = {
        "version": 1,
        "inputs": [{"alias": "orders", "data_source_id": "x"}],
        "steps": steps,
        "output": "c",
    }
    res = engine.run(recipe, lambda a: orders.copy())
    assert res.error is None and [s.id for s in res.steps] == ["a", "c"]


# ------------------------------------------------------------------ leakage


def test_aggregating_the_target_warns(orders):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [{"fn": "mean", "column": "amount"}],
        }
    ]
    assert "leak_target_aggregate" in codes(run(steps, {"orders": orders}, target="amount"))
    assert "leak_target_aggregate" not in codes(run(steps, {"orders": orders}))


def test_a_formula_with_the_target_warns(orders):
    steps = [
        {"id": "c", "op": "compute", "source": "orders", "name": "z", "expression": "amount * 2"}
    ]
    assert "leak_target_expression" in codes(run(steps, {"orders": orders}, target="amount"))


def test_target_leak_travels_through_a_join(orders, custs):
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "orders",
            "keys": ["cust"],
            "aggregations": [{"fn": "mean", "column": "amount", "as": "m"}],
        },
        {
            "id": "j",
            "op": "join",
            "source": "custs",
            "with": "g",
            "how": "left",
            "keys": [{"left": "id", "right": "cust"}],
        },
    ]
    res = run(steps, {"orders": orders, "custs": custs}, target="amount")
    assert [w["step"] for w in res.warnings if w["code"] == "leak_target_aggregate"] == ["g", "j"]


def test_summary_of_dated_rows_joined_back_without_as_of_warns():
    base = pd.DataFrame(
        {"cust": [1, 2], "signup_date": ["2024-01-01", "2024-02-01"], "churned": [0, 1]}
    )
    events = pd.DataFrame(
        {
            "cust": [1, 1, 2],
            "event_date": ["2024-01-02", "2024-06-01", "2024-02-02"],
            "n": [1, 1, 1],
        }
    )
    steps = [
        {
            "id": "g",
            "op": "group_by",
            "source": "events",
            "keys": ["cust"],
            "aggregations": [{"fn": "sum", "column": "n", "as": "events"}],
        },
        {
            "id": "j",
            "op": "join",
            "source": "base",
            "with": "g",
            "how": "left",
            "keys": [{"left": "cust", "right": "cust"}],
        },
    ]
    res = run(steps, {"base": base, "events": events})
    assert "leak_time_unaware_join" in codes(res)
    # a summary of undated data is fine
    plain = pd.DataFrame({"cust": [1, 2], "n": [1, 2]})
    res = run(steps[:1] + [{**steps[1], "with": "g"}], {"base": base, "events": plain})
    assert "leak_time_unaware_join" not in codes(res)


# --------------------------------------------------------------------- caps


def test_cell_column_and_row_caps():
    df = pd.DataFrame({"a": range(100), "b": range(100)})
    step = [{"id": "s", "op": "sort", "source": "df", "by": [{"column": "a"}]}]
    assert run(step, {"df": df}, max_cells=150).error["code"] == "dataprep_cells_over_cap"
    assert run(step, {"df": df}, max_columns=1).error["code"] == "dataprep_columns_over_cap"
    assert run(step, {"df": df}, max_rows=50).error["code"] == "dataprep_rows_over_cap"


def test_memory_cap():
    df = pd.DataFrame(
        {"a": np.arange(300_000, dtype="float64"), "b": np.arange(300_000, dtype="float64")}
    )
    step = [{"id": "s", "op": "sort", "source": "df", "by": [{"column": "a"}]}]
    res = run(step, {"df": df}, max_memory_mb=1)
    assert res.error["code"] == "dataprep_memory_over_cap"


def test_time_cap_is_checked_between_steps_and_while_loading():
    df = pd.DataFrame({"a": [1, 2]})
    steps = [
        {"id": "s1", "op": "sort", "source": "df", "by": [{"column": "a"}]},
        {"id": "s2", "op": "sort", "by": [{"column": "a"}]},
    ]
    recipe = {"version": 1, "inputs": [{"alias": "df", "data_source_id": "x"}], "steps": steps}

    def slow(_alias):
        time.sleep(0.05)
        return df.copy()

    res = engine.run(recipe, slow, engine.Limits(timeout_seconds=0.01))
    assert res.error["code"] == "dataprep_timeout"


def test_unexpected_pandas_failures_become_a_step_error(orders):
    # a column of unorderable mixed values cannot be sorted
    mixed = pd.DataFrame({"a": [1, "x", 2.5, None]})
    res = run(
        [{"id": "s", "op": "sort", "source": "mixed", "by": [{"column": "a"}]}], {"mixed": mixed}
    )
    assert res.error["code"] == "dataprep_step_failed" and res.error["step"] == "s"


# --------------------------------------------------------- recipe structure


def base_recipe(**over):
    r = {
        "version": 1,
        "inputs": [{"alias": "orders", "data_source_id": "ds1"}],
        "steps": [{"op": "sort", "by": [{"column": "a"}]}],
    }
    r.update(over)
    return r


def err(recipe) -> str:
    with pytest.raises(DataPrepError) as e:
        validate_recipe(recipe)
    return e.value.code


def test_valid_recipe_gets_defaults():
    r = validate_recipe(base_recipe())
    assert (
        r["steps"][0]["id"] == "s1" and r["steps"][0]["source"] == "orders" and r["output"] == "s1"
    )
    assert r["target"] is None


def test_unknown_fields_are_dropped():
    r = validate_recipe(
        base_recipe(steps=[{"op": "sort", "by": [{"column": "a", "evil": 1}], "code": "x"}])
    )
    assert "code" not in r["steps"][0] and "evil" not in r["steps"][0]["by"][0]


@pytest.mark.parametrize(
    ("recipe", "code"),
    [
        ("nope", "dataprep_recipe_invalid"),
        (base_recipe(version=2), "dataprep_version_unsupported"),
        (base_recipe(inputs=[]), "dataprep_recipe_invalid"),
        (base_recipe(inputs=[{"alias": "1bad", "data_source_id": "x"}]), "dataprep_recipe_invalid"),
        (
            base_recipe(
                inputs=[
                    {"alias": "a", "data_source_id": "x"},
                    {"alias": "a", "data_source_id": "y"},
                ]
            ),
            "dataprep_recipe_invalid",
        ),
        (
            base_recipe(inputs=[{"alias": f"t{i}", "data_source_id": "x"} for i in range(7)]),
            "dataprep_too_many_inputs",
        ),
        (base_recipe(steps=[]), "dataprep_recipe_invalid"),
        (
            base_recipe(steps=[{"op": "sort", "by": [{"column": "a"}]}] * (MAX_STEPS + 1)),
            "dataprep_too_many_steps",
        ),
        (base_recipe(steps=[{"op": "exec", "code": "1"}]), "dataprep_unknown_op"),
        (
            base_recipe(steps=[{"op": "sort", "source": "ghost", "by": [{"column": "a"}]}]),
            "dataprep_unknown_input",
        ),
        (
            base_recipe(
                steps=[{"op": "join", "with": "ghost", "keys": [{"left": "a", "right": "b"}]}]
            ),
            "dataprep_unknown_input",
        ),
        (
            base_recipe(steps=[{"op": "join", "with": "orders", "keys": []}]),
            "dataprep_recipe_invalid",
        ),
        (
            base_recipe(
                steps=[
                    {
                        "op": "join",
                        "with": "orders",
                        "how": "cross",
                        "keys": [{"left": "a", "right": "b"}],
                    }
                ]
            ),
            "dataprep_recipe_invalid",
        ),
        (base_recipe(steps=[{"op": "filter", "conditions": []}]), "dataprep_recipe_invalid"),
        (
            base_recipe(
                steps=[
                    {
                        "op": "filter",
                        "conditions": [{"column": "a", "operator": "regex", "value": "x"}],
                    }
                ]
            ),
            "dataprep_recipe_invalid",
        ),
        (
            base_recipe(
                steps=[{"op": "filter", "conditions": [{"column": "a", "operator": "eq"}]}]
            ),
            "dataprep_recipe_invalid",
        ),
        (
            base_recipe(steps=[{"op": "group_by", "aggregations": [{"fn": "sum", "column": "*"}]}]),
            "dataprep_recipe_invalid",
        ),
        (
            base_recipe(
                steps=[{"op": "group_by", "aggregations": [{"fn": "eval", "column": "a"}]}]
            ),
            "dataprep_recipe_invalid",
        ),
        (base_recipe(steps=[{"op": "sample"}]), "dataprep_recipe_invalid"),
        (base_recipe(steps=[{"op": "sample", "n": 1, "fraction": 0.5}]), "dataprep_recipe_invalid"),
        (base_recipe(steps=[{"op": "sample", "fraction": 2}]), "dataprep_recipe_invalid"),
        (
            base_recipe(steps=[{"op": "compute", "name": "x", "expression": ""}]),
            "dataprep_recipe_invalid",
        ),
        (
            base_recipe(steps=[{"op": "compute", "name": "x", "expression": "1" + "+1" * 600}]),
            "dataprep_expr_too_complex",
        ),
        (
            base_recipe(steps=[{"op": "sort", "id": "orders", "by": [{"column": "a"}]}]),
            "dataprep_recipe_invalid",
        ),
        (base_recipe(output="ghost"), "dataprep_recipe_invalid"),
        (
            base_recipe(
                steps=[
                    {
                        "op": "rename",
                        "renames": [{"from": "a", "to": "b"}, {"from": "a", "to": "c"}],
                    }
                ]
            ),
            "dataprep_recipe_invalid",
        ),
    ],
)
def test_invalid_recipes(recipe, code):
    assert err(recipe) == code


# ------------------------------------------- shape pre-checks (review M3, M4)


def _pivot(df, **lim):
    return run(
        [
            {
                "id": "p",
                "op": "pivot",
                "source": "df",
                "index": ["a", "b", "c"],
                "columns": "m",
                "values": "v",
            }
        ],
        {"df": df},
        **lim,
    )


def test_pivot_with_several_index_columns_never_builds_the_cartesian_product():
    n = 400  # 400 x 400 x 400 = 64 million index rows if the product were built
    df = pd.DataFrame(
        {
            "a": range(n),
            "b": range(n),
            "c": range(n),
            "m": ["x", "y"] * (n // 2),
            "v": 1.0,
        }
    )
    t0 = time.monotonic()
    res = _pivot(df)
    assert res.error is None and len(res.frame) == n
    assert time.monotonic() - t0 < 20
    assert res.frame.columns.tolist() == ["a", "b", "c", "x", "y"]


def test_pivot_is_refused_from_its_predicted_size():
    n = 150
    df = pd.DataFrame(
        {"a": range(n), "b": range(n), "c": range(n), "m": [f"k{i % 40}" for i in range(n)], "v": 1.0}
    )
    res = _pivot(df, max_cells=1000)
    assert res.error["code"] == "dataprep_cells_over_cap" and res.error["step"] == "p"


def test_a_wide_join_is_refused_before_pandas_merges(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("merge must not run")

    monkeypatch.setattr(pd.DataFrame, "merge", boom)
    left = pd.DataFrame({f"l{i}": 1 for i in range(30)} | {"k": 1}, index=range(50))
    right = pd.DataFrame({f"r{i}": 1 for i in range(30)} | {"k": 1}, index=range(50))
    res = run(
        [
            {
                "id": "j",
                "op": "join",
                "source": "left",
                "with": "right",
                "how": "inner",
                "keys": [{"left": "k", "right": "k"}],
            }
        ],
        {"left": left, "right": right},
        max_cells=100_000,
    )
    assert res.error["code"] == "dataprep_cells_over_cap" and res.error["step"] == "j"


def test_unpivot_is_refused_from_rows_times_columns():
    n = 100
    df = pd.DataFrame({f"i{k}": range(n) for k in range(60)} | {f"v{k}": 1.0 for k in range(40)})
    res = run(
        [
            {
                "id": "u",
                "op": "unpivot",
                "source": "df",
                "id_columns": [f"i{k}" for k in range(60)],
                "value_columns": [f"v{k}" for k in range(40)],
                "name_column": "name",
                "value_column": "value",
            }
        ],
        {"df": df},
        max_cells=20_000,
    )
    assert res.error["code"] == "dataprep_cells_over_cap" and res.error["step"] == "u"


def test_union_is_refused_from_rows_times_columns():
    a = pd.DataFrame({f"c{k}": range(100) for k in range(30)})
    res = run(
        [{"id": "s", "op": "union", "source": "a", "with": "b"}],
        {"a": a, "b": a.copy()},
        max_cells=5000,
    )
    assert res.error["code"] == "dataprep_cells_over_cap" and res.error["step"] == "s"


def test_memory_estimate_looks_beyond_the_first_rows():
    short = ["a"] * 500
    long = ["x" * 1000] * 1000
    df = pd.DataFrame({"t": short + long})
    head_only = len(df) * (49 + 1) / (1024 * 1024)
    assert engine.estimate_mb(df) > 5 * head_only  # a head-only estimate was ~14x too low


def test_any_pandas_failure_is_a_coded_step_error(monkeypatch):
    def boom(df, p, ctx):
        raise OverflowError("x")

    monkeypatch.setitem(engine._OPS, "sort", boom)
    df = pd.DataFrame({"a": [1, 2]})
    res = run([{"id": "s", "op": "sort", "source": "df", "by": [{"column": "a"}]}], {"df": df})
    assert res.error["code"] == "dataprep_step_failed"
    assert res.error["params"]["reason"] == "OverflowError"
