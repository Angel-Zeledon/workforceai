"""Pipeline Studio steps for time-series forecasting.

A forecasting experiment has two kinds of columns, and a Studio step may
only touch one kind:

- the **target series** (the column being forecast) — only invertible,
  value-only transforms are allowed, because every forecast has to be mapped
  back to the original scale (sktime ``TransformedTargetForecaster``);
- the **exogenous columns** (every other column) — any tabular step that
  neither needs the target as a label nor turns columns into text features.

``compile_time_series_spec`` splits a ``steps_json`` list along that line and
builds one sklearn pipeline per side; ``TimeSeriesExperiment`` wraps them in
sktime adaptors.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sklearn.pipeline import Pipeline as SkPipeline

from pycaret.steps.base import get_step
from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec, simulate_schema
from pycaret.steps.validation import check_step_specs

#: Step types that may transform the target series: value-only and invertible.
TARGET_STEP_TYPES: frozenset[str] = frozenset(
    {
        "standard_scaler",
        "minmax_scaler",
        "robust_scaler",
        "maxabs_scaler",
        "power_transformer",
        "log_transform",
    }
)

#: Step types never valid on exogenous columns: they need the target as a
#: supervised label, which a forecaster's exogenous transformers never see.
_EXOGENOUS_EXCLUDED: frozenset[str] = frozenset({"target_encoding", "feature_selection"})
#: Step categories never valid on exogenous columns (sparse text features).
_EXOGENOUS_EXCLUDED_CATEGORIES: frozenset[str] = frozenset({"text"})


def time_series_scopes(step_type: str, category: str | None = None) -> list[str]:
    """Where a step type may run in a forecasting pipeline.

    Returns a subset of ``["exogenous", "target"]``; empty means the step is
    not available for time series at all.
    """
    if category is None:
        category = get_step(step_type).category
    scopes: list[str] = []
    if step_type not in _EXOGENOUS_EXCLUDED and category not in _EXOGENOUS_EXCLUDED_CATEGORIES:
        scopes.append("exogenous")
    if step_type in TARGET_STEP_TYPES:
        scopes.append("target")
    return scopes


@dataclass
class TimeSeriesPreprocessing:
    """The two halves of a compiled forecasting pipeline (either may be ``None``)."""

    exogenous: Any | None = None
    target: Any | None = None


def split_time_series_steps(
    steps: list[dict[str, Any]],
    initial_columns: list[str],
    target: str,
    column_dtypes: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split enabled ``steps`` into ``(exogenous_steps, target_steps)``.

    Raises ``StepValidationError`` when a step mixes the target with other
    columns, when its type is not valid for the side it acts on, or when an
    exogenous step references a column that does not exist at that point.
    """
    check_step_specs(steps)
    exogenous: list[dict[str, Any]] = []
    on_target: list[dict[str, Any]] = []
    for step in steps:
        if not step.get("enabled", True):
            continue
        step_id = step["id"]
        step_type = step["type"]
        columns = list(step.get("columns") or [])
        scopes = time_series_scopes(step_type)
        if target in columns:
            if columns != [target]:
                raise StepValidationError(
                    step_id,
                    f"a step on the target series {target!r} cannot also transform other "
                    "columns; split it into two steps",
                    code="ts_step_mixed_columns",
                    target=target,
                )
            if "target" not in scopes:
                allowed = ", ".join(sorted(TARGET_STEP_TYPES))
                raise StepValidationError(
                    step_id,
                    f"{step_type!r} cannot transform the target series; only invertible "
                    f"transforms can ({allowed})",
                    code="ts_step_target_not_invertible",
                    step_type=step_type,
                    allowed=allowed,
                )
            on_target.append(step)
            continue
        if "exogenous" not in scopes:
            raise StepValidationError(
                step_id,
                f"{step_type!r} is not available for time series (it needs the target as a "
                "label or produces text features)",
                code="ts_step_unavailable",
                step_type=step_type,
            )
        exogenous.append(step)
    exogenous_columns = [c for c in initial_columns if c != target]
    simulate_schema(exogenous, exogenous_columns, column_dtypes=column_dtypes)
    return exogenous, on_target


def compile_time_series_spec(
    steps: list[dict[str, Any]], initial_columns: list[str], target: str
) -> TimeSeriesPreprocessing:
    """Compile ``steps`` into exogenous and target-series sklearn pipelines.

    The exogenous pipeline is the regular Studio compilation over every
    column but the target (pandas in, pandas out). The target pipeline chains
    the bare transformers, so it accepts the 1-column array sktime hands it
    and exposes ``inverse_transform`` for the forecasts.
    """
    exogenous_steps, target_steps = split_time_series_steps(steps, initial_columns, target)
    exogenous = None
    if exogenous_steps:
        exogenous = compile_pipeline_spec(
            exogenous_steps, [c for c in initial_columns if c != target], time_ordered=True
        )
    target_pipeline = None
    if target_steps:
        target_pipeline = SkPipeline(
            [
                (s["id"], get_step(s["type"]).build(dict(s.get("params") or {})))
                for s in target_steps
            ]
        )
    return TimeSeriesPreprocessing(exogenous=exogenous, target=target_pipeline)
