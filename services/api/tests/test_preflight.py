"""Data preflight before training and the post-training metric sanity check."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret_server.errors import ApiError
from pycaret_server.runs.preflight import preflight_supervised, sanitize_metrics


def _frame(n=60, y=None):
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "z": rng.normal(size=n),
            "y": y if y is not None else np.arange(n) % 2,
        }
    )


def _code(fn, *a):
    with pytest.raises(ApiError) as ei:
        fn(*a)
    return ei.value


def test_clean_data_is_untouched():
    df = _frame()
    pre = preflight_supervised(df, "y", "classification", {})
    assert pre.notes == [] and len(pre.df) == 60 and "fold" not in pre.setup_params


def test_target_nan_rows_dropped_with_note():
    y = pd.Series(np.arange(60) % 2, dtype=float)
    y[:5] = np.nan
    pre = preflight_supervised(_frame(y=y), "y", "classification", {})
    assert len(pre.df) == 55
    assert pre.notes[0]["code"] == "preflight_target_rows_dropped"
    assert pre.notes[0]["params"] == {"dropped": 5, "total": 60}


def test_regression_inf_target_and_feature_inf():
    df = _frame(y=np.linspace(0, 1, 60))
    df.loc[0, "y"] = np.inf
    df.loc[3, "x"] = -np.inf
    pre = preflight_supervised(df, "y", "regression", {})
    codes = [n["code"] for n in pre.notes]
    assert "preflight_inf_as_missing" in codes and "preflight_target_rows_dropped" in codes
    assert np.isfinite(pre.df["y"]).all() and pre.df["x"].isna().sum() == 1


def test_constant_target_is_coded():
    e = _code(preflight_supervised, _frame(y=np.zeros(60)), "y", "classification", {})
    assert e.code == "data_target_single_value" and e.status_code == 422
    e = _code(preflight_supervised, _frame(y=np.ones(60)), "y", "regression", {})
    assert e.code == "data_target_single_value"


def test_all_missing_target():
    e = _code(preflight_supervised, _frame(y=np.full(60, np.nan)), "y", "regression", {})
    assert e.code == "data_target_all_missing"


def test_too_few_rows():
    e = _code(preflight_supervised, _frame(8), "y", "classification", {})
    assert e.code == "data_too_few_rows" and e.params["rows"] == 8


def test_singleton_class_is_coded():
    y = np.array([0] * 30 + [1] * 29 + [2])
    e = _code(preflight_supervised, _frame(60, y), "y", "classification", {})
    assert e.code == "data_class_too_small" and e.params["classes"] == ["2"]


def test_folds_reduced_for_a_small_class_with_note():
    y = np.array([0] * 52 + [1] * 8)  # smallest class 8 -> about 5 in train
    pre = preflight_supervised(_frame(60, y), "y", "classification", {"fold": 10})
    assert pre.setup_params["fold"] == 5
    assert pre.notes[0]["code"] == "preflight_folds_reduced_class"
    assert pre.notes[0]["params"]["requested"] == 10


def test_folds_reduced_for_few_rows():
    pre = preflight_supervised(_frame(12), "y", "regression", {"fold": 10})
    assert pre.setup_params["fold"] == 8
    assert "preflight_folds_reduced_rows" in [n["code"] for n in pre.notes]


def test_group_folds_and_other_tasks_skip_fold_logic():
    y = np.array([0] * 52 + [1] * 8)
    pre = preflight_supervised(
        _frame(60, y), "y", "classification", {"fold": 10, "fold_strategy": "groupkfold"}
    )
    assert pre.setup_params["fold"] == 10
    df = _frame(12)
    assert preflight_supervised(df, "y", "clustering", {}).df is df
    assert preflight_supervised(_frame(5), "y", "time_series", {}).notes == []


def test_metrics_empty_and_all_nan_fail_coded():
    assert _code(sanitize_metrics, {}, "classification").code == "trial_metrics_empty"
    e = _code(sanitize_metrics, {"AUC": float("nan"), "R2": float("inf")}, "regression")
    assert e.code == "trial_metrics_not_finite"
    assert sanitize_metrics({}, "clustering") == ({}, [])


def test_metrics_partly_nan_are_nulled_and_flagged():
    clean, notes = sanitize_metrics(
        {"Accuracy": np.float64(0.9), "AUC": float("nan"), "Kappa": float("nan")}, "classification"
    )
    assert clean == {"Accuracy": 0.9}
    assert notes[0]["code"] == "trial_metrics_not_finite_some"
    assert notes[0]["params"]["metrics"] == "AUC, Kappa"


def test_no_feature_columns_is_coded():
    import pandas as pd

    df = pd.DataFrame({"y": [0, 1] * 10})
    with pytest.raises(ApiError) as ei:
        preflight_supervised(df, "y", "classification", {})
    assert ei.value.code == "data_no_features"


def test_step_selecting_target_is_coded():
    import pandas as pd

    df = pd.DataFrame({"a": range(20), "y": [0, 1] * 10})
    steps = [{"id": "s1", "type": "drop_columns", "columns": ["y"]}]
    with pytest.raises(ApiError) as ei:
        preflight_supervised(df, "y", "classification", {}, steps)
    assert ei.value.code == "step_column_is_target"


def test_runtime_step_errors_are_coded():
    from pycaret_server.errors import coded_params
    from pycaret_server.runs.step_failures import coded_step_failure

    e = coded_step_failure(ValueError("No feature in X meets the variance threshold 0.5"))
    assert coded_params(e)[0] == "step_variance_removed_all"
    other = ValueError("boom")
    assert coded_step_failure(other) is other


NOTE_FILES = (
    "panel",
    "preflight",
    "result_checks",
    "run_preflight",
    "suitability",
    "time_series",
    "ts_preflight",
)


def test_every_note_and_warning_has_an_english_and_spanish_text():
    """Codes sent as notes / preflight warnings, with the params their text uses."""
    import ast
    import json
    import re
    from pathlib import Path

    import pycaret_server

    root = Path(pycaret_server.__file__).parent / "runs"
    sent: dict[str, set[str]] = {"cv_folds_failed": {"failed", "total", "reason"}}
    sent["model_settings_impossible"] = {"reason"}
    for name in NOTE_FILES:
        for node in ast.walk(ast.parse((root / f"{name}.py").read_text(encoding="utf8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id not in ("_note", "_warn", "warn", "_found") or not node.args:
                continue
            code = node.args[0]
            if isinstance(code, ast.Constant):
                kw = {k.arg for k in node.keywords if k.arg and k.arg != "fixes"}
                sent.setdefault(code.value, set()).update(kw)
    assert len(sent) > 60
    locales = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"
    for lang in ("en", "es"):
        notes = json.loads((locales / lang / "errors.json").read_text(encoding="utf8"))["notes"]
        assert not sorted(set(sent) - set(notes)), lang
        assert not sorted(set(notes) - set(sent)), f"{lang}: notes nothing sends"
        for code, params in sent.items():
            used = set(re.findall(r"\{\{(\w+)\}\}", notes[code]))
            assert used <= params, (lang, code, used - params)
