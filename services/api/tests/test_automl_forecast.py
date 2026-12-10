"""Forecast backtest: window maths, intervals, short series, panels and the route."""

from __future__ import annotations

import io

import joblib
import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from sklearn.base import BaseEstimator

from pycaret_server.automl import ts_backtest as bt
from pycaret_server.errors import ApiError


class SeasonalFake(BaseEstimator):
    """Repeats the last ``sp`` values; no sktime, no intervals."""

    def __init__(self, sp: int = 4):
        self.sp = sp

    def fit(self, y, X=None):
        self.last_ = np.asarray(y, dtype=float)[-self.sp :]
        self.index_ = y.index
        return self

    def predict(self, fh=None, X=None):
        steps = [int(s) for s in (fh.to_numpy() if hasattr(fh, "to_numpy") else fh)]
        values = [self.last_[(s - 1) % self.sp] for s in steps]
        return pd.Series(values, index=range(len(self.index_), len(self.index_) + len(steps)))


class IntervalFake(SeasonalFake):
    def predict_interval(self, fh=None, X=None, coverage=None):
        pred = self.predict(fh=fh)
        return pd.DataFrame({"lo": pred.to_numpy() - 1.0, "hi": pred.to_numpy() + 1.0})


def _frame(n: int = 60, zero_at: int | None = None) -> pd.DataFrame:
    t = np.arange(n)
    y = 100 + 10 * np.sin(2 * np.pi * t / 4) + 0.1 * t
    if zero_at is not None:
        y[zero_at] = 0.0
    return pd.DataFrame({"y": y}, index=pd.period_range("2020-01", periods=n, freq="M"))


def test_window_maths_and_dates():
    frame = _frame(40)
    out = bt.backtest(SeasonalFake(), frame, "y", fh=4, windows=3, coverage=0.9)
    assert out["interval_method"] == "empirical"
    wins = out["windows_detail"]
    assert [w["index"] for w in wins] == [1, 2, 3]
    assert wins[-1]["end"] == "2023-04-01"  # last window ends at the series end
    assert wins[0]["start"] == "2022-05-01"
    y = frame["y"].to_numpy()
    first = wins[0]
    expected = np.mean(np.abs(y[28:32] - y[24:28]))
    assert first["mae"] == pytest.approx(expected, rel=1e-4)
    assert first["bias"] == pytest.approx(np.mean(y[24:28] - y[28:32]), rel=1e-4)
    assert out["summary"]["mae"] == pytest.approx(np.mean([w["mae"] for w in wins]), rel=1e-4)
    assert len(out["future"]["forecast"]) == 4 and out["future"]["available"]
    assert all(
        lo <= f <= hi
        for lo, f, hi in zip(
            out["future"]["lower"], out["future"]["forecast"], out["future"]["upper"]
        )
    )


def test_mape_skips_zero_actuals():
    frame = _frame(40, zero_at=39)
    out = bt.backtest(SeasonalFake(), frame, "y", fh=4, windows=2, coverage=0.9)
    last = out["windows_detail"][-1]
    y = frame["y"].to_numpy()
    pred = out["windows_detail"][-1]["forecast"]
    keep = y[36:40] != 0
    exp = np.mean(np.abs((np.array(pred) - y[36:40])[keep] / y[36:40][keep])) * 100
    assert last["mape"] == pytest.approx(exp, rel=1e-3)


def test_model_intervals_used_when_supported():
    out = bt.backtest(IntervalFake(), _frame(40), "y", fh=4, windows=2, coverage=0.8)
    assert out["interval_method"] == "model"
    w = out["windows_detail"][0]
    assert w["upper"][0] - w["lower"][0] == pytest.approx(2.0)
    assert 0 <= w["coverage"] <= 1


def test_too_short_series_is_coded():
    with pytest.raises(ApiError) as exc:
        bt.backtest(SeasonalFake(), _frame(12), "y", fh=4, windows=3, coverage=0.9)
    assert exc.value.status_code == 422
    assert exc.value.code == "backtest_series_too_short"
    assert exc.value.params["have"] == 12


def test_argument_ranges():
    with pytest.raises(ApiError) as exc:
        bt.backtest(SeasonalFake(), _frame(60), "y", fh=4, windows=9, coverage=0.9)
    assert exc.value.code == "backtest_windows_out_of_range"
    with pytest.raises(ApiError) as exc:
        bt.backtest(SeasonalFake(), _frame(60), "y", fh=4, windows=3, coverage=1.0)
    assert exc.value.code == "backtest_coverage_out_of_range"


def test_covariates_without_future_values():
    frame = _frame(40).assign(promo=1.0)
    out = bt.backtest(SeasonalFake(), frame, "y", fh=4, windows=2, coverage=0.9)
    assert out["future"] == {"available": False, "reason_code": "future_needs_covariates"}
    future_x = pd.DataFrame({"promo": [1.0] * 4})
    ok = bt.backtest(
        SeasonalFake(), frame, "y", fh=4, windows=2, coverage=0.9, future_X=future_x
    )
    assert ok["future"]["available"]


def test_deadline_stops_the_work():
    with pytest.raises(ApiError) as exc:
        bt.backtest(SeasonalFake(), _frame(40), "y", fh=4, windows=2, coverage=0.9, deadline=0.0)
    assert exc.value.status_code == 504


def test_real_naive_forecaster():
    pytest.importorskip("sktime")
    from sktime.forecasting.naive import NaiveForecaster

    out = bt.backtest(
        NaiveForecaster(strategy="last"), _frame(48), "y", fh=6, windows=3, coverage=0.9
    )
    assert out["interval_method"] in ("model", "empirical")
    assert len(out["windows_detail"]) == 3
    assert out["future"]["available"]
    assert out["future"]["dates"][0] == "2024-01-01"


class FakePanel:
    def __init__(self, keys):
        self.forecasters = {k: SeasonalFake() for k in keys}


def test_panel_hierarchy_note():
    series = {f"s{i}": _frame(40) * (i + 1) for i in range(7)}
    out = bt.backtest_panel(
        FakePanel(series), series, "y", fh=4, windows=2, coverage=0.9
    )
    assert out["mode"] == "panel"
    assert len(out["series"]) == bt.MAX_PANEL_SERIES
    assert out["series"][0]["series"] == "s6"  # largest first
    h = out["hierarchy"]
    assert h["note_code"] == "bottom_up_sum"
    assert len(h["windows"]) == 2 and h["gap_pct"] is not None
    assert 0 < h["share_of_total_pct"] < 100
    assert h["future_sum"]["dates"]


def test_panel_single_series_note():
    series = {"a": _frame(40)}
    out = bt.backtest_panel(FakePanel(series), series, "y", fh=4, windows=2, coverage=0.9)
    assert out["hierarchy"]["note_code"] == "hierarchy_single_series"


# --------------------------------------------------------------------- route


@pytest.fixture
def world(client) -> World:  # noqa: F811
    from pycaret_server.api import automl_forecast

    client.app.include_router(automl_forecast.router, prefix="/api/v1")
    return make_world(client)


def _frame_rows(n: int = 48) -> list[dict]:
    t = np.arange(n)
    dates = pd.date_range("2020-01-31", periods=n, freq="ME").strftime("%Y-%m-%d")
    y = 100 + 10 * np.sin(2 * np.pi * t / 12) + t
    return [{"date": d, "sales": float(v)} for d, v in zip(dates, y)]


def _prepare(w: World, task: str = "time_series", status: str = "succeeded") -> None:
    pytest.importorskip("sktime")
    from sktime.forecasting.naive import NaiveForecaster

    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    rows = _frame_rows()
    model = NaiveForecaster(strategy="last").fit(pd.Series([r["sales"] for r in rows]))
    buf = io.BytesIO()
    joblib.dump(model, buf)
    stored = get_object_store().put_bytes("t/ts.pkl", buf.getvalue())
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": task,
            "target": "sales",
            "setup_params": {"fh": 4, "date_column": "date"},
            "data_inline": rows,
            "data_inline_rows": len(rows),
        }
        t = db.get(Trial, w.trial)
        t.stored_path, t.status = stored, status
        db.commit()


def _post(w: World, who="viewer", **body):
    return w.client.post(
        f"/api/v1/runs/{w.run}/trials/{w.trial}/forecast/backtest", json=body, headers=w.h(who)
    )


def test_route_runs_a_backtest(world: World) -> None:
    _prepare(world)
    r = _post(world, windows=3, coverage=0.8)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["mode"] == "single" and data["windows"] == 3
    assert len(data["windows_detail"]) == 3
    assert data["future"]["available"] is True


def test_route_rejects_other_tasks_and_roles(world: World) -> None:
    _prepare(world, task="regression")
    r = _post(world)
    assert r.status_code == 409 and r.json()["code"] == "backtest_not_time_series"
    assert _post(world, who="outsider").status_code in (403, 404)


def test_route_validates_body(world: World) -> None:
    _prepare(world)
    assert _post(world, windows=9).status_code == 422


def test_route_unfinished_trial(world: World) -> None:
    _prepare(world, status="running")
    r = _post(world)
    assert r.status_code == 409 and r.json()["code"] == "backtest_trial_not_ready"
