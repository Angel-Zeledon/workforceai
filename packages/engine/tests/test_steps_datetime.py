from __future__ import annotations

import pandas as pd
import pytest
from pycaret.steps.base import get_step


@pytest.fixture
def date_df():
    return pd.DataFrame({"fecha": pd.to_datetime(["2026-01-15", "2026-06-30", "2026-12-01"])})


def test_date_extraction_adds_year_month_day_dow(date_df):
    step = get_step("date_extraction")
    tr = step.build({"parts": ["year", "month", "day", "dayofweek"]})
    tr.fit(date_df)
    out = tr.transform(date_df)
    assert list(out.columns) == ["fecha_year", "fecha_month", "fecha_day", "fecha_dayofweek"]
    assert out["fecha_year"].tolist() == [2026, 2026, 2026]
    assert out["fecha_month"].tolist() == [1, 6, 12]


def test_cyclical_encoding_produces_sin_cos_pair(date_df):
    step = get_step("cyclical_encoding")
    months = pd.DataFrame({"month": date_df["fecha"].dt.month})
    tr = step.build({"period": 12})
    tr.fit(months)
    out = tr.transform(months)
    assert list(out.columns) == ["month_sin", "month_cos"]
