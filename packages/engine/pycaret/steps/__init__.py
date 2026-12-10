"""Pipeline Studio transform-step catalog.

Importing this package registers every built-in step type (see
``base.STEP_REGISTRY``). Sub-modules are imported for their
registration side effects only — nothing else should import from
them directly; use ``pycaret.steps.base.get_step`` /
``pycaret.api.describe.list_steps``.
"""

from __future__ import annotations

from pycaret.steps import (  # noqa: F401
    autofe,
    autofe_plus,
    datetime_features,
    dimensionality,
    encoding,
    imputation,
    outliers,
    scaling,
    structural,
    text,
)
from pycaret.steps.base import STEP_REGISTRY, TransformStep, get_step, register_step

__all__ = ["STEP_REGISTRY", "TransformStep", "get_step", "register_step"]
