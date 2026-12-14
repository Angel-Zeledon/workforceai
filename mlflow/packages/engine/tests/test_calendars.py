"""Holiday calendars and retail events used as forecasting features."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from pycaret.utils.calendars import (
    COUNTRIES,
    FEATURE_COLUMNS,
    bridge_days,
    calendar_features,
    easter,
    holidays,
    nth_weekday,
    retail_events,
)


def test_easter_sunday():
    assert easter(2024) == date(2024, 3, 31)
    assert easter(2025) == date(2025, 4, 20)
    assert easter(2026) == date(2026, 4, 5)


def test_nth_and_last_weekday():
    assert nth_weekday(2026, 11, 3, 4) == date(2026, 11, 26)  # US Thanksgiving
    assert nth_weekday(2026, 5, 0, -1) == date(2026, 5, 25)  # last Monday of May


def test_colombia_moves_holidays_to_monday():
    co = holidays("CO", [2026])
    assert co[date(2026, 1, 12)] == "epiphany"  # Jan 6 is a Tuesday
    assert co[date(2026, 3, 23)] == "saint_joseph"
    assert co[date(2026, 4, 2)] == "holy_thursday"
    assert co[date(2026, 4, 3)] == "good_friday"
    assert date(2026, 1, 6) not in co
    assert len(co) == 18


def test_mexico_monday_holidays_and_holy_week():
    mx = holidays("MX", [2026])
    assert mx[date(2026, 2, 2)] == "constitution_day"
    assert mx[date(2026, 3, 16)] == "benito_juarez"
    assert mx[date(2026, 11, 16)] == "revolution_day"
    assert mx[date(2026, 4, 3)] == "good_friday"


def test_argentina_movable_holidays():
    ar = holidays("AR", [2026])
    assert ar[date(2026, 6, 15)] == "guemes"  # Wednesday Jun 17 moves to Monday
    assert ar[date(2026, 11, 23)] == "national_sovereignty"  # Friday Nov 20 moves to Monday


def test_us_observed_and_spain_good_friday():
    us = holidays("US", [2026])
    assert us[date(2026, 7, 3)]  # July 4th on a Saturday is observed on Friday
    assert holidays("ES", [2026])[date(2026, 4, 3)] == "good_friday"


@pytest.mark.parametrize("country", COUNTRIES)
def test_every_country_has_new_year_and_christmas(country):
    days = holidays(country, [2025, 2026])
    for year in (2025, 2026):
        assert date(year, 1, 1) in days and date(year, 12, 25) in days


def test_unknown_country_is_refused():
    with pytest.raises(ValueError):
        holidays("XX", [2026])


def test_retail_events():
    mx = retail_events("MX", [2026])
    assert mx[date(2026, 11, 27)] == "black_friday"
    assert mx[date(2026, 11, 30)] == "cyber_monday"
    assert sorted(d for d, n in mx.items() if n == "buen_fin") == [
        date(2026, 11, 13),
        date(2026, 11, 14),
        date(2026, 11, 15),
        date(2026, 11, 16),
    ]
    hot = sorted(d for d, n in mx.items() if n == "hot_sale")
    assert hot[0] == date(2026, 5, 25) and len(hot) == 9
    assert "hot_sale" not in retail_events("ES", [2026]).values()
    assert "hot_sale" in retail_events("AR", [2026]).values()


def test_bridge_days():
    # A Thursday holiday bridges to Friday; a Tuesday one from Monday.
    assert bridge_days([date(2026, 1, 1), date(2026, 1, 6)]) == {date(2026, 1, 2), date(2026, 1, 5)}


def test_daily_features_are_flags():
    idx = pd.date_range("2026-04-01", periods=5, freq="D")
    f = calendar_features(idx, "ES", events=False)
    assert list(f.columns) == list(FEATURE_COLUMNS[:2])
    assert f["cal_holiday"].tolist() == [0.0, 0.0, 1.0, 0.0, 0.0]


def test_monthly_features_count_days():
    idx = pd.period_range("2026-01", periods=12, freq="M")
    f = calendar_features(idx, "CO")
    assert list(f.columns) == list(FEATURE_COLUMNS)
    assert f["cal_holiday"].iloc[0] == 2  # Jan 1 and the moved Epiphany
    assert f["cal_bridge"].iloc[0] == 1  # Friday Jan 2
    assert f["cal_event"].iloc[10] >= 1  # Black Friday in November
    assert len(f) == 12


def test_time_series_traits_say_which_algorithms_read_extra_columns():
    from pycaret.api.traits import algorithm_traits
    from pycaret.core.tasks import TaskType

    for model_id in ("arima", "lr_cds_dt", "ridge_cds_dt"):
        assert algorithm_traits(TaskType.TIME_SERIES, model_id).uses_exogenous, model_id
    for model_id in ("naive", "ets", "theta", "croston"):
        assert not algorithm_traits(TaskType.TIME_SERIES, model_id).uses_exogenous, model_id
