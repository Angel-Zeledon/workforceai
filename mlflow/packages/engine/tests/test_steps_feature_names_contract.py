"""Feature-name contract for every Pipeline Studio step.

The compiler wraps each step in a ``ColumnTransformer`` under
``set_output(transform="pandas")``. sklearn then names each transformer's
output by calling ``get_feature_names_out()`` with no arguments, so a step
that answers ``[]`` there fails the whole fit with ``Length mismatch:
Expected axis has 1 elements, new values have 0 elements`` (the 2026-11-22
production outage: a ``frequency_encoding`` step failed every trial of the
run). Every step in the catalogue is checked here, on one column and on two.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pycaret.steps  # noqa: F401  (registers the catalogue)
import pytest
from pycaret.steps.base import STEP_REGISTRY
from pycaret.steps.compiler import compile_pipeline_spec

#: Two columns per dtype kind a step can apply to.
_COLUMNS_BY_DTYPE = {
    "numeric": ["num_a", "num_b"],
    "categorical": ["cat_a", "cat_b"],
    "datetime": ["date_a", "date_b"],
    "text": ["text_a", "text_b"],
    "any": ["num_a", "cat_a"],
}

#: Defaults that do not fit a tiny one-column frame.
_PARAM_OVERRIDES = {
    "pca": {"n_components": 1},
    "svd_text_features": {"n_components": 2},
}


def _frame(n: int = 40) -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(0)
    words = ["alpha", "beta", "gamma", "delta", "omega"]
    X = pd.DataFrame(  # noqa: N806
        {
            "num_a": rng.uniform(1.0, 10.0, n),
            "num_b": rng.uniform(1.0, 10.0, n),
            "cat_a": rng.choice(["x", "y", "z"], n),
            "cat_b": rng.choice(["p", "q"], n),
            "date_a": pd.date_range("2020-01-01", periods=n, freq="D"),
            "date_b": pd.date_range("2021-06-01", periods=n, freq="W"),
            "text_a": [" ".join(rng.choice(words, 4)) for _ in range(n)],
            "text_b": [" ".join(rng.choice(words, 3)) for _ in range(n)],
            "other": np.arange(n, dtype=float),
        }
    )
    y = pd.Series(rng.integers(0, 2, n), name="target")
    return X, y


def _cases() -> list:
    cases = []
    for step_id, step_cls in sorted(STEP_REGISTRY.items()):
        if step_id == "dummy_step_for_test":
            continue
        dtype = step_cls.applicable_dtypes[0]
        widths = (1,) if step_cls.category == "text" else (1, 2)
        for width in widths:
            marks = []
            if not step_cls.is_available():
                marks.append(pytest.mark.skip(reason=step_cls.missing_extra_message()))
            cases.append(
                pytest.param(
                    step_id,
                    _COLUMNS_BY_DTYPE[dtype][:width],
                    id=f"{step_id}-{width}col",
                    marks=marks,
                )
            )
    return cases


@pytest.mark.parametrize(("step_id", "columns"), _cases())
def test_step_output_names_match_output_columns(step_id: str, columns: list[str]) -> None:
    step_cls = STEP_REGISTRY[step_id]
    params = {p.name: p.default for p in step_cls.param_schema()}
    params.update(_PARAM_OVERRIDES.get(step_id, {}))
    X, y = _frame()  # noqa: N806
    steps = [{"id": "s1", "type": step_id, "columns": columns, "params": params}]

    pipeline = compile_pipeline_spec(steps, initial_columns=list(X.columns))
    out = pipeline.fit_transform(X, y)

    assert isinstance(out, pd.DataFrame)
    assert len(out) == len(X)
    assert out.columns.is_unique
    # Untouched columns pass through under their own names.
    assert "other" in out.columns
    if step_id != "drop_columns":
        assert len(out.columns) > len(X.columns) - len(columns)

    # The fitted step names its own output when asked with no arguments —
    # exactly how sklearn's pandas output calls it.
    fitted = pipeline.named_steps["s1"].named_transformers_["s1"]
    if not isinstance(fitted, str):
        names = list(fitted.get_feature_names_out())
        assert names, f"{step_id} names no output columns"
        # Compare with the step's own output: the automatic preparation that
        # runs after it drops free-text columns on purpose (``text_dropped``),
        # so a kept raw text column is named by the step but not in ``out``.
        position = [name for name, _ in pipeline.steps].index("s1")
        stage = pipeline[: position + 1].transform(X)
        assert set(names) <= set(stage.columns)

    # The fitted pipeline also transforms unseen rows with the same columns.
    again = pipeline.transform(X.head(5))
    assert list(again.columns) == list(out.columns)
