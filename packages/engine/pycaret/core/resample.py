"""Rebalance a classifier's training rows without leaking into validation.

A resampler that runs before cross-validation copies (or invents) rows that
then land in the folds the model is scored on, so the scores look better than
the model is. :class:`ResampledClassifier` wraps the estimator instead: it
resamples only the rows it is fitted on. Inside ``create_model`` that is the
training part of each fold and, at the end, the whole training split; the rows
it predicts are never touched.

Three methods, written here on top of NumPy and scikit-learn (no extra
dependency):

- ``oversample``: draws extra copies of rows of the smaller classes;
- ``smote``: adds synthetic rows on the line between a row of a smaller class
  and one of its nearest neighbours of the same class (numeric inputs; other
  inputs fall back to ``oversample``);
- ``undersample``: keeps a random part of the larger classes.

``ratio`` is the size the smaller classes are brought to relative to the
largest one (``1.0`` = as many rows as the largest class).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin, clone

METHODS = ("oversample", "smote", "undersample")
DEFAULT_RATIO = 1.0
DEFAULT_NEIGHBOURS = 5


def _targets(counts: dict[Any, int], method: str, ratio: float) -> dict[Any, int]:
    """Rows each class should have after resampling."""
    largest = max(counts.values())
    smallest = min(counts.values())
    if method == "undersample":
        cap = max(smallest, int(math.ceil(smallest / ratio)))
        return {c: min(n, cap) for c, n in counts.items()}
    goal = max(1, int(math.floor(largest * ratio)))
    return {c: max(n, goal) for c, n in counts.items()}


def _as_numeric(X: Any) -> np.ndarray | None:  # noqa: N803
    try:
        arr = np.asarray(X, dtype=float)
    except (TypeError, ValueError):
        return None
    if arr.ndim != 2 or not np.isfinite(arr).all():
        return None
    return arr


def _synthetic(
    rows: np.ndarray, n_new: int, k: int, rng: np.random.RandomState
) -> np.ndarray:
    """``n_new`` rows interpolated between members of ``rows`` and their neighbours."""
    from sklearn.neighbors import NearestNeighbors

    k_eff = min(k, len(rows) - 1)
    nn = NearestNeighbors(n_neighbors=k_eff + 1).fit(rows)
    _, idx = nn.kneighbors(rows)
    base = rng.randint(0, len(rows), size=n_new)
    pick = rng.randint(1, k_eff + 1, size=n_new)
    partner = idx[base, pick]
    gap = rng.uniform(0.0, 1.0, size=(n_new, 1))
    return rows[base] + gap * (rows[partner] - rows[base])


def resample(
    X: Any,  # noqa: N803
    y: Any,
    *,
    method: str = "smote",
    ratio: float = DEFAULT_RATIO,
    k_neighbors: int = DEFAULT_NEIGHBOURS,
    random_state: int = 0,
) -> tuple[Any, np.ndarray]:
    """Return ``(X, y)`` rebalanced with ``method``.

    ``X`` keeps its type (a DataFrame stays a DataFrame with the same columns).
    A target with a single class is returned unchanged.
    """
    if method not in METHODS:
        raise ValueError(f"unknown resampling method {method!r}; use one of {METHODS}")
    if not 0.0 < float(ratio) <= 1.0:
        raise ValueError("ratio must be in (0, 1]")
    y_arr = np.asarray(y)
    labels, counts = np.unique(y_arr, return_counts=True)
    if len(labels) < 2:
        return X, y_arr
    rng = np.random.RandomState(random_state)
    goal = _targets(dict(zip(labels.tolist(), counts.tolist(), strict=True)), method, ratio)
    frame = X if isinstance(X, pd.DataFrame) else None
    numeric = _as_numeric(X) if method == "smote" else None

    keep: list[np.ndarray] = []
    extra_rows: list[np.ndarray] = []
    extra_y: list[np.ndarray] = []
    for label in labels.tolist():
        where = np.flatnonzero(y_arr == label)
        want = goal[label]
        if method == "undersample":
            keep.append(np.sort(rng.choice(where, size=want, replace=False)))
            continue
        keep.append(where)
        n_new = want - len(where)
        if n_new <= 0:
            continue
        if numeric is not None and len(where) >= 2:
            extra_rows.append(_synthetic(numeric[where], n_new, k_neighbors, rng))
            extra_y.append(np.full(n_new, label, dtype=y_arr.dtype))
        else:
            # Copies of existing rows: indices, so any input type works.
            keep.append(rng.choice(where, size=n_new, replace=True))

    idx = np.concatenate(keep)
    if frame is not None:
        X_out: Any = frame.iloc[idx].reset_index(drop=True)
    else:
        X_out = np.asarray(X)[idx]
    y_out = y_arr[idx]
    if extra_rows:
        synth = np.vstack(extra_rows)
        if frame is not None:
            synth_frame = pd.DataFrame(synth, columns=frame.columns)
            X_out = pd.concat(
                [X_out.astype(float), synth_frame], ignore_index=True
            )
        else:
            X_out = np.vstack([np.asarray(X_out, dtype=float), synth])
        y_out = np.concatenate([y_out, *extra_y])
    return X_out, y_out


class ResampledClassifier(ClassifierMixin, BaseEstimator):
    """A classifier fitted on rebalanced copies of its training rows.

    Parameters
    ----------
    estimator : classifier
        The model to fit; cloned on every ``fit``.
    method : {"oversample", "smote", "undersample"}
    ratio : float
        Size of the smaller classes relative to the largest, in (0, 1].
    k_neighbors : int
        Neighbours ``smote`` interpolates towards.
    random_state : int
    """

    def __init__(
        self,
        estimator: Any = None,
        method: str = "smote",
        ratio: float = DEFAULT_RATIO,
        k_neighbors: int = DEFAULT_NEIGHBOURS,
        random_state: int = 0,
    ) -> None:
        self.estimator = estimator
        self.method = method
        self.ratio = ratio
        self.k_neighbors = k_neighbors
        self.random_state = random_state

    def fit(self, X: Any, y: Any, **fit_params: Any) -> ResampledClassifier:  # noqa: N803
        if self.estimator is None:
            raise ValueError("ResampledClassifier needs an estimator")
        X_res, y_res = resample(
            X,
            y,
            method=self.method,
            ratio=self.ratio,
            k_neighbors=self.k_neighbors,
            random_state=self.random_state,
        )
        self.estimator_ = clone(self.estimator).fit(X_res, y_res, **fit_params)
        self.classes_ = getattr(self.estimator_, "classes_", np.unique(np.asarray(y)))
        self.n_features_in_ = getattr(self.estimator_, "n_features_in_", np.shape(X)[1])
        self.n_resampled_ = int(len(y_res))
        return self

    def predict(self, X: Any) -> Any:  # noqa: N803
        return self.estimator_.predict(X)

    def predict_proba(self, X: Any) -> Any:  # noqa: N803
        return self.estimator_.predict_proba(X)

    def decision_function(self, X: Any) -> Any:  # noqa: N803
        return self.estimator_.decision_function(X)

    def __getattr__(self, name: str) -> Any:
        # Importances / coefficients of the fitted model (read by explain and
        # plots). Only fitted attributes are forwarded, and only once fitted.
        if name.endswith("_") and not name.startswith("__") and "estimator_" in self.__dict__:
            return getattr(self.__dict__["estimator_"], name)
        raise AttributeError(name)
