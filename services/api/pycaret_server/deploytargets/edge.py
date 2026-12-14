"""Quantized ONNX and the edge bundle.

``onnxruntime.quantization`` (MIT, part of ``onnxruntime``) shrinks the weights of a converted model
(dynamic int8: no calibration data). The platform measures what it cost: the quantized graph runs on
the run's own rows next to the full-precision one, and an export whose labels disagree more than the
threshold is refused (``edge_quantization_mismatch``) unless the caller accepts it. Tree ensembles
and the other ``ai.onnx.ml`` operators are not quantizable: the model is then delivered unchanged
and the report says so (``effect: none``).

The bundle is a zip that needs only ``onnxruntime`` and ``numpy`` on the device: the model (and, if it
converts, the ORT-format file for mobile builds), a manifest with the columns and checksums, a
dependency-light ``run_edge.py`` and a README. TFLite, CoreML and TensorRT are out of scope.
"""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pycaret_server.exports import onnx_export
from pycaret_server.exports.onnx_errors import OnnxNotSupportedError

if TYPE_CHECKING:
    from pycaret_server.exports.common import ExportContext

MODES = ("none", "dynamic_int8", "dynamic_uint8")
#: Smallest share of rows whose label may stay the same for a classifier.
MIN_AGREEMENT = 0.98
#: Largest mean absolute difference of a regression, relative to the spread of its predictions.
MAX_NORMALISED_ERROR = 0.05
PARITY_ROWS = 400


class EdgeError(Exception):
    """A refused edge export; ``code`` is one of the coded API errors."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params


def quantize(onnx_bytes: bytes, mode: str) -> bytes:
    """The model with its weights quantized (``dynamic_int8`` / ``dynamic_uint8``)."""
    if mode == "none":
        return onnx_bytes
    try:
        from onnxruntime.quantization import QuantType, quantize_dynamic
    except ImportError as exc:  # pragma: no cover - onnxruntime is a core dependency
        raise EdgeError("edge_quantization_unavailable", "onnxruntime quantization is not installed here") from exc
    weight = QuantType.QInt8 if mode == "dynamic_int8" else QuantType.QUInt8
    with tempfile.TemporaryDirectory(prefix="edge-") as tmp:
        src, dst = Path(tmp) / "in.onnx", Path(tmp) / "out.onnx"
        src.write_bytes(onnx_bytes)
        try:
            quantize_dynamic(str(src), str(dst), weight_type=weight)
        except Exception as exc:  # noqa: BLE001 - unsupported operators, shape inference failures
            raise EdgeError(
                "edge_quantization_failed",
                "this model cannot be quantized",
                detail=" ".join(str(exc).split())[:240],
            ) from exc
        return dst.read_bytes()


def parity(ctx: ExportContext, reference: bytes, candidate: bytes) -> dict[str, Any]:
    """Run both graphs on the run's rows and compare them."""
    import numpy as np
    import onnxruntime as ort
    from sklearn.base import is_classifier

    frame = getattr(ctx, "frame", None)
    if frame is None or len(frame) == 0:
        return {"rows": 0, "passed": True, "checked": False}
    names = [c["name"] for c in ctx.columns]
    frame = frame[[n for n in names if n in frame.columns]].head(PARITY_ROWS)
    if list(frame.columns) != names:
        return {"rows": 0, "passed": True, "checked": False}
    ref = ort.InferenceSession(reference, providers=["CPUExecutionProvider"])
    cand = ort.InferenceSession(candidate, providers=["CPUExecutionProvider"])
    a = ref.run(None, onnx_export.onnx_feed(ref, frame))
    b = cand.run(None, onnx_export.onnx_feed(cand, frame))
    pa, pb = np.asarray(a[0]).ravel(), np.asarray(b[0]).ravel()
    est = onnx_export._final_estimator(onnx_export._plain(ctx.pipeline)[0])  # noqa: SLF001
    out: dict[str, Any] = {"rows": int(len(frame)), "checked": True}
    if is_classifier(est):
        agreement = float(np.mean(pa.astype(str) == pb.astype(str)))
        out.update(task="classification", agreement=round(agreement, 5), passed=agreement >= MIN_AGREEMENT)
        if len(a) > 1 and len(b) > 1:
            try:
                out["max_probability_diff"] = float(
                    np.max(np.abs(np.asarray(a[1], dtype=np.float64) - np.asarray(b[1], dtype=np.float64)))
                )
            except (TypeError, ValueError):  # zipmap-style outputs
                pass
    else:
        fa, fb = pa.astype(np.float64), pb.astype(np.float64)
        spread = float(np.std(fa)) or float(np.max(np.abs(fa))) or 1.0
        err = float(np.mean(np.abs(fa - fb)) / spread)
        out.update(task="regression", normalised_error=round(err, 6), max_abs_diff=float(np.max(np.abs(fa - fb))))
        out["passed"] = err <= MAX_NORMALISED_ERROR
    return out


def to_ort_format(onnx_bytes: bytes) -> tuple[bytes | None, str | None]:
    """The ORT-format file for mobile builds, or ``(None, reason)``."""
    try:
        from onnxruntime.tools.convert_onnx_models_to_ort import OptimizationStyle, convert_onnx_models_to_ort
    except ImportError as exc:
        return None, f"not available: {type(exc).__name__}"
    with tempfile.TemporaryDirectory(prefix="edge-ort-") as tmp:
        src = Path(tmp) / "model.onnx"
        src.write_bytes(onnx_bytes)
        try:
            convert_onnx_models_to_ort(src, optimization_styles=[OptimizationStyle.Fixed])
        except Exception as exc:  # noqa: BLE001
            return None, " ".join(f"{type(exc).__name__}: {exc}".split())[:200]
        found = sorted(Path(tmp).glob("*.ort"))
        return (found[0].read_bytes() if found else None), (None if found else "no ORT file was produced")


def prepare(ctx: ExportContext, *, quantization: str = "dynamic_int8", accept_mismatch: bool = False) -> tuple[bytes, bytes, dict[str, Any]]:
    """``(reference_onnx, delivered_onnx, report)``; refuses a quantization that costs too much accuracy."""
    if quantization not in MODES:
        raise EdgeError("edge_quantization_invalid", "quantization must be none, dynamic_int8 or dynamic_uint8")
    reference = onnx_export.render(ctx)  # may raise OnnxNotSupportedError (coded 422 upstream)
    delivered = quantize(reference, quantization)
    report: dict[str, Any] = {
        "quantization": quantization,
        "size_before": len(reference),
        "size_after": len(delivered),
        "ratio": round(len(delivered) / max(1, len(reference)), 4),
        "effect": "none" if quantization == "none" or delivered == reference else "quantized",
    }
    if report["effect"] == "quantized" and report["size_after"] >= report["size_before"] * 0.999:
        report["effect"] = "none"  # nothing in the graph could be quantized
    if report["effect"] == "quantized":
        report["parity"] = parity(ctx, reference, delivered)
        if not report["parity"]["passed"] and not accept_mismatch:
            raise EdgeError(
                "edge_quantization_mismatch",
                "the quantized model disagrees with the original on too many rows",
                detail=json.dumps(report["parity"]),
                parity=report["parity"],
            )
    else:
        delivered = reference
        report["size_after"] = report["size_before"]
        report["ratio"] = 1.0
    return reference, delivered, report


_RUN_EDGE = '''"""Score rows with the edge model. Needs only onnxruntime and numpy.

    python run_edge.py sample.json
"""

import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "edge_manifest.json").read_text(encoding="utf-8"))
MODEL = HERE / MANIFEST["model_file"]
session = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def _feed(rows):
    feed = {}
    for inp, col in zip(session.get_inputs(), MANIFEST["columns"], strict=True):
        values = [row.get(col["name"]) for row in rows]
        if "string" in inp.type:
            arr = np.array(["" if v is None else str(v) for v in values], dtype=object)
        else:
            arr = np.array([np.nan if v is None else float(v) for v in values], dtype=np.float64)
        feed[inp.name] = arr.reshape(-1, 1)
    return feed


def predict(rows):
    """``rows``: a list of dicts with the columns of edge_manifest.json. Returns the model outputs."""
    outputs = session.run(None, _feed(rows))
    result = {"predictions": np.asarray(outputs[0]).ravel().tolist()}
    if len(outputs) > 1:
        try:
            result["probabilities"] = np.asarray(outputs[1], dtype=np.float64).tolist()
        except (TypeError, ValueError):
            pass
    return result


if __name__ == "__main__":
    rows = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if len(sys.argv) > 1 else []
    print(json.dumps(predict(rows), indent=2))
'''


def build(
    ctx: ExportContext, *, quantization: str = "dynamic_int8", ort_format: bool = False, accept_mismatch: bool = False
) -> tuple[bytes, dict[str, Any]]:
    """The edge bundle (zip bytes) and its report."""
    _reference, delivered, report = prepare(ctx, quantization=quantization, accept_mismatch=accept_mismatch)
    files: dict[str, bytes] = {"model.onnx": delivered}
    model_file = "model.onnx"
    if ort_format:
        ort_bytes, reason = to_ort_format(delivered)
        report["ort_format"] = {"included": ort_bytes is not None, "reason": reason}
        if ort_bytes is not None:
            files["model.ort"] = ort_bytes
    manifest = {
        "format_version": 1,
        "model_id": ctx.model_id,
        "task": ctx.task,
        "target": ctx.target,
        "columns": ctx.columns,
        "model_file": model_file,
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        "quantization": report,
        "runtime": {"onnxruntime": ">=1.19", "numpy": ">=1.26"},
        "created_at": datetime.now(UTC).isoformat(),
    }
    readme = (
        f"# Edge bundle: {ctx.model_id}\n\n"
        "Runs with `onnxruntime` and `numpy` only (no scikit-learn, no pandas).\n\n"
        "```\npip install -r requirements.txt\npython run_edge.py sample.json\n```\n\n"
        f"Quantization: `{report['quantization']}` (size {report['size_before']} -> {report['size_after']} bytes"
        + (
            f"; label agreement {report['parity'].get('agreement')}" if report.get("parity", {}).get("agreement") is not None else ""
        )
        + ").\n`edge_manifest.json` lists the input columns in the order the model takes them and the SHA-256 of each file.\n"
        + (
            "`model.ort` is the ORT-format file for mobile builds of onnxruntime.\n" if "model.ort" in files else ""
        )
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        zf.writestr("edge_manifest.json", json.dumps(manifest, indent=2, default=str) + "\n")
        zf.writestr("edge_report.json", json.dumps(report, indent=2, default=str) + "\n")
        zf.writestr("run_edge.py", _RUN_EDGE)
        zf.writestr("requirements.txt", "onnxruntime>=1.19\nnumpy>=1.26\n")
        zf.writestr("sample.json", json.dumps([ctx.sample_row], indent=2, default=str) + "\n")
        zf.writestr("README.md", readme)
    return buf.getvalue(), report


__all__ = ["MODES", "EdgeError", "OnnxNotSupportedError", "build", "parity", "prepare", "quantize"]
