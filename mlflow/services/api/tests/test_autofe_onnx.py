"""The feature-building steps of automatic feature engineering in an ONNX export.

Same contract as ``test_onnx_pipelines``: the graph computes what the fitted
pipeline computes, on the rows, on rows with gaps and on unseen categories.
"""

from __future__ import annotations

import pytest
from test_onnx_pipelines import (
    _assert_same,
    _classifier,
    _ctx,
    _fit,
    _regressor,
    _step,
    _synthetic,
)

pytest.importorskip("skl2onnx")
pytest.importorskip("onnx")
pytest.importorskip("onnxruntime")

CASES = {
    "ratio_difference_product": [
        _step("s", "numeric_combination", ["n1", "n2"], ops=["ratio", "difference", "product"])
    ],
    "three_numbers": [_step("s", "numeric_combination", ["n1", "n2", "n3"], ops=["difference"])],
    "group_mean_and_count": [
        _step("s", "group_statistics", ["c1", "n1", "n3"], by="c1", stats=["mean", "count"])
    ],
    "group_by_other_category": [
        _step("s", "group_statistics", ["c2", "n2"], by="c2", stats=["mean"])
    ],
    "missing_flags": [_step("s", "missing_indicator", ["n1", "c1"])],
    "date_parts": [
        _step(
            "s",
            "date_features",
            ["d"],
            parts=["year", "month", "dayofweek", "hour", "is_weekend"],
            cyclical=["month", "dayofweek", "hour"],
        )
    ],
    "date_only_text": [_step("s", "date_features", ["d2"], parts=["month", "is_weekend"])],
    "log_and_sqrt": [_step("s", "numeric_transform", ["n1", "n3"], ops=["log", "sqrt"])],
    "bins": [_step("s", "quantile_binning", ["n1", "n2"], n_bins=4)],
    "target_encoded_candidate": [_step("s", "target_encoding", ["c2"], smoothing=10.0)],
    "frequency_candidate": [_step("s", "frequency_encoding", ["c2"])],
    "chained": [
        _step("a", "missing_indicator", ["n1"]),
        _step("b", "numeric_combination", ["n1", "n2"], ops=["ratio"]),
        _step("c", "group_statistics", ["c2", "n2"], by="c2", stats=["mean"]),
        _step("d", "date_features", ["d"], parts=["month", "is_weekend"], cyclical=["month"]),
    ],
}


@pytest.mark.parametrize("task", ["classification", "regression"])
@pytest.mark.parametrize("case", sorted(CASES))
def test_new_steps_match_the_pipeline(case: str, task: str) -> None:
    from pycaret_server.exports.onnx_export import render

    X, y_cls, y_reg = _synthetic()  # noqa: N806
    if task == "classification":
        pipe = _fit(CASES[case], X, y_cls, _classifier())
    else:
        pipe = _fit(CASES[case], X, y_reg, _regressor())
    _assert_same(pipe, render(_ctx(pipe, X, task)), X, f"{case}/{task}")


@pytest.mark.parametrize(
    "steps",
    [
        [_step("s", "text_statistics", ["c1"])],
        [_step("s", "date_features", ["d"], parts=["month"], days_since_latest=True)],
    ],
    ids=["text_statistics", "days_since_latest"],
)
def test_unsupported_ones_are_refused_with_a_code(steps) -> None:
    from pycaret_server.exports.onnx_errors import OnnxNotSupportedError
    from pycaret_server.exports.onnx_export import render

    X, y, _ = _synthetic()  # noqa: N806
    pipe = _fit(steps, X, y, _classifier())
    with pytest.raises(OnnxNotSupportedError) as err:
        render(_ctx(pipe, X, "classification"))
    assert err.value.code == "onnx_step_unsupported"
