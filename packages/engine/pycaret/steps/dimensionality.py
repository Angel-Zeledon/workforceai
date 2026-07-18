"""Dimensionality-reduction and feature-selection steps."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.decomposition import PCA
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.feature_selection import SelectFromModel, VarianceThreshold

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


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
        return [
            ParameterCard(
                name="threshold", kind=ParameterKind.FLOAT, default=0.0, minimum=0.0
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> VarianceThreshold:
        return VarianceThreshold(threshold=float(params.get("threshold", 0.0)))


class _CorrelationRemovalTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, threshold: float = 0.95) -> None:
        self.threshold = threshold

    def fit(self, X: Any, y: Any = None) -> "_CorrelationRemovalTransformer":  # noqa: N803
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


@register_step
class FeatureSelectionStep(TransformStep):
    id = "feature_selection"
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
        estimator = ExtraTreesClassifier(n_estimators=100, random_state=0)
        return SelectFromModel(estimator, threshold="median")
