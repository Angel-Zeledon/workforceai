"""Column-kind inference and per-step dtype compatibility.

One vocabulary (``numeric`` / ``categorical`` / ``datetime`` / ``text`` /
``boolean``, plus ``empty`` for an all-null column) shared by the engine's
automatic feature preparation, the compiler's column filter and the API's
run validation, so all three agree on what a column is and which steps
may act on it.
"""

from __future__ import annotations

import warnings
from typing import Any

import pandas as pd

#: Kind of an all-null column. No step accepts it; the automatic
#: preparation stage drops it.
EMPTY = "empty"

_SAMPLE = 500
_DATE_HIT_RATE = 0.9
_DATE_SEPARATORS = ("-", "/", ":", ".")
_TEXT_MEAN_CHARS = 50.0
_TEXT_MEAN_WORDS = 4.0
_TEXT_UNIQUE_MIN = 50
_TEXT_UNIQUE_RATIO = 0.5


def _looks_like_dates(values: pd.Series) -> bool:
    """Whether most of the non-null strings in ``values`` parse as dates."""
    strings = values.astype(str).str.strip()
    # A bare number ("12", "2020") parses as a date; a date needs a separator.
    plausible = strings[
        strings.str.contains(r"\d", regex=True)
        & strings.apply(lambda v: any(sep in v for sep in _DATE_SEPARATORS))
    ]
    if len(plausible) < _DATE_HIT_RATE * len(strings):
        return False
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        parsed = pd.to_datetime(plausible, errors="coerce", format="mixed")
    return float(parsed.notna().sum()) >= _DATE_HIT_RATE * len(strings)


def infer_kind(series: pd.Series) -> str:
    """Kind of a pandas column: numeric, boolean, datetime, categorical, text or empty.

    ``object`` columns are resolved by sampling: strings that mostly parse
    as dates are ``datetime``, long free-form or near-unique strings are
    ``text``, everything else ``categorical``.
    """
    non_null = series.dropna()
    if non_null.empty:
        return EMPTY
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    if isinstance(series.dtype, pd.CategoricalDtype):
        return "categorical"
    sample = non_null.head(_SAMPLE)
    if all(isinstance(v, (bool,)) for v in sample):
        return "boolean"
    if all(isinstance(v, (pd.Timestamp,)) or hasattr(v, "year") for v in sample):
        return "datetime"
    if _looks_like_dates(sample):
        return "datetime"
    strings = sample.astype(str)
    if (
        strings.str.len().mean() >= _TEXT_MEAN_CHARS
        or strings.str.split().str.len().mean() >= _TEXT_MEAN_WORDS
    ):
        return "text"
    n = int(non_null.shape[0])
    unique = int(non_null.nunique())
    if unique > _TEXT_UNIQUE_MIN and unique / n > _TEXT_UNIQUE_RATIO:
        return "text"
    return "categorical"


def kind_from_dtype(dtype: str) -> str | None:
    """Kind of a pandas dtype string, or ``None`` when it is ambiguous (``object``)."""
    d = (dtype or "").lower()
    if d.startswith(("int", "uint", "float")):
        return "numeric"
    if d.startswith("bool"):
        return "boolean"
    if d.startswith("datetime"):
        return "datetime"
    return None


def kind_from_schema_column(
    column: dict[str, Any], sample_rows: list[dict[str, Any]]
) -> str | None:
    """Kind of a stored dataset-schema column (``dtype`` plus the sampled rows).

    ``None`` when the dtype is ambiguous and the sample cannot settle it.
    """
    kind = kind_from_dtype(str(column.get("dtype", "")))
    if kind is not None:
        return kind
    name = column.get("name")
    values = [r[name] for r in sample_rows if isinstance(r, dict) and r.get(name) is not None]
    if not values:
        return None
    return infer_kind(pd.Series(values, dtype=object))


def accepted_kinds(step_cls: Any, params: dict[str, Any] | None = None) -> frozenset[str] | None:
    """Column kinds ``step_cls`` can run on, or ``None`` when it accepts any."""
    return step_cls.accepted_dtypes_for(dict(params or {}))


def step_accepts(step_cls: Any, kind: str, params: dict[str, Any] | None = None) -> bool:
    """Whether ``step_cls`` may act on a column of ``kind``."""
    accepted = accepted_kinds(step_cls, params)
    return accepted is None or kind in accepted
