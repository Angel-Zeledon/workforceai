"""Dimensionality-reduction and feature-selection steps."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.decomposition import PCA
from sklearn.ensemble import ExtraTreesClassifier, ExtraTreesRegressor
from sklearn.feature_selection import SelectFromModel, VarianceThreshold
from sklearn.utils.multiclass import type_of_target

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step
from pycaret.steps.validation import StepValidationError


@register_step
class PCAStep(TransformStep):
    id = "pca"
    name = "PCA"
    category = "dimensionality"
    description = "Projects numeric columns onto principal components."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="n_components",
                kind=ParameterKind.INT,
                default=2,
                minimum=1,
                description="Number of principal components to keep.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> PCA:
        return PCA(n_components=int(params.get("n_components", 2)))


@register_step
class LowVarianceRemovalStep(TransformStep):
    id = "low_variance_removal"
    name = "Low-Variance Removal"
    category = "feature_selection"
    description = "Drops numeric columns whose variance is at or below a threshold."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [ParameterCard(name="threshold", kind=ParameterKind.FLOAT, default=0.0, minimum=0.0)]

    @classmethod
    def build(cls, params: dict[str, Any]) -> VarianceThreshold:
        return VarianceThreshold(threshold=float(params.get("threshold", 0.0)))


class _CorrelationRemovalTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, threshold: float = 0.95) -> None:
        self.threshold = threshold

    def fit(self, X: Any, y: Any = None) -> _CorrelationRemovalTransformer:  # noqa: N803
        df = pd.DataFrame(X)
        corr = df.corr().abs()
        upper = corr.where(np.triu(np.ones(corr.shape), k=1).astype(bool))
        self.drop_cols_ = [c for c in upper.columns if (upper[c] > self.threshold).any()]
        self.keep_cols_ = [c for c in df.columns if c not in self.drop_cols_]
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X)
        return df[self.keep_cols_]

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        return list(self.keep_cols_)


@register_step
class CorrelationRemovalStep(TransformStep):
    id = "correlation_removal"
    name = "Correlation Removal"
    category = "feature_selection"
    description = "Drops one column from each pair whose absolute correlation exceeds a threshold."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="threshold", kind=ParameterKind.FLOAT, default=0.95, minimum=0.0, maximum=1.0
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _CorrelationRemovalTransformer:
        return _CorrelationRemovalTransformer(threshold=float(params.get("threshold", 0.95)))


class _ImportanceSelector(SelectFromModel):
    """``SelectFromModel`` whose forest matches the target: the importance of a
    feature for a continuous target comes from a regressor, else a classifier."""

    def __init__(self, n_estimators: int = 100) -> None:
        self.n_estimators = n_estimators
        super().__init__(
            ExtraTreesClassifier(n_estimators=n_estimators, random_state=0), threshold="median"
        )

    def get_params(self, deep: bool = True) -> dict[str, Any]:
        return {"n_estimators": self.n_estimators}

    def fit(self, X: Any, y: Any = None, **fit_params: Any) -> _ImportanceSelector:  # noqa: N803
        if y is None:
            raise StepValidationError(
                "",
                "feature selection learns from the target, and this task has none",
                code="step_needs_target",
                step_type="feature_selection",
            )
        if type_of_target(np.asarray(y)).startswith("continuous"):
            self.estimator = ExtraTreesRegressor(n_estimators=self.n_estimators, random_state=0)
        return super().fit(X, y, **fit_params)


@register_step
class FeatureSelectionStep(TransformStep):
    id = "feature_selection"
    requires_target = True
    name = "Feature Selection"
    category = "feature_selection"
    description = "Keeps features whose importance (from an ExtraTrees model) is above the median."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> SelectFromModel:
        return _ImportanceSelector()
