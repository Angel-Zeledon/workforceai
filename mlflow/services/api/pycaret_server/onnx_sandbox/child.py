"""One sandbox request, run in a throw-away child process.

Started by ``service`` as ``python -I child.py <mode> <model file>`` (``mode`` is
``verify`` or ``predict``). It is a plain script on purpose: it imports nothing from
``pycaret_server`` and nothing heavy until its resource limits are set. One JSON
object arrives on stdin (``{"limits": {...}, "request": {...}}``), one JSON line goes
to stdout. The parent kills the whole process group on timeout, and any crash or
signal (address space, CPU time) simply leaves no answer, which the parent reports
as "limits exceeded".

The static checks are importable (``static_check``) so tests can feed them crafted
models without starting a process.
"""

from __future__ import annotations

import json
import math
import sys
from typing import Any

#: Operators by domain. Control flow (Loop / Scan / If) and operators that build a tensor from
#: a dynamic shape (ConstantOfShape / Expand / Tile / Range / Resize ...) are deliberately
#: absent. A name is only valid in its own domain (an ML operator in the standard domain is refused).
STD_OPS = frozenset(
    """Abs Add And ArgMax ArgMin AveragePool BatchNormalization Cast CastLike Ceil Clip Compress
    Concat Constant Conv Div Dropout Elu Equal Erf Exp Flatten Floor Gather GatherElements Gemm
    GlobalAveragePool GlobalMaxPool Greater GreaterOrEqual HardSigmoid Identity IsNaN LeakyRelu
    Less LessOrEqual Log LogSoftmax MatMul Max MaxPool Mean Min Mod Mul Neg Not Or Pad Pow PRelu
    Reciprocal ReduceL1 ReduceL2 ReduceLogSum ReduceMax ReduceMean ReduceMin ReduceProd ReduceSum
    ReduceSumSquare Relu Reshape Round Selu Shape Sigmoid Sign Slice Softmax Softplus Softsign
    Split Sqrt Squeeze Sub Sum Tanh ThresholdedRelu TopK Transpose Unsqueeze Where Xor""".split()
)
ML_OPS = frozenset(
    """ArrayFeatureExtractor Binarizer CastMap CategoryMapper DictVectorizer Imputer LabelEncoder
    LinearClassifier LinearRegressor Normalizer OneHotEncoder SVMClassifier SVMRegressor Scaler
    TreeEnsembleClassifier TreeEnsembleRegressor ZipMap""".split()
)
ALLOWED_DOMAINS = frozenset({"", "ai.onnx", "ai.onnx.ml"})
MAX_NAME = 256
MAX_IO = 256


def op_allowed(domain: str, op: str) -> bool:
    if domain in ("", "ai.onnx"):
        return op in STD_OPS
    return domain == "ai.onnx.ml" and op in ML_OPS


DEFAULT_LIMITS: dict[str, Any] = {
    "memory_bytes": 2048 * 1024 * 1024,
    "cpu_seconds": 30,
    "max_nodes": 20_000,
    "max_tensor_elements": 50_000_000,
    "max_total_elements": 100_000_000,
    "max_dim": 10_000_000,
    "max_rows": 10_000,
    "max_input_elements": 2_000_000,
    "max_output_bytes": 16 * 1024 * 1024,
}

_NP = {
    "tensor(float)": "float32",
    "tensor(double)": "float64",
    "tensor(float16)": "float16",
    "tensor(int64)": "int64",
    "tensor(int32)": "int32",
    "tensor(int16)": "int16",
    "tensor(int8)": "int8",
    "tensor(uint8)": "uint8",
    "tensor(bool)": "bool",
    "tensor(string)": "object",
}


class Reject(Exception):
    """The file (or request) is refused. ``code`` is stable; ``detail`` is short and safe."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------- static checks
def _scan(model: Any, onnx: Any) -> dict[str, Any]:
    """Walk EVERY message below ``model`` (iteratively): subgraphs, functions, sparse
    tensors, attribute tensors and constants are all reached the same way."""
    from google.protobuf.message import Message

    found: dict[str, Any] = {
        "external": False,
        "nodes": 0,
        "domains": set(),
        "ops": set(),
        "graphs": 0,
        "max_tensor": 0,
        "total": 0,
        "negative": False,
    }
    stack: list[Any] = [model]
    while stack:
        msg = stack.pop()
        if isinstance(msg, onnx.GraphProto):
            found["graphs"] += 1
        if isinstance(msg, onnx.TensorProto):
            if msg.external_data or msg.data_location == onnx.TensorProto.EXTERNAL:
                found["external"] = True
        if isinstance(msg, (onnx.TensorProto, onnx.SparseTensorProto)):
            dims = list(msg.dims)
            if any(d < 0 for d in dims):
                found["negative"] = True
            n = math.prod(abs(d) for d in dims) if dims else 1
            found["max_tensor"] = max(found["max_tensor"], n)
            found["total"] += n
        if isinstance(msg, onnx.NodeProto):
            found["nodes"] += 1
            found["domains"].add(msg.domain)
            found["ops"].add((msg.domain, msg.op_type))
        for field, value in msg.ListFields():
            if field.message_type is None:
                continue
            items = [value] if isinstance(value, Message) else list(value)
            for item in items:
                if isinstance(item, Message):
                    stack.append(item)
    return found


def _bad_name(name: str) -> bool:
    return len(name) > MAX_NAME or not name.isprintable()


def _check_io(model: Any, limits: dict[str, Any]) -> None:
    if len(model.graph.input) > MAX_IO or len(model.graph.output) > MAX_IO:
        raise Reject("io_too_big", "the model has too many inputs or outputs")
    if any(_bad_name(io.name) for io in (*model.graph.input, *model.graph.output)):
        raise Reject("io_too_big", "an input or output name is too long or not plain text")
    init_names = {t.name for t in model.graph.initializer} | {
        t.values.name for t in model.graph.sparse_initializer
    }
    for io in model.graph.input:
        if io.name in init_names:
            continue
        if not io.type.HasField("tensor_type"):
            raise Reject("input_type", "only plain tensor inputs are supported")
        tt = io.type.tensor_type
        if not tt.HasField("shape"):
            raise Reject("dynamic_shape", "an input has no declared shape")
        for axis, d in enumerate(tt.shape.dim):
            if d.HasField("dim_value"):
                if d.dim_value < 0 or d.dim_value > limits["max_dim"]:
                    raise Reject("dim_too_large", "a declared dimension is too large")
            elif axis > 0:
                raise Reject("dynamic_shape", "only the first (row) dimension may vary")
    for io in model.graph.output:
        if io.type.HasField("tensor_type") and io.type.tensor_type.HasField("shape"):
            for d in io.type.tensor_type.shape.dim:
                if d.HasField("dim_value") and (d.dim_value < 0 or d.dim_value > limits["max_dim"]):
                    raise Reject("dim_too_large", "a declared dimension is too large")


def _is_ort_format(data: bytes) -> bool:
    return data[4:8] == b"ORTM"


def prepare(data: bytes, limits: dict[str, Any]) -> tuple[bytes, Any, dict[str, Any]]:
    """Checked model plus its CANONICAL bytes. ORT is given those, re-serialized from the
    parsed message, never the upload: it only ever sees what the checks saw."""
    model, stats = parse_and_check(data, limits)
    canon = model.SerializeToString()
    if _is_ort_format(canon):  # pragma: no cover - a serialized ModelProto starts with a varint tag
        raise Reject("not_onnx", "the file is not a valid ONNX model")
    return canon, model, stats


def static_check(data: bytes, limits: dict[str, Any] | None = None) -> dict[str, Any]:
    """Raise :class:`Reject`, else return ``{"nodes", "ops", "total_elements"}``."""
    return parse_and_check(data, limits)[1]


def parse_and_check(
    data: bytes, limits: dict[str, Any] | None = None
) -> tuple[Any, dict[str, Any]]:
    """Parse ``data`` as an ONNX protobuf and run every check; return ``(model, stats)``.

    Priority (most dangerous first): external data, functions, custom domains,
    size of the graph, operators, sub-graphs, tensor sizes, declared shapes.
    """
    import onnx

    lim = {**DEFAULT_LIMITS, **(limits or {})}
    if _is_ort_format(data):
        raise Reject("not_onnx", "the file is not a valid ONNX model")
    model = onnx.ModelProto()
    try:
        model.ParseFromString(data)
        model.DiscardUnknownFields()
    except Exception as exc:  # noqa: BLE001 - any parse failure means "not ONNX"
        raise Reject("not_onnx", "the file is not a valid ONNX model") from exc
    found = _scan(model, onnx)
    if found["external"]:
        raise Reject("external_data", "models that read tensors from other files are not accepted")
    if model.functions:
        raise Reject("functions", "models with local functions are not accepted")
    if any(i.domain not in ALLOWED_DOMAINS for i in model.opset_import) or any(
        d not in ALLOWED_DOMAINS for d in found["domains"]
    ):
        raise Reject("custom_domain", "operators from custom domains are not accepted")
    if found["nodes"] == 0:
        raise Reject("empty_graph", "the ONNX graph is empty")
    if found["nodes"] > lim["max_nodes"]:
        raise Reject("too_many_nodes", "the model has too many nodes")
    for domain, op in sorted(found["ops"]):
        if not op_allowed(domain, op):
            safe = "".join(c for c in op[:40] if c.isalnum() or c == "_")
            raise Reject("op_not_allowed", safe)
    if found["graphs"] > 1:
        raise Reject("subgraph", "nested graphs are not accepted")
    if (
        found["negative"]
        or found["max_tensor"] > lim["max_tensor_elements"]
        or found["total"] > lim["max_total_elements"]
    ):
        raise Reject("tensor_too_large", "the model stores too many values")
    _check_io(model, lim)
    return model, {
        "nodes": found["nodes"],
        "ops": sorted({op for _d, op in found["ops"]}),
        "total_elements": found["total"],
    }


# ------------------------------------------------------------------- the session
def _session(data: bytes) -> Any:
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    so.inter_op_num_threads = 1
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.enable_cpu_mem_arena = False
    so.enable_mem_pattern = False
    so.log_severity_level = 3
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    # Never sniff the bytes: an ORT-format (flatbuffer) file would skip every check.
    so.add_session_config_entry("session.load_model_format", "ONNX")
    return ort.InferenceSession(data, sess_options=so, providers=["CPUExecutionProvider"])


def _shape(shape: Any) -> list[int | None]:
    return [d if isinstance(d, int) and d >= 0 else None for d in (shape or [])]


def signature(sess: Any) -> dict[str, Any]:
    return {
        "inputs": [
            {"name": i.name, "type": i.type, "shape": _shape(i.shape)} for i in sess.get_inputs()
        ],
        "outputs": [
            {"name": o.name, "type": o.type, "shape": _shape(o.shape)} for o in sess.get_outputs()
        ],
    }


def _sig_meta(m: Any) -> dict[str, Any]:
    return {
        "ir_version": int(m.ir_version),
        "opsets": {(i.domain or "ai.onnx"): int(i.version) for i in m.opset_import},
        "producer": "".join(c for c in m.producer_name[:60] if c.isprintable()),
    }


def do_verify(data: bytes, limits: dict[str, Any]) -> dict[str, Any]:
    try:
        canon, model, stats = prepare(data, limits)
    except Reject as exc:
        return {"ok": False, "code": exc.code, "detail": exc.detail}
    try:
        sess = _session(canon)
        sig = signature(sess)
    except MemoryError:
        return {"ok": False, "code": "out_of_memory", "detail": ""}
    except Exception:  # noqa: BLE001 - detail of a failed load is not passed on
        return {"ok": False, "code": "load_failed", "detail": ""}
    return {"ok": True, "signature": {**sig, **_sig_meta(model)}, "stats": stats}


# ---------------------------------------------------------------------- predict
def _clean(value: Any) -> Any:
    """JSON-safe nested lists: NaN / inf become null."""
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return value


def _dump(value: Any, np: Any) -> dict[str, Any]:
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return {
            "kind": "maps",
            "data": [[[str(k), _clean(float(v))] for k, v in row.items()] for row in value],
        }
    arr = np.asarray(value)
    return {"kind": "array", "dtype": str(arr.dtype), "data": _clean(arr.tolist())}


def _feed(sess: Any, request: dict[str, Any], limits: dict[str, Any], np: Any) -> dict[str, Any]:
    inputs = request.get("inputs")
    if inputs is None and "rows" in request:
        specs = sess.get_inputs()
        if len(specs) != 1:
            raise Reject("bad_input", "this model has several inputs: send them by name")
        inputs = {specs[0].name: request["rows"]}
    if not isinstance(inputs, dict) or not inputs:
        raise Reject("bad_input", "send rows or inputs")
    declared = {i.name: i for i in sess.get_inputs()}
    if set(inputs) != set(declared):
        raise Reject("bad_input", "the inputs do not match the model's input names")
    total = 0
    feed: dict[str, Any] = {}
    for name, spec in declared.items():
        dtype = _NP.get(spec.type)
        if dtype is None:
            raise Reject("bad_input", "this model has an input type that is not supported")
        try:
            arr = np.array(inputs[name], dtype=object if dtype == "object" else dtype)
        except (ValueError, TypeError, OverflowError) as exc:
            raise Reject("bad_input", "the values do not fit the model's input type") from exc
        shape = _shape(spec.shape)
        if arr.ndim != len(shape):
            raise Reject("bad_input", f"input {name[:40]} must have {len(shape)} dimensions")
        for axis, (got, want) in enumerate(zip(arr.shape, shape, strict=True)):
            if want is not None and got != want:
                raise Reject("bad_input", f"input {name[:40]} must be {want} wide on axis {axis}")
        if arr.ndim and arr.shape[0] > limits["max_rows"]:
            raise Reject("too_many_rows", "too many rows in one request")
        total += int(arr.size)
        if total > limits["max_input_elements"]:
            raise Reject("too_many_rows", "the request has too many values")
        feed[name] = arr
    return feed


def do_predict(data: bytes, request: dict[str, Any], limits: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    try:
        canon, _model, _stats = prepare(data, limits)  # re-checked on every run
        sess = _session(canon)
        feed = _feed(sess, request, limits, np)
        outs = sess.run(None, feed)
        names = [o.name for o in sess.get_outputs()]
        payload = [{"name": n, **_dump(o, np)} for n, o in zip(names, outs, strict=True)]
    except Reject as exc:
        return {"ok": False, "code": exc.code, "detail": exc.detail}
    except MemoryError:
        return {"ok": False, "code": "out_of_memory", "detail": ""}
    except Exception:  # noqa: BLE001 - runtime text is never passed on
        return {"ok": False, "code": "model_failed", "detail": ""}
    if len(json.dumps(payload)) > limits["max_output_bytes"]:
        return {"ok": False, "code": "output_too_large", "detail": ""}
    return {"ok": True, "outputs": payload}


# ------------------------------------------------------------------------- main
def _set_limits(limits: dict[str, Any]) -> bool:
    """Apply and VERIFY the resource limits. False = they could not be set: do not go on."""
    try:
        import resource
    except ImportError:  # Windows: no rlimits (dev machines only); the parent's timeout applies
        return True
    cpu = int(limits["cpu_seconds"])
    wanted = (
        (resource.RLIMIT_AS, limits["memory_bytes"], limits["memory_bytes"]),
        (resource.RLIMIT_CPU, cpu, cpu + 5),
        (resource.RLIMIT_CORE, 0, 0),
        (resource.RLIMIT_FSIZE, 0, 0),
        (resource.RLIMIT_NOFILE, 128, 128),
    )
    for res, soft, hard in wanted:
        try:
            resource.setrlimit(res, (soft, hard))
            if resource.getrlimit(res) != (soft, hard):
                return False
        except (ValueError, OSError):
            return False
    return True


def _say(result: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(result, allow_nan=False) + "\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    mode, path = argv[1], argv[2]
    envelope = json.loads(sys.stdin.read() or "{}")
    limits = {**DEFAULT_LIMITS, **envelope.get("limits", {})}
    with open(path, "rb") as fh:
        data = fh.read()
    if not _set_limits(limits):
        _say({"ok": False, "code": "sandbox_misconfigured", "detail": ""})
        return 0
    if mode == "verify":
        result = do_verify(data, limits)
    elif mode == "predict":
        result = do_predict(data, envelope.get("request", {}), limits)
    else:
        result = {"ok": False, "code": "bad_mode", "detail": ""}
    _say(result)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except MemoryError:
        sys.stdout.write(json.dumps({"ok": False, "code": "out_of_memory", "detail": ""}) + "\n")
        sys.exit(0)
