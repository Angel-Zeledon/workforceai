"""Static checks of an uploaded ONNX file, before any runtime sees it.

The file is untrusted. These checks only parse the protobuf (bounded by the
file size cap) and look at the graph: no operator is executed here. A model
that passes is still only ever loaded and run in the resource-capped sandbox
process (``onnx_sandbox``), never in the API process.

Rejected: external-data tensors anywhere (they would read files next to the
server's working directory), functions, custom operator domains, operators
outside the allowlist (so no ``Loop`` / ``Scan`` / ``If`` / ``ConstantOfShape``
/ ``Expand`` / ``Tile`` / ``Range``), more nodes than the cap, and tensors
whose stored size is over the element cap.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.config import get_settings


def require_enabled() -> None:
    """409 ``tracking_onnx_disabled`` when this deployment does not run user ONNX models."""
    if get_settings().tracking_onnx_allowed is False:
        from fastapi import status

        from pycaret_server.errors import ApiError

        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_onnx_disabled",
            "Registering ONNX models from code isn't available yet on the hosted service",
        )


class OnnxUnavailable(RuntimeError):
    """``onnx`` / ``onnxruntime`` are not installed on this server."""


class OnnxRejected(ValueError):
    """The file is not a usable ONNX model (the text is a short English hint)."""


#: Operators of the standard and ML domains a classic model needs. Control flow and
#: operators that create tensors from a dynamic shape are deliberately absent.
ALLOWED_OPS = frozenset(
    """Abs Add And ArgMax ArgMin ArrayFeatureExtractor AveragePool BatchNormalization Binarizer
    Cast CastLike CastMap CategoryMapper Ceil Clip Compress Concat Constant Conv DictVectorizer
    Div Dropout Elu Equal Erf Exp Flatten Floor Gather GatherElements Gemm GlobalAveragePool
    GlobalMaxPool Greater GreaterOrEqual HardSigmoid Identity Imputer IsNaN LabelEncoder LeakyRelu
    Less LessOrEqual LinearClassifier LinearRegressor Log LogSoftmax MatMul Max MaxPool Mean Min
    Mod Mul Neg Normalizer Not OneHotEncoder Or Pad Pow PRelu Reciprocal ReduceL1 ReduceL2
    ReduceLogSum ReduceMax ReduceMean ReduceMin ReduceProd ReduceSum ReduceSumSquare Relu Reshape
    Round SVMClassifier SVMRegressor Scaler Selu Shape Sigmoid Sign Slice Softmax Softplus Softsign
    Split Sqrt Squeeze Sub Sum Tanh ThresholdedRelu TopK Transpose TreeEnsembleClassifier
    TreeEnsembleRegressor Unsqueeze Where Xor ZipMap""".split()
)
_DOMAINS = frozenset({"", "ai.onnx", "ai.onnx.ml"})
#: Largest static dimension accepted in a declared input / output shape.
_MAX_DIM = 10_000_000


def _libs() -> Any:
    try:
        import onnx
        import onnxruntime  # noqa: F401  (the sandbox needs it; fail early and clearly)
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise OnnxUnavailable(str(exc)) from exc
    return onnx


def _walk(msg: Any, onnx: Any, seen: list[int]) -> None:
    """Every message below ``msg``: external data, sizes and the node count."""
    from google.protobuf.message import Message

    if isinstance(msg, (onnx.TensorProto, onnx.SparseTensorProto)):
        tensors = [msg] if isinstance(msg, onnx.TensorProto) else [msg.values, msg.indices]
        for t in tensors:
            if t.external_data or t.data_location == onnx.TensorProto.EXTERNAL:
                raise OnnxRejected("models that read tensors from other files are not accepted")
        dims = list(msg.dims)
        if dims:
            n = math.prod(max(1, abs(d)) for d in dims)
            if n > get_settings().tracking_onnx_max_tensor_elements:
                raise OnnxRejected("a stored tensor in the model is too large")
    if isinstance(msg, onnx.NodeProto):
        seen[0] += 1
        if seen[0] > get_settings().tracking_onnx_max_nodes:
            raise OnnxRejected("the model has too many nodes")
        if msg.domain not in _DOMAINS:
            raise OnnxRejected("operators from custom domains are not accepted")
        if msg.op_type not in ALLOWED_OPS:
            raise OnnxRejected(f"the operator {msg.op_type[:40]} is not supported")
    for field, value in msg.ListFields():
        if field.message_type is None:
            continue
        for item in [value] if isinstance(value, Message) else list(value):
            if isinstance(item, Message):
                _walk(item, onnx, seen)


def check(data: bytes) -> None:
    """Raise :class:`OnnxRejected` / :class:`OnnxUnavailable`, else the file may go to the sandbox."""
    onnx = _libs()
    try:
        model = onnx.ModelProto()
        model.ParseFromString(data)
    except Exception as exc:  # noqa: BLE001 - any parse failure means "not ONNX"
        raise OnnxRejected("the file is not a valid ONNX model") from exc
    if not model.graph.node:
        raise OnnxRejected("the ONNX graph is empty")
    if model.functions:
        raise OnnxRejected("models with local functions are not accepted")
    for imp in model.opset_import:
        if imp.domain not in _DOMAINS:
            raise OnnxRejected("operators from custom domains are not accepted")
    for io in (*model.graph.input, *model.graph.output):
        shape = io.type.tensor_type.shape
        if any(d.dim_value > _MAX_DIM for d in shape.dim):
            raise OnnxRejected("a declared input or output dimension is too large")
    _walk(model, onnx, [0])
