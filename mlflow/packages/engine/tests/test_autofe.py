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


def _timed(jump_after_checkpoints: int | None):
    """A fake clock that jumps far past any budget once ``checkpoint`` was called N times."""
    state = {"t": 0.0, "calls": 0}

    def clock() -> float:
        return state["t"]

    def checkpoint() -> None:
        state["calls"] += 1
        if jump_after_checkpoints is not None and state["calls"] >= jump_after_checkpoints:
            state["t"] = 10_000.0

    return clock, checkpoint


def test_budget_skips_remaining_candidates():
    X, y, _, _ = prepare(_frame(200), "y", "classification", AutoFeLimits())  # noqa: N806
    lim = AutoFeLimits(time_budget_seconds=5)
    cands = propose_candidates(X, y, "classification", lim)
    now = {"t": 0.0}

    def progress(done: int, total: int, phase: str) -> None:
        if phase == "candidates":  # the baseline is done: the budget is gone
            now["t"] = 10_000.0

    res = evaluate_candidates(
        X, y, "classification", cands, lim, clock=lambda: now["t"], progress=progress
    )
    assert res.stopped_early
    assert all(r.status == "skipped" for r in res.candidates)
    assert res.candidates[0].explanation_code == "skipped_budget"


def test_budget_covers_the_baseline():
    X, y, _, _ = prepare(_frame(200), "y", "classification", AutoFeLimits())  # noqa: N806
    lim = AutoFeLimits(time_budget_seconds=5)
    cands = propose_candidates(X, y, "classification", lim)
    clock, checkpoint = _timed(1)  # the clock runs out as the first fold starts
    with pytest.raises(ConfigurationError) as err:
        evaluate_candidates(X, y, "classification", cands, lim, clock=clock, checkpoint=checkpoint)
    assert err.value.code == "autofe_baseline_failed"


def test_budget_covers_the_first_candidate():
    X, y, _, _ = prepare(_frame(200), "y", "classification", AutoFeLimits())  # noqa: N806
    lim = AutoFeLimits(time_budget_seconds=5)
    cands = propose_candidates(X, y, "classification", lim)[:3]
    clock, checkpoint = _timed(4)  # baseline = 3 folds; the 4th checkpoint is the candidate's first
    res = evaluate_candidates(X, y, "classification", cands, lim, clock=clock, checkpoint=checkpoint)
    assert res.stopped_early
    assert [r.status for r in res.candidates] == ["skipped"] * len(cands)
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


# ------------------------------------------------------------- the newer steps


def _measure(df, target, candidate, task):
    X, y, _, _ = prepare(df, target, task, AutoFeLimits(sample_rows=5000))  # noqa: N806
    res = evaluate_candidates(
        X, y, task, [candidate], AutoFeLimits(sample_rows=5000, time_budget_seconds=300)
    )
    return res.candidates[0]


def _cand(kind, step_type, columns, params, new_columns):
    from pycaret.steps.autofe_search import _mk

    return _mk(
        kind,
        columns,
        [{"type": step_type, "columns": columns, "params": params}],
        new_columns,
        {},
        "_".join(columns),
    )


def test_numeric_transform_is_signed_and_replays_on_new_rows():
    df = pd.DataFrame({"x": [-8.0, 0.0, 3.0, 99.0, 5.0]})
    steps = [{"id": "s", "type": "numeric_transform", "columns": ["x"], "params": {"ops": ["log", "sqrt"]}}]
    assert simulate_schema(steps, ["x"])  # names known to the schema check
    pipe = compile_pipeline_spec(steps, ["x"], auto_impute=False).fit(df)
    out = pipe.transform(pd.DataFrame({"x": [-8.0, 0.0, 99.0]}))
    assert np.allclose(out["x_log"], [-np.log1p(8), 0.0, np.log1p(99)])
    assert np.allclose(out["x_sqrt"], [-np.sqrt(8), 0.0, np.sqrt(99)])
    assert "x" in out.columns


def test_binning_learns_edges_on_training_rows_only():
    train = pd.DataFrame({"x": np.arange(100, dtype=float)})
    steps = [{"id": "s", "type": "quantile_binning", "columns": ["x"], "params": {"n_bins": 4}}]
    pipe = compile_pipeline_spec(steps, ["x"], auto_impute=False).fit(train)
    out = pipe.transform(pd.DataFrame({"x": [-5.0, 10.0, 60.0, 500.0, np.nan]}))
    assert out["x_bin"].tolist()[:4] == [0.0, 0.0, 2.0, 3.0]
    assert np.isnan(out["x_bin"].iloc[4])
    assert simulate_schema(steps, ["x"]) and "x_bin" in simulate_schema(steps, ["x"])


def test_binning_rejects_a_bad_bin_count():
    from pycaret.steps.validation import StepValidationError

    steps = [{"id": "s", "type": "quantile_binning", "columns": ["x"], "params": {"n_bins": 1}}]
    with pytest.raises(StepValidationError):
        simulate_schema(steps, ["x"])


def test_product_of_two_numbers_helps_a_product_target():
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"a": rng.normal(size=900), "b": rng.normal(size=900)})
    df["y"] = df["a"] * df["b"] + rng.normal(scale=0.05, size=900)
    r = _measure(df, "y", _cand("product", "numeric_combination", ["a", "b"], {"ops": ["product"]}, ["a_times_b"]), "regression")
    assert r.status == "helps" and r.gain > 0.1


def test_group_mean_helps_when_the_target_follows_it():
    rng = np.random.default_rng(2)
    n, groups = 1500, 24
    g = rng.integers(0, groups, n)
    centre = rng.normal(scale=10, size=groups)
    v = centre[g] + rng.normal(scale=10, size=n)
    df = pd.DataFrame({"grp": [f"g{i}" for i in rng.permutation(groups)[g]], "v": v})
    df["y"] = 3 * centre[g]
    cand = _cand(
        "group_stats",
        "group_statistics",
        ["grp", "v"],
        {"by": "grp", "stats": ["mean"]},
        ["v_mean_by_grp"],
    )
    r = _measure(df, "y", cand, "regression")
    assert r.status == "helps" and r.gain > 0.05


def test_out_of_fold_target_encoding_helps_and_an_id_column_cannot_cheat():
    rng = np.random.default_rng(3)
    n, levels = 1500, 60
    g = rng.integers(0, levels, n)
    effect = rng.normal(scale=5, size=levels)
    df = pd.DataFrame({"cat": [f"c{i}" for i in rng.permutation(levels)[g]], "noise": rng.normal(size=n)})
    df["y"] = effect[g] + rng.normal(scale=1, size=n)
    enc = _cand("target_encoding", "target_encoding", ["cat"], {"smoothing": 10.0}, ["cat"])
    r = _measure(df, "y", enc, "regression")
    assert r.status == "helps" and r.gain > 0.02
    # A different value on every row, and a target that is pure noise: no gain may appear.
    ids = pd.DataFrame({"rid": [f"r{i}" for i in range(n)], "noise": rng.normal(size=n), "y": rng.normal(size=n)})
    r = _measure(ids, "y", _cand("target_encoding", "target_encoding", ["rid"], {"smoothing": 10.0}, ["rid"]), "regression")
    assert r.status != "helps"


def test_new_kinds_are_proposed_explained_and_flag_onnx():
    rng = np.random.default_rng(4)
    n = 500
    df = pd.DataFrame(
        {
            "income": rng.lognormal(mean=3, sigma=1.2, size=n),
            "age": rng.uniform(18, 80, n),
            "city": rng.choice([f"c{i}" for i in range(12)], n),
            "grp": rng.choice(["a", "b", "c"], n),
        }
    )
    df["y"] = (df["age"] > 50).astype(int)
    X, y, _, _ = prepare(df, "y", "classification", AutoFeLimits())  # noqa: N806
    cands = propose_candidates(X, y, "classification", AutoFeLimits(max_candidates=60))
    by_kind = {c.kind: c for c in cands}
    assert {"log_scale", "binning", "target_encoding", "product"} <= set(by_kind)
    assert by_kind["log_scale"].columns == ["income"]
    assert all(c.why for c in cands) and all(c.onnx_supported for c in cands if c.kind in {"log_scale", "binning", "target_encoding", "product"})
    # Multi-class targets get no target encoding (it needs one number per row).
    df["y"] = pd.cut(df["age"], [0, 35, 55, 100], labels=False)
    X, y, _, _ = prepare(df, "y", "classification", AutoFeLimits())  # noqa: N806
    assert "target_encoding" not in {c.kind for c in propose_candidates(X, y, "classification", AutoFeLimits(max_candidates=60))}


def test_every_new_step_replays_on_unseen_rows():
    train = _frame(300)
    new = _frame(40, seed=9)
    new.loc[0, "region"] = "unseen"
    new.loc[1, "a"] = np.nan
    specs = [
        {"id": "a", "type": "numeric_transform", "columns": ["a", "b"], "params": {"ops": ["log", "sqrt"]}},
        {"id": "b", "type": "quantile_binning", "columns": ["a", "b"], "params": {"n_bins": 5}},
        {"id": "d", "type": "group_statistics", "columns": ["region", "a"], "params": {"by": "region", "stats": ["mean"]}},
        {"id": "c", "type": "target_encoding", "columns": ["region"], "params": {}},
    ]
    pipe = compile_pipeline_spec(specs, [c for c in train.columns if c != "y"])
    pipe.fit(train.drop(columns=["y"]), train["y"])
    out = pipe.transform(new.drop(columns=["y"]))
    assert len(out) == 40 and {"a_log", "b_sqrt", "a_bin", "a_mean_by_region"} <= set(out.columns)
