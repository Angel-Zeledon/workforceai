"""Experiment tracking: ``client.tracking`` (REST) and the fluent module API.

>>> import mlflow_es.tracking as tracking                      # doctest: +SKIP
>>> tracking.set_experiment("churn", project_id="prj_...")     # doctest: +SKIP
>>> with tracking.start_run("baseline"):                       # doctest: +SKIP
...     tracking.log_param("depth", 4)
...     tracking.log_metric("auc", 0.91, step=1)
"""

from __future__ import annotations

from mlflow_es.tracking._autolog import autolog
from mlflow_es.tracking._buffer import TrackingFlushError
from mlflow_es.tracking._client import TrackingClient
from mlflow_es.tracking._job import JobRun, is_main_process
from mlflow_es.tracking._fluent import (
    ActiveRun,
    active_run,
    disable_system_metrics_logging,
    enable_system_metrics_logging,
    end_run,
    get_client,
    log_artifact,
    log_artifacts,
    log_confusion_matrix,
    log_dict,
    log_figure,
    log_image,
    log_input,
    log_metric,
    log_metrics,
    log_model,
    log_param,
    log_params,
    log_text,
    register_model,
    search_runs,
    set_client,
    set_experiment,
    set_notes,
    set_tag,
    set_tags,
    start_run,
)

__all__ = [
    "ActiveRun",
    "TrackingClient",
    "JobRun",
    "TrackingFlushError",
    "active_run",
    "autolog",
    "disable_system_metrics_logging",
    "enable_system_metrics_logging",
    "end_run",
    "get_client",
    "is_main_process",
    "log_artifact",
    "log_artifacts",
    "log_confusion_matrix",
    "log_dict",
    "log_figure",
    "log_image",
    "log_input",
    "log_metric",
    "log_metrics",
    "log_model",
    "log_param",
    "log_params",
    "log_text",
    "register_model",
    "search_runs",
    "set_client",
    "set_experiment",
    "set_notes",
    "set_tag",
    "set_tags",
    "start_run",
]
