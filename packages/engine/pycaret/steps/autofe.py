"""Steps that build new columns (automatic feature engineering).

Every step here is fitted in ``fit`` (so inside the training part of each
cross-validation fold) and replays the same numbers at predict time. Unlike
most catalogue steps they keep their input columns and add new ones, and
they name what they add through :meth:`TransformStep.added_columns`.

``ONNX_SUPPORT`` says which of them a downloaded ONNX model can include.
"""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import InputNamesMixin, TransformStep, register_step

DATE_PARTS = ("year", "month", "day", "dayofweek", "hour", "is_weekend")
#: Periodic parts that can also be encoded as a sin / cos pair, with their period.
CYCLES = {"month": 12.0, "dayofweek": 7.0, "hour": 24.0}
PAIR_OPS = ("ratio", "difference", "product")
GROUP_STATS = ("mean", "count")
TRANSFORM_OPS = ("log", "sqrt")
MIN_BINS, MAX_BINS = 2, 20
_OP_SUFFIX = {"ratio": "div", "difference": "minus", "product": "times"}

#: Which of these steps an ONNX export can contain, and why not.
ONNX_SUPPORT: dict[str, str | None] = {
    "date_features": None,
    "numeric_combination": None,
    "group_statistics": None,
    "missing_indicator": None,
    "text_statistics": "word and character counts have no ONNX equivalent",
    "numeric_transform": None,
    "quantile_binning": None,
    # Advanced steps (``autofe_plus``): fitted on the data or stateful, so never exportable.
    "target_encoding_plus": "its encoding of the training rows is computed out of fold",
    "lag_features": "it remembers the latest rows of each series, which a graph cannot hold",
    "stability_selection": "it selects columns by a bootstrap that is fitted on the data",
}
#: A ``date_features`` step with this switched on cannot be exported either.
DATE_ONNX_BLOCKER = "days_since_latest"


def onnx_blocker(step_type: str, params: dict[str, Any] | None = None) -> str | None:
    """Why a step of this type and settings cannot go in an ONNX model, or ``None``."""
    if step_type not in ONNX_SUPPORT:
        return None
    if step_type == "date_features" and (params or {}).get(DATE_ONNX_BLOCKER):
        return "the days since the latest date depend on the data it was fitted on"
    return ONNX_SUPPORT[step_type]


def _frame(X: Any) -> pd.DataFrame:  # noqa: N803
    return X if isinstance(X, pd.DataFrame) else pd.DataFrame(X)


def _dates(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return series.dt.tz_localize(None) if getattr(series.dt, "tz", None) else series
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return pd.to_datetime(series, errors="coerce", format="mixed")


def _combine(df: pd.DataFrame, new: dict[str, Any]) -> pd.DataFrame:
    extra = pd.DataFrame(new, index=df.index)
    return pd.concat([df, extra], axis=1) if len(extra.columns) else df


# ----------------------------------------------------------------- date features


def date_feature_names(column: str, params: dict[str, Any]) -> list[str]:
    parts = [p for p in params.get("parts") or [] if p in DATE_PARTS]
    names = [f"{column}_{p}" for p in parts]
    for p in params.get("cyclical") or []:
        if p in CYCLES:
            names += [f"{column}_{p}_sin", f"{column}_{p}_cos"]
    if params.get("days_since_latest"):
        names.append(f"{column}_days_since_latest")
    return names


class _DateFeaturesTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(
        self,
        parts: list[str] | None = None,
        cyclical: list[str] | None = None,
        days_since_latest: bool = False,
    ) -> None:
        self.parts = parts
        self.cyclical = cyclical
        self.days_since_latest = days_since_latest

    def _params(self) -> dict[str, Any]:
        return {
            "parts": ["year", "month", "dayofweek"] if self.parts is None else list(self.parts),
            "cyclical": list(self.cyclical or []),
            "days_since_latest": self.days_since_latest,
        }

    def fit(self, X: Any, y: Any = None) -> _DateFeaturesTransformer:  # noqa: N803
        df = _frame(X)
        self._remember_input_names(df)
        self.latest_: dict[str, Any] = {}
        for c in df.columns:
            d = _dates(df[c])
            self.latest_[c] = d.max() if d.notna().any() else pd.NaT
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        p = self._params()
        out: dict[str, Any] = {}
        for c in df.columns:
            d = _dates(df[c])
            dt = d.dt
            values = {
                "year": dt.year,
                "month": dt.month,
                "day": dt.day,
                "dayofweek": dt.dayofweek,
                "hour": dt.hour,
                "is_weekend": (dt.dayofweek >= 5).where(d.notna()),
            }
            for part in p["parts"]:
                if part in values:
                    out[f"{c}_{part}"] = values[part].astype("float64")
            for part in p["cyclical"]:
                if part in CYCLES:
                    rad = 2 * np.pi * values[part].astype("float64") / CYCLES[part]
                    out[f"{c}_{part}_sin"] = np.sin(rad)
                    out[f"{c}_{part}_cos"] = np.cos(rad)
            if p["days_since_latest"]:
                latest = self.latest_.get(c, pd.NaT)
                out[f"{c}_days_since_latest"] = (
                    (latest - d).dt.total_seconds() / 86400.0 if pd.notna(latest) else np.nan
                )
        return pd.DataFrame(out, index=df.index)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        p = self._params()
        return [n for c in self._input_names(input_features) for n in date_feature_names(c, p)]


@register_step
class DateFeaturesStep(TransformStep):
    id = "date_features"
    name = "Date features"
    category = "datetime"
    description = (
        "Turns a date column into numbers a model can use: year, month, weekday, "
        "weekend flag, optional repeating (sin/cos) versions and days since the latest date."
    )
    applicable_dtypes = ["datetime"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="parts",
                kind=ParameterKind.LIST,
                default=["year", "month", "dayofweek"],
                choices=list(DATE_PARTS),
                description="Which date parts to add.",
            ),
            ParameterCard(
                name="cyclical",
                kind=ParameterKind.LIST,
                default=[],
                choices=list(CYCLES),
                description="Parts that repeat (month, weekday, hour) to also add as sin/cos pairs.",
            ),
            ParameterCard(
                name="days_since_latest",
                kind=ParameterKind.BOOL,
                default=False,
                description="Add how many days before the latest date of the training data each row is.",
            ),
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        bad = [p for p in params.get("parts") or [] if p not in DATE_PARTS]
        bad += [p for p in params.get("cyclical") or [] if p not in CYCLES]
        return f"unknown date part(s) {bad}" if bad else None

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        p = {"parts": ["year", "month", "dayofweek"], **params}
        return [n for c in columns for n in date_feature_names(c, p)]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _DateFeaturesTransformer:
        return _DateFeaturesTransformer(
            parts=list(params["parts"]) if "parts" in params else None,
            cyclical=list(params.get("cyclical") or []),
            days_since_latest=bool(params.get("days_since_latest", False)),
        )


# ----------------------------------------------------------- numeric combination


def pair_name(a: str, op: str, b: str) -> str:
    return f"{a}_{_OP_SUFFIX[op]}_{b}"


def pairs(columns: list[str]) -> list[tuple[str, str]]:
    return [(a, b) for i, a in enumerate(columns) for b in columns[i + 1 :]]


class _NumericCombinationTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(self, ops: list[str] | None = None) -> None:
        self.ops = ops

    def _ops(self) -> list[str]:
        return list(self.ops) if self.ops else ["ratio", "difference"]

    def fit(self, X: Any, y: Any = None) -> _NumericCombinationTransformer:  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        cols = list(df.columns)
        new: dict[str, Any] = {}
        for a, b in pairs(cols):
            x = pd.to_numeric(df[a], errors="coerce").astype("float64")
            z = pd.to_numeric(df[b], errors="coerce").astype("float64")
            for op in self._ops():
                if op == "ratio":
                    with np.errstate(divide="ignore", invalid="ignore"):
                        r = x / z.where(z != 0)
                    new[pair_name(a, op, b)] = r.replace([np.inf, -np.inf], np.nan)
                elif op == "difference":
                    new[pair_name(a, op, b)] = x - z
                else:
                    new[pair_name(a, op, b)] = x * z
        return _combine(df, new)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        return cols + [pair_name(a, op, b) for a, b in pairs(cols) for op in self._ops()]


@register_step
class NumericCombinationStep(TransformStep):
    id = "numeric_combination"
    name = "Combine numbers"
    category = "feature_interaction"
    description = (
        "Adds a new column made from two number columns: one divided by the other, "
        "their difference or their product. The originals stay."
    )
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="ops",
                kind=ParameterKind.LIST,
                default=["ratio", "difference"],
                choices=list(PAIR_OPS),
                description="What to compute for every pair of the selected columns.",
            )
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        bad = [o for o in params.get("ops") or [] if o not in PAIR_OPS]
        return f"unknown operation(s) {bad}" if bad else None

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        ops = list(params.get("ops") or ["ratio", "difference"])
        return [pair_name(a, op, b) for a, b in pairs(columns) for op in ops]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _NumericCombinationTransformer:
        return _NumericCombinationTransformer(ops=list(params.get("ops") or []) or None)


# ------------------------------------------------------------- group statistics


def group_names(by: str, values: list[str], stats: list[str]) -> list[str]:
    names = [f"{v}_mean_by_{by}" for v in values] if "mean" in stats else []
    if "count" in stats:
        names.append(f"{by}_count")
    return names


def _split_by(columns: list[str], by: str | None, df: pd.DataFrame | None = None) -> tuple[str, list[str]]:
    """The grouping column and the value columns of a group-statistics step."""
    if by is None or by not in columns:
        by = None
        if df is not None:
            by = next((c for c in columns if not pd.api.types.is_numeric_dtype(df[c])), None)
        by = by or columns[0]
    return by, [c for c in columns if c != by]


class _GroupStatisticsTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(self, by: str | None = None, stats: list[str] | None = None) -> None:
        self.by = by
        self.stats = stats

    def _stats(self) -> list[str]:
        return list(self.stats) if self.stats else ["mean"]

    def fit(self, X: Any, y: Any = None) -> _GroupStatisticsTransformer:  # noqa: N803
        df = _frame(X)
        self._remember_input_names(df)
        by, values = _split_by(list(df.columns), self.by, df)
        self.by_ = by
        self.values_ = values
        key = df[by].astype("string")
        self.means_: dict[str, dict[str, float]] = {}
        self.overall_: dict[str, float] = {}
        for v in values:
            num = pd.to_numeric(df[v], errors="coerce")
            grouped = num.groupby(key).mean()
            self.means_[v] = {str(k): float(m) for k, m in grouped.items() if pd.notna(m)}
            self.overall_[v] = float(num.mean()) if num.notna().any() else 0.0
        counts = key.value_counts()
        self.counts_ = {str(k): float(n) for k, n in counts.items()}
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        key = df[self.by_].astype("string")
        new: dict[str, Any] = {}
        stats = self._stats()
        if "mean" in stats:
            for v in self.values_:
                new[f"{v}_mean_by_{self.by_}"] = (
                    key.map(self.means_[v]).astype("float64").fillna(self.overall_[v])
                )
        if "count" in stats:
            new[f"{self.by_}_count"] = key.map(self.counts_).astype("float64").fillna(0.0)
        return _combine(df, new)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        by = getattr(self, "by_", None) or _split_by(cols, self.by)[0]
        values = [c for c in cols if c != by]
        return cols + group_names(by, values, self._stats())


@register_step
class GroupStatisticsStep(TransformStep):
    id = "group_statistics"
    name = "Group statistics"
    category = "feature_interaction"
    description = (
        "Adds, for a category column, the average of a number column within each category "
        "and/or how common the category is. Learned from the training rows only."
    )
    applicable_dtypes = ["any"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="by",
                kind=ParameterKind.COLUMN,
                default=None,
                description="The category column to group by (default: the first non-number column).",
            ),
            ParameterCard(
                name="stats",
                kind=ParameterKind.LIST,
                default=["mean"],
                choices=list(GROUP_STATS),
                description="Average of each number column per category, and/or category count.",
            ),
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        bad = [s for s in params.get("stats") or [] if s not in GROUP_STATS]
        return f"unknown statistic(s) {bad}" if bad else None

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        by = params.get("by")
        if not columns or by not in columns:
            return None  # which column groups is decided when the data is seen
        return group_names(by, [c for c in columns if c != by], list(params.get("stats") or ["mean"]))

    @classmethod
    def build(cls, params: dict[str, Any]) -> _GroupStatisticsTransformer:
        return _GroupStatisticsTransformer(
            by=params.get("by") or None, stats=list(params.get("stats") or []) or None
        )


# ------------------------------------------------------------- missing indicator


class _MissingIndicatorTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def fit(self, X: Any, y: Any = None) -> _MissingIndicatorTransformer:  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        return _combine(df, {f"{c}_was_missing": df[c].isna().astype("float64") for c in df.columns})

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        return cols + [f"{c}_was_missing" for c in cols]


@register_step
class MissingIndicatorStep(TransformStep):
    id = "missing_indicator"
    name = "Missing-value flag"
    category = "feature_engineering"
    description = "Adds a 0/1 column that says whether the value was missing in each row."
    applicable_dtypes = ["any"]
    changes_columns = False
    needs_raw_missing = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        return [f"{c}_was_missing" for c in columns]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _MissingIndicatorTransformer:
        return _MissingIndicatorTransformer()


# --------------------------------------------------------------- text statistics


class _TextStatisticsTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def fit(self, X: Any, y: Any = None) -> _TextStatisticsTransformer:  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        new: dict[str, Any] = {}
        for c in df.columns:
            text = df[c].where(df[c].notna(), "").astype(str)
            new[f"{c}_chars"] = text.str.len().astype("float64")
            new[f"{c}_words"] = text.str.split().str.len().astype("float64")
        return _combine(df, new)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        return cols + [f"{c}_{s}" for c in cols for s in ("chars", "words")]


@register_step
class TextStatisticsStep(TransformStep):
    id = "text_statistics"
    name = "Text length"
    category = "feature_engineering"
    description = "Adds the number of characters and of words of a text column."
    applicable_dtypes = ["text", "categorical"]
    changes_columns = False

    @classmethod
    def accepted_dtypes_for(cls, params: dict[str, Any]) -> frozenset[str] | None:
        return frozenset({"text", "categorical"})

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        return [f"{c}_{s}" for c in columns for s in ("chars", "words")]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _TextStatisticsTransformer:
        return _TextStatisticsTransformer()


# ------------------------------------------------------------- numeric transform


def transform_names(columns: list[str], ops: list[str]) -> list[str]:
    return [f"{c}_{op}" for c in columns for op in ops]


class _NumericTransformTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """Signed log / square root: ``sign(x) * log1p(|x|)`` and ``sign(x) * sqrt(|x|)``."""

    def __init__(self, ops: list[str] | None = None) -> None:
        self.ops = ops

    def _ops(self) -> list[str]:
        return [o for o in (self.ops or ["log"]) if o in TRANSFORM_OPS]

    def fit(self, X: Any, y: Any = None) -> _NumericTransformTransformer:  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        new: dict[str, Any] = {}
        for c in df.columns:
            x = pd.to_numeric(df[c], errors="coerce").astype("float64")
            sign, mag = np.sign(x), x.abs()
            for op in self._ops():
                new[f"{c}_{op}"] = sign * (np.log1p(mag) if op == "log" else np.sqrt(mag))
        return _combine(df, new)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        return cols + transform_names(cols, self._ops())


@register_step
class NumericTransformStep(TransformStep):
    id = "numeric_transform"
    name = "Log / square root"
    category = "feature_engineering"
    description = (
        "Adds a log or square-root version of a number column (keeping the sign), "
        "which tames long right tails. The original stays."
    )
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="ops",
                kind=ParameterKind.LIST,
                default=["log"],
                choices=list(TRANSFORM_OPS),
                description="Which versions to add for each selected column.",
            )
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        bad = [o for o in params.get("ops") or [] if o not in TRANSFORM_OPS]
        return f"unknown operation(s) {bad}" if bad else None

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        return transform_names(columns, list(params.get("ops") or ["log"]))

    @classmethod
    def build(cls, params: dict[str, Any]) -> _NumericTransformTransformer:
        return _NumericTransformTransformer(ops=list(params.get("ops") or []) or None)


# ---------------------------------------------------------------- quantile binning


class _QuantileBinningTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """Bin number n of a column, with edges learned from the training rows only."""

    def __init__(self, n_bins: int = 5) -> None:
        self.n_bins = n_bins

    def fit(self, X: Any, y: Any = None) -> _QuantileBinningTransformer:  # noqa: N803
        df = _frame(X)
        self._remember_input_names(df)
        n = int(min(max(self.n_bins, MIN_BINS), MAX_BINS))
        qs = np.linspace(0, 1, n + 1)[1:-1]
        self.edges_: dict[str, list[float]] = {}
        for c in df.columns:
            x = pd.to_numeric(df[c], errors="coerce").dropna()
            edges = sorted({float(v) for v in np.quantile(x, qs)}) if len(x) else []
            self.edges_[c] = edges
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        new: dict[str, Any] = {}
        for c in df.columns:
            x = pd.to_numeric(df[c], errors="coerce").astype("float64")
            codes = np.searchsorted(np.asarray(self.edges_.get(c, [])), x.to_numpy(), side="right")
            new[f"{c}_bin"] = pd.Series(codes.astype("float64"), index=df.index).where(x.notna())
        return _combine(df, new)

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        return cols + [f"{c}_bin" for c in cols]


@register_step
class QuantileBinningStep(TransformStep):
    id = "quantile_binning"
    name = "Bins"
    category = "feature_engineering"
    description = (
        "Adds the bin (0, 1, 2...) each value of a number column falls in, with bins "
        "holding about the same number of training rows. The original stays."
    )
    applicable_dtypes = ["numeric"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="n_bins",
                kind=ParameterKind.INT,
                default=5,
                description=f"How many bins ({MIN_BINS} to {MAX_BINS}).",
            )
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        n = params.get("n_bins", 5)
        if not isinstance(n, int) or isinstance(n, bool) or not MIN_BINS <= n <= MAX_BINS:
            return f"n_bins must be a whole number from {MIN_BINS} to {MAX_BINS}"
        return None

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        return [f"{c}_bin" for c in columns]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _QuantileBinningTransformer:
        return _QuantileBinningTransformer(n_bins=int(params.get("n_bins", 5)))


__all__ = ["ONNX_SUPPORT", "onnx_blocker"]
