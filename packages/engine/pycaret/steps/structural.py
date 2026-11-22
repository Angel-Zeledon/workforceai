"""Structural transform steps: drop / rename / change dtype."""

from __future__ import annotations

from typing import Any

from sklearn.base import BaseEstimator, TransformerMixin

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import InputNamesMixin, TransformStep, register_step


@register_step
class DropColumnsStep(TransformStep):
    id = "drop_columns"
    name = "Drop columns"
    category = "structural"
    description = "Removes the selected columns entirely."
    applicable_dtypes = ["any"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return []

    @classmethod
    def build(cls, params: dict[str, Any]) -> str:
        return "drop"


class _RenameColumnsTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(self, mapping: dict[str, str]) -> None:
        self.mapping = mapping

    def fit(self, X, y=None):  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X):  # noqa: N803
        return X.rename(columns=self.mapping)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return [self.mapping.get(c, c) for c in self._input_names(input_features)]


@register_step
class RenameColumnsStep(TransformStep):
    id = "rename_columns"
    name = "Rename columns"
    category = "structural"
    description = "Renames the selected columns per an old->new mapping."
    applicable_dtypes = ["any"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="mapping",
                kind=ParameterKind.UNKNOWN,
                default={},
                description="Old name -> new name mapping.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _RenameColumnsTransformer:
        return _RenameColumnsTransformer(mapping=dict(params.get("mapping") or {}))


class _ChangeDtypeTransformer(InputNamesMixin, BaseEstimator, TransformerMixin):
    def __init__(self, dtype: str) -> None:
        self.dtype = dtype

    def fit(self, X, y=None):  # noqa: N803
        self._remember_input_names(X)
        return self

    def transform(self, X):  # noqa: N803
        return X.astype(self.dtype)

    def get_feature_names_out(self, input_features=None) -> list[str]:
        return self._input_names(input_features)


@register_step
class ChangeDtypeStep(TransformStep):
    id = "change_dtype"
    name = "Change data type"
    category = "structural"
    description = "Casts the selected columns to a target dtype."
    applicable_dtypes = ["any"]
    changes_columns = False

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="dtype",
                kind=ParameterKind.ENUM,
                default="str",
                choices=["str", "float", "int", "category", "bool"],
                description="Target pandas/numpy dtype name.",
                required=True,
            )
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> _ChangeDtypeTransformer:
        return _ChangeDtypeTransformer(dtype=str(params.get("dtype", "str")))
