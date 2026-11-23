"""Missing-value imputation step."""

from __future__ import annotations

import math
from typing import Any

import pandas as pd
from sklearn.impute import SimpleImputer

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step
from pycaret.steps.validation import StepValidationError


def _numeric_flags(X: Any) -> list[tuple[bool, bool]]:
    """Per column of ``X``: ``(is_numeric, is_integer)`` (booleans count as text)."""
    if isinstance(X, pd.DataFrame):
        out = []
        for dt in X.dtypes:
            num = pd.api.types.is_numeric_dtype(dt) and not pd.api.types.is_bool_dtype(dt)
            out.append((num, num and pd.api.types.is_integer_dtype(dt)))
        return out
    kind = getattr(getattr(X, "dtype", None), "kind", "O")
    n = X.shape[1] if getattr(X, "ndim", 1) == 2 else 1
    return [(kind in "iuf", kind in "iu")] * n


class ConstantTypedImputer(SimpleImputer):
    """``SimpleImputer`` whose constant ``fill_value`` follows each column's dtype.

    The step takes the fill as text (it comes from a text field), so ``-1`` on a
    float column would reach sklearn as the string ``'-1'`` and fail to cast. At
    fit:

    - all-numeric selection: the fill is parsed to a number (a coded
      ``step_fill_value_type`` error when it is not one);
    - text-only selection: the fill is its text form (a number becomes text);
    - mixed selection: text columns get the text form and numeric columns the
      parsed number; when the fill is not a number the numeric columns keep the
      text fill, exactly as before, so older saved specs still train.

    Other strategies are untouched.
    """

    def fit(self, X: Any, y: Any = None) -> ConstantTypedImputer:
        if self.strategy != "constant" or self.fill_value is None:
            return super().fit(X, y)
        flags = _numeric_flags(X)
        original = self.fill_value
        numeric = [i for i, (num, _) in enumerate(flags) if num]
        if len(numeric) == len(flags):
            self.fill_value = self._parse(original, all(i for _, i in flags))
            try:
                return super().fit(X, y)
            finally:
                self.fill_value = original
        text_fill = original if isinstance(original, str) else str(original)
        self.fill_value = text_fill
        try:
            super().fit(X, y)
        finally:
            self.fill_value = original
        if numeric:
            try:
                for i in numeric:
                    self.statistics_[i] = self._parse(original, flags[i][1])
            except StepValidationError:
                pass  # not a number: numeric columns keep the text fill (pre-change)
        return self

    @staticmethod
    def _parse(value: Any, integer: bool) -> int | float:
        try:
            num = float(value.strip() if isinstance(value, str) else value)
            if not math.isfinite(num):
                raise ValueError(value)
        except (TypeError, ValueError):
            raise StepValidationError(
                "",
                f"the constant fill value {value!r} is not a number but the column is numeric",
                code="step_fill_value_type",
                fill_value=value,
            ) from None
        return int(num) if integer and num.is_integer() else num


@register_step
class ImputationStep(TransformStep):
    id = "imputation"
    name = "Imputation"
    category = "imputation"
    description = "Fills missing values using the selected strategy."
    applicable_dtypes = ["numeric", "categorical"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="strategy",
                kind=ParameterKind.ENUM,
                default="mean",
                choices=["mean", "median", "most_frequent", "constant"],
                description="Imputation strategy (sklearn SimpleImputer).",
                required=True,
            ),
            ParameterCard(
                name="fill_value",
                kind=ParameterKind.STRING,
                default=None,
                description="Value used when strategy='constant'.",
            ),
        ]

    @classmethod
    def accepted_dtypes_for(cls, params: dict[str, Any]) -> frozenset[str] | None:
        # mean / median need numbers; most_frequent / constant take strings too.
        if params.get("strategy", "mean") in ("mean", "median"):
            return frozenset({"numeric", "boolean"})
        return frozenset({"numeric", "boolean", "categorical", "text"})

    @classmethod
    def build(cls, params: dict[str, Any]) -> SimpleImputer:
        strategy = params.get("strategy", "mean")
        fill_value = params.get("fill_value")
        kwargs: dict[str, Any] = {"strategy": strategy}
        if strategy == "constant":
            kwargs["fill_value"] = fill_value
        return ConstantTypedImputer(**kwargs)
