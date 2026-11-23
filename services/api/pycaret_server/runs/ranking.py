"""One ranking rule for every reader of a Run's trials.

The metric a Run is ranked by is the user's own choice (``plan_params``
``sort`` / ``optimize``) when the trials report it, else the task default
(classification Accuracy, regression R2, time series MASE, clustering
Silhouette; anomaly detection has none). When neither applies the legacy
order (Accuracy, AUC, F1, R2, then MAE, RMSE, MSE) is used. Direction comes
from the engine's metric containers. Missing / NaN / infinite values sort
last, in their original order.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

#: Task default ranking metric. ``anomaly`` has none (its trials stay unranked).
TASK_DEFAULT_METRIC: dict[str, str] = {
    "classification": "Accuracy",
    "regression": "R2",
    "time_series": "MASE",
    "clustering": "Silhouette",
}
#: Legacy fallback order (the pre-fix heuristic).
LEGACY_METRICS: tuple[str, ...] = ("Accuracy", "AUC", "F1", "R2", "MAE", "RMSE", "MSE")


def default_metric(task: str | None) -> str | None:
    """Default ranking metric of ``task`` (``None`` for anomaly / unknown)."""
    return TASK_DEFAULT_METRIC.get(str(task)) if task else None


def finite(value: Any) -> float | None:
    """``value`` as a finite float, else ``None`` (bools, NaN and inf excluded)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def configured_metric(*param_sources: Mapping[str, Any] | None) -> str | None:
    """First ``sort`` / ``optimize`` metric in the given plan_params dicts."""
    for params in param_sources:
        for key in ("sort", "optimize"):
            value = (params or {}).get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def custom_directions(*param_sources: Mapping[str, Any] | None) -> dict[str, bool]:
    """``{name: greater_is_better}`` for custom metrics declared in plan_params."""
    out: dict[str, bool] = {}
    for params in param_sources:
        for item in (params or {}).get("custom_metrics") or []:
            if isinstance(item, Mapping):
                name = item.get("name") or item.get("id")
                if name and "greater_is_better" in item:
                    out[str(name).lower()] = bool(item["greater_is_better"])
    return out


def _has_value(rows: Sequence[Mapping[str, Any]], name: str) -> bool:
    return any(finite(r.get(name)) is not None for r in rows)


def _match(rows: Sequence[Mapping[str, Any]], name: str) -> str | None:
    """``name`` as spelled by the rows (case-insensitive), when any row has it."""
    if _has_value(rows, name):
        return name
    low = name.lower()
    for r in rows:
        for key in r:
            if isinstance(key, str) and key.lower() == low and finite(r.get(key)) is not None:
                return key
    return None


def choose_metric(
    task: str | None,
    configured: str | None,
    rows: Sequence[Mapping[str, Any]],
) -> str | None:
    """Metric to rank ``rows`` (metric dicts of the succeeded trials) by."""
    if configured:
        hit = _match(rows, configured)
        if hit:
            return hit
    default = default_metric(task)
    if default:
        hit = _match(rows, default)
        if hit:
            return hit
    if str(task) == "anomaly":
        return None
    for name in LEGACY_METRICS:
        if _has_value(rows, name):
            return name
    return None


def metric_direction(
    metric: str,
    task: str | None,
    custom: Mapping[str, bool] | None = None,
) -> bool:
    """``greater_is_better`` for ``metric`` (custom declarations win)."""
    if custom and metric.lower() in custom:
        return custom[metric.lower()]
    from pycaret_server.retraining import higher_is_better

    return higher_is_better(metric, task)


def rank_order(
    metrics: Sequence[Mapping[str, Any]],
    metric: str | None,
    greater_is_better: bool,
) -> list[int]:
    """Indices of ``metrics`` best-first; stable, non-finite values last."""
    idx = list(range(len(metrics)))
    if metric is None:
        return idx

    def key(i: int) -> tuple[int, float]:
        v = finite(metrics[i].get(metric))
        if v is None:
            return (1, 0.0)
        return (0, -v if greater_is_better else v)

    return sorted(idx, key=key)


def rank_metrics(
    task: str | None,
    metrics: Sequence[Mapping[str, Any]],
    plan_params: Sequence[Mapping[str, Any] | None] = (),
) -> tuple[list[int], str | None]:
    """Best-first order of ``metrics`` and the metric it was ranked by."""
    metric = choose_metric(task, configured_metric(*plan_params), metrics)
    if metric is None:
        return list(range(len(metrics))), None
    hib = metric_direction(metric, task, custom_directions(*plan_params))
    return rank_order(metrics, metric, hib), metric


def run_ranked_by(run: Any) -> str | None:
    """Metric a finished Run was ranked by, as recorded at finalisation.

    ``None`` for runs finished before it was recorded (their stored ranks are
    kept as they are) and for runs with no applicable metric.
    """
    summary = getattr(run, "metrics_summary", None)
    value = summary.get("ranked_by") if isinstance(summary, dict) else None
    return value if isinstance(value, str) and value else None
