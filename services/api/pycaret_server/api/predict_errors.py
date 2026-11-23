"""Coded 422s for rows that do not match a deployed model's input schema.

``serving`` (and the engine's ``AutoImputer`` inside new artifacts) raise
:class:`~pycaret.core.errors.PredictSchemaError`; the prediction routes turn
it into an :class:`~pycaret_server.errors.ApiError` here, one literal code per
case so ``tests/test_error_codes.py`` can check every code has an English and
Spanish string. Batch jobs store the same ``code`` / ``params`` on the failed
row (``error_details``) so the web app translates both from one catalogue.
"""

from __future__ import annotations

from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError


def _joined(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return "" if value is None else str(value)


def predict_schema_params(exc: Any) -> dict[str, str]:
    """The string params of a ``PredictSchemaError`` (lists joined with ``", "``)."""
    return {k: _joined(v) for k, v in (getattr(exc, "params", None) or {}).items()}


def predict_schema_api_error(exc: Any) -> ApiError:
    """The 422 :class:`ApiError` for a ``PredictSchemaError``."""
    p = predict_schema_params(exc)
    code = getattr(exc, "code", "")
    unprocessable = status.HTTP_422_UNPROCESSABLE_CONTENT
    if code == "predict_missing_columns":
        columns, expected = p.get("columns", ""), p.get("expected", "")
        return ApiError(
            unprocessable,
            "predict_missing_columns",
            f"the input is missing columns the model was trained on: {columns}",
            columns=columns,
            expected=expected,
        )
    if code == "predict_column_not_numeric":
        column, value = p.get("column", ""), p.get("value", "")
        return ApiError(
            unprocessable,
            "predict_column_not_numeric",
            f"column {column} must be numeric, but it has the value {value}",
            column=column,
            value=value,
        )
    if code == "predict_missing_values":
        columns = p.get("columns", "")
        return ApiError(
            unprocessable,
            "predict_missing_values",
            f"the input has missing values in {columns}; this model was trained before "
            "missing values were filled automatically, so fill them in or retrain it",
            columns=columns,
        )
    if code == "predict_invalid_value":
        value = p.get("value", "")
        return ApiError(
            unprocessable,
            "predict_invalid_value",
            f"the input has the value {value} where the model expects a number",
            value=value,
        )
    message = str(exc)
    return ApiError(
        unprocessable,
        "predict_input_invalid",
        f"the input is not valid: {message}",
        message=message,
    )
