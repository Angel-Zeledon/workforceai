"""Automatic, safe handling of the columns a spec's steps left unprocessed.

A Pipeline Studio spec only lists the steps the user chose. Columns no step
dealt with (a raw string column, a date string, free text, a boolean, an
all-null column) must still reach the estimator in a form it can take, so
the compiler adds two small stages:

* :class:`BoolToInt` first, so numeric steps can run on boolean columns.
* :class:`AutoFeaturePrep` last, which turns what is left into numbers:
  categorical columns are ordinal-encoded (unseen and missing values map to
  ``-1``), dates become year/month/day/day-of-week columns, boolean columns
  become 0/1, and all-null, constant non-numeric and free-text columns are
  dropped. Every decision is recorded in ``notes_`` (and logged) so it can be
  reported instead of happening silently.
"""

from __future__ import annotations

import logging
import warnings
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.steps.dtypes import EMPTY, infer_kind

logger = logging.getLogger(__name__)

#: Date parts extracted from a date column the user did not handle.
DATE_PARTS = ("year", "month", "day", "dayofweek")

#: Value that unseen and missing categories (and missing date parts) encode to.
UNKNOWN_CODE = -1

#: Note codes that mean a column was thrown away (logged as warnings).
DROP_CODES = ("all_null_dropped", "constant_dropped", "text_dropped")


def _as_frame(X: Any) -> pd.DataFrame:  # noqa: N803
    return X if isinstance(X, pd.DataFrame) else pd.DataFrame(X)


def _truth(value: Any) -> Any:
    if isinstance(value, (bool, np.bool_)):
        return float(value)
    return {"true": 1.0, "false": 0.0}.get(str(value).strip().lower(), np.nan)


def _to_number(series: pd.Series) -> pd.Series:
    """0/1 for a boolean column (NaN where missing)."""
    if pd.api.types.is_bool_dtype(series) and not series.isna().any():
        return series.astype("int8")
    return series.map(lambda v: _truth(v) if pd.notna(v) else np.nan).astype("float64")


class BoolToInt(BaseEstimator, TransformerMixin):
    """Casts boolean columns to integers; every other column is left alone."""

    def fit(self, X: Any, y: Any = None) -> BoolToInt:  # noqa: N803
        df = _as_frame(X)
        self.feature_names_in_ = np.asarray(df.columns, dtype=object)
        self.n_features_in_ = df.shape[1]
        self.bool_columns_ = [c for c in df.columns if pd.api.types.is_bool_dtype(df[c])]
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _as_frame(X)
        if not self.bool_columns_:
            return df
        out = df.copy()
        for c in self.bool_columns_:
            if c in out.columns:
                out[c] = _to_number(out[c])
        return out

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        return np.asarray(
            list(input_features) if input_features is not None else self.feature_names_in_,
            dtype=object,
        )


class AutoFeaturePrep(BaseEstimator, TransformerMixin):
    """Turns whatever the spec's steps left non-numeric into numbers (see module docs).

    Attributes
    ----------
    notes_ : list of dict
        One entry per automatic decision: ``{"code", "column", ...}`` with
        ``code`` in ``all_null_dropped``, ``constant_dropped``,
        ``text_dropped``, ``categorical_encoded``, ``date_expanded``,
        ``boolean_cast``.
    """

    def fit(self, X: Any, y: Any = None) -> AutoFeaturePrep:  # noqa: N803
        df = _as_frame(X)
        self.feature_names_in_ = np.asarray(df.columns, dtype=object)
        self.n_features_in_ = df.shape[1]
        plan: list[tuple[Any, str, Any]] = []
        notes: list[dict[str, Any]] = []
        for c in df.columns:
            s = df[c]
            kind = infer_kind(s)
            if kind == EMPTY:
                notes.append({"code": "all_null_dropped", "column": str(c)})
                plan.append((c, "drop", None))
            elif kind == "numeric":
                plan.append((c, "keep", None))
            elif kind == "boolean":
                plan.append((c, "bool", None))
                notes.append({"code": "boolean_cast", "column": str(c)})
            elif kind == "datetime":
                parsed = self._parse_dates(s)
                if parsed.nunique(dropna=True) <= 1:
                    notes.append({"code": "constant_dropped", "column": str(c)})
                    plan.append((c, "drop", None))
                else:
                    parts = list(DATE_PARTS)
                    if (parsed.dt.hour.fillna(0) != 0).any():
                        parts.append("hour")
                    plan.append((c, "date", parts))
                    notes.append({"code": "date_expanded", "column": str(c), "parts": parts})
            elif kind == "text":
                notes.append({"code": "text_dropped", "column": str(c)})
                plan.append((c, "drop", None))
            else:  # categorical
                cats = sorted(s.dropna().astype(str).unique())
                if len(cats) <= 1:
                    notes.append({"code": "constant_dropped", "column": str(c)})
                    plan.append((c, "drop", None))
                else:
                    plan.append((c, "cat", {v: i for i, v in enumerate(cats)}))
                    notes.append({"code": "categorical_encoded", "column": str(c), "n": len(cats)})
        self._plan = plan
        self.notes_ = notes
        for note in notes:
            level = logging.WARNING if note["code"] in DROP_CODES else logging.INFO
            logger.log(level, "automatic preparation: %s", note)
        return self

    @staticmethod
    def _parse_dates(s: pd.Series) -> pd.Series:
        if pd.api.types.is_datetime64_any_dtype(s):
            return s
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return pd.to_datetime(s, errors="coerce", format="mixed")

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _as_frame(X)
        cols: dict[str, pd.Series] = {}
        for c, action, info in self._plan:
            if action == "drop" or c not in df.columns:
                continue
            s = df[c]
            if action == "keep":
                cols[c] = s
            elif action == "bool":
                cols[c] = _to_number(s)
            elif action == "date":
                parsed = self._parse_dates(s)
                for part in info:
                    cols[f"{c}_{part}"] = (
                        getattr(parsed.dt, part).fillna(UNKNOWN_CODE).astype(float)
                    )
            else:  # cat
                cols[c] = s.map(
                    lambda v, m=info: m.get(str(v), UNKNOWN_CODE) if pd.notna(v) else UNKNOWN_CODE
                ).astype(float)
        return pd.DataFrame(cols, index=df.index)

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray:
        names: list[str] = []
        for c, action, info in self._plan:
            if action == "drop":
                continue
            if action == "date":
                names.extend(f"{c}_{part}" for part in info)
            else:
                names.append(str(c))
        return np.asarray(names, dtype=object)
