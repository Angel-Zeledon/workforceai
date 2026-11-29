"""The frame a run trained on, repaired the way its trials repair it."""

from __future__ import annotations

from typing import Any

import pandas as pd

from pycaret_server.runs.preflight import preflight_supervised


def repaired_frame(
    df: pd.DataFrame,
    target: str,
    task: str,
    setup_params: dict[str, Any],
    steps: list[Any] | None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """``(df, setup_params)`` after the same data repairs every trial applies."""
    pre = preflight_supervised(df, target, task, dict(setup_params), steps)
    return pre.df, pre.setup_params


def run_frame(snapshot: dict[str, Any], run_id: str) -> tuple[pd.DataFrame, str, dict[str, Any]]:
    """Load a run's data from its snapshot and repair it as its trials did.

    Returns ``(df, target, setup_params)``. Uses the orchestrator's own loader, so the
    file is only read as an upload of the run's workspace.
    """
    from pycaret.core.tasks import TaskType

    from pycaret_server.runs.orchestrator import RunSpec, get_orchestrator

    spec = RunSpec(
        run_id=run_id,
        experiment_id="",
        task=TaskType(snapshot.get("task")),
        target=snapshot.get("target"),
        setup_params=dict(snapshot.get("setup_params") or {}),
        sklearn_dataset=snapshot.get("sklearn_dataset"),
        data_inline=snapshot.get("data_inline"),
        data_source_path=snapshot.get("data_source_path"),
        pipeline_spec_steps=snapshot.get("pipeline_spec_steps"),
    )
    df, target = get_orchestrator()._load_data(spec)  # noqa: SLF001
    target = target or spec.target or ""
    df, setup = repaired_frame(df, target, spec.task.value, spec.setup_params, spec.pipeline_spec_steps)
    return df, target, setup
