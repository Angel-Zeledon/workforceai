"""Categorical encoding steps."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.model_selection import KFold
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import InputNamesMixin, TransformStep, register_step
from pycaret.steps.validation import StepValidationError


@register_step
class OneHotEncodingStep(TransformStep):
    id = "one_hot_encoding"
    name = "One-Hot Encoding"
    category = "encoding"
    description = "One column per category; recommended for low cardinality."
    applicable_dtypes = ["categorical"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> OneHotEncoder:
        return OneHotEncoder(sparse_output=False, handle_unknown="ignore")


@register_step
class OrdinalEncodingStep(TransformStep):
    id = "ordinal_encoding"
    name = "Ordinal Encoding"
    category = "encoding"
    description = "Integer-codes categories in alphabetical (sorted) order; categories unseen at fit time become -1."
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> OrdinalEncoder:
        return OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)


@register_step
class LabelEncodingStep(TransformStep):
    id = "label_encoding"
    name = "Label Encoding"
    category = "encoding"
    description = (
        "Integer-codes each column independently. Computationally identical "
        "to Ordinal Encoding; kept as a separate catalog entry because users "
        "commonly reach for it by that name for feature (not target) columns."
    )
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> OrdinalEncoder:
        return OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)


class _FrequencyEncodingTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):  # noqa: N803
        self._remember_input_names(X)
        df = pd.DataFrame(X)
        n = len(df)
        self.freq_maps_: list[dict[Any, float]] = [
            (df[c].value_counts() / n).to_dict() for c in df.columns
        ]
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        out = np.zeros(df.shape, dtype=float)
        for i, c in enumerate(df.columns):
            out[:, i] = df[c].map(self.freq_maps_[i]).fillna(0.0).to_numpy()
        return out

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return self._input_names(input_features)


@register_step
class FrequencyEncodingStep(TransformStep):
    id = "frequency_encoding"
    name = "Frequency Encoding"
    category = "encoding"
    description = "Replaces each category with its relative frequency in training data."
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> _FrequencyEncodingTransformer:
        return _FrequencyEncodingTransformer()


class _TargetEncodingTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(self, smoothing: float = 10.0) -> None:
        self.smoothing = smoothing

    def fit(self, X, y=None):  # noqa: N803
        if y is None:
            raise StepValidationError(
                "",
                "target encoding learns from the target, and this task has none",
                code="step_needs_target",
                step_type="target_encoding",
            )
        self._remember_input_names(X)
        df = pd.DataFrame(X)
        y_arr = pd.Series(np.asarray(y), index=df.index)
        self.global_mean_ = float(y_arr.mean())
        self.category_means_: list[dict[Any, float]] = []
        for c in df.columns:
            grouped = y_arr.groupby(df[c])
            counts = grouped.count()
            means = grouped.mean()
            smoothed = (counts * means + self.smoothing * self.global_mean_) / (
                counts + self.smoothing
            )
            self.category_means_.append(smoothed.to_dict())
        return self

    def fit_transform(self, X, y=None):  # noqa: N803
        """Fit, and encode the training rows with means of *other* rows.

        A row encoded with a mean that includes its own target gives the model
        the answer (an ID column would score a perfect 1.0), so the training
        rows are encoded out of fold; new rows use every training row.
        """
        self.fit(X, y)
        df = pd.DataFrame(X).reset_index(drop=True)
        n = len(df)
        if n < 4:
            return self.transform(X)
        y_arr = np.asarray(y)
        out = np.zeros(df.shape, dtype=float)
        folds = KFold(n_splits=min(5, n), shuffle=True, random_state=0)
        for rest, held in folds.split(df):
            part = _TargetEncodingTransformer(self.smoothing).fit(df.iloc[rest], y_arr[rest])
            out[held] = part.transform(df.iloc[held])
        return out

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        out = np.full(df.shape, self.global_mean_, dtype=float)
        for i, c in enumerate(df.columns):
            out[:, i] = df[c].map(self.category_means_[i]).fillna(self.global_mean_).to_numpy()
        return out

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return self._input_names(input_features)


@register_step
class TargetEncodingStep(TransformStep):
    id = "target_encoding"
    requires_target = True
    name = "Target Encoding"
    category = "encoding"
    description = "Replaces each category with a smoothed mean of the target."
    applicable_dtypes = ["categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="smoothing",
                kind=ParameterKind.FLOAT,
                default=10.0,
                description="Higher values pull rare categories toward the global mean.",
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _TargetEncodingTransformer:
        return _TargetEncodingTransformer(smoothing=float(params.get("smoothing", 10.0)))


class _BinaryEncodingTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """Ordinal-codes then expands to ceil(log2(n_categories)) binary columns."""

    def fit(self, X, y=None):  # noqa: N803
        self._remember_input_names(X)
        df = pd.DataFrame(X)
        self.ordinal_ = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)
        self.ordinal_.fit(df)
        n_categories = max(len(cats) for cats in self.ordinal_.categories_)
        self.n_bits_ = max(1, math.ceil(math.log2(max(n_categories, 2))))
        return self

    def transform(self, X):  # noqa: N803
        df = pd.DataFrame(X)
        codes = self.ordinal_.transform(df).astype(int)
        n_rows, n_cols = codes.shape
        out = np.zeros((n_rows, n_cols * self.n_bits_), dtype=float)
        for col in range(n_cols):
            for bit in range(self.n_bits_):
                out[:, col * self.n_bits_ + bit] = (codes[:, col] >> bit) & 1
        return out

    def get_feature_names_out(self, input_features=None) -> list[str]:
        cols = self._input_names(input_features)
        return [f"{c}_bit{b}" for c in cols for b in range(self.n_bits_)]


@register_step
class BinaryEncodingStep(TransformStep):
    id = "binary_encoding"
    name = "Binary Encoding"
    category = "encoding"
    description = "Ordinal-codes then represents each code in binary — fewer columns than One-Hot for high cardinality."
    applicable_dtypes = ["categorical"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> _BinaryEncodingTransformer:
        return _BinaryEncodingTransformer()
