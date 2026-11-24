"""Automatic missing-value guard for compiled Pipeline Studio pipelines.

A Studio spec lists the user's own steps only. Before this guard, a spec with
no imputation step produced a pipeline that crashed with sklearn's raw
``Input X contains NaN`` as soon as a training feature or a row sent to a
deployment had a missing value. :func:`pycaret.steps.compiler.compile_pipeline_spec`
builds, in this order: input guard -> ``BoolToInt`` -> the user's steps ->
output guard (only when there are user steps) -> ``AutoFeaturePrep``.

- the **input guard** runs first, on the raw columns. It learns one fill value
  per column on the training rows: the median for numeric columns, the most
  frequent value for boolean columns, ``""`` for the columns of a text step.
  Categorical, date and all-null columns are NOT touched: ``AutoFeaturePrep``
  maps a missing / unseen category or date part to -1 and drops an all-null
  column (noting ``all_null_dropped``). Columns a user ``imputation`` step
  handles are left to that step. At predict time it also checks the input
  schema: a missing column, or a non-numeric value in a numeric column,
  raises a typed :class:`~pycaret.core.errors.PredictSchemaError`; extra
  columns are dropped so the rest of the pipeline sees exactly the training
  layout.
- the **output guard** runs after the user's steps and fills a missing value
  a numeric step may introduce (an unparseable date in ``date_extraction``, a
  ``log_transform`` of a negative number, ...) with the training median of
  that output column.

Estimators that accept NaN natively also go through the guard: the fill is
cheap and keeps every pipeline's behaviour the same whatever its model.

The class is pickled by reference (``pycaret.steps.auto_impute.AutoImputer``)
inside every new artifact, so its import path and attribute names are part of
the artifact format: never rename them. Artifacts saved before the guard
existed do not reference it and keep loading unchanged.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.utils.validation import check_is_fitted

from pycaret.core.errors import PredictSchemaError

#: Pipeline step names of the two guards. Leading underscore: never a Studio step id.
INPUT_STEP_NAME = "_auto_impute_in"
OUTPUT_STEP_NAME = "_auto_impute_out"

_KIND_NUMERIC = "numeric"
_KIND_BOOLEAN = "boolean"
_KIND_CATEGORICAL = "categorical"
_KIND_EMPTY = "empty"

#: Constant an all-null column becomes when ``fill_empty`` is set (no AutoFeaturePrep after).
EMPTY_FILL = 0.0
_KIND_SKIP = "skip"


def _column_kind(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return _KIND_BOOLEAN
    if pd.api.types.is_datetime64_any_dtype(s) or isinstance(s.dtype, pd.PeriodDtype):
        return _KIND_SKIP
    if pd.api.types.is_numeric_dtype(s):
        return _KIND_NUMERIC
    return _KIND_SKIP  # categorical / date strings: AutoFeaturePrep maps gaps to -1


#: Beyond this a value overflows the 32-bit floats tree models work in.
LARGEST_VALUE = 1e37


def unusable_numbers(s: pd.Series) -> pd.Series:
    """Mask of the infinite or absurdly large values of a numeric column."""
    values = s.to_numpy(dtype=float, na_value=np.nan)
    with np.errstate(invalid="ignore"):
        return pd.Series(np.abs(values) > LARGEST_VALUE, index=s.index)


def _without_unusable(s: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(s) or not pd.api.types.is_numeric_dtype(s):
        return s
    bad = unusable_numbers(s)
    return s.astype(float).mask(bad) if bad.any() else s


def _most_frequent(s: pd.Series) -> Any:
    counts = s.dropna().value_counts(sort=True)
    if counts.empty:
        return None
    value = counts.index[0]
    return value.item() if isinstance(value, np.generic) else value


class AutoImputer(TransformerMixin, BaseEstimator):
    """Fill missing values with per-column values learned on the training rows.

    Parameters
    ----------
    exclude : tuple of str
        Columns to leave untouched (a user ``imputation`` step handles them,
        or a ``datetime`` step parses them and the output guard fills what it
        derives).
    text_columns : tuple of str
        Columns a text step vectorises: a missing value becomes ``""``.
    check_schema : bool
        Input guard only: reject a frame that lacks a training column or has a
        non-numeric value in a numeric column, and drop extra columns.
    time_ordered : bool
        Forecasting exogenous columns: carry the last observed value forward
        (within the frame being transformed) before falling back to the
        learned value, so a gap in a regressor keeps its recent level.
    fill_empty : bool
        Replace a column with no value at all in training by the constant 0.0.
        Only for a bare guard that no ``AutoFeaturePrep`` follows (forecasting
        regressors without steps); compiled pipelines leave such columns to
        ``AutoFeaturePrep``, which drops them.
    """

    def __init__(
        self,
        exclude: tuple[str, ...] = (),
        text_columns: tuple[str, ...] = (),
        check_schema: bool = True,
        time_ordered: bool = False,
        fill_empty: bool = False,
    ) -> None:
        self.exclude = exclude
        self.text_columns = text_columns
        self.check_schema = check_schema
        self.time_ordered = time_ordered
        self.fill_empty = fill_empty

    # ------------------------------------------------------------------ fit

    def fit(self, X: Any, y: Any = None) -> AutoImputer:  # noqa: N803
        df = self._as_frame(X)
        self.feature_names_in_ = np.asarray(list(df.columns), dtype=object)
        self.n_features_in_ = df.shape[1]
        skip = set(self.exclude or ())
        text = set(self.text_columns or ())
        kinds: dict[Any, str] = {}
        fills: dict[Any, Any] = {}
        for col in df.columns:
            s = _without_unusable(df[col])
            if col in skip:
                kinds[col] = _KIND_SKIP
                continue
            if col in text:
                kinds[col] = _KIND_CATEGORICAL
                fills[col] = ""
                continue
            kind = _column_kind(s)
            if not s.notna().any():
                # Empty in training: left alone, AutoFeaturePrep drops it (and
                # notes ``all_null_dropped``); at predict time it is ignored.
                kind = _KIND_EMPTY if self.fill_empty else _KIND_SKIP
            kinds[col] = kind
            if kind == _KIND_EMPTY:
                fills[col] = EMPTY_FILL
            elif kind == _KIND_NUMERIC:
                fills[col] = float(pd.to_numeric(s, errors="coerce").dropna().median())
            elif kind == _KIND_BOOLEAN:
                fills[col] = _most_frequent(s)
        self.kinds_ = kinds
        self.fill_values_ = fills
        return self

    # ------------------------------------------------------------ transform

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        check_is_fitted(self, "fill_values_")
        df = self._as_frame(X)
        expected = list(self.feature_names_in_)
        if self.check_schema:
            have = set(df.columns)
            missing = [c for c in expected if c not in have]
            if missing:
                raise PredictSchemaError(
                    f"the input is missing {len(missing)} column(s) the model was trained "
                    f"on: {', '.join(map(str, missing))}",
                    code="predict_missing_columns",
                    columns=[str(c) for c in missing],
                    expected=[str(c) for c in expected],
                )
            df = df[expected]
        df = df.copy()
        for col in df.columns:
            df[col] = _without_unusable(df[col])
            kind = self.kinds_.get(col)
            if kind is None or kind == _KIND_SKIP:
                continue
            if kind == _KIND_EMPTY:
                df[col] = np.full(len(df), EMPTY_FILL)
                continue
            s = df[col]
            if kind == _KIND_NUMERIC and not pd.api.types.is_numeric_dtype(s):
                s = self._to_numeric(col, s)
            if self.time_ordered:
                s = s.ffill()
            if s.isna().any():
                fill = self.fill_values_[col]
                if kind == _KIND_NUMERIC:
                    s = s.fillna(fill)
                else:
                    s = s.astype(object).where(s.notna(), fill)
            if kind == _KIND_BOOLEAN and s.dtype == object and s.isin([True, False]).all():
                s = s.astype(bool)
            df[col] = s
        return df

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        check_is_fitted(self, "feature_names_in_")
        return np.asarray([str(c) for c in self.feature_names_in_], dtype=object)

    def __sklearn_tags__(self):  # noqa: ANN204 - sklearn's Tags type
        tags = super().__sklearn_tags__()
        tags.input_tags.allow_nan = True
        tags.input_tags.string = True
        return tags

    # ------------------------------------------------------------- helpers

    def _as_frame(self, X: Any) -> pd.DataFrame:  # noqa: N803
        if isinstance(X, pd.DataFrame):
            return X
        if isinstance(X, pd.Series):
            return X.to_frame()
        arr = np.asarray(X, dtype=object)
        if arr.ndim == 1:
            arr = arr.reshape(-1, 1)
        names = getattr(self, "feature_names_in_", None)
        if names is not None and len(names) == arr.shape[1]:
            return pd.DataFrame(arr, columns=list(names)).infer_objects()
        return pd.DataFrame(arr).infer_objects()

    def _to_numeric(self, col: Any, s: pd.Series) -> pd.Series:
        """Coerce an object column a JSON body or CSV produced for a numeric
        feature: ``None`` and numeric strings are fine, anything else is a
        schema error (never silently turned into a missing value)."""
        converted = pd.to_numeric(s.where(s.notna(), np.nan), errors="coerce")
        bad = s.notna() & converted.isna()
        if self.check_schema and bad.any():
            value = s[bad].iloc[0]
            raise PredictSchemaError(
                f"column {col!r} must be numeric, but it has the value {value!r}",
                code="predict_column_not_numeric",
                column=str(col),
                value=str(value)[:80],
            )
        return converted.astype(float)
