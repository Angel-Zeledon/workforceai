"""Compiles a Pipeline Studio ``steps_json`` list into a real
``sklearn.pipeline.Pipeline``, and simulates the evolving column
schema for validation.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline as SkPipeline

from pycaret.steps.base import get_step


class StepValidationError(Exception):
    """Raised when a ``PipelineSpec``'s steps don't validate against the
    dataset schema — e.g. a step references a column that doesn't exist
    (or was already consumed by an earlier step)."""

    def __init__(self, step_id: str, message: str) -> None:
        self.step_id = step_id
        self.message = message
        super().__init__(f"step {step_id!r}: {message}")


def _opaque_name(step: dict[str, Any]) -> str:
    return f"<{step['type']}:{step['id']}>"


def simulate_schema(steps: list[dict[str, Any]], initial_columns: list[str]) -> list[str]:
    """Return the column list surviving after applying every enabled step,
    in order. Raises ``StepValidationError`` on a bad column reference.

    See ``pycaret/steps/compiler.py`` module docstring / the design spec
    for the per-step-type schema-evolution rules.
    """
    schema = list(initial_columns)
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_id = step["id"]
        step_type = step["type"]
        columns = list(step.get("columns") or [])
        step_cls = get_step(step_type)

        missing = [c for c in columns if c not in schema]
        if missing:
            raise StepValidationError(
                step_id, f"columns {missing} do not exist at this point in the pipeline"
            )

        if not step_cls.changes_columns:
            continue  # values change, column set doesn't

        if step_type == "drop_columns":
            schema = [c for c in schema if c not in columns]
        elif step_type == "rename_columns":
            mapping = dict((step.get("params") or {}).get("mapping") or {})
            schema = [mapping.get(c, c) for c in schema]
        else:
            # Opaque block: original columns consumed, replaced by one
            # placeholder name. See module docstring.
            schema = [c for c in schema if c not in columns] + [_opaque_name(step)]

    return schema


def compile_pipeline_spec(steps: list[dict[str, Any]], initial_columns: list[str]) -> SkPipeline:
    """Validate ``steps`` (raises ``StepValidationError`` on failure) and
    build the corresponding (unfitted) ``sklearn.pipeline.Pipeline``.

    Text-category steps (``StepCard.category == "text"``) are wrapped
    with a small column-squeeze so sklearn's text vectorizers receive a
    1-D iterable instead of a 2-D DataFrame slice, matching the shape
    the individual step tests (Task 8) exercise directly.
    """
    simulate_schema(steps, initial_columns)  # raises on any invalid reference

    sk_steps: list[tuple[str, Any]] = []
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_id = step["id"]
        step_type = step["type"]
        columns = list(step.get("columns") or [])
        params = dict(step.get("params") or {})
        step_cls = get_step(step_type)
        transformer = step_cls.build(params)

        if step_cls.category == "text":
            transformer = _TextColumnAdapter(transformer)

        ct = ColumnTransformer(
            [(step_id, transformer, columns)],
            remainder="passthrough",
            verbose_feature_names_out=False,
        )
        sk_steps.append((step_id, ct))

    if not sk_steps:
        # Pipeline C from PORPUSE.md: no preprocessing steps at all.
        sk_steps = [("passthrough", "passthrough")]

    pipeline = SkPipeline(sk_steps)
    pipeline.set_output(transform="pandas")
    return pipeline


class _TextColumnAdapter:
    """Squeezes a single-column DataFrame slice to a 1-D Series before
    handing it to a text vectorizer, which expects an iterable of
    strings rather than a 2-D array."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def fit(self, X: Any, y: Any = None) -> _TextColumnAdapter:  # noqa: N803
        self.inner.fit(self._squeeze(X), y)
        return self

    def transform(self, X: Any) -> Any:  # noqa: N803
        return self.inner.transform(self._squeeze(X))

    def fit_transform(self, X: Any, y: Any = None) -> Any:  # noqa: N803
        return self.inner.fit_transform(self._squeeze(X), y)

    def get_feature_names_out(self, input_features: Any = None) -> Any:
        try:
            return self.inner.get_feature_names_out(input_features)
        except (AttributeError, TypeError):
            return getattr(self.inner, "get_feature_names_out", lambda: [])()

    @staticmethod
    def _squeeze(X: Any) -> pd.Series:  # noqa: N803
        df = pd.DataFrame(X)
        return df.iloc[:, 0]
