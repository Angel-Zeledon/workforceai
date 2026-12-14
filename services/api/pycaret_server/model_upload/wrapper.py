"""The deployable stand-in for an uploaded pickle / native booster model.

The server pickles :class:`UploadedModel` itself (it holds only a URI, a hash and the
schema), so the normal serving path loads it like any pipeline. ``predict`` /
``predict_proba`` send the rows to the model's sandbox child (:mod:`sandbox`); the API
process never holds the user's model object. The original file is fetched from the
object store when a child starts and checked against the hash recorded at upload.
"""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np

# Artifact signing (INT22b): the object store signs serialized keys (pickle/joblib/keras/h5) when
# ``store_original`` writes them, and ``_fetch`` reads through ``integrity.read_verified`` before
# also checking the SHA-256 recorded in the database at upload.


class UploadedModel:
    """sklearn-like proxy: ``feature_names_in_`` / ``predict`` (+ ``classes_``)."""

    def __init__(
        self,
        *,
        artifact_uri: str,
        sha256: str,
        fmt: str,
        stored_name: str,
        columns: list[str],
        task: str,
        classes: list[Any] | None,
        pred_kind: str = "label",
    ) -> None:
        self.artifact_uri = artifact_uri
        self.sha256 = sha256
        self.fmt = fmt
        self.stored_name = stored_name
        self.task = task
        self._classes = list(classes) if classes else None
        self.pred_kind = pred_kind
        self.columns = list(columns)
        self.feature_names_in_ = np.array(self.columns, dtype=object)
        self.n_features_in_ = len(self.columns)

    @property
    def classes_(self) -> np.ndarray:
        if self._classes is None:
            raise AttributeError("classes_")
        return np.array(self._classes)

    # ------------------------------------------------------------------ plumbing
    def _fetch(self) -> bytes:
        from pycaret_server.artifact_integrity import integrity
        from pycaret_server.model_upload.sandbox import SandboxFailure

        try:
            data = integrity.read_verified(self.artifact_uri)
        except integrity.ArtifactIntegrityError as exc:
            raise SandboxFailure("integrity", "the stored model file failed its signature check") from exc
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise SandboxFailure("integrity", "the stored model file changed since it was uploaded")
        return data

    def _call(self, df: Any, proba: bool) -> dict[str, Any]:
        from pycaret_server.model_upload import service
        from pycaret_server.model_upload.sandbox import worker_for

        service.require_servable(self.fmt)
        frame = df[self.columns] if all(c in df.columns for c in self.columns) else df
        rows = frame.astype(object).where(frame.notna(), None).values.tolist()
        worker = worker_for(self.sha256, self.fmt, self.stored_name, self._fetch)
        reply = worker.predict(self.columns, rows, proba)
        pred = reply.get("pred")
        if not isinstance(pred, list) or len(pred) != len(frame):
            raise ValueError("the uploaded model returned an answer of the wrong size")
        return reply

    def _labels(self, pred: list[Any]) -> np.ndarray:
        if self.pred_kind == "index" and self._classes:
            out = []
            for p in pred:
                i = int(p) if isinstance(p, (int, float)) and p is not None else -1
                out.append(self._classes[i] if 0 <= i < len(self._classes) else p)
            return np.array(out, dtype=object)
        return np.asarray(pred)

    def predict(self, df: Any) -> np.ndarray:
        return self._labels(self._call(df, proba=False)["pred"])


class UploadedClassifier(UploadedModel):
    """An uploaded classifier that gives probabilities."""

    def predict_proba(self, df: Any) -> np.ndarray:
        reply = self._call(df, proba=True)
        proba = reply.get("proba")
        if not isinstance(proba, list) or len(proba) != len(reply["pred"]):
            raise AttributeError("predict_proba")
        arr = np.asarray(proba, dtype=float)
        if self._classes is None:
            self._classes = list(range(arr.shape[1]))
        return arr


def build(
    *,
    artifact_uri: str,
    sha256: str,
    fmt: str,
    stored_name: str,
    columns: list[str],
    task: str,
    classes: list[Any] | None,
    has_proba: bool,
    pred_kind: str,
) -> UploadedModel:
    cls = UploadedClassifier if task == "classification" and has_proba else UploadedModel
    return cls(
        artifact_uri=artifact_uri,
        sha256=sha256,
        fmt=fmt,
        stored_name=stored_name,
        columns=columns,
        task=task,
        classes=classes,
        pred_kind=pred_kind,
    )
