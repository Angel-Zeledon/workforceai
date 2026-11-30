"""A deployable model made from an ONNX file a user logged.

ONNX is data, not code: the file is checked (:func:`inspect_onnx`) and wrapped
in :class:`OnnxPipeline`, a class of ours that the existing serving path loads
like any fitted pipeline (``predict`` / ``predict_proba`` / ``classes_`` /
``feature_names_in_``). The server pickles *this class* itself; it never
unpickles anything a user sent.

Inputs: a graph with one named input per column (what ``skl2onnx`` makes for a
pipeline fitted on a DataFrame), or one 2-D tensor input plus the column names
given at registration. Needs ``onnx`` and ``onnxruntime`` (the ``export`` extra);
they are imported lazily.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

_TYPES = {
    "tensor(float)": np.float32,
    "tensor(double)": np.float64,
    "tensor(int64)": np.int64,
    "tensor(int32)": np.int32,
    "tensor(string)": object,
    "tensor(bool)": np.bool_,
}


class OnnxUnavailable(RuntimeError):
    """``onnx`` / ``onnxruntime`` are not installed on this server."""


class OnnxRejected(ValueError):
    """The file is not a usable ONNX model (``reason`` is a short English hint)."""


@dataclass(frozen=True)
class OnnxInfo:
    input_names: list[str]
    #: ``True`` when the graph has one 2-D tensor input (columns come from the caller).
    single_tensor: bool
    n_features: int | None
    classifier: bool


def _libs() -> tuple[Any, Any]:
    try:
        import onnx
        import onnxruntime
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise OnnxUnavailable(str(exc)) from exc
    return onnx, onnxruntime


def _external_data(model: Any) -> bool:
    """True when any tensor of the graph (or a sub-graph) reads from a file next to the model."""
    from onnx import TensorProto

    def tensors(graph: Any):
        yield from graph.initializer
        for node in graph.node:
            for attr in node.attribute:
                if attr.HasField("t"):
                    yield attr.t
                yield from attr.tensors
                if attr.HasField("g"):
                    yield from tensors(attr.g)
                for g in attr.graphs:
                    yield from tensors(g)

    return any(t.data_location == TensorProto.EXTERNAL or t.external_data for t in tensors(model.graph))


def inspect_onnx(data: bytes) -> OnnxInfo:
    """Parse and load ``data``; raise :class:`OnnxRejected` / :class:`OnnxUnavailable`."""
    onnx, ort = _libs()
    try:
        model = onnx.load_from_string(data, load_external_data=False) if _accepts_kw(onnx) else onnx.load_from_string(data)
    except Exception as exc:  # noqa: BLE001 - any parse failure means "not ONNX"
        raise OnnxRejected("the file is not a valid ONNX model") from exc
    if not model.graph.node:
        raise OnnxRejected("the ONNX graph is empty")
    if _external_data(model):
        raise OnnxRejected("models that read tensors from other files are not accepted")
    try:
        sess = ort.InferenceSession(data, providers=["CPUExecutionProvider"])
    except Exception as exc:  # noqa: BLE001
        raise OnnxRejected("the ONNX model could not be loaded") from exc
    inputs = sess.get_inputs()
    if not inputs:
        raise OnnxRejected("the ONNX model has no inputs")
    outputs = sess.get_outputs()
    single = len(inputs) == 1 and len(inputs[0].shape or []) == 2 and inputs[0].shape[1] != 1
    if len(inputs) == 1 and len(inputs[0].shape or []) == 2 and inputs[0].shape[1] == 1:
        single = False
    n_features = None
    if single:
        dim = inputs[0].shape[1]
        n_features = dim if isinstance(dim, int) else None
    classifier = len(outputs) >= 2 and (
        "prob" in outputs[1].name.lower() or "seq" in outputs[1].type.lower()
        or "tensor(float)" in outputs[1].type
    )
    return OnnxInfo([i.name for i in inputs], single, n_features, classifier)


def _accepts_kw(onnx: Any) -> bool:
    import inspect

    try:
        return "load_external_data" in inspect.signature(onnx.load_from_string).parameters
    except (TypeError, ValueError):  # pragma: no cover
        return False


class OnnxPipeline:
    """sklearn-like wrapper around an ONNX session (no pickled user objects)."""

    def __init__(
        self,
        onnx_bytes: bytes,
        *,
        columns: list[str] | None,
        single_tensor: bool,
        classifier: bool,
        classes: list[Any] | None = None,
    ) -> None:
        self._onnx = onnx_bytes
        self._single = single_tensor
        self._classifier = classifier
        self._classes = list(classes) if classes else None
        self._columns = list(columns) if columns else None
        self._session: Any = None
        self.feature_names_in_ = np.array(self._input_columns(), dtype=object)

    # --- pickling: keep the bytes, rebuild the session on first use
    def __getstate__(self) -> dict[str, Any]:
        state = dict(self.__dict__)
        state["_session"] = None
        return state

    def _sess(self) -> Any:
        if self._session is None:
            _onnx, ort = _libs()
            self._session = ort.InferenceSession(self._onnx, providers=["CPUExecutionProvider"])
        return self._session

    def _input_columns(self) -> list[str]:
        if self._columns:
            return self._columns
        return [i.name for i in self._sess().get_inputs()]

    @property
    def classes_(self) -> np.ndarray:
        if self._classes is None:
            raise AttributeError("classes_")
        return np.array(self._classes)

    def _feed(self, df: Any) -> dict[str, Any]:
        sess = self._sess()
        inputs = sess.get_inputs()
        if self._single:
            spec = inputs[0]
            dtype = _TYPES.get(spec.type, np.float32)
            return {spec.name: df[self._input_columns()].to_numpy().astype(dtype)}
        feed: dict[str, Any] = {}
        for spec in inputs:
            dtype = _TYPES.get(spec.type, np.float32)
            col = df[spec.name].to_numpy()
            feed[spec.name] = (col.astype(str).astype(object) if dtype is object else col.astype(dtype)).reshape(-1, 1)
        return feed

    def _run(self, df: Any) -> list[Any]:
        return self._sess().run(None, self._feed(df))

    def predict(self, df: Any) -> np.ndarray:
        out = self._run(df)
        return np.asarray(out[0]).reshape(len(df), -1)[:, 0] if np.asarray(out[0]).ndim > 1 else np.asarray(out[0])

    def predict_proba(self, df: Any) -> np.ndarray:
        if not self._classifier:
            raise AttributeError("predict_proba")
        out = self._run(df)
        raw = out[1]
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            labels = self._classes or sorted(raw[0])
            if self._classes is None:
                self._classes = list(labels)
            return np.array([[float(row[c]) for c in labels] for row in raw])
        arr = np.asarray(raw, dtype=float)
        if self._classes is None:
            self._classes = list(range(arr.shape[1]))
        return arr


def build(data: bytes, info: OnnxInfo, columns: list[str] | None, classes: list[Any] | None,
          task: str | None) -> OnnxPipeline:
    classifier = info.classifier if task is None else task == "classification"
    return OnnxPipeline(
        data,
        columns=columns if info.single_tensor else None,
        single_tensor=info.single_tensor,
        classifier=classifier,
        classes=classes,
    )
