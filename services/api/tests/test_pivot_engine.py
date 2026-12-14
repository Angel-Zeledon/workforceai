"""Pivot math: totals, percentages, bucketing, top-N "Other", empties, NaN, caps, metrics, explore specs."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret_server.ask_data import executor
from pycaret_server.metrics import compute
from pycaret_server.pivot import engine, spec as specmod
from pycaret_server.pivot.engine import PivotError, PivotLimits


def _orders() -> pd.DataFrame:
    rows = [
        ("2025-01-05", "north", "A", 10, 2.0, "c1"),
        ("2025-01-20", "north", "B", 20, 3.0, "c2"),
        ("2025-02-03", "south", "A", 30, 4.0, "c1"),
        ("2025-02-10", "south", "A", 40, 1.0, "c3"),
        ("2025-04-01", "east", "B", 50, 5.0, "c4"),
        ("2025-04-15", "north", "A", 60, 2.0, "c1"),
    ]
    df = pd.DataFrame(rows, columns=["date", "region", "product", "units", "price", "customer"])
    df["date"] = pd.to_datetime(df["date"])
    df["revenue"] = df["units"] * df["price"]
    return df


def run(df: pd.DataFrame, spec: dict, limits: PivotLimits | None = None, metrics: dict | None = None) -> dict:
    p = executor.prepare(df.copy())
    names = {k: v.name for k, v in (metrics or {}).items()}
    valid = specmod.validate_spec(spec, p.columns, names)
    return engine.execute(p, valid, limits or PivotLimits(), metrics)


def grid(res: dict) -> dict[tuple, list]:
    return {(r["type"], tuple(r["keys"])): r["cells"] for r in res["rows"]}


def sum_units(**extra) -> dict:
    return {"measures": [{"fn": "sum", "column": "units", "as": "units"}], **extra}


def approx(cells: list, expected: list) -> None:
    assert len(cells) == len(expected)
    for got, want in zip(cells, expected, strict=True):
        if want is None:
            assert got is None
        else:
            assert got == pytest.approx(want)


# ------------------------------------------------------------------- totals


def test_two_axes_with_row_column_and_grand_totals():
    res = run(_orders(), sum_units(rows=[{"column": "region"}], columns=[{"column": "product"}]))
    g = grid(res)
    assert [r["keys"] for r in res["rows"]] == [["east"], ["north"], ["south"], []]
    approx(g[("data", ("east",))], [None, 50, 50])
    approx(g[("data", ("north",))], [70, 20, 90])
    approx(g[("data", ("south",))], [70, None, 70])
    approx(g[("total", ())], [140, 70, 210])
    assert [leaf["total"] for leaf in res["leaves"]] == [False, False, True]
    assert [n["label"] for n in res["header_levels"][0]] == ["A", "B", "Total"]
    assert [n["span"] for n in res["header_levels"][0]] == [1, 1, 1]
    assert res["meta"]["matched_rows"] == 6 and res["meta"]["input_rows"] == 6


def test_totals_can_be_switched_off():
    res = run(
        _orders(),
        sum_units(
            rows=[{"column": "region"}],
            columns=[{"column": "product"}],
            totals={"rows": False, "columns": False},
        ),
    )
    assert all(r["type"] == "data" for r in res["rows"])
    assert len(res["leaves"]) == 2 and not any(leaf["total"] for leaf in res["leaves"])


def test_mean_total_is_the_mean_of_the_rows_not_of_the_cell_means():
    res = run(_orders(), {"rows": [{"column": "region"}], "measures": [{"fn": "mean", "column": "units", "as": "avg"}]})
    g = grid(res)
    approx(g[("data", ("north",))], [30])
    approx(g[("data", ("east",))], [50])
    approx(g[("total", ())], [35])  # 210 / 6; the mean of the means would be 38.33


def test_median_distinct_min_max_totals_come_from_the_rows():
    measures = [
        {"fn": "median", "column": "units", "as": "med"},
        {"fn": "nunique", "column": "customer", "as": "cust"},
        {"fn": "min", "column": "units", "as": "lo"},
        {"fn": "max", "column": "date", "as": "last"},
    ]
    res = run(_orders(), {"rows": [{"column": "region"}], "measures": measures})
    g = grid(res)
    assert g[("data", ("north",))][:3] == [20, 2, 10]
    assert g[("data", ("south",))][1] == 2
    # two regions have 2 customers and one has 1, but only 4 customers exist
    assert g[("total", ())] == [35, 4, 10, "2025-04-15"]


def test_ratio_total_is_ratio_of_totals_and_zero_denominator_is_empty():
    spec = {
        "rows": [{"column": "region"}],
        "measures": [
            {
                "fn": "ratio",
                "numerator": {"fn": "sum", "column": "revenue"},
                "denominator": {"fn": "sum", "column": "units"},
                "as": "price per unit",
            }
        ],
    }
    g = grid(run(_orders(), spec))
    approx(g[("data", ("north",))], [200 / 90])
    approx(g[("total", ())], [610 / 210])
    zero = _orders()
    zero.loc[zero["region"] == "east", "units"] = 0
    g = grid(run(zero, spec))
    assert g[("data", ("east",))] == [None]


def test_count_without_a_column_counts_rows_and_with_a_column_counts_non_empty():
    df = _orders()
    df.loc[0, "units"] = np.nan
    res = run(df, {"rows": [{"column": "region"}], "measures": [{"fn": "count", "as": "rows"}, {"fn": "count", "column": "units", "as": "filled"}]})
    g = grid(res)
    assert g[("data", ("north",))] == [3, 2]
    assert g[("total", ())] == [6, 5]


def test_subtotals_follow_their_group():
    res = run(
        _orders(),
        sum_units(rows=[{"column": "region"}, {"column": "product"}], totals={"subtotals": True}),
    )
    seq = [(r["type"], tuple(r["keys"]), r["cells"][0]) for r in res["rows"]]
    assert seq == [
        ("data", ("east", "B"), 50),
        ("subtotal", ("east",), 50),
        ("data", ("north", "A"), 70),
        ("data", ("north", "B"), 20),
        ("subtotal", ("north",), 90),
        ("data", ("south", "A"), 70),
        ("subtotal", ("south",), 70),
        ("total", (), 210),
    ]


def test_without_row_fields_the_result_is_one_row():
    res = run(_orders(), {"measures": [{"fn": "sum", "column": "units", "as": "u"}, {"fn": "count", "as": "n"}]})
    assert [r["type"] for r in res["rows"]] == ["data"]
    assert res["rows"][0]["cells"] == [210, 6]
    assert [n["label"] for n in res["header_levels"][0]] == ["u", "n"]


def test_two_measures_add_a_header_level_and_keep_cells_aligned():
    res = run(
        _orders(),
        {
            "rows": [{"column": "region"}],
            "columns": [{"column": "product"}],
            "measures": [{"fn": "sum", "column": "units", "as": "u"}, {"fn": "count", "as": "n"}],
        },
    )
    assert len(res["header_levels"]) == 2
    assert [n["span"] for n in res["header_levels"][0]] == [2, 2, 2]
    assert [n["label"] for n in res["header_levels"][1]] == ["u", "n"] * 3
    assert len(res["leaves"]) == len(res["rows"][0]["cells"]) == 6
    approx(grid(res)[("data", ("north",))], [70, 2, 20, 1, 90, 3])


# ----------------------------------------------------------------- percents


def _pct(kind: str) -> dict:
    return grid(
        run(
            _orders(),
            sum_units(rows=[{"column": "region"}], columns=[{"column": "product"}], percent_of=kind),
        )
    )


def test_percent_of_row():
    g = _pct("row")
    approx(g[("data", ("north",))], [70 / 90, 20 / 90, 1.0])
    approx(g[("total", ())], [140 / 210, 70 / 210, 1.0])


def test_percent_of_column():
    g = _pct("column")
    approx(g[("data", ("north",))], [0.5, 20 / 70, 90 / 210])
    approx(g[("total", ())], [1.0, 1.0, 1.0])


def test_percent_of_total():
    g = _pct("total")
    approx(g[("data", ("north",))], [70 / 210, 20 / 210, 90 / 210])
    approx(g[("total", ())], [140 / 210, 70 / 210, 1.0])


def test_percent_only_touches_additive_measures():
    res = run(
        _orders(),
        {
            "rows": [{"column": "region"}],
            "measures": [{"fn": "sum", "column": "units", "as": "u"}, {"fn": "mean", "column": "units", "as": "m"}],
            "percent_of": "total",
        },
    )
    assert [m["percent"] for m in res["measures"]] == [True, False]
    approx(grid(res)[("data", ("north",))], [90 / 210, 30])


def test_percent_with_a_zero_total_is_empty():
    df = _orders()
    df["units"] = 0
    g = grid(run(df, sum_units(rows=[{"column": "region"}], percent_of="total")))
    assert g[("data", ("north",))] == [None]


# --------------------------------------------------------------- bucketing


def _by(bucket: str) -> dict[str, float]:
    res = run(_orders(), sum_units(rows=[{"column": "date", "bucket": bucket}], totals={"rows": False}))
    return {r["keys"][0]: r["cells"][0] for r in res["rows"]}


def test_month_quarter_year_buckets_are_chronological_and_labelled():
    assert _by("month") == {"2025-01": 30, "2025-02": 70, "2025-04": 110}
    assert _by("quarter") == {"2025-Q1": 100, "2025-Q2": 110}
    assert _by("year") == {"2025": 210}
    assert list(_by("month")) == sorted(_by("month"))


def test_week_bucket_starts_on_monday_and_day_bucket_keeps_each_day():
    weeks = _by("week")
    assert weeks["2024-12-30"] == 10  # Sunday 5 Jan 2025 belongs to the week of Monday 30 Dec
    assert weeks["2025-01-20"] == 20
    assert len(_by("day")) == 6


def test_date_part_groups_across_years():
    df = pd.concat([_orders(), _orders().assign(date=lambda d: d["date"] + pd.DateOffset(years=1))])
    res = run(df, sum_units(rows=[{"column": "date", "part": "month"}], totals={"rows": False}))
    assert {r["keys"][0]: r["cells"][0] for r in res["rows"]} == {"1": 60, "2": 140, "4": 220}


def test_numeric_bins_by_count_and_by_width():
    count = {"fn": "count", "as": "n"}
    res = run(_orders(), {"rows": [{"column": "units", "bins": 2}], "measures": [count]})
    assert {r["keys"][0]: r["cells"][0] for r in res["rows"] if r["type"] == "data"} == {"10 to 35": 3, "35 to 60": 3}
    res = run(_orders(), {"rows": [{"column": "units", "bin_width": 20}], "measures": [count]})
    assert {r["keys"][0]: r["cells"][0] for r in res["rows"] if r["type"] == "data"} == {
        "0 to 20": 1,
        "20 to 40": 2,
        "40 to 60": 2,
        "60 to 80": 1,
    }


def test_bins_on_a_constant_column_make_one_bin():
    df = _orders().assign(units=5)
    res = run(df, {"rows": [{"column": "units", "bins": 4}], "measures": [{"fn": "count", "as": "n"}]})
    data = [r for r in res["rows"] if r["type"] == "data"]
    assert len(data) == 1 and data[0]["cells"] == [6]


def test_missing_dimension_values_form_a_last_empty_group():
    df = _orders()
    df.loc[0, "region"] = None
    df.loc[1, "date"] = pd.NaT
    res = run(df, sum_units(rows=[{"column": "region"}], totals={"rows": False}))
    last = res["rows"][-1]
    assert last["keys"] == ["(empty)"] and last["specials"] == ["empty"] and last["cells"] == [10]
    res = run(df, sum_units(rows=[{"column": "date", "bucket": "month"}], totals={"rows": False}))
    assert res["rows"][-1]["specials"] == ["empty"] and res["rows"][-1]["cells"] == [20]


# -------------------------------------------------------------------- top N


def test_top_n_merges_the_rest_before_aggregating():
    res = run(
        _orders(),
        {"rows": [{"column": "region", "top_n": 1}], "measures": [{"fn": "median", "column": "units", "as": "med"}]},
    )
    g = grid(res)
    assert [r["keys"] for r in res["rows"]] == [["east"], ["Other"], []]  # medians: east 50, south 35, north 20
    assert g[("data", ("east",))] == [50]
    assert g[("data", ("Other",))] == [30]  # median of 10, 20, 30, 40, 60 (not of the cell medians 20 and 35)
    assert g[("total", ())] == [35]
    assert res["rows"][1]["specials"] == ["other"]


def test_top_n_orders_by_rank_and_names_other():
    res = run(_orders(), sum_units(rows=[{"column": "region", "top_n": 2, "other_label": "Rest"}]))
    assert [r["keys"][0] for r in res["rows"] if r["type"] == "data"] == ["north", "south", "Rest"]


def test_top_n_without_other_drops_the_rest_from_every_total():
    res = run(_orders(), sum_units(rows=[{"column": "region", "top_n": 1, "other": False}]))
    g = grid(res)
    assert list(g) == [("data", ("north",)), ("total", ())]
    assert g[("total", ())] == [90]


def test_top_n_larger_than_the_members_adds_no_other():
    res = run(_orders(), sum_units(rows=[{"column": "region", "top_n": 10}]))
    assert "Other" not in [r["keys"][0] for r in res["rows"] if r["keys"]]


def test_top_by_ranks_with_another_measure():
    res = run(
        _orders(),
        {
            "rows": [{"column": "region", "top_n": 1, "top_by": "n"}],
            "measures": [{"fn": "sum", "column": "units", "as": "u"}, {"fn": "count", "as": "n"}],
        },
    )
    assert res["rows"][0]["keys"] == ["north"]  # 3 rows, the most
    res = run(
        _orders(),
        {
            "rows": [{"column": "region", "top_n": 1, "top_by": "u"}],
            "measures": [{"fn": "sum", "column": "units", "as": "u"}, {"fn": "count", "as": "n"}],
        },
    )
    assert res["rows"][0]["keys"] == ["north"]


def test_top_n_on_the_column_axis():
    res = run(
        _orders(),
        sum_units(rows=[{"column": "product"}], columns=[{"column": "region", "top_n": 1}]),
    )
    assert [n["label"] for n in res["header_levels"][0]] == ["north", "Other", "Total"]
    approx(grid(res)[("data", ("A",))], [70, 70, 140])


# ------------------------------------------------------------------ sorting


def test_sort_rows_by_a_measure_and_by_label():
    res = run(_orders(), sum_units(rows=[{"column": "region"}], sort={"by": "units", "direction": "desc"}))
    assert [r["keys"][0] for r in res["rows"] if r["type"] == "data"] == ["north", "south", "east"]
    res = run(_orders(), sum_units(rows=[{"column": "region"}], sort={"by": "label", "direction": "desc"}))
    assert [r["keys"][0] for r in res["rows"] if r["type"] == "data"] == ["south", "north", "east"]


def test_sort_keeps_empty_and_other_last():
    df = _orders()
    df.loc[0, "region"] = None
    res = run(df, sum_units(rows=[{"column": "region"}], sort={"by": "label", "direction": "desc"}))
    assert [r["keys"][0] for r in res["rows"] if r["type"] == "data"][-1] == "(empty)"


def test_nested_sort_orders_children_inside_their_parent():
    res = run(
        _orders(),
        sum_units(rows=[{"column": "region"}, {"column": "product"}], sort={"by": "units", "direction": "desc"}),
    )
    data = [tuple(r["keys"]) for r in res["rows"] if r["type"] == "data"]
    assert data == [("north", "A"), ("north", "B"), ("south", "A"), ("east", "B")]


# ----------------------------------------------------------- empties and NaN


def test_filter_matching_nothing_gives_an_empty_grid_with_zero_totals():
    res = run(
        _orders(),
        sum_units(rows=[{"column": "region"}], filters=[{"column": "region", "op": "eq", "value": "nowhere"}]),
    )
    assert [r["type"] for r in res["rows"]] == ["total"]
    assert res["rows"][0]["cells"] == [0]
    assert res["meta"]["matched_rows"] == 0 and res["meta"]["input_rows"] == 6
    assert res["chart"]["x"] == [] and res["chart"]["series"][0]["values"] == []


def test_a_dataset_with_no_rows_does_not_fail():
    res = run(
        _orders().iloc[:0],
        sum_units(rows=[{"column": "region"}], columns=[{"column": "product"}], percent_of="row"),
    )
    assert [r["type"] for r in res["rows"]] == ["total"]
    assert res["meta"]["input_rows"] == 0


def test_nan_and_inf_never_reach_the_output():
    df = _orders()
    df.loc[df["region"] == "east", "units"] = np.nan
    df.loc[0, "price"] = np.inf
    res = run(
        df,
        {
            "rows": [{"column": "region"}],
            "measures": [{"fn": "mean", "column": "units", "as": "m"}, {"fn": "sum", "column": "price", "as": "p"}],
        },
    )
    g = grid(res)
    assert g[("data", ("east",))][0] is None  # mean of nothing
    for row in res["rows"]:
        assert all(v is None or np.isfinite(v) for v in row["cells"])


def test_sort_by_a_measure_with_empty_values_does_not_fail():
    df = _orders()
    df.loc[df["region"] == "east", "units"] = np.nan
    res = run(df, {"rows": [{"column": "region"}], "measures": [{"fn": "mean", "column": "units", "as": "m"}], "sort": {"by": "m"}})
    assert [r["keys"][0] for r in res["rows"] if r["type"] == "data"][-1] == "east"


# ------------------------------------------------------------------- caps


def test_a_dimension_with_huge_cardinality_is_refused():
    df = pd.DataFrame({"id": [f"id{i}" for i in range(300)], "x": 1.0})
    with pytest.raises(PivotError) as e:
        run(df, {"rows": [{"column": "id"}], "measures": [{"fn": "sum", "column": "x", "as": "x"}]}, PivotLimits(max_cells=100))
    assert e.value.kind == "dimension_too_wide" and e.value.params["column"] == "id"


def test_top_n_makes_a_huge_dimension_usable():
    df = pd.DataFrame({"id": [f"id{i}" for i in range(300)], "x": np.arange(300.0)})
    res = run(
        df,
        {"rows": [{"column": "id", "top_n": 5}], "measures": [{"fn": "sum", "column": "x", "as": "x"}]},
        PivotLimits(max_cells=100),
    )
    data = [r for r in res["rows"] if r["type"] == "data"]
    assert len(data) == 6 and data[0]["keys"] == ["id299"] and data[-1]["keys"] == ["Other"]
    assert res["rows"][-1]["cells"] == [float(np.arange(300).sum())]


def test_too_many_cells_is_refused_before_aggregating():
    with pytest.raises(PivotError) as e:
        run(_orders(), sum_units(rows=[{"column": "region"}], columns=[{"column": "product"}]), PivotLimits(max_cells=5))
    assert e.value.kind == "too_many_cells" and e.value.params == {"cells": 6, "limit": 5}


def test_the_deadline_stops_a_slow_pivot():
    with pytest.raises(PivotError) as e:
        run(_orders(), sum_units(rows=[{"column": "region"}]), PivotLimits(time_limit_s=-1))
    assert e.value.kind == "time"


def test_a_cross_of_two_high_cardinality_fields_is_refused_not_computed():
    df = pd.DataFrame({"a": np.arange(400) % 40, "b": np.arange(400) % 41, "x": 1.0})
    with pytest.raises(PivotError) as e:
        run(df, {"rows": [{"column": "a"}], "columns": [{"column": "b"}], "measures": [{"fn": "sum", "column": "x", "as": "x"}]}, PivotLimits(max_cells=1000))
    assert e.value.kind == "too_many_cells"


# ------------------------------------------------------------------ metrics


def _metric(slug: str, name: str, spec: dict) -> compute.Resolved:
    return compute.Resolved(id=slug, slug=slug, name=name, version=2, spec={"name": name, **spec}, approved_by="Ana")


def test_a_governed_metric_is_a_measure_with_its_own_filters():
    net = _metric(
        "net",
        "Net sales",
        {"aggregation": "sum", "expression": "units * price", "filters": [{"column": "product", "op": "eq", "value": "A"}]},
    )
    res = run(
        _orders(),
        {"rows": [{"column": "region"}], "measures": [{"fn": "metric", "metric": "net"}]},
        metrics={"net": net},
    )
    g = grid(res)
    assert g[("data", ("north",))] == [140]
    assert g[("data", ("south",))] == [160]
    assert g[("total", ())] == [300]
    assert res["measures"][0]["alias"] == "Net sales"
    assert res["meta"]["metrics"][0]["slug"] == "net" and res["meta"]["metrics"][0]["version"] == 2


def test_a_ratio_metric_works_by_column_and_total():
    sales = _metric("sales", "Sales", {"aggregation": "sum", "expression": "revenue", "filters": []})
    orders = _metric("orders", "Orders", {"aggregation": "count", "filters": []})
    aov = _metric("aov", "Average order", {"aggregation": "ratio", "numerator": "sales", "denominator": "orders", "filters": []})
    aov.components = {"sales": sales, "orders": orders}
    res = run(
        _orders(),
        {"rows": [{"column": "region"}], "columns": [{"column": "product"}], "measures": [{"fn": "metric", "metric": "aov"}]},
        metrics={"aov": aov},
    )
    g = grid(res)
    approx(g[("total", ())], [300 / 4, 310 / 2, 610 / 6])


def test_an_unapproved_metric_is_refused_by_the_validator():
    p = executor.prepare(_orders())
    with pytest.raises(specmod.SpecError) as e:
        specmod.validate_spec({"measures": [{"fn": "metric", "metric": "nope"}]}, p.columns, {})
    assert e.value.kind == "unknown_metric"


# -------------------------------------------------------------------- chart


def test_chart_series_follow_the_columns_and_skip_totals():
    res = run(_orders(), sum_units(rows=[{"column": "region"}], columns=[{"column": "product"}]))
    chart = res["chart"]
    assert chart["x"] == ["east", "north", "south"] and chart["x_kind"] == "category"
    assert [s["name"] for s in chart["series"]] == ["A", "B"]
    assert chart["series"][0]["values"] == [None, 70, 70]
    assert chart["suggested"] == "bar"


def test_a_single_date_axis_suggests_a_line_and_the_caller_can_choose():
    res = run(_orders(), sum_units(rows=[{"column": "date", "bucket": "month"}]))
    assert res["chart"]["suggested"] == "line" and res["chart"]["x_kind"] == "date"
    res = run(_orders(), sum_units(rows=[{"column": "date", "bucket": "month"}], chart={"type": "area"}))
    assert res["chart"]["suggested"] == "area"


def test_chart_with_several_measures_names_series_by_measure():
    res = run(
        _orders(),
        {"rows": [{"column": "region"}], "measures": [{"fn": "sum", "column": "units", "as": "u"}, {"fn": "count", "as": "n"}]},
    )
    assert [s["name"] for s in res["chart"]["series"]] == ["u", "n"]


def test_date_valued_measures_stay_out_of_the_chart():
    res = run(_orders(), {"rows": [{"column": "region"}], "measures": [{"fn": "max", "column": "date", "as": "last"}]})
    assert res["chart"]["series"] == []
    assert res["measures"][0]["value"] == "date"


def test_chart_series_are_capped():
    df = pd.DataFrame({"a": ["x"] * 60, "b": [f"b{i}" for i in range(60)], "v": 1.0})
    res = run(df, {"rows": [{"column": "a"}], "columns": [{"column": "b"}], "measures": [{"fn": "sum", "column": "v", "as": "v"}]})
    assert len(res["chart"]["series"]) == engine.MAX_CHART_SERIES and res["chart"]["truncated_series"]


# --------------------------------------------------------- segment compare


def test_segment_compare_puts_two_filters_side_by_side():
    spec = {
        "kind": "segment_compare",
        "segments": [
            {"name": "North", "filters": [{"column": "region", "op": "eq", "value": "north"}]},
            {"name": "South", "filters": [{"column": "region", "op": "eq", "value": "south"}]},
        ],
        "rows": [{"column": "product"}],
        "measures": [{"fn": "sum", "column": "units", "as": "u"}],
    }
    res = run(_orders(), spec)
    g = grid(res)
    approx(g[("data", ("A",))], [70, 70, 0, 0.0])
    assert g[("data", ("B",))] == [20, None, None, None]
    approx(g[("total", ())], [90, 70, -20, -20 / 90])
    assert [n["label"] for n in res["header_levels"][1]] == ["North", "South", "", ""]
    assert res["meta"]["segments"] == [{"name": "North", "rows": 3}, {"name": "South", "rows": 2}]
    assert [s["name"] for s in res["chart"]["series"]] == ["North", "South"]


def test_segments_may_overlap_and_a_common_filter_applies_to_both():
    spec = {
        "kind": "segment_compare",
        "segments": [
            {"name": "All", "filters": []},
            {"name": "Big", "filters": [{"column": "units", "op": "gte", "value": 30}]},
        ],
        "measures": [{"fn": "count", "as": "n"}],
        "filters": [{"column": "product", "op": "eq", "value": "A"}],
    }
    res = run(_orders(), spec)
    approx(grid(res)[("data", ())], [4, 3, -1, -0.25])


# ----------------------------------------------------------------- cohorts


def _events() -> pd.DataFrame:
    rows = [
        ("c1", "2025-01-05", 10),
        ("c1", "2025-02-03", 20),
        ("c1", "2025-04-15", 30),
        ("c2", "2025-01-20", 40),
        ("c3", "2025-02-10", 50),
        ("c3", "2025-03-12", 60),
        ("c4", "2025-04-01", 70),
    ]
    df = pd.DataFrame(rows, columns=["customer", "date", "amount"])
    df["date"] = pd.to_datetime(df["date"])
    return df


def test_cohort_table_counts_retained_entities_and_leaves_the_future_empty():
    res = run(_events(), {"kind": "cohort", "entity": "customer", "date": "date", "periods": 3})
    g = grid(res)
    approx(g[("data", ("2025-01",))], [2, 1.0, 0.5, 0.0])
    approx(g[("data", ("2025-02",))], [1, 1.0, 1.0, 0.0])
    approx(g[("data", ("2025-04",))], [1, 1.0, None, None])
    approx(g[("total", ())][1:], [1.0, 2 / 3, 0.0])
    assert [n["label"] for n in res["header_levels"][1]] == ["", "0", "1", "2"]


def test_cohort_table_with_absolute_counts_and_a_value_column():
    res = run(_events(), {"kind": "cohort", "entity": "customer", "date": "date", "periods": 2, "percent": False})
    assert grid(res)[("data", ("2025-01",))] == [2, 2, 1]
    res = run(
        _events(),
        {"kind": "cohort", "entity": "customer", "date": "date", "periods": 2, "percent": False, "value": {"fn": "sum", "column": "amount"}},
    )
    assert grid(res)[("data", ("2025-01",))] == [2, 50, 20]


def test_cohort_period_week_and_quarter():
    res = run(_events(), {"kind": "cohort", "entity": "customer", "date": "date", "period": "quarter", "periods": 2})
    g = grid(res)
    approx(g[("data", ("2025-Q1",))], [3, 1.0, 1 / 3])
    res = run(_events(), {"kind": "cohort", "entity": "customer", "date": "date", "period": "week", "periods": 2})
    assert ("data", ("2024-12-30",)) in grid(res)


def test_cohort_with_too_many_cells_is_refused_and_empty_data_is_fine():
    with pytest.raises(PivotError) as e:
        run(_events(), {"kind": "cohort", "entity": "customer", "date": "date", "periods": 24}, PivotLimits(max_cells=20))
    assert e.value.kind == "too_many_cells"
    res = run(_events(), {"kind": "cohort", "entity": "customer", "date": "date", "filters": [{"column": "amount", "op": "gt", "value": 999}]})
    assert res["rows"] == []


# ----------------------------------------------------------------- funnels


def _funnel_events() -> pd.DataFrame:
    rows = [
        ("u1", "view", "2025-01-01"),
        ("u1", "cart", "2025-01-02"),
        ("u1", "buy", "2025-01-03"),
        ("u2", "view", "2025-01-01"),
        ("u2", "cart", "2025-01-05"),
        ("u3", "view", "2025-01-02"),
        ("u3", "buy", "2025-01-01"),
        ("u4", "cart", "2025-01-01"),
        ("u5", "cart", "2025-01-01"),
        ("u5", "view", "2025-01-02"),
        ("u5", "buy", "2025-01-03"),
    ]
    df = pd.DataFrame(rows, columns=["user", "event", "at"])
    df["at"] = pd.to_datetime(df["at"])
    return df


def _steps() -> list[dict]:
    return [{"name": n, "filters": [{"column": "event", "op": "eq", "value": n}]} for n in ("view", "cart", "buy")]


def test_funnel_without_a_date_counts_entities_that_reached_each_step():
    res = run(_funnel_events(), {"kind": "funnel", "entity": "user", "steps": _steps()})
    g = grid(res)
    approx(g[("data", ("view",))], [4, 1.0, 1.0, 0])
    approx(g[("data", ("cart",))], [3, 0.75, 0.75, 1])
    approx(g[("data", ("buy",))], [2, 0.5, 2 / 3, 1])
    assert res["ordered"] is False


def test_funnel_with_a_date_requires_the_steps_in_order():
    res = run(_funnel_events(), {"kind": "funnel", "entity": "user", "date": "at", "steps": _steps()})
    g = grid(res)
    assert [g[("data", (n,))][0] for n in ("view", "cart", "buy")] == [4, 2, 1]
    assert res["ordered"] is True
    assert res["chart"]["series"][0]["values"] == [4, 2, 1]


def test_funnel_step_matching_nobody_ends_at_zero():
    steps = _steps() + [{"name": "refund", "filters": [{"column": "event", "op": "eq", "value": "refund"}]}]
    res = run(_funnel_events(), {"kind": "funnel", "entity": "user", "steps": steps})
    last = grid(res)[("data", ("refund",))]
    assert last[0] == 0 and last[2] == 0


# ------------------------------------------------------------- validation


def _cols():
    return executor.prepare(_orders()).columns


@pytest.mark.parametrize(
    ("spec", "kind"),
    [
        ("not an object", "malformed"),
        ({"kind": "mystery"}, "malformed"),
        ({"measures": [{"fn": "sum", "column": "units"}], "rows": [{"column": "region"}], "extra": 1}, "malformed"),
        ({"measures": []}, "malformed"),
        ({"measures": [{"fn": "sum", "column": "nope"}]}, "unknown_column"),
        ({"measures": [{"fn": "sum", "column": "region"}]}, "type_mismatch"),
        ({"measures": [{"fn": "sum"}]}, "malformed"),
        ({"measures": [{"fn": "median", "column": "units"}] * 7}, "too_large"),
        ({"measures": [{"fn": "count", "as": "x"}, {"fn": "sum", "column": "units", "as": "x"}]}, "malformed"),
        ({"measures": [{"fn": "count", "as": "1 bad; drop"}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region", "bucket": "month"}]}, "type_mismatch"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "date", "bins": 3}]}, "type_mismatch"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "units", "bucket": "month"}]}, "type_mismatch"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "date", "bucket": "decade"}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "units", "bins": 1}]}, "too_large"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "units", "bins": True}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "units", "bin_width": 0}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "units", "bins": 3, "bin_width": 2}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region", "top_n": 0}]}, "too_large"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region", "other": False}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region", "top_n": 2, "top_by": "ghost"}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region"}] * 4}, "too_large"),
        ({"measures": [{"fn": "count"}], "columns": [{"column": "region"}, {"column": "product"}, {"column": "units"}]}, "too_large"),
        ({"measures": [{"fn": "count"}], "rows": [{"column": "region"}], "columns": [{"column": "region"}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "percent_of": "diagonal"}, "malformed"),
        ({"measures": [{"fn": "count"}], "sort": {"by": "ghost"}}, "unknown_column"),
        ({"measures": [{"fn": "count"}], "sort": {"direction": "sideways"}}, "malformed"),
        ({"measures": [{"fn": "count"}], "totals": {"rows": "yes"}}, "malformed"),
        ({"measures": [{"fn": "count"}], "filters": [{"column": "ghost", "op": "eq", "value": 1}]}, "unknown_column"),
        ({"measures": [{"fn": "count"}], "filters": [{"column": "units", "op": "eq", "value": "x"}]}, "type_mismatch"),
        ({"measures": [{"fn": "count"}], "filters": [{"column": "units", "op": "contains", "value": "x"}]}, "type_mismatch"),
        ({"measures": [{"fn": "count"}], "filters": [{"column": "units", "op": "between", "value": [1]}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "filters": [{"column": "units", "op": "eq", "value": True}]}, "type_mismatch"),
        ({"measures": [{"fn": "ratio", "numerator": {"fn": "sum", "column": "units"}}]}, "malformed"),
        ({"measures": [{"fn": "ratio", "column": "units", "numerator": {"fn": "count"}, "denominator": {"fn": "count"}}]}, "malformed"),
        ({"measures": [{"fn": "ratio", "numerator": {"fn": "max", "column": "date"}, "denominator": {"fn": "count"}}]}, "type_mismatch"),
        ({"measures": [{"fn": "sum", "column": "units", "metric": "x"}]}, "malformed"),
        ({"measures": [{"fn": "count"}], "chart": {"type": "pie"}}, "malformed"),
    ],
)
def test_the_validator_refuses_hostile_or_wrong_specs(spec, kind):
    with pytest.raises(specmod.SpecError) as e:
        specmod.validate_spec(spec, _cols(), {})
    assert e.value.kind == kind


def test_the_validator_normalises_defaults():
    spec = specmod.validate_spec(
        {"rows": [{"column": "region", "top_n": 3}], "measures": [{"fn": "ratio", "numerator": {"fn": "sum", "column": "revenue"}, "denominator": {"fn": "count"}}]},
        _cols(),
    )
    assert spec["kind"] == "pivot" and spec["columns"] == [] and spec["filters"] == []
    assert spec["totals"] == {"rows": True, "columns": True, "subtotals": False}
    assert spec["sort"] == {"by": "label", "direction": "asc"}
    assert spec["rows"][0]["other"] is True and spec["rows"][0]["other_label"] == "Other"
    assert spec["measures"][0]["as"] == "sum of revenue per count"


@pytest.mark.parametrize(
    "spec",
    [
        {"kind": "segment_compare", "segments": [{"name": "a"}], "measures": [{"fn": "count"}]},
        {"kind": "segment_compare", "segments": [{"name": "a"}, {"name": "a"}], "measures": [{"fn": "count"}]},
        {"kind": "cohort", "entity": "customer", "date": "units"},
        {"kind": "cohort", "entity": "customer", "date": "date", "period": "decade"},
        {"kind": "cohort", "entity": "customer", "date": "date", "periods": 25},
        {"kind": "cohort", "entity": "customer", "date": "date", "value": {"fn": "mean", "column": "units"}},
        {"kind": "funnel", "entity": "customer", "steps": [{"name": "a", "filters": [{"column": "units", "op": "gt", "value": 1}]}]},
        {"kind": "funnel", "entity": "customer", "steps": [{"name": "a", "filters": []}, {"name": "b", "filters": []}]},
        {"kind": "funnel", "entity": "customer", "date": "units", "steps": []},
    ],
)
def test_explore_specs_are_validated_too(spec):
    with pytest.raises(specmod.SpecError):
        specmod.validate_spec(spec, _cols(), {})


def test_text_values_that_look_like_commands_are_only_data():
    df = _orders()
    df.loc[0, "region"] = "<script>alert(1)</script>; DROP TABLE x -- {{7*7}}"
    res = run(df, sum_units(rows=[{"column": "region"}]))
    keys = [r["keys"][0] for r in res["rows"] if r["keys"]]
    assert "<script>alert(1)</script>; DROP TABLE x -- {{7*7}}" in keys
