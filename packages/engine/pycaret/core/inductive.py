"""Out-of-sample assignment for clusterers that only label their training rows.

``SpectralClustering``, ``AgglomerativeClustering``, ``DBSCAN`` and ``OPTICS``
have ``fit_predict`` but no ``predict``, so a deployed pipeline could not label
new rows. Each defines its clusters by connectivity or density, not by a
centre, so a centroid rule would misassign non-convex clusters. The faithful
inductive rule is the training point's label: a new row joins the cluster of
its nearest training row. Noise (``-1`` for DBSCAN / OPTICS) is a label like
any other, so a row nearest to noise stays noise.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.base import BaseEstimator, ClusterMixin

#: registry ids whose estimators have no ``predict`` and get the wrapper.
NO_PREDICT_CLUSTERERS: tuple[str, ...] = ("sc", "hclust", "dbscan", "optics")


class NearestTrainingRowClusterer(ClusterMixin, BaseEstimator):
    """Wrap a fitted, ``predict``-less clusterer; ``predict`` = 1-NN on its labels."""

    def __init__(self, estimator: Any) -> None:
        self.estimator = estimator
        self._nn: Any = None

    @classmethod
    def from_fitted(cls, estimator: Any, X: Any) -> NearestTrainingRowClusterer:
        """Index the rows ``estimator`` was already fitted on."""
        obj = cls(estimator)
        obj._index(X)
        return obj

    def _index(self, X: Any) -> None:
        from sklearn.neighbors import KNeighborsClassifier

        self._nn = KNeighborsClassifier(n_neighbors=1).fit(
            np.asarray(X, dtype=float), np.asarray(self.estimator.labels_)
        )

    def fit(self, X: Any, y: Any = None, **kwargs: Any) -> NearestTrainingRowClusterer:
        self.estimator.fit(X, **kwargs)
        self._index(X)
        return self

    def predict(self, X: Any) -> np.ndarray:
        if self._nn is None:
            raise AttributeError("predict needs a fitted model")
        return self._nn.predict(np.asarray(X, dtype=float))

    def fit_predict(self, X: Any, y: Any = None) -> np.ndarray:
        return self.fit(X).estimator.labels_

    def __getattr__(self, name: str) -> Any:
        # Only reached for names not found normally; guard against recursion
        # while unpickling / copying before ``estimator`` is set.
        if name in ("estimator", "_nn") or name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.estimator, name)
