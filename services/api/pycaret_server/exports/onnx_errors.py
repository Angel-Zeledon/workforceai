"""The error ONNX export raises when a pipeline cannot be represented.

Kept in its own module so the graph compiler and the route layer share it
without importing each other. The error carries a stable ``code`` and the
``params`` its English and Spanish strings interpolate (see
``apps/web/src/i18n/locales/*/errors.json``); the route forwards both through
``pycaret_server.errors.from_exception``.
"""

from __future__ import annotations

from typing import Any


class OnnxNotSupportedError(Exception):
    """Raised when the trial's model family or pipeline can't be converted.

    Parameters
    ----------
    message : str
        English text, also the HTTP ``detail``.
    code : str
        Machine code (``onnx_step_unsupported`` ...), a literal at every raise site.
    **params
        Values the localised strings interpolate; always JSON-able.
    """

    def __init__(self, message: str, *, code: str = "invalid_request", **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = dict(params)


def refuse_step(step: str, detail: str) -> OnnxNotSupportedError:
    """The pipeline has a step ONNX cannot reproduce exactly."""
    return OnnxNotSupportedError(
        f"ONNX cannot represent the step {step!r} ({detail}). "
        "Download the model as a Python file or use the API instead.",
        code="onnx_step_unsupported",
        step=step,
        detail=detail,
    )


def refuse_model(model: str, detail: str) -> OnnxNotSupportedError:
    """The final estimator has no ONNX converter."""
    return OnnxNotSupportedError(
        f"ONNX cannot represent the model {model!r} ({detail}). "
        "Download the model as a Python file or use the API instead.",
        code="onnx_model_unsupported",
        model=model,
        detail=detail,
    )


def refuse_task(task: str) -> OnnxNotSupportedError:
    """Only classification and regression models export to ONNX."""
    return OnnxNotSupportedError(
        f"ONNX export covers classification and regression models, not {task!r}. "
        "Download the model as a Python file or use the API instead.",
        code="onnx_task_unsupported",
        task=task,
    )


def refuse_schema() -> OnnxNotSupportedError:
    """The input columns of the trial could not be resolved."""
    return OnnxNotSupportedError(
        "The input columns of this model could not be resolved, so no ONNX inputs can be built. "
        "Download the model as a Python file or use the API instead.",
        code="onnx_schema_unavailable",
    )


def refuse_unverified(detail: str) -> OnnxNotSupportedError:
    """The converted graph did not reproduce the pipeline on real rows."""
    return OnnxNotSupportedError(
        "The converted ONNX model did not reproduce this pipeline's predictions on the training "
        "rows, so it was not exported. Download the model as a Python file or use the API instead.",
        code="onnx_not_verified",
        detail=detail,
    )


def refuse_dependency() -> OnnxNotSupportedError:
    """The optional ``export`` extra is not installed."""
    return OnnxNotSupportedError(
        "ONNX export needs the optional export dependencies "
        "(install with `pip install 'pycaret-server[export]'`).",
        code="onnx_dependency_missing",
    )
