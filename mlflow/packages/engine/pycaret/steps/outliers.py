"""Outlier-treatment steps."""

from __future__ import annotations

from typing import Any

import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import InputNamesMixin, TransformStep, register_step


class _WinsorizationTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(self, limits: float = 0.05) -> None:
        self.limits = limits

    def fit(self, X: Any, y: Any = None) -> _WinsorizationTransformer:  # noqa: N803
        self._remember_input_names(X)
        df = pd.DataFrame(X)
        self.lower_ = df.quantile(self.limits)
        self.upper_ = df.quantile(1 - self.limits)
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X)
        return df.clip(lower=self.lower_, upper=self.upper_, axis=1)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        return self._input_names(input_features)


@register_step
class WinsorizationStep(TransformStep):
    id = "winsorization"
    name = "Winsorization"
    category = "outliers"
    description = "Clips values below/above the given lower/upper quantile."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="limits", kind=ParameterKind.FLOAT, default=0.05, minimum=0.0, maximum=0.5
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _WinsorizationTransformer:
        return _WinsorizationTransformer(limits=float(params.get("limits", 0.05)))


class _OutlierTreatmentTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """IQR-based outlier treatment. ``method='clip'`` clips to the IQR
    fence; ``method='remove'`` is intentionally NOT supported here — row
    removal can't be expressed inside a ``ColumnTransformer`` step (it
    would desync X/y row counts). Use the engine's existing
    ``remove_outliers`` experiment-level flag for row removal instead;
    this step only supports clipping.
    """

    def fit(self, X: Any, y: Any = None) -> _OutlierTreatmentTransformer:  # noqa: N803
        self._remember_input_names(X)
        df = pd.DataFrame(X)
        q1 = df.quantile(0.25)
        q3 = df.quantile(0.75)
        iqr = q3 - q1
        self.lower_ = q1 - 1.5 * iqr
        self.upper_ = q3 + 1.5 * iqr
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X)
        return df.clip(lower=self.lower_, upper=self.upper_, axis=1)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        return self._input_names(input_features)


@register_step
class OutlierTreatmentStep(TransformStep):
    id = "outlier_treatment"
    name = "Outlier Treatment"
    category = "outliers"
    description = "Clips values outside the 1.5*IQR fence."
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="method",
                kind=ParameterKind.ENUM,
                default="clip",
                choices=["clip"],
                description="Only 'clip' is supported at the column-step level.",
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _OutlierTreatmentTransformer:
        return _OutlierTreatmentTransformer()
