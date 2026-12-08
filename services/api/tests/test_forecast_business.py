"""Forecasting as businesses record sales (finding H7).

Many series in one file (a SKU / store column), missing days that mean "sold
nothing", holiday calendars and algorithms that actually read them, and
intermittent demand. Synthetic data only.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select
from test_pipeline_specs_time_series_anomaly import (  # noqa: F401 - fixture
    _bootstrap,
    _create,
    _execute_and_wait,
    _upload,
    client,
)

from pycaret_server.errors import ApiError
from pycaret_server.runs.time_series import TimeSeriesDataError

DAYS = pd.date_range("2025-01-01", periods=70, freq="D")


def _sales(rates=(("A", 20.0), ("B", 6.0), ("C", 0.4)), seed: int = 0) -> pd.DataFrame:
    """Till export: one row per SKU and day *with sales*; days without sales have no row."""
    rng = np.random.default_rng(seed)
    rows = []
    for sku, rate in rates:
        for d in DAYS:
            q = int(rng.poisson(rate))
            if q > 0:
                rows.append({"fecha": d.strftime("%Y-%m-%d"), "sku": sku, "ventas": q})
    return pd.DataFrame(rows)


def _one(df: pd.DataFrame, sku: str) -> pd.DataFrame:
    return df[df["sku"] == sku].drop(columns="sku").reset_index(drop=True)


def _codes(frame: pd.DataFrame) -> dict[str, dict]:
    return {n["code"]: n["params"] for n in frame.attrs.get("notes", [])}


# ── (b) what a missing day means ───────────────────────────────────────────


def test_default_gap_rule_comes_from_the_column_name():
    from pycaret_server.runs.time_series import default_gap_fill

    for name in ("ventas", "Unidades_Vendidas", "units sold", "qty", "facturación", "orders"):
        assert default_gap_fill(name) == "zero", name
    for name in ("stock", "stock_units", "precio", "temperature", "y", None):
        assert default_gap_fill(name) == "interpolate", name


def test_missing_days_of_sales_count_as_zero():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = _sales()
    raw = _one(df, "C")  # a slow SKU: most days have no row
    out = prepare_time_series_frame(raw, "ventas", date_column="fecha", gap_fill="zero")
    assert isinstance(out.index, pd.PeriodIndex)
    first = pd.Timestamp(raw["fecha"].min())
    assert len(out) == (DAYS[-1] - first).days + 1
    added = len(out) - len(raw)
    assert added > 0
    assert _codes(out)["preflight_dates_filled_zero"] == {"count": added}
    assert out["ventas"].sum() == raw["ventas"].sum()  # nothing was invented
    assert out.attrs["gap_fill"] == "zero"
    assert out.attrs["zero_share"] == pytest.approx(added / len(out))


def test_no_rule_keeps_estimating_even_for_sales():
    """A pipeline saved before the setting existed keeps its results."""
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = pd.DataFrame({"fecha": DAYS.strftime("%Y-%m-%d"), "ventas": 10.0}).drop(index=[5, 6])
    out = prepare_time_series_frame(df, "ventas", date_column="fecha")
    assert out.attrs["gap_fill"] == "interpolate"
    assert out["ventas"].iloc[5] == 10.0
    assert "preflight_dates_filled" in _codes(out)


def test_levels_are_still_interpolated_and_the_user_can_choose():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    stock = pd.DataFrame(
        {"fecha": DAYS.strftime("%Y-%m-%d"), "stock": np.linspace(100.0, 30.0, len(DAYS))}
    ).drop(index=[10, 11, 40])
    out = prepare_time_series_frame(stock, "stock", date_column="fecha")
    assert out.attrs["gap_fill"] == "interpolate"
    assert "preflight_dates_filled" in _codes(out)
    assert out["stock"].iloc[10] == pytest.approx(np.linspace(100.0, 30.0, len(DAYS))[10])
    # Same data with the explicit zero rule.
    zero = prepare_time_series_frame(stock, "stock", date_column="fecha", gap_fill="zero")
    assert zero["stock"].iloc[10] == 0 and zero.attrs["gap_fill"] == "zero"
    # And sales with the explicit interpolate rule (few gaps): estimates, not zeros.
    sales = stock.rename(columns={"stock": "ventas"})
    est = prepare_time_series_frame(sales, "ventas", date_column="fecha", gap_fill="interpolate")
    assert est["ventas"].iloc[10] > 0


def test_empty_cells_of_sales_are_zero_too():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = pd.DataFrame({"fecha": DAYS.strftime("%Y-%m-%d"), "ventas": 5.0})
    df.loc[[3, 4], "ventas"] = np.nan
    out = prepare_time_series_frame(df, "ventas", date_column="fecha", gap_fill="zero")
    assert out["ventas"].iloc[3] == 0 and out["ventas"].iloc[4] == 0
    assert _codes(out)["preflight_series_gaps_zero"] == {"count": 2}


# ── (c) holiday calendars ──────────────────────────────────────────────────


def test_calendar_adds_holiday_bridge_and_event_columns():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    raw = _one(_sales(), "A")
    out = prepare_time_series_frame(
        raw, "ventas", date_column="fecha", calendar={"country": "CO", "events": True}
    )
    assert list(out.columns) == ["ventas", "cal_holiday", "cal_bridge", "cal_event"]
    from pycaret.utils.calendars import calendar_features

    assert out.loc[pd.Period("2025-01-06", "D"), "cal_holiday"] == 1  # Epiphany, a Monday
    expected = calendar_features(out.index, "CO")
    pd.testing.assert_frame_equal(out[list(expected.columns)], expected, check_names=False)
    no_events = prepare_time_series_frame(
        raw, "ventas", date_column="fecha", calendar={"country": "CO", "events": False}
    )
    assert "cal_event" not in no_events.columns


def test_calendar_needs_a_date_column():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    plain = pd.DataFrame({"ventas": np.arange(40.0)})
    with pytest.raises(TimeSeriesDataError) as e:
        prepare_time_series_frame(plain, "ventas", calendar={"country": "MX"})
    assert e.value.code == "ts_calendar_needs_dates"


# ── (a) many series ────────────────────────────────────────────────────────


def test_panel_splits_caps_and_zero_fills_every_series():
    from pycaret_server.runs.panel import prepare_panel

    df = _sales()
    panel = prepare_panel(df, "ventas", "sku", date_column="fecha", cap=2, gap_fill="zero")
    assert list(panel.series) == ["A", "B"]  # the largest two by total sales
    assert panel.capped == ["C"] and panel.total_series == 3
    notes = {n["code"]: n["params"] for n in panel.notes}
    assert notes["preflight_series_capped"] == {"kept": 2, "total": 3, "cap": 2}
    for key, frame in panel.series.items():
        assert frame.index[-1] == pd.Period(DAYS[-1], "D"), key
        assert frame["ventas"].sum() == _one(df, key)["ventas"].sum()


def test_panel_total_is_the_sum_per_date_with_the_series_attrs():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = _sales()
    total = prepare_time_series_frame(
        df, "ventas", date_column="fecha", series_column="sku", series_cap=10, gap_fill="zero"
    )
    assert total["ventas"].sum() == df["ventas"].sum()
    assert total.attrs["series_column"] == "sku"
    assert total.attrs["series_count"] == 3 and total.attrs["series_total"] == 3
    assert total.attrs["intermittent_series"] >= 1  # SKU C sells on few days


def test_too_short_series_are_left_out_and_all_short_is_an_error():
    from pycaret_server.runs.panel import prepare_panel

    df = _sales()
    late = pd.DataFrame(
        {"fecha": DAYS[-5:].strftime("%Y-%m-%d"), "sku": "NEW", "ventas": [1, 2, 3, 4, 5]}
    )
    panel = prepare_panel(
        pd.concat([df, late]), "ventas", "sku", date_column="fecha", min_rows=20, gap_fill="zero"
    )
    assert panel.too_short == ["NEW"] and "NEW" not in panel.series
    with pytest.raises(TimeSeriesDataError) as e:
        prepare_panel(df, "ventas", "sku", date_column="fecha", min_rows=500, gap_fill="zero")
    assert e.value.code == "ts_series_all_too_short"


@pytest.mark.parametrize(
    ("column", "kwargs", "code"),
    [
        ("store", {"date_column": "fecha"}, "ts_series_column_missing"),
        ("ventas", {"date_column": "fecha"}, "ts_series_column_is_target"),
        ("sku", {}, "ts_series_needs_dates"),
    ],
)
def test_unusable_series_column_is_a_coded_error(column, kwargs, code):
    from pycaret_server.runs.panel import prepare_panel

    df = _sales()
    if code == "ts_series_needs_dates":
        df = df.drop(columns="fecha")
    with pytest.raises(TimeSeriesDataError) as e:
        prepare_panel(df, "ventas", column, **kwargs)
    assert e.value.code == code


def test_repeated_date_within_a_series_needs_a_merge_rule():
    from pycaret_server.runs.panel import prepare_panel

    df = _sales()
    df = pd.concat([df, df[df["sku"] == "A"].head(2)], ignore_index=True)
    with pytest.raises(TimeSeriesDataError) as e:
        prepare_panel(df, "ventas", "sku", date_column="fecha")
    assert e.value.code == "ts_series_date_duplicates"
    merged = prepare_panel(
        df, "ventas", "sku", date_column="fecha", duplicates="sum", gap_fill="zero"
    )
    assert merged.series["A"]["ventas"].sum() == df[df["sku"] == "A"]["ventas"].sum()


class _Stub:
    def __init__(self, value: float, index: pd.Index) -> None:
        self.value, self.index = value, index

    def predict(self, fh=None, X=None):
        return pd.Series([self.value] * len(self.index), index=self.index)


def test_fit_panel_scores_each_series_and_averages():
    from pycaret_server.runs.panel import PanelForecaster, fit_panel, prepare_panel

    panel = prepare_panel(_sales(), "ventas", "sku", date_column="fecha", gap_fill="zero")

    def fit_one(key, frame):
        if key == "C":
            raise ValueError("too few sales")
        future = pd.period_range(frame.index[-1] + 1, periods=3, freq="D")
        return _Stub(float(frame["ventas"].mean()), future), {"MASE": {"A": 0.6, "B": 1.0}[key]}

    model, mean, record = fit_panel(panel, fit_one, fh=3)
    assert isinstance(model, PanelForecaster) and set(model.forecasters) == {"A", "B"}
    assert mean == {"MASE": pytest.approx(0.8)}
    assert record["trained"] == 2 and record["total"] == 3
    assert record["failed"][0]["series"] == "C" and "too few sales" in record["failed"][0]["error"]
    assert [r["series"] for r in record["rows"]] == ["A", "B"]  # largest first
    json.dumps(record)  # stored on the trial as params._series
    by_series = model.predict_by_series(fh=[1, 2, 3])
    assert set(by_series["series"]) == {"A", "B"} and len(by_series) == 6
    total = model.predict(fh=[1, 2, 3])
    assert len(total) == 3
    assert total.iloc[0] == pytest.approx(
        panel.series["A"]["ventas"].mean() + panel.series["B"]["ventas"].mean()
    )


def test_fit_panel_fails_only_when_no_series_trains():
    from pycaret_server.runs.panel import fit_panel, prepare_panel

    panel = prepare_panel(_sales(), "ventas", "sku", date_column="fecha")

    def broken(key, frame):
        raise RuntimeError(f"bad {key}")

    with pytest.raises(RuntimeError, match="bad"):
        fit_panel(panel, broken, fh=3)


def test_series_cap_is_the_plan_limit_on_the_hosted_app(monkeypatch):
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("PYCARET_FORECAST_MAX_SERIES", "300")
    try:
        assert get_settings().forecast_max_series == 300
    finally:
        get_settings.cache_clear()
    assert DEFAULT_PLAN_LIMITS["free"]["max_forecast_series"] == 20


# ── settings validation ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("forecast", "code"),
    [
        ({"gap_fill": "ffill"}, "forecast_gap_fill_invalid"),
        ({"calendar": {"country": "BR"}}, "forecast_calendar_invalid"),
        ({"calendar": "MX"}, "forecast_calendar_invalid"),
        ({"calendar": {"country": "MX", "events": "yes"}}, "forecast_calendar_invalid"),
        ({"series_column": ""}, "forecast_series_column_invalid"),
        ({"series_column": "fecha", "date_column": "fecha"}, "forecast_series_column_invalid"),
    ],
)
def test_bad_forecast_settings_are_refused(forecast, code):
    from pycaret_server.api.model_selection import validate_model_selection

    with pytest.raises(ApiError) as e:
        validate_model_selection(
            "time_series", {"mode": "compare", "models": [{"id": "naive"}], "forecast": forecast}
        )
    assert e.value.code == code


def test_forecast_settings_ride_on_the_setup():
    from pycaret_server.api.model_selection import (
        forecast_setup_params,
        time_series_choices,
        validate_model_selection,
    )

    forecast = {
        "fh": 7,
        "gap_fill": "zero",
        "calendar": {"country": "MX", "events": True},
        "series_column": "sku",
        "date_column": "fecha",
    }
    selection = {"mode": "compare", "models": [{"id": "arima"}], "forecast": forecast}
    validate_model_selection("time_series", selection)
    setup = forecast_setup_params("time_series", selection)
    assert setup["_gap_fill"] == "zero"
    assert setup["_calendar"] == {"country": "MX", "events": True}
    assert setup["_series_column"] == "sku"
    choices = time_series_choices(setup)
    assert choices["gap_fill"] == "zero" and choices["series_column"] == "sku"
    assert choices["calendar"] == {"country": "MX", "events": True}
    # Omitted settings leave the setup exactly as before.
    plain = forecast_setup_params(
        "time_series", {"mode": "compare", "models": [{"id": "naive"}], "forecast": {"fh": 7}}
    )
    assert not {"_gap_fill", "_calendar", "_series_column"} & set(plain)


# ── preflight ──────────────────────────────────────────────────────────────


def _preflight(df, models, **setup):
    from pycaret_server.runs.run_preflight import run_preflight

    found = run_preflight(
        df,
        task="time_series",
        target="ventas",
        selection={"models": [{"id": m} for m in models]},
        setup_params={"fh": 7, "fold": 2, "fold_strategy": "expanding", **setup},
    )
    json.dumps([i.to_json() for i in found])
    return {i.code: i for i in found}


def test_intermittent_demand_suggests_croston():
    found = _preflight(_one(_sales(), "C"), ["naive"], _date_column="fecha", _gap_fill="zero")
    issue = found["data_intermittent_demand"]
    assert issue.fixes == [
        {"action": "add_model", "params": {"model_id": "croston", "name": "Croston"}}
    ]
    assert "data_target_zeros_mape" not in found
    # Already chosen: still said, without the button.
    chosen = _preflight(_one(_sales(), "C"), ["croston"], _date_column="fecha", _gap_fill="zero")
    assert chosen["data_intermittent_demand"].fixes == []


def test_algorithms_that_ignore_holidays_are_named():
    df = _one(_sales(), "A")
    found = _preflight(df, ["naive", "arima"], _date_column="fecha", _calendar={"country": "ES"})
    issue = found["data_models_ignore_exogenous"]
    assert issue.params["models"] == "naive"
    assert "cal_holiday" in issue.params["columns"]
    assert issue.fixes == [{"action": "remove_model", "params": {"model_id": "naive"}}]
    assert "data_models_ignore_exogenous" not in _preflight(
        df, ["arima"], _date_column="fecha", _calendar={"country": "ES"}
    )


def test_series_column_is_found_and_offered():
    df = _sales()
    found = _preflight(df, ["naive"], _date_column="fecha")
    dup = next(i for code, i in found.items() if code.startswith("ts_date_duplicates"))
    assert {"action": "set_series_column", "params": {"column": "sku"}} in dup.fixes
    with_series = _preflight(
        df, ["naive"], _date_column="fecha", _series_column="sku", _gap_fill="zero"
    )
    seen = with_series["data_series_found"].params
    assert seen["column"] == "sku" and seen["series"] == 3 and seen["used"] == 3
    assert "data_intermittent_series" in with_series


def test_older_sales_pipeline_gets_a_one_click_zero_suggestion():
    df = _one(_sales(), "C")  # most days have no row
    found = _preflight(df, ["naive"], _date_column="fecha")
    issue = found["data_gaps_look_like_sales"]
    assert issue.params["column"] == "ventas" and issue.params["count"] > 0
    assert issue.fixes == [{"action": "set_gap_fill", "params": {"rule": "zero"}}]
    # Chosen either way, or not named like sales: nothing to suggest.
    assert "data_gaps_look_like_sales" not in _preflight(
        df, ["naive"], _date_column="fecha", _gap_fill="interpolate"
    )
    assert "data_gaps_look_like_sales" not in _preflight(
        df, ["naive"], _date_column="fecha", _gap_fill="zero"
    )
    stock = df.rename(columns={"ventas": "stock"})
    from pycaret_server.runs.run_preflight import run_preflight

    found = run_preflight(
        stock,
        task="time_series",
        target="stock",
        selection={"models": [{"id": "naive"}]},
        setup_params={"fh": 7, "fold": 2, "_date_column": "fecha"},
    )
    assert "data_gaps_look_like_sales" not in {i.code for i in found}


def test_only_new_pipelines_named_like_sales_start_with_zero():
    from pycaret_server.api.model_selection import with_new_pipeline_gap_fill

    sel = {"mode": "compare", "models": [{"id": "naive"}], "forecast": {"fh": 7}}
    assert with_new_pipeline_gap_fill("time_series", "ventas", sel)["forecast"] == {
        "fh": 7,
        "gap_fill": "zero",
    }
    assert with_new_pipeline_gap_fill("time_series", "stock", sel) == sel
    assert with_new_pipeline_gap_fill("time_series", None, sel) == sel
    assert with_new_pipeline_gap_fill("regression", "ventas", sel) == sel
    chosen = {**sel, "forecast": {"gap_fill": "interpolate"}}
    assert with_new_pipeline_gap_fill("time_series", "ventas", chosen) == chosen
    bare = with_new_pipeline_gap_fill("time_series", "units", {"mode": "single"})
    assert bare == {"mode": "single", "forecast": {"gap_fill": "zero"}}


def test_create_records_the_rule_but_updates_and_clones_do_not(client):  # noqa: F811 - fixture
    headers, ws_id, pid = _bootstrap(client)
    sel = {"mode": "compare", "models": [{"id": "naive"}], "forecast": {"fh": 3, "fold": 2}}
    r = _create(client, headers, pid, task="time_series", target="ventas", selection=sel)
    assert r.status_code == 201, r.text
    spec = r.json()
    assert spec["model_selection"]["forecast"]["gap_fill"] == "zero"
    other = {**sel, "forecast": dict(sel["forecast"])}  # _create names a spec by id(selection)
    r = _create(client, headers, pid, task="time_series", target="nivel_stock", selection=other)
    assert r.status_code == 201, r.text
    assert "gap_fill" not in r.json()["model_selection"]["forecast"]
    # An update that drops the rule (an older client) is not refilled.
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec['id']}",
        json={"model_selection": sel},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    assert "gap_fill" not in r.json()["model_selection"]["forecast"]
    r = client.post(f"/api/v1/pipeline-specs/{r.json()['id']}/clone", json={}, headers=headers)
    assert r.status_code in (200, 201), r.text
    assert "gap_fill" not in r.json()["model_selection"]["forecast"]


# ── end to end ─────────────────────────────────────────────────────────────


@pytest.mark.slow
def test_many_series_train_per_series_and_report_each(client):  # noqa: F811 - fixture
    pytest.importorskip("sktime")
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    headers, ws_id, pid = _bootstrap(client)
    ds_id, dataset_id = _upload(client, headers, ws_id, _sales())
    selection = {
        "mode": "compare",
        "models": [{"id": "naive"}],
        "forecast": {"fh": 7, "fold": 2, "date_column": "fecha", "series_column": "sku"},
    }
    spec = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="ventas",
        selection=selection,
        dataset_id=dataset_id,
    )
    assert spec.status_code == 201, spec.text
    run_id = _execute_and_wait(client, headers, spec.json()["id"], {"data_source_id": ds_id})
    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    real = [t for t in trials if not t.is_baseline]
    assert len(real) == 1
    trial = real[0]
    assert trial.status == "succeeded", trial.error
    record = trial.params["_series"]
    assert record["column"] == "sku" and record["trained"] == 3 and record["total"] == 3
    assert {r["series"] for r in record["rows"]} == {"A", "B", "C"}
    assert "MASE" in trial.metrics
    per_series = [r["metrics"].get("MASE") for r in record["rows"]]
    numbers = [v for v in per_series if v is not None]
    assert trial.metrics["MASE"] == pytest.approx(sum(numbers) / len(numbers))
