"""Saved classifiers that answer with the labels of the training data.

Training encodes a classification target to ``0..n-1``, so the fitted pipeline
predicts those codes. Served as it is, a model trained on ``yes`` / ``no`` (or
on the classes ``1`` / ``2``) answers ``1``, which the caller cannot map back.
:class:`LabelPipeline` is the same fitted pipeline with the code-to-label table
attached; it is what gets saved. ``predict``, ``classes_`` and ``score`` speak
labels, probabilities and scores are untouched, and a refit (or a clone, as in
cross-validation) drops the table because it learns from whatever it is given.

The import path and the attribute name are part of the saved-artifact format.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.pipeline import Pipeline


class LabelPipeline(Pipeline):
    """A fitted classification ``Pipeline`` whose predictions are original labels."""

    def _labels(self) -> np.ndarray | None:
        return self.__dict__.get("target_labels_")

    def _decode(self, codes: Any) -> Any:
        labels = self._labels()
        if labels is None:
            return codes
        return labels[np.asarray(codes).astype(int)]

    def fit(self, X: Any, y: Any = None, **params: Any) -> LabelPipeline:
        self.__dict__.pop("target_labels_", None)
        return super().fit(X, y, **params)

    def predict(self, X: Any, **params: Any) -> Any:
        return self._decode(super().predict(X, **params))

    @property
    def classes_(self) -> Any:
        return self._decode(super().classes_)

    def score(self, X: Any, y: Any = None, sample_weight: Any = None, **params: Any) -> float:
        if self._labels() is None:
            return super().score(X, y, sample_weight=sample_weight, **params)
        from sklearn.metrics import accuracy_score

        return float(accuracy_score(y, self.predict(X), sample_weight=sample_weight))


def with_original_labels(model: Any, experiment: Any) -> Any:
    """``model`` as a :class:`LabelPipeline` when its target was encoded.

    Returned unchanged for anything else: other tasks, a bare estimator, or a
    target that already was ``0..n-1``.
    """
    state = getattr(experiment, "_fit_state", None) or {}
    encoder = state.get("label_encoder") if isinstance(state, dict) else None
    classes = getattr(encoder, "classes_", None)
    if classes is None or type(model) is not Pipeline:
        return model
    labels = np.asarray(classes)
    if labels.dtype.kind in "iuf" and np.array_equal(labels, np.arange(len(labels))):
        return model
    out = _as(LabelPipeline, model)
    out.target_labels_ = labels
    return out


def _as(cls: type[Pipeline], model: Pipeline) -> Any:
    """``model`` as an instance of ``cls``, sharing its fitted steps."""
    out = cls.__new__(cls)
    out.__dict__.update(model.__dict__)
    out.__dict__.pop("target_labels_", None)
    return out


def without_labels(model: Any) -> Any:
    """The plain pipeline behind a :class:`LabelPipeline` (encoded predictions).

    For code that goes on training with it, or converts it step by step.
    """
    if isinstance(model, LabelPipeline):
        return _as(Pipeline, model)
    return model
