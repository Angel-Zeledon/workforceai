"""Missing-value imputation step."""

from __future__ import annotations

from typing import Any

from sklearn.impute import SimpleImputer

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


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
        return SimpleImputer(**kwargs)
