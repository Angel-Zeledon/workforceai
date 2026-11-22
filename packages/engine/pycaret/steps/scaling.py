"""Scaling and value-transform steps."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.preprocessing import (
    MaxAbsScaler,
    MinMaxScaler,
    Normalizer,
    PowerTransformer,
    QuantileTransformer,
    RobustScaler,
    StandardScaler,
)

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import InputNamesMixin, TransformStep, register_step


def _numeric_scaling_step(step_id: str, name: str, description: str, cls):
    _step_id = step_id
    _name = name
    _desc = description
    _sklearn_cls = cls

    @register_step
    class _Step(TransformStep):
        id = _step_id
        name = _name  # noqa: A003
        category = "scaling"
        description = _desc
        applicable_dtypes = ["numeric"]
        changes_columns = False

        @classmethod
        def param_schema(cls_inner) -> list[ParameterCard]:
            return []

        @classmethod
        def build(cls_inner, params: dict[str, Any]):
            return _sklearn_cls()

    _Step.__name__ = f"{step_id.title().replace('_', '')}Step"
    return _Step


standard_scaler_step = _numeric_scaling_step(
    "standard_scaler", "Standard Scaler", "Zero mean, unit variance.", StandardScaler
)
minmax_scaler_step = _numeric_scaling_step(
    "minmax_scaler", "Min-Max Scaler", "Scales to a [0, 1] range.", MinMaxScaler
)
robust_scaler_step = _numeric_scaling_step(
    "robust_scaler",
    "Robust Scaler",
    "Scales using median/IQR — robust to outliers.",
    RobustScaler,
)
maxabs_scaler_step = _numeric_scaling_step(
    "maxabs_scaler", "MaxAbs Scaler", "Scales by the maximum absolute value.", MaxAbsScaler
)
normalizer_step = _numeric_scaling_step(
    "normalizer", "Normalizer", "Scales each row to unit norm.", Normalizer
)
quantile_transformer_step = _numeric_scaling_step(
    "quantile_transformer",
    "Quantile Transformer",
    "Maps values to a uniform (or normal) distribution.",
    QuantileTransformer,
)


@register_step
class PowerTransformerStep(TransformStep):
    id = "power_transformer"
    name = "Power Transformer"
    category = "scaling"
    description = "Box-Cox (positive-only) or Yeo-Johnson (handles negatives)."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="method",
                kind=ParameterKind.ENUM,
                default="yeo-johnson",
                choices=["yeo-johnson", "box-cox"],
                description="box-cox requires strictly positive values.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> PowerTransformer:
        return PowerTransformer(method=params.get("method", "yeo-johnson"))


class _Log1pTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X):  # noqa: N803
        return np.log1p(np.asarray(X, dtype=float))

    def inverse_transform(self, X):  # noqa: N803
        # Needed when the step transforms a forecast target: predictions
        # are mapped back to the original scale.
        return np.expm1(np.asarray(X, dtype=float))

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return self._input_names(input_features)


@register_step
class LogTransformStep(TransformStep):
    id = "log_transform"
    name = "Log Transform"
    category = "scaling"
    description = "log1p transform — requires values > -1."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> _Log1pTransformer:
        return _Log1pTransformer()
