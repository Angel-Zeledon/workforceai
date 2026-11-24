"""Code the data-dependent step failures sklearn reports as a bare ``ValueError``.

The result is a :class:`StepValidationError` carrying a ``code``, so the trial
worker stores it through the same mechanism as every other coded engine error
(``errors.coded_params``) and the web shows it in the user's language.
"""

from __future__ import annotations

import re

from pycaret.steps.compiler import StepValidationError


def coded_step_failure(exc: BaseException) -> BaseException:
    """``exc`` as a coded :class:`StepValidationError` when it is a known step failure."""
    if not isinstance(exc, ValueError):
        return exc
    text = str(exc)
    m = re.search(r"n_components=(\d+) must be (strictly less than|between \d+ and) .*?(\d+)", text)
    if m:
        return StepValidationError(
            "",
            f"the step keeps {m[1]} components but the data only allows {m[3]}",
            code="step_components_exceed_data",
            components=int(m[1]),
            allowed=int(m[3]),
        )
    m = re.search(
        r"(?:could not convert string to float|invalid literal for int\(\) with base 10): (.*)$",
        text.splitlines()[0] if text else "",
    )
    if m:
        value = m[1].strip().strip("'\"")[:60]
        return StepValidationError(
            "",
            f"a step needs numbers but the column has the value {value!r}",
            code="step_value_not_numeric",
            value=value,
        )
    if "contains infinity or a value too large" in text or "Input contains infinity" in text:
        return StepValidationError(
            "",
            "a step produced or received values too large to work with",
            code="step_values_too_large",
        )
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
