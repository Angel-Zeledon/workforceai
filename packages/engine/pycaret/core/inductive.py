"""Out-of-sample assignment for clusterers that only label their training rows.

``SpectralClustering``, ``AgglomerativeClustering``, ``DBSCAN`` and ``OPTICS``
have ``fit_predict`` but no ``predict``, so a deployed pipeline could not label
new rows. Each defines its clusters by connectivity or density, not by a
centre, so a centroid rule would misassign non-convex clusters.

* ``sc`` / ``hclust`` have no noise concept: a new row joins the cluster of its
  nearest training row (1-NN on the training labels).
* ``dbscan`` uses the standard inductive rule: a new row joins the cluster of
  its nearest *core sample* if that core sample is within ``eps``; otherwise it
  is noise (``-1``). A point far from all data therefore stays noise.
* ``optics`` has no single ``eps``. Its equivalent: a new row joins the cluster
  of its nearest clustered (non-noise) training row ``i`` only if the distance
  is within that row's ``core_distances_[i]`` (its own neighbourhood radius,
  capped at ``max_eps``); otherwise it is noise (``-1``).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.base import BaseEstimator, ClusterMixin

#: registry ids whose estimators have no ``predict`` and get the wrapper.
NO_PREDICT_CLUSTERERS: tuple[str, ...] = ("sc", "hclust", "dbscan", "optics")


class NearestTrainingRowClusterer(ClusterMixin, BaseEstimator):
    """Wrap a fitted, ``predict``-less clusterer with the inductive rule above."""

    def __init__(self, estimator: Any) -> None:
        self.estimator = estimator
        self._nn: Any = None
        self._fitted = False

    @classmethod
    def from_fitted(cls, estimator: Any, X: Any) -> NearestTrainingRowClusterer:
        """Index the rows ``estimator`` was already fitted on."""
        obj = cls(estimator)
        obj._index(X)
        return obj

    def _index(self, X: Any) -> None:
        from sklearn.neighbors import NearestNeighbors

        est = self.estimator
        X = np.asarray(X, dtype=float)
        labels = np.asarray(est.labels_)
        if hasattr(est, "core_sample_indices_") and hasattr(est, "eps"):  # DBSCAN
            idx = np.asarray(est.core_sample_indices_, dtype=int)
            ref, ref_labels = X[idx], labels[idx]
            radius = np.full(len(idx), float(est.eps))
        elif hasattr(est, "core_distances_"):  # OPTICS
            keep = np.flatnonzero(labels != -1)
            ref, ref_labels = X[keep], labels[keep]
            radius = np.minimum(
                np.asarray(est.core_distances_, dtype=float)[keep],
                float(getattr(est, "max_eps", np.inf)),
            )
        else:  # no noise concept: plain 1-NN on every training row
            ref, ref_labels = X, labels
            radius = np.full(len(X), np.inf)
        self._ref_labels = ref_labels
        self._radius = radius
        self._nn = NearestNeighbors(n_neighbors=1).fit(ref) if len(ref) else None
        self._fitted = True

    def fit(self, X: Any, y: Any = None, **kwargs: Any) -> NearestTrainingRowClusterer:
        self.estimator.fit(X, **kwargs)
        self._index(X)
        return self

    def predict(self, X: Any) -> np.ndarray:
        if not getattr(self, "_fitted", False):
            raise AttributeError("predict needs a fitted model")
        X = np.asarray(X, dtype=float)
        if self._nn is None:  # nothing but noise was found in training
            return np.full(len(X), -1)
        dist, idx = self._nn.kneighbors(X)
        idx = idx[:, 0]
        return np.where(dist[:, 0] <= self._radius[idx], self._ref_labels[idx], -1)

    def fit_predict(self, X: Any, y: Any = None) -> np.ndarray:
        return self.fit(X).estimator.labels_

    def __getattr__(self, name: str) -> Any:
        # Only reached for names not found normally; guard against recursion
        # while unpickling / copying before ``estimator`` is set.
        if name in ("estimator", "_nn", "_fitted") or name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.estimator, name)


#: pyod detectors whose ``decision_function`` only compares the given rows with
#: each other: a single new row crashes, a small batch gets a meaningless score.
BATCH_ONLY_DETECTORS: tuple[str, ...] = ("sod", "sos", "cof")
#: pyod detectors that only run on arrays of floats (numba code).
FLOAT_ONLY_DETECTORS: tuple[str, ...] = ("abod",)

#: Training rows kept to score new rows against.
MAX_CONTEXT_ROWS = 1000


class TabularDetector(BaseEstimator):
    """A fitted anomaly detector that can score any new rows.

    Rows are handed to the detector as a float array. With ``context`` (the
    batch-only detectors) new rows are scored together with a sample of the
    training rows, a few at a time, so each one is judged against the data the
    model learned from and not against the other rows of the request.
    """

    def __init__(self, estimator: Any, context: Any = None) -> None:
        self.estimator = estimator
        self.context = context

    @classmethod
    def from_fitted(cls, estimator: Any, X: Any, *, keep_rows: bool) -> TabularDetector:
        """Wrap ``estimator``, already fitted on ``X``."""
        context = None
        if keep_rows:
            context = np.asarray(X, dtype=float)
            if len(context) > MAX_CONTEXT_ROWS:
                pick = np.random.RandomState(0).choice(len(context), MAX_CONTEXT_ROWS, False)
                context = context[np.sort(pick)]
        return cls(estimator, context)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name in ("estimator", "context"):
            raise AttributeError(name)
        return getattr(self.estimator, name)

    def fit(self, X: Any, y: Any = None) -> TabularDetector:  # noqa: N803
        rows = np.asarray(X, dtype=float)
        self.estimator.fit(rows)
        if self.context is not None:
            self.context = self.from_fitted(self.estimator, rows, keep_rows=True).context
        return self

    def decision_function(self, X: Any) -> np.ndarray:  # noqa: N803
        rows = np.asarray(X, dtype=float)
        if self.context is None:
            return np.asarray(self.estimator.decision_function(rows))
        base = self.context
        chunk = max(1, len(base) // 10)
        scores = [
            np.asarray(self.estimator.decision_function(np.vstack([base, part])))[len(base) :]
            for part in (rows[i : i + chunk] for i in range(0, len(rows), chunk))
        ]
        return np.concatenate(scores) if scores else np.zeros(0)

    def predict(self, X: Any) -> np.ndarray:  # noqa: N803
        scores = self.decision_function(X)
        return (scores > self.estimator.threshold_).astype(int)
