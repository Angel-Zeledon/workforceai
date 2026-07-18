"""Date-part extraction and cyclical-encoding steps."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step

_VALID_PARTS = ("year", "month", "day", "dayofweek", "hour", "quarter")


class _DateExtractionTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, parts: list[str] | None = None) -> None:
        self.parts = parts or ["year", "month", "day", "dayofweek"]

    def fit(self, X: pd.DataFrame, y: Any = None) -> _DateExtractionTransformer:  # noqa: N803
        self.columns_ = list(pd.DataFrame(X).columns)
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X)
        out = {}
        for c in df.columns:
            dt = pd.to_datetime(df[c])
            for part in self.parts:
                out[f"{c}_{part}"] = getattr(dt.dt, part)
        return pd.DataFrame(out, index=df.index)

    def get_feature_names_out(self, input_features: list[str] | None = None) -> list[str]:
        cols = list(input_features) if input_features is not None else self.columns_
        return [f"{c}_{part}" for c in cols for part in self.parts]


@register_step
class DateExtractionStep(TransformStep):
    id = "date_extraction"
    name = "Date Extraction"
    category = "datetime"
    description = "Derives year/month/day/dayofweek/hour/quarter columns from a datetime column."
    applicable_dtypes = ["datetime"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="parts",
                kind=ParameterKind.LIST,
                default=["year", "month", "day", "dayofweek"],
                choices=list(_VALID_PARTS),
                description="Which date parts to extract.",
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _DateExtractionTransformer:
        return _DateExtractionTransformer(parts=list(params.get("parts") or []))


class _CyclicalEncodingTransformer(BaseEstimator, TransformerMixin):
    def __init__(self, period: float = 12.0) -> None:
        self.period = period

    def fit(self, X: pd.DataFrame, y: Any = None) -> _CyclicalEncodingTransformer:  # noqa: N803
        self.columns_ = list(pd.DataFrame(X).columns)
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:  # noqa: N803
        df = pd.DataFrame(X)
        out = {}
        for c in df.columns:
            radians = 2 * np.pi * df[c].astype(float) / self.period
            out[f"{c}_sin"] = np.sin(radians)
            out[f"{c}_cos"] = np.cos(radians)
        return pd.DataFrame(out, index=df.index)

    def get_feature_names_out(self, input_features: list[str] | None = None) -> list[str]:
        cols = list(input_features) if input_features is not None else self.columns_
        return [f"{c}_{suffix}" for c in cols for suffix in ("sin", "cos")]


@register_step
class CyclicalEncodingStep(TransformStep):
    id = "cyclical_encoding"
    name = "Cyclical Variables"
    category = "datetime"
    description = "Encodes a periodic integer column (e.g. month, hour) as sin/cos pairs."
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="period",
                kind=ParameterKind.FLOAT,
                default=12.0,
                description="The cycle length (12 for month, 24 for hour, 7 for day-of-week, ...).",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _CyclicalEncodingTransformer:
        return _CyclicalEncodingTransformer(period=float(params.get("period", 12.0)))
