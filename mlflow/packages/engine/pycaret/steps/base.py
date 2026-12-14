"""Step registry — the extension point for the Pipeline Studio catalog.

Registering a new transform type is: subclass ``TransformStep``, apply
``@register_step``. No other file needs to change — ``list_steps()``
(``pycaret/api/describe.py``) and the compiler
(``pycaret/steps/compiler.py``) both read off ``STEP_REGISTRY``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

import numpy as np
from sklearn.utils.validation import check_is_fitted

from pycaret.api.cards import ParameterCard, StepCard

STEP_REGISTRY: dict[str, type[TransformStep]] = {}

#: Retired step ids that stored pipeline specs, run snapshots and exported
#: code may still reference, mapped to the id that replaced them. Resolved by
#: :func:`get_step` and :func:`canonical_step_type`; never listed in the
#: catalogue. Entries are permanent: removing one breaks every saved spec that
#: still uses the old id.
STEP_ALIASES: dict[str, str] = {
    # Studio v2 Task 33: "embeddings" computed TF-IDF + TruncatedSVD (latent
    # semantic analysis), not a learned embedding. Renamed to say so.
    "embeddings": "svd_text_features",
}


class MissingStepExtraError(ModuleNotFoundError):
    """Raised when a step needs an optional ``pycaret[<extra>]`` that is not
    installed. A ``ModuleNotFoundError`` so existing ``except ImportError``
    handlers keep working."""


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
    #: Learns from the target, so it cannot run where there is none
    #: (clustering, anomaly detection).
    requires_target: ClassVar[bool] = False
    #: Name of the optional ``pycaret[<extra>]`` this step needs, or ``None``.
    requires_extra: ClassVar[str | None] = None
    #: Reads missing values itself (a missing-value indicator), so the input
    #: guard must not fill the step's columns before it runs.
    needs_raw_missing: ClassVar[bool] = False

    @classmethod
    def added_columns(cls, columns: list[str], params: dict[str, Any]) -> list[str] | None:
        """Names of the columns the step adds, for ``simulate_schema``.

        ``None`` (the default) means the step adds none or cannot say. A step
        with ``changes_columns`` removes its inputs and adds these; one
        without keeps its inputs and adds these after them.
        """
        return None

    @classmethod
    def is_available(cls) -> bool:
        """Whether this step can be built in the current environment.

        Steps with an optional dependency override this with a cheap check
        (e.g. ``importlib.util.find_spec``) that does not import the
        dependency itself.
        """
        return True

    @classmethod
    def missing_extra_message(cls) -> str:
        """Human-readable explanation of why this step is unavailable."""
        extra = cls.requires_extra or "?"
        return (
            f"step type {cls.id!r} needs the optional {extra!r} extra, which is not "
            f"installed. Install it with: pip install 'pycaret[{extra}]'"
        )

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        """Return a message if ``params`` are invalid for this step, else ``None``.

        Called by ``simulate_schema`` so the problem shows up at validation
        time. The default accepts anything.
        """
        return None

    @classmethod
    def accepted_dtypes_for(cls, params: dict[str, Any]) -> frozenset[str] | None:
        """Column kinds this step can actually run on with ``params`` (``None`` = any).

        Looser than ``applicable_dtypes`` (what the catalogue recommends): a
        numeric step also takes boolean columns (the compiler casts them to
        integers first) and an encoder also takes numeric ones. A column of
        any other kind is refused at validation time and skipped by the
        compiler instead of reaching the estimator and crashing.
        """
        applicable = set(cls.applicable_dtypes)
        if not applicable or "any" in applicable:
            return None
        if "numeric" in applicable:
            applicable.add("boolean")
        if "categorical" in applicable:
            applicable.update({"text", "boolean", "numeric"})
        return frozenset(applicable)

    @classmethod
    def require_available(cls) -> None:
        """Raise :class:`MissingStepExtraError` if this step is unavailable."""
        if not cls.is_available():
            raise MissingStepExtraError(cls.missing_extra_message())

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
            accepted_dtypes=_accepted_list(cls),
            param_schema=cls.param_schema(),
            changes_columns=cls.changes_columns,
            time_series_scopes=time_series_scopes(cls.id, cls.category),
            requires_extra=cls.requires_extra,
            available=cls.is_available(),
        )


def _accepted_list(step_cls: type[TransformStep]) -> list[str]:
    accepted = step_cls.accepted_dtypes_for({})
    return ["any"] if accepted is None else sorted(accepted)


class InputNamesMixin:
    """Remembers the column names a custom step transformer was fitted on.

    The compiler runs every step under ``set_output(transform="pandas")``,
    and sklearn names a transformer's output by calling
    ``get_feature_names_out()`` with *no* arguments. A transformer that can
    only name its output from ``input_features`` answers ``[]`` there and the
    whole fit fails with ``Length mismatch: Expected axis has N elements,
    new values have 0 elements``. Call :meth:`_remember_input_names` in
    ``fit`` and build ``get_feature_names_out`` on :meth:`_input_names`.
    """

    def _remember_input_names(self, X: Any) -> None:  # noqa: N803
        if hasattr(X, "columns"):
            names = list(X.columns)
        else:
            shape = np.shape(X)
            names = [f"x{i}" for i in range(shape[1] if len(shape) > 1 else 1)]
        self.feature_names_in_ = np.asarray(names, dtype=object)
        self.n_features_in_ = len(names)

    def _input_names(self, input_features: Any = None) -> list[Any]:
        if input_features is not None:
            return list(input_features)
        check_is_fitted(self, "feature_names_in_")
        return list(self.feature_names_in_)


def register_step(step_cls: type[TransformStep]) -> type[TransformStep]:
    """Class decorator: registers ``step_cls`` under ``step_cls.id``."""
    if step_cls.id in STEP_REGISTRY:
        raise ValueError(f"step id {step_cls.id!r} already registered")
    if step_cls.id in STEP_ALIASES:
        raise ValueError(f"step id {step_cls.id!r} is reserved as an alias of a retired step")
    STEP_REGISTRY[step_cls.id] = step_cls
    return step_cls


def canonical_step_type(step_type: str) -> str:
    """Return the current id for ``step_type``, resolving retired aliases."""
    return STEP_ALIASES.get(step_type, step_type)


def canonicalize_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return ``steps`` with every retired ``type`` replaced by its current id.

    Steps that need no change are returned as-is; renamed ones are shallow
    copies, so the input list is never mutated.
    """
    out: list[dict[str, Any]] = []
    for step in steps:
        step_type = step.get("type") if isinstance(step, dict) else None
        if isinstance(step_type, str) and step_type in STEP_ALIASES:
            step = {**step, "type": STEP_ALIASES[step_type]}
        out.append(step)
    return out


def get_step(step_id: str) -> type[TransformStep]:
    """Look up a registered step class by id (retired aliases included).

    Raises ``KeyError`` if unknown.
    """
    try:
        return STEP_REGISTRY[canonical_step_type(step_id)]
    except KeyError:
        raise KeyError(
            f"unknown step type {step_id!r}; registered types: {sorted(STEP_REGISTRY)}"
        ) from None
