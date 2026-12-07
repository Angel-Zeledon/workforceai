"""Automatic feature engineering: the new steps and the candidate search."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pycaret.steps  # noqa: F401
import pytest
from pycaret.core.errors import ConfigurationError
from pycaret.steps.autofe import onnx_blocker
from pycaret.steps.autofe_search import (
    AutoFeCancelled,
    AutoFeLimits,
    evaluate_candidates,
    prepare,
    propose_candidates,
    search,
)
from pycaret.steps.compiler import compile_pipeline_spec, simulate_schema


def _frame(n: int = 400, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    a = rng.uniform(1, 10, n)
    b = rng.uniform(1, 10, n)
    c = rng.uniform(0, 5, n)
    region = rng.choice(["n", "s", "e"], n)
    when = pd.Timestamp("2022-01-01") + pd.to_timedelta(rng.integers(0, 400, n), unit="D")
    y = (a / b > 1.0).astype(int)
    c = np.where(rng.random(n) < 0.2, np.nan, c)
    return pd.DataFrame(
        {"a": a, "b": b, "c": c, "region": region, "when": when.astype(str), "y": y}
    )


def test_numeric_combination_keeps_inputs_and_names_new_columns():
    df = _frame(50).drop(columns=["y"])
    steps = [
        {"id": "s", "type": "numeric_combination", "columns": ["a", "b"], "params": {"ops": ["ratio"]}}
    ]
    assert "a_div_b" in simulate_schema(steps, list(df.columns))
    out = compile_pipeline_spec(steps, list(df.columns)).fit_transform(df)
    assert {"a", "b", "a_div_b"} <= set(out.columns)
    assert np.allclose(out["a_div_b"], df["a"] / df["b"])


def test_ratio_by_zero_is_missing_then_filled():
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0], "b": [0.0, 1.0, 2.0, 4.0]})
    steps = [
        {"id": "s", "type": "numeric_combination", "columns": ["a", "b"], "params": {"ops": ["ratio"]}}
    ]
    out = compile_pipeline_spec(steps, ["a", "b"]).fit_transform(df)
    assert out["a_div_b"].notna().all()


def test_group_statistics_fit_on_train_rows_only():
    train = pd.DataFrame({"g": ["x", "x", "y", "y"], "v": [1.0, 3.0, 10.0, 30.0]})
    steps = [
        {
            "id": "s",
            "type": "group_statistics",
            "columns": ["g", "v"],
            "params": {"by": "g", "stats": ["mean", "count"]},
        }
    ]
    pipe = compile_pipeline_spec(steps, ["g", "v"]).fit(train)
    new = pd.DataFrame({"g": ["x", "z"], "v": [100.0, 5.0]})
    out = pipe.transform(new)
    assert out["v_mean_by_g"].tolist() == [2.0, 11.0]  # unseen "z" -> training mean
    assert out["g_count"].tolist() == [2.0, 0.0]


def test_missing_indicator_sees_the_gap_before_imputation():
    df = pd.DataFrame({"a": [1.0, np.nan, 3.0, np.nan], "b": [1, 2, 3, 4]})
    steps = [{"id": "s", "type": "missing_indicator", "columns": ["a"], "params": {}}]
    out = compile_pipeline_spec(steps, ["a", "b"]).fit_transform(df)
    assert out["a_was_missing"].tolist() == [0.0, 1.0, 0.0, 1.0]
    assert out["a"].notna().all()


def test_date_features_and_text_statistics():
    df = pd.DataFrame(
        {
            "d": pd.date_range("2024-01-01", periods=10, freq="D").astype(str),
            "t": ["hello big world"] * 10,
        }
    )
    steps = [
        {
            "id": "s1",
            "type": "date_features",
            "columns": ["d"],
            "params": {"parts": ["month", "is_weekend"], "cyclical": ["month"], "days_since_latest": True},
        },
        {"id": "s2", "type": "text_statistics", "columns": ["t"], "params": {}},
    ]
    names = simulate_schema(steps, ["d", "t"])
    assert "d_days_since_latest" in names and "d" not in names and "t_words" in names
    out = compile_pipeline_spec(steps, ["d", "t"]).fit_transform(df)
    assert out["d_days_since_latest"].iloc[-1] == 0.0
    assert out["d_days_since_latest"].iloc[0] == 9.0
    assert out["t_words"].iloc[0] == 3.0 and out["t_chars"].iloc[0] == 15.0


def test_new_column_collision_is_refused():
    from pycaret.steps.validation import StepValidationError

    steps = [
        {"id": "s", "type": "numeric_combination", "columns": ["a", "b"], "params": {"ops": ["ratio"]}}
    ]
    with pytest.raises(StepValidationError):
        simulate_schema(steps, ["a", "b", "a_div_b"])


def test_onnx_blockers():
    assert onnx_blocker("numeric_combination") is None
    assert onnx_blocker("text_statistics")
    assert onnx_blocker("date_features", {"days_since_latest": True})
    assert onnx_blocker("date_features", {"days_since_latest": False}) is None
    assert onnx_blocker("one_hot_encoding") is None


def test_proposals_are_deterministic_bounded_and_flag_onnx():
    X, y, _, _ = prepare(_frame(), "y", "classification", AutoFeLimits())  # noqa: N806
    lim = AutoFeLimits(max_candidates=8)
    one = propose_candidates(X, y, "classification", lim)
    two = propose_candidates(X, y, "classification", lim)
    assert [c.id for c in one] == [c.id for c in two]
    assert len(one) == 8
    kinds = {c.kind for c in one}
    assert {"date_parts", "group_stats", "ratio"} <= kinds
    days = [c for c in propose_candidates(X, y, "classification", AutoFeLimits()) if c.kind == "days_since"]
    assert days and not days[0].onnx_supported and days[0].onnx_reason
    assert all(s["id"] for c in one for s in c.steps)


def test_search_finds_the_ratio_that_defines_the_target():
    res = search(_frame(600), "y", "classification", AutoFeLimits(max_candidates=12, time_budget_seconds=120))
    by_id = {r.candidate.id: r for r in res.candidates}
    ratio = next(r for i, r in by_id.items() if i.startswith("ratio:"))
    assert ratio.status == "helps" and (ratio.gain or 0) > 0.002
    assert ratio.explanation_code == "gain_helps" and "went from" in ratio.explanation
    assert res.metric == "roc_auc" and 0.5 < res.baseline_score <= 1.0
    assert ratio.candidate.id in res.combined_ids
    assert res.rows_used == 600


def test_budget_skips_remaining_candidates():
    ticks = iter(range(0, 10_000, 100))
    X, y, _, _ = prepare(_frame(200), "y", "classification", AutoFeLimits())  # noqa: N806
    lim = AutoFeLimits(time_budget_seconds=5)
    cands = propose_candidates(X, y, "classification", lim)
    res = evaluate_candidates(X, y, "classification", cands, lim, clock=lambda: float(next(ticks)))
    assert res.stopped_early
    assert all(r.status == "skipped" for r in res.candidates)
    assert res.candidates[0].explanation_code == "skipped_budget"


def test_cancel_stops_the_search():
    calls = {"n": 0}

    def checkpoint() -> None:
        calls["n"] += 1
        if calls["n"] > 4:
            raise AutoFeCancelled

    with pytest.raises(AutoFeCancelled):
        search(_frame(300), "y", "classification", AutoFeLimits(), checkpoint=checkpoint)


def test_progress_reports_phases():
    seen: list[str] = []
    search(
        _frame(200),
        "y",
        "classification",
        AutoFeLimits(max_candidates=2),
        progress=lambda d, t, p: seen.append(p),
    )
    assert seen[0] == "preparing" and seen[-1] == "done" and "candidates" in seen


def test_regression_uses_r2():
    df = _frame(300)
    df["y"] = df["a"] * df["b"]
    res = search(df, "y", "regression", AutoFeLimits(max_candidates=4))
    assert res.metric == "r2"


@pytest.mark.parametrize(
    ("df", "target", "task", "code"),
    [
        (_frame(50), "y", "classification", "autofe_too_few_rows"),
        (_frame(200), "nope", "classification", "autofe_target_missing"),
        (_frame(200), "y", "time_series", "autofe_task_unsupported"),
    ],
)
def test_refusals_are_coded(df, target, task, code):
    with pytest.raises(ConfigurationError) as err:
        prepare(df, target, task, AutoFeLimits())
    assert err.value.code == code


def test_cell_cap_refuses_and_sampling_is_noted():
    with pytest.raises(ConfigurationError) as err:
        prepare(_frame(300), "y", "classification", AutoFeLimits(max_cells=300))
    assert err.value.code == "autofe_too_big"
    _, _, total, notes = prepare(_frame(500), "y", "classification", AutoFeLimits(sample_rows=200))
    assert total == 500 and notes[0]["code"] == "sampled"
