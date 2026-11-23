"""Code the data-dependent step failures sklearn reports as a bare ``ValueError``.

The result is a :class:`StepValidationError` carrying a ``code``, so the trial
worker stores it through the same mechanism as every other coded engine error
(``errors.coded_params``) and the web shows it in the user's language.
"""

from __future__ import annotations

from pycaret.steps.compiler import StepValidationError


def coded_step_failure(exc: BaseException) -> BaseException:
    """``exc`` as a coded :class:`StepValidationError` when it is a known step failure."""
    if not isinstance(exc, ValueError):
        return exc
    text = str(exc)
    if "No feature in X meets the variance threshold" in text:
        return StepValidationError(
            "",
            "the low-variance step would remove every selected column",
            code="step_variance_removed_all",
        )
    if "Box-Cox transformation can only be applied to strictly positive" in text:
        return StepValidationError(
            "", "Box-Cox needs strictly positive values", code="step_boxcox_needs_positive"
        )
    if "cannot be cast to the input data" in text:
        return StepValidationError(
            "",
            "the constant fill value does not fit the column's type",
            code="step_fill_value_type",
        )
    if "Cannot convert non-finite values" in text:
        return StepValidationError(
            "",
            "cannot cast to a whole number while the column has missing values",
            code="step_cast_needs_complete_values",
        )
    return exc
