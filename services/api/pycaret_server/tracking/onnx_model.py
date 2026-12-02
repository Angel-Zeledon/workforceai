"""A deployable model made from an ONNX file a user logged.

ONNX is data, not code, but a hostile graph can still eat memory and CPU. So the
file is first checked statically (:mod:`onnx_check`: operator allowlist, no
external data, size caps), then loaded and run ONLY in a separate resource-capped
process (:mod:`onnx_sandbox`). :class:`OnnxPipeline` is the sklearn-like object the
existing serving path loads (``predict`` / ``predict_proba`` / ``classes_`` /
``feature_names_in_``); the server pickles *this class* itself and never unpickles
anything a user sent. The API process never creates an ``onnxruntime`` session.

Inputs: a graph with one named input per column (what ``skl2onnx`` makes for a
pipeline fitted on a DataFrame), or one 2-D tensor input plus the column names
given at registration.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from pycaret_server.config import get_settings
from pycaret_server.tracking import onnx_check, onnx_sandbox
from pycaret_server.tracking.onnx_check import OnnxRejected, OnnxUnavailable

__all__ = ["OnnxInfo", "OnnxPipeline", "OnnxRejected", "OnnxUnavailable", "build", "inspect_onnx"]

_TYPES = {
    "tensor(float)": np.float32,
    "tensor(double)": np.float64,
    "tensor(int64)": np.int64,
    "tensor(int32)": np.int32,
    "tensor(string)": object,
    "tensor(bool)": np.bool_,
}


@dataclass(frozen=True)
class OnnxInfo:
    input_names: list[str]
    inputs: list[dict[str, Any]]
    #: ``True`` when the graph has one 2-D tensor input (columns come from the caller).
    single_tensor: bool
    n_features: int | None
    classifier: bool


def inspect_onnx(data: bytes) -> OnnxInfo:
    """Check ``data`` statically, then load it once in the sandbox."""
    onnx_check.require_enabled()
    onnx_check.check(data)
    try:
        meta = onnx_sandbox.probe(data)
    except onnx_sandbox.OnnxSandboxError as exc:
        raise OnnxRejected("the ONNX model could not be loaded within the limits") from exc
    inputs = meta["inputs"]
    outputs = meta["outputs"]
    if not inputs:
        raise OnnxRejected("the ONNX model has no inputs")
    shape = inputs[0]["shape"]
    single = len(inputs) == 1 and len(shape) == 2 and shape[1] != 1
    n_features = shape[1] if single and isinstance(shape[1], int) else None
    classifier = len(outputs) >= 2 and (
        "prob" in outputs[1]["name"].lower()
        or "seq" in outputs[1]["type"].lower()
        or "tensor(float)" in outputs[1]["type"]
    )
    return OnnxInfo([i["name"] for i in inputs], inputs, single, n_features, classifier)


class OnnxPipeline:
    """sklearn-like wrapper around an ONNX model running in the sandbox process."""

    def __init__(
        self,
        onnx_bytes: bytes,
        *,
        inputs: list[dict[str, Any]],
        columns: list[str] | None,
        single_tensor: bool,
        classifier: bool,
        classes: list[Any] | None = None,
    ) -> None:
        self._onnx = onnx_bytes
        self._inputs = inputs
        self._single = single_tensor
        self._classifier = classifier
        self._classes = list(classes) if classes else None
        self._columns = list(columns) if columns else None
        self._worker: onnx_sandbox.OnnxWorker | None = None
        self.feature_names_in_ = np.array(self._input_columns(), dtype=object)

    # pickling keeps the bytes; the sandbox process is started on first use
    def __getstate__(self) -> dict[str, Any]:
        state = dict(self.__dict__)
        state["_worker"] = None
        return state

    def _input_columns(self) -> list[str]:
        return self._columns if self._columns else [i["name"] for i in self._inputs]

    def _sandbox(self) -> onnx_sandbox.OnnxWorker:
        onnx_check.require_enabled()
        if self._worker is None:
            self._worker = onnx_sandbox.OnnxWorker(self._onnx)
        return self._worker

    @property
    def classes_(self) -> np.ndarray:
        if self._classes is None:
            raise AttributeError("classes_")
        return np.array(self._classes)

    def _feed(self, df: Any) -> dict[str, Any]:
        if len(df) > get_settings().tracking_onnx_max_predict_rows:
            raise ValueError("too many rows for one prediction of this model")
        feed: dict[str, Any] = {}
        if self._single:
            spec = self._inputs[0]
            dtype = _TYPES.get(spec["type"], np.float32)
            arr = df[self._input_columns()].to_numpy().astype(dtype)
            feed[spec["name"]] = {"shape": list(arr.shape), "data": arr.tolist()}
            return feed
        for spec in self._inputs:
            dtype = _TYPES.get(spec["type"], np.float32)
            col = df[spec["name"]].to_numpy()
            col = col.astype(str).astype(object) if dtype is object else col.astype(dtype)
            feed[spec["name"]] = {"shape": [len(col), 1], "data": col.reshape(-1, 1).tolist()}
        return feed

    @staticmethod
    def _load(out: dict[str, Any]) -> Any:
        if out["kind"] == "maps":
            return [{k: v for k, v in row} for row in out["data"]]
        return np.asarray(out["data"])

    def _run(self, df: Any) -> list[Any]:
        return [self._load(o) for o in self._sandbox().predict(self._feed(df))]

    def predict(self, df: Any) -> np.ndarray:
        first = self._run(df)[0]
        return first.reshape(len(df), -1)[:, 0] if first.ndim > 1 else first

    def predict_proba(self, df: Any) -> np.ndarray:
        if not self._classifier:
            raise AttributeError("predict_proba")
        raw = self._run(df)[1]
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            labels = self._classes or sorted(raw[0])
            if self._classes is None:
                self._classes = list(labels)
            return np.array([[float(row[c]) for c in labels] for row in raw])
        arr = np.asarray(raw, dtype=float)
        if self._classes is None:
            self._classes = list(range(arr.shape[1]))
        return arr


def build(
    data: bytes,
    info: OnnxInfo,
    columns: list[str] | None,
    classes: list[Any] | None,
    task: str | None,
) -> OnnxPipeline:
    classifier = info.classifier if task is None else task == "classification"
    return OnnxPipeline(
        data,
        inputs=info.inputs,
        columns=columns if info.single_tensor else None,
        single_tensor=info.single_tensor,
        classifier=classifier,
        classes=classes,
    )
