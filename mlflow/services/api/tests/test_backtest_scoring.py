"""Scoring maths of a check on new data: metrics, verdict, business view, input drift."""

from __future__ import annotations

import numpy as np
import pytest

from pycaret_server.backtest import scoring


def _binary(n: int = 400, signal: float = 0.6, seed: int = 0):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 2, n)
    score = np.clip(y * signal + rng.random(n) * (1 - signal) + 0.0, 0, 1)
    proba = np.c_[1 - score, score]
    y_true = ["yes" if v else "no" for v in y]
    y_pred = ["yes" if s >= 0.5 else "no" for s in score]
    return y_true, y_pred, proba, score


def test_binary_metrics_are_those_of_the_positive_class() -> None:
    t, p, proba, _ = _binary()
    m = scoring.classification_metrics(t, p, proba, ["no", "yes"], "yes")
    assert set(m) == {"Accuracy", "AUC", "PR-AUC", "F1", "Recall", "Prec."}
    assert m["AUC"] > 0.9 and m["PR-AUC"] > 0.9 and 0 <= m["Accuracy"] <= 1
    # The other class as the one looked for flips recall and precision, not accuracy.
    flipped = scoring.classification_metrics(t, p, proba[:, ::-1], ["yes", "no"], "no")
    assert flipped["Accuracy"] == m["Accuracy"]


def test_a_file_with_one_class_has_no_auc() -> None:
    m = scoring.classification_metrics(["a"] * 5, ["a"] * 5, np.c_[np.ones(5), np.zeros(5)], ["a", "b"], "b")
    assert m["Accuracy"] == 1.0 and m["AUC"] is None and m["PR-AUC"] is None


def test_multiclass_uses_weighted_one_vs_rest() -> None:
    rng = np.random.default_rng(1)
    classes = ["a", "b", "c"]
    proba = rng.dirichlet([1, 1, 1], 90)
    t = [classes[i] for i in proba.argmax(1)]
    m = scoring.classification_metrics(t, t, proba, classes, None)
    assert m["Accuracy"] == 1.0 and m["AUC"] > 0.95 and m["PR-AUC"] is None


def test_regression_and_forecast_metrics() -> None:
    m = scoring.regression_metrics([1, 2, 3, 0], [1, 2, 4, 1])
    assert m["MAE"] == 0.5 and m["RMSE"] == pytest.approx(0.707107) and m["MAPE"] == pytest.approx(1 / 9, abs=1e-5)
    f = scoring.forecast_metrics([10, 11], [11, 11], [1, 2, 3, 4, 5, 6], sp=1)
    # MAE 0.5 over a naive in-sample error of 1.0.
    assert f["MAE"] == 0.5 and f["MASE"] == 0.5
    assert scoring.forecast_metrics([], [], [1, 2])["MASE"] is None


def test_original_values_are_found_by_name_and_alias() -> None:
    stored = {"Accuracy": 0.8, "Prec.": 0.7, "average precision": 0.5, "flag": True}
    assert scoring.original_value(stored, "accuracy") == 0.8
    assert scoring.original_value(stored, "Prec.") == 0.7
    assert scoring.original_value(stored, "flag") is None and scoring.original_value(None, "AUC") is None


def test_verdict_boundary_is_the_larger_of_five_percent_and_the_noise() -> None:
    big = scoring.verdict("AUC", 0.90, 0.88, 5000, n_min_class=2000, needed=30)
    assert big["status"] == "as_good" and big["margin_pct"] == 5.0
    assert big["threshold"] == pytest.approx(0.855, abs=1e-3)  # 5% of 0.90 beats the tiny noise
    assert scoring.verdict("AUC", 0.90, 0.84, 5000, n_min_class=2000, needed=30)["status"] == "worse"
    assert scoring.verdict("AUC", 0.90, 0.99, 5000, n_min_class=2000, needed=30)["status"] == "better"
    # On 60 rows the noise is wide, so the same drop is not called worse.
    small = scoring.verdict("Accuracy", 0.90, 0.82, 60, needed=30)
    assert small["status"] == "as_good" and small["noise"] > 0.05 * 0.9


def test_verdict_for_error_metrics_runs_the_other_way() -> None:
    assert scoring.verdict("RMSE", 2.0, 4.0, 400, needed=30)["status"] == "worse"
    assert scoring.verdict("RMSE", 2.0, 1.0, 400, needed=30)["status"] == "better"
    assert scoring.verdict("MASE", 1.0, 1.02, 400, needed=3)["status"] == "as_good"


def test_verdict_is_unclear_without_a_comparison_or_enough_rows() -> None:
    assert scoring.verdict(None, None, None, 100)["reason"] == "no_comparable_metric"
    assert scoring.verdict("AUC", None, 0.8, 100)["status"] == "unclear"
    few = scoring.verdict("AUC", 0.9, 0.5, 10, needed=30)
    assert few["status"] == "unclear" and few["reason"] == "too_few_rows" and few["needed"] == 30


def test_compare_pairs_original_and_new_and_skips_empty_rows() -> None:
    rows = scoring.compare({"AUC": 0.8, "F1": None}, {"AUC": 0.9, "Recall": 0.7}, ["AUC", "F1", "Recall", "MAE"], "AUC")
    names = [r["name"] for r in rows]
    assert names == ["AUC", "Recall"]
    assert rows[0] == {"name": "AUC", "original": 0.9, "new": 0.8, "delta": -0.1, "higher_is_better": True, "primary": True}
    assert rows[1]["new"] is None and rows[1]["delta"] is None


def test_business_view_counts_and_money_are_exact() -> None:
    is_pos = np.array([1, 1, 1, 0, 0, 0, 0, 0], dtype=bool)
    score = np.array([0.9, 0.8, 0.2, 0.7, 0.1, 0.1, 0.1, 0.1])
    values = {"cases": 1000, "value": 100, "act_cost": 5, "miss_cost": 10, "tn_value": 0, "success_pct": 100}
    summary = {"net": 8000.0, "share": 0.4, "of_100_contacted_real": 75.0, "of_100_real_reached": 80.0}
    b = scoring.business_view(
        is_pos, score, positive_class="yes", threshold=0.5, source="saved_decision",
        values=values, currency="EUR", summary=summary,
    )
    assert (b["acted"], b["right"], b["wrong"], b["missed"], b["real_positives"]) == (3, 2, 1, 1, 3)
    assert b["right_share"] == pytest.approx(2 / 3) and b["caught_share"] == pytest.approx(2 / 3)
    # 2 right (100-5 each), 1 false alarm (-5), 1 miss (-10): 190 - 5 - 10.
    assert b["money"]["net"] == 175.0 and b["money"]["nothing"] == -30.0
    assert b["money"]["expected"] == pytest.approx(8000 / 1000 * 8)
    assert b["original"] == {"acted_share": 0.4, "right_share": 0.75, "caught_share": 0.8}


def test_business_view_without_values_has_no_money() -> None:
    b = scoring.business_view(np.array([True, False]), np.array([0.9, 0.1]), positive_class="y", threshold=0.5, source="x")
    assert b["money"] is None and b["original"] is None and b["right_share"] == 1.0


def test_frame_drift_reuses_the_training_drift_scores() -> None:
    from pycaret_server.drift_monitor import frame_drift

    rng = np.random.default_rng(0)
    ref = {"x": rng.normal(0, 1, 5000).tolist(), "seg": rng.choice(["a", "b"], 5000).tolist()}
    same = {"x": rng.normal(0, 1, 1000).tolist(), "seg": rng.choice(["a", "b"], 1000).tolist()}
    moved = {"x": rng.normal(3, 1, 1000).tolist(), "seg": same["seg"]}
    quiet = frame_drift(ref, same, 500)
    shifted = frame_drift(ref, moved, 500)
    assert quiet["status"] == "none" and shifted["status"] != "none"
    assert shifted["features"][0]["name"] == "x" and shifted["features"][0]["score"] > 0.2
    few = frame_drift(ref, {"x": same["x"][:60], "seg": same["seg"][:60]}, 500)
    assert few["status"] == "not_enough_rows" and few["rows"] == 60 and few["needed"] > 60


def test_combine_keeps_history_drops_only_duplicate_new_rows() -> None:
    import pandas as pd

    from pycaret_server.backtest.service import combine_frames

    old = pd.DataFrame({"a": [1, 2, 2], "y": [0, 1, 1]})  # the history may repeat itself
    new = pd.DataFrame({"a": [2, 3, 3, 4], "y": [1, 0, 0, None], "extra": 1})
    out, n = combine_frames(old, new, "y")
    assert list(out.columns) == ["a", "y"]
    assert n == {"rows_original": 3, "rows_new": 3, "duplicates_removed": 2, "rows_combined": 4}
    assert out["a"].tolist() == [1, 2, 2, 3]


def test_combine_appends_only_later_periods_for_a_forecast_and_sorts() -> None:
    import pandas as pd

    from pycaret_server.backtest.service import combine_frames

    old = pd.DataFrame({"ds": ["2024-01-01", "2024-02-01"], "y": [1.0, 2.0]})
    new = pd.DataFrame({"ds": ["2024-04-01", "2024-02-01", "2024-03-01"], "y": [4.0, 2.0, 3.0]})
    out, n = combine_frames(old, new, "y", date_col="ds")
    assert out["ds"].tolist() == ["2024-01-01", "2024-02-01", "2024-03-01", "2024-04-01"]
    assert n["rows_new"] == 2 and n["rows_combined"] == 4


def test_pr_auc_follows_the_engine_class_acted_on() -> None:
    """INT21b (evalfix): PR-AUC is about the run's positive_class, else the rarer class."""
    from sklearn.metrics import average_precision_score

    from pycaret_server.runs.same_holdout import pr_auc_class

    t = ["no"] * 8 + ["yes"] * 2
    p = ["no"] * 9 + ["yes"]
    proba = np.c_[np.linspace(0.9, 0.1, 10), np.linspace(0.1, 0.9, 10)]
    tt = np.asarray(t)
    rare = scoring.classification_metrics(t, p, proba, ["no", "yes"], "no")
    assert pr_auc_class(["no", "yes"], tt) == "yes"
    assert rare["PR-AUC"] == pytest.approx(average_precision_score(tt == "yes", proba[:, 1]))
    chosen = scoring.classification_metrics(t, p, proba, ["no", "yes"], "no", pr_auc_positive="no")
    assert chosen["PR-AUC"] == pytest.approx(average_precision_score(tt == "no", proba[:, 0]))
