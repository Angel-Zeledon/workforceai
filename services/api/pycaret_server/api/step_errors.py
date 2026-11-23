"""Turn the engine's coded :class:`StepValidationError` into an :class:`ApiError`.

One place maps each step-validation code to its literal ``ApiError`` so the
error-code scan (``tests/test_error_codes.py``) sees every code and its params,
and so the HTTP routes, the ``/validate`` endpoint and the trial worker report
the same code with the same params.
"""

from __future__ import annotations

from typing import Any

from fastapi import status
from pycaret.steps.compiler import StepValidationError

from pycaret_server.errors import ApiError

_UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_ENTITY


def _scalar(value: Any) -> Any:
    """A value the web can interpolate into a sentence."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def step_api_error(e: StepValidationError) -> ApiError:  # noqa: C901
    """The coded 422 for ``e`` (a generic step message when ``e`` has no code)."""
    p = e.params
    sid = e.step_id
    code = e.code
    if code == "step_invalid_shape":
        return ApiError(_UNPROCESSABLE, "step_invalid_shape", e.message, position=p.get("position"))
    if code == "step_missing_id":
        return ApiError(_UNPROCESSABLE, "step_missing_id", e.message, position=p.get("position"))
    if code == "step_missing_type":
        return ApiError(_UNPROCESSABLE, "step_missing_type", e.message, step_id=sid)
    if code == "step_duplicate_id":
        return ApiError(_UNPROCESSABLE, "step_duplicate_id", e.message, step_id=sid)
    if code == "step_unknown_type":
        return ApiError(
            _UNPROCESSABLE,
            "step_unknown_type",
            e.message,
            step_id=sid,
            step_type=p.get("step_type"),
        )
    if code == "step_columns_invalid":
        return ApiError(
            _UNPROCESSABLE,
            "step_columns_invalid",
            e.message,
            step_id=sid,
            step_type=p.get("step_type"),
        )
    if code == "step_params_invalid":
        return ApiError(
            _UNPROCESSABLE,
            "step_params_invalid",
            e.message,
            step_id=sid,
            step_type=p.get("step_type"),
        )
    if code == "step_param_type":
        return ApiError(
            _UNPROCESSABLE,
            "step_param_type",
            e.message,
            step_id=sid,
            step_type=p.get("step_type"),
            field=p.get("field"),
            value=_scalar(p.get("value")),
            expected=p.get("expected"),
        )
    if code == "step_param_out_of_range":
        return ApiError(
            _UNPROCESSABLE,
            "step_param_out_of_range",
            e.message,
            step_id=sid,
            step_type=p.get("step_type"),
            field=p.get("field"),
            value=_scalar(p.get("value")),
            allowed=p.get("allowed"),
        )
    if code == "step_param_choice":
        return ApiError(
            _UNPROCESSABLE,
            "step_param_choice",
            e.message,
            step_id=sid,
            step_type=p.get("step_type"),
            field=p.get("field"),
            value=_scalar(p.get("value")),
            allowed=p.get("allowed"),
        )
    if code == "step_components_exceed_columns":
        return ApiError(
            _UNPROCESSABLE,
            "step_components_exceed_columns",
            e.message,
            step_id=sid,
            n_components=p.get("n_components"),
            n_columns=p.get("n_columns"),
        )
    if code == "step_text_needs_one_column":
        return ApiError(
            _UNPROCESSABLE,
            "step_text_needs_one_column",
            e.message,
            step_id=sid,
            count=p.get("count"),
        )
    if code == "step_rename_collision":
        return ApiError(
            _UNPROCESSABLE, "step_rename_collision", e.message, step_id=sid, name=p.get("name")
        )
    if code == "step_text_empty_vocabulary":
        return ApiError(_UNPROCESSABLE, "step_text_empty_vocabulary", e.message, step_id=sid)
    if code == "step_svd_vocabulary_too_small":
        return ApiError(
            _UNPROCESSABLE,
            "step_svd_vocabulary_too_small",
            e.message,
            step_id=sid,
            n_components=p.get("n_components"),
        )
    return ApiError(
        _UNPROCESSABLE,
        "step_step_id_message",
        f"step {sid}: {e.message}",
        step_id=sid,
        message_=e.message,
    )


def runtime_step_error(exc: Exception) -> Exception:
    """A coded error for a data-dependent step failure sklearn reports as ValueError."""
    if not isinstance(exc, ValueError):
        return exc
    text = str(exc)
    if "No feature in X meets the variance threshold" in text:
        return ApiError(
            _UNPROCESSABLE,
            "step_variance_removed_all",
            "the low-variance step would remove every selected column",
        )
    if "Box-Cox transformation can only be applied to strictly positive" in text:
        return ApiError(
            _UNPROCESSABLE,
            "step_boxcox_needs_positive",
            "Box-Cox needs strictly positive values",
        )
    if "cannot be cast to the input data" in text:
        return ApiError(
            _UNPROCESSABLE,
            "step_fill_value_type",
            "the constant fill value does not fit the column's type",
        )
    if "Cannot convert non-finite values" in text:
        return ApiError(
            _UNPROCESSABLE,
            "step_cast_needs_complete_values",
            "cannot cast to a whole number while the column has missing values",
        )
    return exc
