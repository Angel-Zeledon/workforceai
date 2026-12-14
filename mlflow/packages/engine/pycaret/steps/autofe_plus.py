"""Leakage-safe automatic feature-engineering steps (second wave).

Three steps, all own implementations on numpy / pandas / scikit-learn:

* ``target_encoding_plus`` -- smoothed target encoding with three flavours
  (smoothed mean, weight of evidence, one column per class). Training rows are
  encoded out of fold so a column that identifies rows (an ID) cannot hand the
  model the answer.
* ``lag_features`` -- previous values and rolling statistics of number columns,
  computed in date order inside each series, never including the row's own value.
* ``stability_selection`` -- keeps the number columns a sparse model picks again
  and again on random half samples of the training rows.

Each one learns only from the rows it is fitted on, so inside a
cross-validation fold nothing of the validation rows is used. None of them has
an ONNX equivalent: an export refuses them with a reason (the exporter answers
"no ONNX equivalent" for any transformer it does not know).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.ensemble import ExtraTreesClassifier, ExtraTreesRegressor
from sklearn.linear_model import Lasso, LogisticRegression
from sklearn.model_selection import KFold

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.autofe import _dates, _frame
from pycaret.steps.base import InputNamesMixin, TransformStep, register_step
from pycaret.steps.validation import StepValidationError

# ------------------------------------------------------------ target encoding plus

TE_VARIANTS = ("m_estimate", "woe", "per_class")
#: A per-class encoding makes one column per class; beyond this the target is
#: a number or an identifier, not a class.
MAX_TE_CLASSES = 50
_WOE_EPS = 1e-6


def _is_integer_valued(values: np.ndarray) -> bool:
    return bool(np.all(np.isfinite(values)) and np.all(values == np.round(values)))


def _fit_stats(
    df: pd.DataFrame, target: np.ndarray, ok: np.ndarray
) -> tuple[np.ndarray, list[tuple[pd.Index, np.ndarray, np.ndarray]]]:
    """Per column: category -> (sum of target columns, row count), plus the prior.

    Sums and counts (not rates) are kept so the smoothing can be applied at
    encoding time with whatever strength the step was given.
    """
    prior = target[ok].mean(axis=0) if ok.any() else np.zeros(target.shape[1])
    tables = []
    for c in df.columns:
        keys = pd.Series(df[c]).astype(object).to_numpy()[ok]
        grouped = pd.DataFrame(target[ok]).groupby(keys, sort=False)
        sums = grouped.sum()
        counts = grouped.size()
        tables.append((sums.index, sums.to_numpy(dtype=float), counts.to_numpy(dtype=float)))
    return prior, tables


def _lookup(
    table: tuple[pd.Index, np.ndarray, np.ndarray],
    values: Any,
    prior: np.ndarray,
    smoothing: float,
) -> np.ndarray:
    """Smoothed rates of ``values`` (n, k); unseen categories get the prior."""
    index, sums, counts = table
    n = len(values)
    if len(index) == 0:
        return np.tile(prior, (n, 1))
    rates = (sums + smoothing * prior) / (counts[:, None] + smoothing)
    keys = pd.Index(pd.Series(values).astype(object).to_numpy())
    pos = index.get_indexer(keys)
    found = pos >= 0
    return np.where(found[:, None], rates[np.maximum(pos, 0)], prior)


class _TargetEncodingPlusTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """Smoothed target encoding whose training rows are encoded out of fold.

    A row encoded with statistics that include its own target hands the model
    the answer; an ID column would then score a perfect 1.0. ``fit_transform``
    therefore encodes each training row with statistics of the *other* folds,
    while ``transform`` (new rows) uses every training row. Categories never
    seen in training and missing values get the overall prior.

    Parameters
    ----------
    variant : {"m_estimate", "woe", "per_class"}
        ``m_estimate``: smoothed mean of a numeric or two-class target.
        ``woe``: weight of evidence ``ln((p + eps) / (1 - p + eps))`` of the
        smoothed positive rate (two-class target only). ``per_class``: one
        column ``<col>__te_<class>`` per class with the smoothed class share.
    smoothing : float
        Pseudo-count pulling rare categories toward the overall prior.
    """

    def __init__(self, variant: str = "m_estimate", smoothing: float = 10.0) -> None:
        self.variant = variant
        self.smoothing = smoothing

    # -- target -----------------------------------------------------------

    def _build_target(self, y: Any) -> tuple[np.ndarray, np.ndarray]:
        s = pd.Series(np.asarray(y).ravel())
        ok = s.notna().to_numpy()
        present = s[ok]
        numeric = pd.api.types.is_numeric_dtype(present) or pd.api.types.is_bool_dtype(present)
        classes = sorted(present.unique().tolist(), key=lambda v: (str(type(v)), v))
        variant = self.variant
        if variant == "m_estimate":
            if numeric:
                self.classes_: list[Any] = []
                return s.astype("float64").fillna(0.0).to_numpy()[:, None], ok
            if len(classes) != 2:
                raise StepValidationError(
                    "",
                    "this encoding needs a number or a two-class target",
                    code="te_plus_needs_numeric_target",
                    step_type="target_encoding_plus",
                    classes=len(classes),
                )
        elif variant == "woe":
            if len(classes) != 2:
                raise StepValidationError(
                    "",
                    "weight of evidence needs a target with exactly two classes, "
                    f"this one has {len(classes)}",
                    code="te_plus_needs_two_classes",
                    step_type="target_encoding_plus",
                    classes=len(classes),
                )
        elif variant == "per_class":
            continuous = numeric and not _is_integer_valued(
                present.to_numpy(dtype="float64", na_value=np.nan)
            )
            if continuous or not 2 <= len(classes) <= MAX_TE_CLASSES:
                raise StepValidationError(
                    "",
                    f"one column per class needs a target with 2 to {MAX_TE_CLASSES} classes, "
                    f"this one has {len(classes)}",
                    code="te_plus_needs_classes",
                    step_type="target_encoding_plus",
                    classes=len(classes),
                    maximum=MAX_TE_CLASSES,
                )
        else:
            raise StepValidationError(
                "",
                f"unknown variant {variant!r}",
                code="te_plus_needs_classes",
                step_type="target_encoding_plus",
                classes=len(classes),
                maximum=MAX_TE_CLASSES,
            )
        self.classes_ = classes
        use = classes if variant == "per_class" else [classes[1]]
        matrix = np.column_stack([(s == c).to_numpy(dtype="float64") for c in use])
        return matrix, ok

    # -- fit / transform --------------------------------------------------

    def _fit_impl(self, X: Any, y: Any) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:  # noqa: N803
        if y is None:
            raise StepValidationError(
                "",
                "target encoding learns from the target, and this task has none",
                code="step_needs_target",
                step_type="target_encoding_plus",
            )
        self._remember_input_names(X)
        df = _frame(X).reset_index(drop=True)
        target, ok = self._build_target(y)
        self.n_outputs_per_column_ = target.shape[1]
        self.prior_, self.tables_ = _fit_stats(df, target, ok)
        return df, target, ok

    def fit(self, X: Any, y: Any = None) -> _TargetEncodingPlusTransformer:  # noqa: N803
        self._fit_impl(X, y)
        return self

    def _rates(self, df: pd.DataFrame, prior: Any, tables: Any) -> np.ndarray:
        blocks = [
            _lookup(tables[i], df[c], prior, float(self.smoothing)) for i, c in enumerate(df.columns)
        ]
        return np.hstack(blocks) if blocks else np.zeros((len(df), 0))

    def _finish(self, rates: np.ndarray) -> np.ndarray:
        if self.variant == "woe":
            return np.log((rates + _WOE_EPS) / (1.0 - rates + _WOE_EPS))
        return rates

    def fit_transform(self, X: Any, y: Any = None, **fit_params: Any) -> np.ndarray:  # noqa: N803
        df, target, ok = self._fit_impl(X, y)
        n = len(df)
        if n < 4:
            return self._finish(self._rates(df, self.prior_, self.tables_))
        out = np.zeros((n, df.shape[1] * target.shape[1]), dtype=float)
        folds = KFold(n_splits=min(5, n), shuffle=True, random_state=0)
        for rest, held in folds.split(df):
            prior, tables = _fit_stats(df.iloc[rest], target[rest], ok[rest])
            out[held] = self._rates(df.iloc[held], prior, tables)
        return self._finish(out)

    def transform(self, X: Any) -> np.ndarray:  # noqa: N803
        df = _frame(X).reset_index(drop=True)
        return self._finish(self._rates(df, self.prior_, self.tables_))

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        if self.variant != "per_class":
            return cols
        check_names = getattr(self, "classes_", None)
        if check_names is None:
            raise AttributeError("per_class names are known only once the step is fitted")
        return [f"{c}__te_{k}" for c in cols for k in check_names]


@register_step
class TargetEncodingPlusStep(TransformStep):
    id = "target_encoding_plus"
    requires_target = True
    name = "Target encoding (safe)"
    category = "encoding"
    description = (
        "Replaces a category with what the target did for it: a smoothed average, "
        "a weight of evidence or one share per class. Training rows are encoded "
        "from other rows only, so the answer cannot leak."
    )
    applicable_dtypes = ["categorical"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="variant",
                kind=ParameterKind.ENUM,
                default="m_estimate",
                choices=list(TE_VARIANTS),
                description="Smoothed mean, weight of evidence (two classes), or one column per class.",
            ),
            ParameterCard(
                name="smoothing",
                kind=ParameterKind.FLOAT,
                default=10.0,
                minimum=0.0,
                description="Higher values pull rare categories toward the overall average.",
            ),
        ]

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        if params.get("variant") == "per_class":
            return None  # one column per class: known only once the target is seen
        return list(columns)

    @classmethod
    def build(cls, params: dict[str, Any]) -> _TargetEncodingPlusTransformer:
        return _TargetEncodingPlusTransformer(
            variant=str(params.get("variant") or "m_estimate"),
            smoothing=float(params.get("smoothing", 10.0)),
        )


# --------------------------------------------------------------------- lag features

LAG_STATS = ("mean", "std")
MAX_LAG = 366
MAX_LIST = 12


def lag_names(values: list[str], lags: list[int], windows: list[int], stats: list[str]) -> list[str]:
    names: list[str] = []
    for v in values:
        names += [f"{v}__lag{k}" for k in lags]
        names += [f"{v}__roll{w}_{s}" for w in windows for s in stats]
    return names


def _int_list(value: Any, default: list[int]) -> list[int]:
    if value is None:
        return list(default)
    return [int(v) for v in value]


class _LagFeaturesTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """Previous values and rolling statistics in date order, per series.

    The value of row ``i`` never reaches its own features: lags look ``k`` rows
    back and each rolling window covers the ``w`` rows before the row. ``fit``
    keeps the last ``max(lags, windows)`` rows of every series, so rows that
    arrive later (prediction) see their true recent past; rows already seen in
    training only use history strictly older than themselves, so scoring the
    training rows again does not double count them.

    Parameters
    ----------
    date_column : str or None
        Column that orders the rows. ``None`` means the rows are already in
        time order (new rows are taken to follow the training rows).
    group_column : str or None
        Series identifier; every series is lagged on its own.
    lags, windows, stats
        Which lags, rolling window sizes and rolling statistics to add.
    """

    def __init__(
        self,
        date_column: str | None = None,
        group_column: str | None = None,
        lags: list[int] | None = None,
        windows: list[int] | None = None,
        stats: list[str] | None = None,
    ) -> None:
        self.date_column = date_column
        self.group_column = group_column
        self.lags = lags
        self.windows = windows
        self.stats = stats

    def _lags(self) -> list[int]:
        return _int_list(self.lags, [1, 7])

    def _windows(self) -> list[int]:
        return _int_list(self.windows, [7])

    def _stats(self) -> list[str]:
        return [s for s in (self.stats or list(LAG_STATS)) if s in LAG_STATS]

    def _keys(self, df: pd.DataFrame) -> np.ndarray:
        if self.group_column is None:
            return np.full(len(df), "", dtype=object)
        return df[self.group_column].astype("string").fillna("<missing>").to_numpy(dtype=object)

    def _check_columns(self, df: pd.DataFrame) -> None:
        for field, column in (("date_column", self.date_column), ("group_column", self.group_column)):
            if column is not None and column not in df.columns:
                raise StepValidationError(
                    "",
                    f"{field} {column!r} is not among the step's columns",
                    code="lag_column_missing",
                    step_type="lag_features",
                    field=field,
                    column=column,
                )

    def _ordered(self, df: pd.DataFrame) -> pd.DataFrame:
        """Key, date, original position and the number columns of ``df``."""
        n = len(df)
        if self.date_column is None:
            dates = np.arange(n, dtype="float64")
        else:
            dates = _dates(df[self.date_column]).to_numpy()
        work = pd.DataFrame({"_key": self._keys(df), "_date": dates, "_pos": np.arange(n)})
        for v in self.value_columns_:
            work[v] = pd.to_numeric(df[v], errors="coerce").astype("float64").to_numpy()
        return work[work["_date"].notna()]

    def fit(self, X: Any, y: Any = None) -> _LagFeaturesTransformer:  # noqa: N803
        df = _frame(X)
        self._remember_input_names(df)
        self._check_columns(df)
        skip = {self.date_column, self.group_column}
        self.value_columns_: list[str] = [
            c
            for c in df.columns
            if c not in skip
            and (pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_bool_dtype(df[c]))
        ]
        keep = max([*self._lags(), *self._windows()] or [1])
        work = self._ordered(df).sort_values(["_date", "_pos"], kind="stable")
        self.history_: dict[str, pd.DataFrame] = {
            str(k): g.tail(keep).drop(columns=["_key", "_pos"]).reset_index(drop=True)
            for k, g in work.groupby("_key", sort=False)
        }
        return self

    def _compute(self, df: pd.DataFrame, use_history: bool) -> dict[str, np.ndarray]:
        n = len(df)
        vals = self.value_columns_
        lags, windows, stats = self._lags(), self._windows(), self._stats()
        out = {name: np.full(n, np.nan) for name in lag_names(vals, lags, windows, stats)}
        if not vals or n == 0:
            return out
        dated = self.date_column is not None
        work = self._ordered(df)
        for key, g in work.groupby("_key", sort=False):
            g = g.sort_values(["_date", "_pos"], kind="stable")
            hist = self.history_.get(str(key)) if use_history else None
            if hist is not None and dated:
                hist = hist[hist["_date"] < g["_date"].min()]
            n_hist = 0 if hist is None else len(hist)
            comb = pd.concat([hist[vals], g[vals]], ignore_index=True) if n_hist else g[vals]
            pos = g["_pos"].to_numpy()
            for v in vals:
                s = comb[v].reset_index(drop=True)
                for k in lags:
                    out[f"{v}__lag{k}"][pos] = s.shift(k).to_numpy()[n_hist:]
                before = s.shift(1)
                for w in windows:
                    if "mean" in stats:
                        out[f"{v}__roll{w}_mean"][pos] = (
                            before.rolling(w, min_periods=1).mean().to_numpy()[n_hist:]
                        )
                    if "std" in stats:
                        out[f"{v}__roll{w}_std"][pos] = (
                            before.rolling(w, min_periods=2).std().to_numpy()[n_hist:]
                        )
        return out

    def _assemble(self, df: pd.DataFrame, new: dict[str, np.ndarray]) -> pd.DataFrame:
        extra = pd.DataFrame(new, index=df.index)
        return pd.concat([df, extra], axis=1) if len(extra.columns) else df

    def fit_transform(self, X: Any, y: Any = None, **fit_params: Any) -> pd.DataFrame:  # noqa: N803
        self.fit(X, y)
        df = _frame(X)
        return self._assemble(df, self._compute(df, use_history=False))

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        return self._assemble(df, self._compute(df, use_history=True))

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        cols = self._input_names(input_features)
        values = getattr(self, "value_columns_", None)
        if values is None:
            values = [c for c in cols if c not in {self.date_column, self.group_column}]
        return cols + lag_names(values, self._lags(), self._windows(), self._stats())


@register_step
class LagFeaturesStep(TransformStep):
    id = "lag_features"
    name = "Past values"
    category = "feature_engineering"
    description = (
        "Adds, for each number column, its value a few rows back and the average / spread "
        "of the previous rows, in date order within each series. A row never sees its own value."
    )
    applicable_dtypes = ["any"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="date_column",
                kind=ParameterKind.COLUMN,
                default=None,
                description="Column that orders the rows; select it among the step's columns.",
            ),
            ParameterCard(
                name="group_column",
                kind=ParameterKind.COLUMN,
                default=None,
                description="Optional series identifier (customer, store...); each series is lagged apart.",
            ),
            ParameterCard(
                name="lags",
                kind=ParameterKind.LIST,
                default=[1, 7],
                description="How many rows back to look (1 = the previous row).",
            ),
            ParameterCard(
                name="windows",
                kind=ParameterKind.LIST,
                default=[7],
                description="Sizes of the rolling windows over the previous rows.",
            ),
            ParameterCard(
                name="stats",
                kind=ParameterKind.LIST,
                default=list(LAG_STATS),
                choices=list(LAG_STATS),
                description="Rolling average and/or spread (standard deviation).",
            ),
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        for name, low in (("lags", 1), ("windows", 2)):
            values = params.get(name)
            if values is None:
                continue
            if not isinstance(values, (list, tuple)) or len(values) > MAX_LIST:
                return f"{name} must be a list of at most {MAX_LIST} whole numbers"
            for v in values:
                if (
                    isinstance(v, bool)
                    or not isinstance(v, (int, float))
                    or not float(v).is_integer()
                    or not low <= v <= MAX_LAG
                ):
                    return f"every entry of {name} must be a whole number from {low} to {MAX_LAG}"
        bad = [s for s in params.get("stats") or [] if s not in LAG_STATS]
        return f"unknown statistic(s) {bad}" if bad else None

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        skip = {params.get("date_column"), params.get("group_column")}
        return lag_names(
            [c for c in columns if c not in skip],
            _int_list(params.get("lags"), [1, 7]),
            _int_list(params.get("windows"), [7]),
            list(params.get("stats") or LAG_STATS),
        )

    @classmethod
    def build(cls, params: dict[str, Any]) -> _LagFeaturesTransformer:
        return _LagFeaturesTransformer(
            date_column=params.get("date_column") or None,
            group_column=params.get("group_column") or None,
            lags=_int_list(params.get("lags"), [1, 7]),
            windows=_int_list(params.get("windows"), [7]),
            stats=list(params.get("stats") or LAG_STATS),
        )


# ------------------------------------------------------------ stability selection

SELECTORS = ("l1", "tree")
MIN_ROUNDS, MAX_ROUNDS = 5, 200
#: Cap on the rows of one round's sample, so a large table stays quick.
MAX_ROUND_ROWS = 20000
_L1_C = 0.1
_LASSO_ALPHA = 0.1
_MAX_OVR_CLASSES = 10


def _looks_like_classification(y: np.ndarray) -> bool:
    s = pd.Series(y).dropna()
    if not (pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s)):
        return True
    values = s.to_numpy(dtype="float64")
    return bool(_is_integer_valued(values) and s.nunique() <= 20)


class _StabilitySelectionTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    """Keeps the number columns that a sparse model picks over and over.

    On each of ``n_rounds`` random half samples of the training rows a sparse
    model (L1 logistic regression / Lasso on standardised, randomly re-weighted
    columns, or a small ExtraTrees forest keeping its top importances) selects
    columns. A column survives if it was selected in at least ``threshold`` of
    the rounds, which is far steadier than one fit. Columns that are not numbers
    pass through untouched and are not scored.

    Parameters
    ----------
    n_rounds : int
        Number of random subsamples (5 to 200).
    sample_fraction : float
        Share of the training rows in each subsample.
    threshold : float
        Share of rounds a column must be selected in to be kept.
    selector : {"l1", "tree"}
        Sparse linear model or tree importances.
    max_features : int or None
        Keep at most this many columns (the most frequently selected).
    """

    def __init__(
        self,
        n_rounds: int = 30,
        sample_fraction: float = 0.5,
        threshold: float = 0.6,
        selector: str = "l1",
        max_features: int | None = None,
    ) -> None:
        self.n_rounds = n_rounds
        self.sample_fraction = sample_fraction
        self.threshold = threshold
        self.selector = selector
        self.max_features = max_features

    def _prepare(self, df: pd.DataFrame) -> np.ndarray:
        cols = []
        for c in self.numeric_columns_:
            x = pd.to_numeric(df[c], errors="coerce").astype("float64")
            fill = self.fill_[c]
            cols.append(x.fillna(fill).to_numpy())
        return np.column_stack(cols)

    def _select_round(
        self, X: np.ndarray, y: np.ndarray, classification: bool, seed: int  # noqa: N803
    ) -> np.ndarray | None:
        """Boolean mask of the columns selected in one round (``None`` = skipped)."""
        rng = np.random.default_rng(seed)
        n, p = X.shape
        size = int(min(max(2, round(self.sample_fraction * n)), MAX_ROUND_ROWS, n))
        rows = rng.choice(n, size=size, replace=False)
        Xs, ys = X[rows], y[rows]
        if classification and len(np.unique(ys)) < 2:
            return None
        if self.selector == "tree":
            k = int(self.max_features) if self.max_features else max(1, p // 2)
            k = min(max(1, k), p)
            model: Any = (
                ExtraTreesClassifier(n_estimators=30, max_depth=5, random_state=seed)
                if classification
                else ExtraTreesRegressor(n_estimators=30, max_depth=5, random_state=seed)
            )
            model.fit(Xs, ys)
            importance = model.feature_importances_
            chosen = np.zeros(p, dtype=bool)
            top = np.argsort(-importance, kind="stable")[:k]
            chosen[top[importance[top] > 0]] = True
            return chosen
        # Randomised weights (0.5 or 1) on the columns make "always chosen" mean
        # something even when two columns carry the same signal.
        weights = rng.choice([0.5, 1.0], size=p)
        Xw = Xs * weights
        if classification:
            classes, counts = np.unique(ys, return_counts=True)
            if len(classes) == 2:
                targets = [classes[1]]
            else:
                targets = list(classes[np.argsort(-counts, kind="stable")[:_MAX_OVR_CLASSES]])
            chosen = np.zeros(p, dtype=bool)
            for cls in targets:
                lr = LogisticRegression(
                    penalty="l1", C=_L1_C, solver="liblinear", random_state=seed, max_iter=200
                )
                lr.fit(Xw, (ys == cls).astype(int))
                chosen |= np.abs(lr.coef_.ravel()) > 1e-8
            return chosen
        yv = ys.astype("float64")
        spread = yv.std()
        yv = (yv - yv.mean()) / (spread if spread > 0 else 1.0)
        lasso = Lasso(alpha=_LASSO_ALPHA, max_iter=2000, random_state=seed)
        lasso.fit(Xw, yv)
        return np.abs(lasso.coef_) > 1e-8

    def fit(self, X: Any, y: Any = None) -> _StabilitySelectionTransformer:  # noqa: N803
        if y is None:
            raise StepValidationError(
                "",
                "stability selection learns from the target, and this task has none",
                code="step_needs_target",
                step_type="stability_selection",
            )
        df = _frame(X).reset_index(drop=True)
        self._remember_input_names(df)
        y_arr = np.asarray(y).ravel()
        known = pd.Series(y_arr).notna().to_numpy()
        self.numeric_columns_: list[str] = [
            c
            for c in df.columns
            if (pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_bool_dtype(df[c]))
        ]
        self.selection_frequency_: dict[str, float] = {}
        if not self.numeric_columns_:
            self.kept_columns_ = list(df.columns)
            return self
        self.fill_: dict[str, float] = {}
        for c in self.numeric_columns_:
            x = pd.to_numeric(df[c], errors="coerce").astype("float64")
            med = x.median()
            self.fill_[c] = float(med) if pd.notna(med) else 0.0
        matrix = self._prepare(df)[known]
        y_known = y_arr[known]
        mean = matrix.mean(axis=0)
        std = matrix.std(axis=0)
        self.mean_, self.scale_ = mean, np.where(std > 0, std, 1.0)
        matrix = (matrix - self.mean_) / self.scale_
        classification = _looks_like_classification(y_known)
        if classification and not pd.api.types.is_numeric_dtype(pd.Series(y_known)):
            y_known = pd.factorize(pd.Series(y_known), sort=True)[0]
        counts = np.zeros(matrix.shape[1])
        done = 0
        for r in range(int(self.n_rounds)):
            chosen = self._select_round(matrix, y_known, classification, seed=r)
            if chosen is None:
                continue
            counts += chosen
            done += 1
        freq = counts / done if done else np.ones(matrix.shape[1])
        self.selection_frequency_ = {
            c: float(f) for c, f in zip(self.numeric_columns_, freq, strict=True)
        }
        selected = [i for i, f in enumerate(freq) if f >= float(self.threshold)]
        if not selected:
            selected = [int(np.argmax(freq))]
        if self.max_features:
            ranked = sorted(selected, key=lambda i: (-freq[i], i))[: int(self.max_features)]
            selected = sorted(ranked)
        winners = {self.numeric_columns_[i] for i in selected}
        self.kept_columns_ = [
            c for c in df.columns if c not in self.selection_frequency_ or c in winners
        ]
        return self

    def transform(self, X: Any) -> pd.DataFrame:  # noqa: N803
        df = _frame(X)
        return df[self.kept_columns_]

    def get_feature_names_out(self, input_features: Any = None) -> list[str]:
        self._input_names(input_features)  # asserts the step is fitted
        return list(self.kept_columns_)


@register_step
class StabilitySelectionStep(TransformStep):
    id = "stability_selection"
    requires_target = True
    name = "Stable column selection"
    category = "feature_selection"
    description = (
        "Keeps the number columns that a simple model picks again and again on random "
        "halves of the training rows, so a lucky pick does not decide. Other columns stay."
    )
    applicable_dtypes = ["numeric"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="n_rounds",
                kind=ParameterKind.INT,
                default=30,
                minimum=MIN_ROUNDS,
                maximum=MAX_ROUNDS,
                description="How many random halves of the training rows to try.",
            ),
            ParameterCard(
                name="sample_fraction",
                kind=ParameterKind.FLOAT,
                default=0.5,
                minimum=0.1,
                maximum=0.9,
                description="Share of the training rows used in each try.",
            ),
            ParameterCard(
                name="threshold",
                kind=ParameterKind.FLOAT,
                default=0.6,
                minimum=0.1,
                maximum=1.0,
                description="A column is kept if it was picked in at least this share of the tries.",
            ),
            ParameterCard(
                name="selector",
                kind=ParameterKind.ENUM,
                default="l1",
                choices=list(SELECTORS),
                description="Simple linear model (l1) or small forest of trees (tree) to pick columns.",
            ),
            ParameterCard(
                name="max_features",
                kind=ParameterKind.INT,
                default=None,
                minimum=1,
                description="Optional cap on how many columns to keep (the most often picked).",
            ),
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _StabilitySelectionTransformer:
        cap = params.get("max_features")
        return _StabilitySelectionTransformer(
            n_rounds=int(params.get("n_rounds", 30)),
            sample_fraction=float(params.get("sample_fraction", 0.5)),
            threshold=float(params.get("threshold", 0.6)),
            selector=str(params.get("selector") or "l1"),
            max_features=int(cap) if cap else None,
        )
