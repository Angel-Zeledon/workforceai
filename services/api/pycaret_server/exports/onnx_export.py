"""Best-effort ONNX export for a fitted trial pipeline.

``skl2onnx`` (+ ``onnx`` for post-conversion validation) are new, optional
dependencies (``pycaret-server[export]``), lazy-imported here only — never
at module import time, per this repo's convention for optional heavy deps.
Neither package is on ``docs/revamp/KILL_LIST.md``.

ONNX conversion is inherently best-effort: ``skl2onnx`` only understands
plain scikit-learn estimators/transformers. Gradient-boosting libraries
(XGBoost / LightGBM / CatBoost) and non-sklearn task families (PyOD anomaly
models, sktime forecasters) need separate, model-family-specific converter
packages this sub-project does not add. Rather than let those calls fail
with an opaque internal ``skl2onnx`` traceback, known-incompatible families
are detected up front by the final estimator's module path and reported
with :class:`OnnxNotSupportedError` — the route layer turns that into a
clean HTTP 422 instead of a 500.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pycaret_server.exports.common import ExportContext


class OnnxNotSupportedError(Exception):
    """Raised when the trial's model family/pipeline can't be converted."""


# Module-path prefixes known to need a converter package skl2onnx alone
# doesn't provide. Mapped to a short, actionable hint for the error message.
_KNOWN_INCOMPATIBLE: dict[str, str] = {
    "xgboost": "XGBoost models need the `onnxmltools` converter package, not installed here",
    "lightgbm": "LightGBM models need the `onnxmltools` converter package, not installed here",
    "catboost": "CatBoost models ship their own ONNX exporter "
    "(`model.save_model(path, format='onnx')`) rather than going through skl2onnx",
    "pyod": "PyOD anomaly-detection models are not supported by any ONNX converter",
    "sktime": "sktime time-series models are not supported by any ONNX converter",
}


def _final_estimator(model: Any) -> Any:
    """Return the terminal estimator of a fitted sklearn ``Pipeline`` (or
    ``model`` itself if it isn't wrapped in one)."""
    if hasattr(model, "steps") and model.steps:
        return model.steps[-1][1]
    return model


def _without_auto_impute(model: Any) -> Any:
    """``model`` without the engine's automatic stages that skl2onnx cannot convert.

    Drops the ``AutoImputer`` guards and ``BoolToInt`` (ONNX inputs are float
    tensors already), and ``AutoFeaturePrep`` when it only passes numeric
    columns through. The ONNX graph then expects complete, already imputed
    rows: it has no imputer, and onnxruntime does not raise on NaN. An
    ``AutoFeaturePrep`` that encodes categories or dates stays in, and the
    conversion fails with skl2onnx's own reason.
    """
    steps = getattr(model, "steps", None)
    if not steps:
        return model
    from pycaret.core.label_pipeline import without_labels

    # The converter only knows the plain Pipeline (the graph predicts codes).
    model = without_labels(model)
    from pycaret.steps.auto_impute import AutoImputer
    from pycaret.steps.autoprep import AutoFeaturePrep, BoolToInt
    from sklearn.pipeline import Pipeline

    def removable(step: Any) -> bool:
        if isinstance(step, (AutoImputer, BoolToInt)):
            return True
        plan = getattr(step, "_plan", None)
        return (
            isinstance(step, AutoFeaturePrep)
            and plan is not None
            and all(action == "keep" for _c, action, _i in plan)
        )

    kept = [(n, s) for n, s in steps if not removable(s)]
    return model if len(kept) == len(steps) else Pipeline(kept)


def _check_known_incompatible(model: Any) -> None:
    est = _final_estimator(model)
    module = type(est).__module__.split(".")[0]
    if module in _KNOWN_INCOMPATIBLE:
        raise OnnxNotSupportedError(
            f"not convertible: {type(est).__name__} ({module}) — {_KNOWN_INCOMPATIBLE[module]}"
        )


def render(ctx: ExportContext) -> bytes:
    """Convert ``ctx.pipeline`` to ONNX bytes, or raise
    :class:`OnnxNotSupportedError`."""
    _check_known_incompatible(ctx.pipeline)

    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType, StringTensorType
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise OnnxNotSupportedError(
            "ONNX export requires the optional `skl2onnx` dependency "
            "(install with `pip install 'pycaret-server[export]'`)"
        ) from exc

    if not ctx.columns:
        raise OnnxNotSupportedError(
            "not convertible: could not resolve the trial's input feature "
            "schema (holdout dataset unavailable), so no ONNX input tensors "
            "could be constructed"
        )

    numeric_dtype_prefixes = ("int", "float", "bool", "uint")
    initial_types = []
    for col in ctx.columns:
        dtype = col["dtype"].lower()
        tensor_type = (
            FloatTensorType([None, 1])
            if dtype.startswith(numeric_dtype_prefixes)
            else StringTensorType([None, 1])
        )
        initial_types.append((col["name"], tensor_type))

    pipeline = _without_auto_impute(ctx.pipeline)
    est = _final_estimator(pipeline)
    options = {id(est): {"zipmap": False}} if hasattr(est, "predict_proba") else None

    try:
        onnx_model = convert_sklearn(
            pipeline,
            initial_types=initial_types,
            options=options,
        )
    except Exception as exc:  # noqa: BLE001 — genuinely best-effort; report, don't crash
        raise OnnxNotSupportedError(f"not convertible: {exc}") from exc

    try:
        import onnx

        onnx.checker.check_model(onnx_model)
    except Exception as exc:  # noqa: BLE001
        raise OnnxNotSupportedError(f"conversion produced an invalid ONNX model: {exc}") from exc

    return onnx_model.SerializeToString()
