"""Unit tests for the deterministic profile signals.

Pure functions, so these run without an HTTP client, a database or an
upload — the point of factoring them out of ``data_sources.py``. The
end-to-end proof that they fire through the real routes lives in
``test_profile_signals_api.py``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret_server.api import profile_signals as sig
from pycaret_server.api.data_sources import _compute_dataset_profile


def _profile_columns(df: pd.DataFrame) -> list[dict]:
    """Reuse the real per-column profile so the fixtures cannot drift."""
    return _compute_dataset_profile(df)["columns"]


# ────────────────────────────────────────────── duplicate columns


def test_duplicate_column_groups_finds_identical_columns() -> None:
    df = pd.DataFrame({"a": [1, 2, 3], "b": [1, 2, 3], "c": [9, 9, 9]})
    assert sig.duplicate_column_groups(df) == [["a", "b"]]


def test_duplicate_column_groups_ignores_dtype_storage_differences() -> None:
    """int64 and float64 columns holding the same numbers are duplicates."""
    df = pd.DataFrame({"a": [1, 2, 3], "b": [1.0, 2.0, 3.0]})
    assert sig.duplicate_column_groups(df) == [["a", "b"]]


def test_duplicate_column_groups_treats_nan_positions_as_part_of_the_value() -> None:
    same = pd.DataFrame({"a": [1.0, None, 3.0], "b": [1.0, None, 3.0]})
    different = pd.DataFrame({"a": [1.0, None, 3.0], "b": [1.0, 2.0, 3.0]})
    assert sig.duplicate_column_groups(same) == [["a", "b"]]
    assert sig.duplicate_column_groups(different) == []


def test_duplicate_column_groups_handles_three_way_and_empty_frames() -> None:
    df = pd.DataFrame({"a": [1, 2], "b": [1, 2], "c": [1, 2], "d": [3, 4]})
    assert sig.duplicate_column_groups(df) == [["a", "b", "c"]]
    assert sig.duplicate_column_groups(pd.DataFrame({"a": [1]})) == []
    assert sig.duplicate_column_groups(pd.DataFrame()) == []


def test_duplicate_column_warning_names_every_member() -> None:
    (warning,) = sig.duplicate_column_warnings([["a", "b", "c"]])
    assert warning["kind"] == "duplicate_columns"
    assert warning["column"] == "a"
    for name in ("a", "b", "c"):
        assert name in warning["message"]


# ───────────────────────────────────────────────────────── leakage


def _leaky_frame(n: int = 100) -> pd.DataFrame:
    """``leak`` is a re-scaled copy of ``y``; ``noise`` alternates freely."""
    y = [i % 4 == 0 for i in range(n)]
    return pd.DataFrame(
        {
            "y": [int(v) for v in y],
            "leak": [100.0 if v else 1.0 for v in y],
            "noise": [float(i % 7) for i in range(n)],
            "text_leak": ["churned" if v else "active" for v in y],
        }
    )


def test_leakage_flags_the_leak_and_spares_the_noise() -> None:
    df = _leaky_frame()
    scores, warnings = sig.leakage_signals(df, _profile_columns(df), "y")
    flagged = {w["column"] for w in warnings}
    assert "leak" in flagged
    assert "text_leak" in flagged, "a categorical copy of the label must be caught too"
    assert "noise" not in flagged
    assert scores[0]["strength"] > 0.95
    assert all(s["column"] != "y" for s in scores), "the target never scores against itself"


def test_leakage_message_names_column_target_statistic_and_value() -> None:
    df = _leaky_frame()
    _, warnings = sig.leakage_signals(df, _profile_columns(df), "y")
    message = next(w for w in warnings if w["column"] == "leak")["message"]
    assert "leak" in message and "y" in message
    assert "Pearson" in message
    assert "1.00" in message


def test_leakage_is_silent_without_a_target_or_below_the_row_floor() -> None:
    df = _leaky_frame()
    assert sig.leakage_signals(df, _profile_columns(df), None) == ([], [])
    assert sig.leakage_signals(df, _profile_columns(df), "nope") == ([], [])
    tiny = _leaky_frame(sig.LEAKAGE_MIN_ROWS - 1)
    assert sig.leakage_signals(tiny, _profile_columns(tiny), "y") == ([], [])


def test_leakage_skips_id_like_and_high_cardinality_columns() -> None:
    """Mutual information saturates on near-unique columns; that is not evidence."""
    n = 100
    df = pd.DataFrame(
        {
            "y": [i % 2 for i in range(n)],
            "row_id": list(range(n)),
            "free_text": [f"note-{i}" for i in range(n)],
        }
    )
    scores, _ = sig.leakage_signals(df, _profile_columns(df), "y")
    assert {s["column"] for s in scores} == set()


# ─────────────────────────────────────────────────── class balance


def test_class_balance_reports_counts_and_names_the_ratio() -> None:
    df = pd.DataFrame({"y": ["a"] * 90 + ["b"] * 10, "x": list(range(100))})
    balance, warnings = sig.class_balance(df, _profile_columns(df), "y")
    assert balance is not None
    assert balance["n_classes"] == 2
    assert balance["imbalance_ratio"] == 9.0
    assert balance["majority_class"] == "a"
    (warning,) = warnings
    assert warning["kind"] == "class_imbalance"
    assert warning["severity"] == "warn"
    assert "9.0:1" in warning["message"]
    assert "90.0%" in warning["message"]


def test_class_balance_escalates_past_the_severe_ratio() -> None:
    df = pd.DataFrame({"y": ["a"] * 195 + ["b"] * 5})
    _, warnings = sig.class_balance(df, _profile_columns(df), "y")
    assert warnings[0]["severity"] == "error"


def test_class_balance_flags_a_class_too_small_to_split() -> None:
    df = pd.DataFrame({"y": ["a"] * 50 + ["b"] * 20 + ["c"]})
    _, warnings = sig.class_balance(df, _profile_columns(df), "y")
    kinds = {w["kind"] for w in warnings}
    assert "rare_class" in kinds


def test_class_balance_is_none_for_a_continuous_target() -> None:
    df = pd.DataFrame({"y": [i * 1.5 for i in range(100)]})
    assert sig.class_balance(df, _profile_columns(df), "y") == (None, [])


def test_class_balance_stays_quiet_when_classes_are_even() -> None:
    df = pd.DataFrame({"y": ["a"] * 50 + ["b"] * 50})
    balance, warnings = sig.class_balance(df, _profile_columns(df), "y")
    assert balance is not None and balance["imbalance_ratio"] == 1.0
    assert warnings == []


# ──────────────────────────────────────── correlation and outliers


def _corr(pairs: dict[tuple[int, int], float], names: list[str]) -> dict:
    matrix = [[1.0 if i == j else 0.0 for j in range(len(names))] for i in range(len(names))]
    for (i, j), r in pairs.items():
        matrix[i][j] = matrix[j][i] = r
    return {"columns": names, "matrix": matrix}


def test_high_correlation_warning_uses_the_engine_threshold() -> None:
    from pycaret.steps.recommender import HIGH_CORRELATION_THRESHOLD

    columns = [{"name": n} for n in ("a", "b", "c")]
    just_over = _corr({(0, 1): HIGH_CORRELATION_THRESHOLD + 0.01}, ["a", "b", "c"])
    just_under = _corr({(0, 1): HIGH_CORRELATION_THRESHOLD}, ["a", "b", "c"])
    assert len(sig.high_correlation_warnings(columns, just_over)) == 1
    assert sig.high_correlation_warnings(columns, just_under) == []
    assert sig.high_correlation_warnings(columns, None) == []


def test_high_correlation_skips_the_target_because_that_is_leakage() -> None:
    columns = [{"name": n} for n in ("a", "y")]
    corr = _corr({(0, 1): 0.99}, ["a", "y"])
    assert sig.high_correlation_warnings(columns, corr) != []
    assert sig.high_correlation_warnings(columns, corr, target="y") == []


def test_outlier_warning_fires_above_the_engine_threshold_only() -> None:
    from pycaret.steps.recommender import MANY_OUTLIERS_PCT

    loud = [{"name": "a", "stats": {"outliers_iqr": 12}}]
    quiet = [{"name": "a", "stats": {"outliers_iqr": 1}}]
    assert len(sig.outlier_warnings(loud, 100)) == 1
    assert sig.outlier_warnings(quiet, 100) == []
    assert sig.outlier_warnings([{"name": "a", "stats": None}], 100) == []
    assert MANY_OUTLIERS_PCT == sig.MANY_OUTLIERS_PCT


# ─────────────────────────────────────────────────── quality score


def _score(**overrides) -> dict:
    base = dict(
        n_rows=100,
        n_cols=10,
        missing_pct=0.0,
        duplicate_rows=0,
        duplicate_column_count=0,
        uninformative_columns=0,
        outlier_column_count=0,
        numeric_column_count=5,
        high_correlation_pairs=0,
        imbalance_ratio=None,
        leakage_flagged=0,
        has_target=False,
    )
    base.update(overrides)
    return sig.quality_score(**base)


def test_quality_score_is_100_for_a_clean_dataset() -> None:
    result = _score()
    assert result["score"] == 100.0
    assert result["grade"] == "A"


def test_quality_score_weights_sum_to_the_declared_applicable_weight() -> None:
    result = _score(has_target=True, imbalance_ratio=1.0)
    assert result["applicable_weight"] == sum(sig.QUALITY_WEIGHTS.values())
    assert sum(c["weight"] for c in result["components"]) == result["applicable_weight"]


def test_quality_score_excludes_target_only_components_without_a_target() -> None:
    names = {c["name"] for c in _score()["components"]}
    assert "leakage" not in names and "class_balance" not in names


def test_quality_score_penalty_is_the_documented_arithmetic() -> None:
    result = _score(has_target=True, leakage_flagged=1)
    weights = sum(c["weight"] for c in result["components"])
    expected = 100.0 * (1.0 - sig.QUALITY_WEIGHTS["leakage"] / weights)
    assert result["score"] == pytest.approx(round(expected, 1))


def test_quality_score_every_component_carries_a_weight_penalty_and_detail() -> None:
    for component in _score(has_target=True, imbalance_ratio=2.0)["components"]:
        assert component["weight"] > 0
        assert 0.0 <= component["penalty"] <= 1.0
        assert component["detail"].strip()


def test_quality_score_grades_track_the_score() -> None:
    assert _score(missing_pct=1.0, duplicate_rows=100)["grade"] in {"D", "F"}


# ────────────────────────────────────────────────── suggested task


def test_suggest_task_without_a_target_is_unsupervised() -> None:
    df = pd.DataFrame({"a": range(30), "b": range(30)})
    result = sig.suggest_task(df, _profile_columns(df), None)
    assert result["task"] == "clustering"
    assert result["target"] is None
    assert "anomaly" in result["reason"]


def test_suggest_task_categorical_target_is_classification() -> None:
    df = pd.DataFrame({"y": ["a", "b"] * 15, "x": range(30)})
    result = sig.suggest_task(df, _profile_columns(df), "y")
    assert result["task"] == "classification"
    assert "2 distinct values" in result["reason"]


def test_suggest_task_discrete_numeric_target_is_classification() -> None:
    df = pd.DataFrame({"y": [0, 1, 2] * 10, "x": range(30)})
    result = sig.suggest_task(df, _profile_columns(df), "y")
    assert result["task"] == "classification"
    assert "whole-number" in result["reason"]


def test_suggest_task_continuous_target_is_regression() -> None:
    df = pd.DataFrame({"y": [i + 0.5 for i in range(30)], "x": range(30)})
    result = sig.suggest_task(df, _profile_columns(df), "y")
    assert result["task"] == "regression"
    assert "continuous quantity" in result["reason"]


def test_suggest_task_many_integer_levels_is_regression_not_classification() -> None:
    """Whole numbers alone are not a label — a row count is not a class."""
    df = pd.DataFrame({"y": list(range(sig.MAX_DISCRETE_TARGET_UNIQUE + 20))})
    result = sig.suggest_task(df, _profile_columns(df), "y")
    assert result["task"] == "regression"


def test_suggest_task_time_series_needs_a_lone_date_and_a_lone_series() -> None:
    dates = pd.date_range("2024-01-01", periods=40, freq="D")
    single = pd.DataFrame({"ds": dates, "sales": [float(i) + 0.5 for i in range(40)]})
    assert sig.suggest_task(single, _profile_columns(single), "sales")["task"] == "time_series"

    # Add a cross-sectional feature and it is no longer one series over time.
    panel = single.assign(store=["a", "b"] * 20)
    assert sig.suggest_task(panel, _profile_columns(panel), "sales")["task"] == "regression"


def test_suggest_task_recognises_unparsed_csv_dates() -> None:
    """pd.read_csv leaves dates as strings; the rule must still fire."""
    df = pd.DataFrame(
        {
            "ds": [f"2024-01-{d:02d}" for d in range(1, 21)],
            "sales": [float(i) + 0.5 for i in range(20)],
        }
    )
    assert sig.datetime_like_columns(df, _profile_columns(df)) == ["ds"]
    assert sig.suggest_task(df, _profile_columns(df), "sales")["task"] == "time_series"


def test_datetime_like_columns_rejects_plain_categoricals() -> None:
    df = pd.DataFrame({"region": ["north", "south"] * 10, "code": ["1", "2"] * 10})
    assert sig.datetime_like_columns(df, _profile_columns(df)) == []


def test_suggest_task_constant_target_says_so() -> None:
    df = pd.DataFrame({"y": [1] * 30, "x": range(30)})
    result = sig.suggest_task(df, _profile_columns(df), "y")
    assert result["task"] is None
    assert "single value" in result["reason"]


def test_suggest_task_is_deterministic() -> None:
    """Same input, same answer — the whole reason this is not an LLM."""
    df = pd.DataFrame({"y": ["a", "b"] * 15, "x": range(30)})
    columns = _profile_columns(df)
    first = sig.suggest_task(df, columns, "y")
    assert all(sig.suggest_task(df, columns, "y") == first for _ in range(5))


# ------------------------------------------- cost caps and association


def test_categorical_copy_of_multiclass_coded_target_is_flagged() -> None:
    rng = np.random.default_rng(0)
    y = rng.integers(0, 3, 300)
    df = pd.DataFrame(
        {
            "y": y,
            "y_label": pd.Series(y).map({0: "low", 1: "mid", 2: "high"}),
            "y_copy": y,
            "noise": rng.normal(size=300),
        }
    )
    scores, warnings = sig.leakage_signals(df, _profile_columns(df), "y")
    flagged = {w["column"] for w in warnings}
    assert {"y_label", "y_copy"} <= flagged
    assert "noise" not in flagged
    by_col = {s["column"]: s for s in scores}
    # Integer codes are labels: Pearson must not be used against them.
    assert by_col["y_copy"]["measure"] == "normalised mutual information"


def test_leakage_skips_datetime_features() -> None:
    n = 200
    df = pd.DataFrame(
        {
            "y": [0, 1] * (n // 2),
            "ts": pd.date_range("2020-01-01", periods=n, freq="h"),
            "x": np.random.default_rng(1).integers(0, 10, n),
        }
    )
    scores, _ = sig.leakage_signals(df, _profile_columns(df), "y")
    assert [s["column"] for s in scores] == ["x"]


def test_high_cardinality_target_is_lumped_not_exploded() -> None:
    n = 400
    df = pd.DataFrame({"y": [f"k{i % 120}" for i in range(n)], "x": range(n)})
    sig.leakage_signals(df, _profile_columns(df), "y")
    lumped = sig._discretise(df["y"], 0)
    assert lumped.nunique() <= sig.LEAKAGE_MAX_LEVELS + 1


def test_wide_and_long_frame_is_capped_and_reports_it() -> None:
    rng = np.random.default_rng(2)
    n, width = 60_000, 300
    data = {f"f{i}": rng.integers(0, 5, n).astype("int8") for i in range(width)}
    data["y"] = rng.integers(0, 2, n).astype("int8")
    df = pd.DataFrame(data)
    columns = _profile_columns(df)
    scores, _, meta = sig.leakage_signals_with_meta(df, columns, "y")
    assert meta["sampled"] is True
    assert meta["rows_used"] <= sig.LEAKAGE_MAX_ROWS + 5
    assert meta["capped"] is True
    assert meta["features_scored"] == sig.LEAKAGE_MAX_FEATURES
    assert meta["features_eligible"] == width
    assert len(scores) <= sig.LEAKAGE_MAX_FEATURES


def test_datetime_probe_skipped_unless_two_columns() -> None:
    df = pd.DataFrame({"d": ["2020-01-01", "2020-01-02"] * 15, "v": range(30), "w": range(30)})
    assert sig.suggest_task(df, _profile_columns(df), "v")["task"] != "time_series"


# ───────────────────────────────────────────── codes + params for the UI
def test_warnings_carry_params_so_clients_can_localise() -> None:
    (dup,) = sig.duplicate_column_warnings([["a", "b", "c"]])
    assert dup["params"] == {"columns": "a, b, c", "drop": "b, c", "keep": "a"}

    df = pd.DataFrame({"y": ["a"] * 90 + ["b"] * 10, "x": list(range(100))})
    _, warnings = sig.class_balance(df, _profile_columns(df), "y")
    params = warnings[0]["params"]
    assert params["ratio"] == 9.0
    assert params["majority"] == "a"
    assert params["majority_count"] == 90
    assert params["minority_pct"] == 10.0

    df = _leaky_frame()
    _, leak = sig.leakage_signals(df, _profile_columns(df), "y")
    p = next(w for w in leak if w["column"] == "leak")["params"]
    assert p["measure_code"] == "pearson"
    assert p["target"] == "y"
    assert p["verdict"] in ("certain", "suspicious")


def test_quality_components_and_suggestions_carry_codes() -> None:
    result = _score()
    assert all(isinstance(c["params"], dict) for c in result["components"])
    assert next(c for c in result["components"] if c["name"] == "missing")["params"]["pct"] == 0.0

    df = pd.DataFrame({"a": range(30), "b": range(30)})
    none = sig.suggest_task(df, _profile_columns(df), None)
    assert none["reason_code"] == "no_target"
    assert none["params"]["rows"] == 30
    df = pd.DataFrame({"y": ["a", "b"] * 15, "x": range(30)})
    cls = sig.suggest_task(df, _profile_columns(df), "y")
    assert cls["reason_code"] == "label_binary"
