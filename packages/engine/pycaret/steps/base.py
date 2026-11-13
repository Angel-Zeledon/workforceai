"""Step registry — the extension point for the Pipeline Studio catalog.

Registering a new transform type is: subclass ``TransformStep``, apply
``@register_step``. No other file needs to change — ``list_steps()``
(``pycaret/api/describe.py``) and the compiler
(``pycaret/steps/compiler.py``) both read off ``STEP_REGISTRY``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from pycaret.api.cards import ParameterCard, StepCard

STEP_REGISTRY: dict[str, type[TransformStep]] = {}


class TransformStep(ABC):
    """Base class for one Pipeline Studio transform-step type.

    Subclasses are never instantiated by user code — they're a bundle
    of class-level metadata + a ``build()`` factory. The compiler calls
    ``build(params)`` to get a real sklearn-compatible transformer (or
    the strings ``"passthrough"`` / ``"drop"``), which it then wraps in
    a ``ColumnTransformer`` scoped to the step's selected columns.
    """

    id: ClassVar[str]
    name: ClassVar[str]
    category: ClassVar[str]
    description: ClassVar[str] = ""
    applicable_dtypes: ClassVar[list[str]] = ["any"]
    changes_columns: ClassVar[bool] = False

    @classmethod
    @abstractmethod
    def param_schema(cls) -> list[ParameterCard]:
        """Describe this step's configurable parameters."""

    @classmethod
    @abstractmethod
    def build(cls, params: dict[str, Any]) -> Any:
        """Return a fit-able sklearn-compatible transformer for ``params``,
        or the sklearn shorthand strings ``"passthrough"`` / ``"drop"``."""

    @classmethod
    def to_card(cls) -> StepCard:
        from pycaret.steps.time_series import time_series_scopes

        return StepCard(
            id=cls.id,
            name=cls.name,
            category=cls.category,
            description=cls.description,
            applicable_dtypes=list(cls.applicable_dtypes),
            param_schema=cls.param_schema(),
            changes_columns=cls.changes_columns,
            time_series_scopes=time_series_scopes(cls.id, cls.category),
        )


def register_step(step_cls: type[TransformStep]) -> type[TransformStep]:
    """Class decorator: registers ``step_cls`` under ``step_cls.id``."""
    if step_cls.id in STEP_REGISTRY:
        raise ValueError(f"step id {step_cls.id!r} already registered")
    STEP_REGISTRY[step_cls.id] = step_cls
    return step_cls


def get_step(step_id: str) -> type[TransformStep]:
    """Look up a registered step class by id. Raises ``KeyError`` if unknown."""
    try:
        return STEP_REGISTRY[step_id]
    except KeyError:
        raise KeyError(
            f"unknown step type {step_id!r}; registered types: {sorted(STEP_REGISTRY)}"
        ) from None
