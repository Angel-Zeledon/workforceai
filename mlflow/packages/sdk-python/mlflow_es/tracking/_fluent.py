"""Module-level tracking API with an active-run stack per thread.

    import mlflow_es.tracking as tracking

    tracking.set_experiment("churn", project_id="...")
    with tracking.start_run("baseline"):
        tracking.log_param("depth", 4)
        tracking.log_metric("auc", 0.91, step=1)

The default client reads ``MLFLOW_ES_URL`` / ``MLFLOW_ES_API_KEY`` (and the
project from ``MLFLOW_ES_PROJECT_ID``). The active run belongs to the thread
that started it; other threads must pass the run they want to log to.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Mapping, Sequence
from typing import Any

from mlflow_es.errors import ConfigurationError, MlflowEsError
from mlflow_es.tracking._buffer import MetricBuffer, TrackingFlushError
from mlflow_es.tracking._client import TrackingClient, metric_point
from mlflow_es.tracking._system import SystemMetricsSampler

logger = logging.getLogger("mlflow_es.tracking")

ENV_PROJECT = "MLFLOW_ES_PROJECT_ID"
ENV_EXPERIMENT = "MLFLOW_ES_EXPERIMENT"
#: Set to ``0`` / ``false`` to stop ``start_run`` from sending the run's provenance.
ENV_LOG_REPRO = "MLFLOW_ES_LOG_REPRO"
DEFAULT_EXPERIMENT = "Default"


class _State:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.client: TrackingClient | None = None
        self.project_id: str | None = None
        self.experiment_name: str | None = None
        self.experiment_id: str | None = None
        self.system_metrics = False
        self.system_interval = 10.0


_state = _State()
_local = threading.local()


def _stack() -> list[ActiveRun]:
    stack = getattr(_local, "stack", None)
    if stack is None:
        stack = _local.stack = []
    return stack


def _now_ms() -> int:
    return int(time.time() * 1000)


# --------------------------------------------------------------------- client


def set_client(client: Any) -> None:
    """Use ``client`` (a :class:`mlflow_es.Client` or a :class:`TrackingClient`) by default."""
    with _state.lock:
        _state.client = getattr(client, "tracking", client)


def get_client() -> TrackingClient:
    """The default tracking client, built from the environment on first use."""
    with _state.lock:
        if _state.client is None:
            from mlflow_es.client import Client

            _state.client = Client().tracking
        return _state.client


def reset() -> None:
    """Forget the default client, experiment and system-metrics settings (tests)."""
    with _state.lock:
        _state.client = None
        _state.project_id = _state.experiment_name = _state.experiment_id = None
        _state.system_metrics = False
        _state.system_interval = 10.0


# ----------------------------------------------------------------- experiment


def set_experiment(name: str, project_id: str | None = None) -> dict[str, Any]:
    """Select (creating if needed) the experiment new runs are logged to."""
    pid = project_id or _state.project_id or os.environ.get(ENV_PROJECT)
    if not pid:
        raise ConfigurationError(
            f"set_experiment needs project_id= (or set {ENV_PROJECT}): experiments live in a project"
        )
    exp = get_client().get_or_create_experiment(pid, name)
    with _state.lock:
        _state.project_id = pid
        _state.experiment_name = name
        _state.experiment_id = exp["id"]
    return exp


def _experiment_id() -> str:
    with _state.lock:
        if _state.experiment_id:
            return _state.experiment_id
    name = _state.experiment_name or os.environ.get(ENV_EXPERIMENT) or DEFAULT_EXPERIMENT
    return set_experiment(name)["id"]


def enable_system_metrics_logging(interval: float = 10.0) -> None:
    """Sample CPU, memory, disk, network and GPU every ``interval`` seconds in new runs."""
    with _state.lock:
        _state.system_metrics = True
        _state.system_interval = float(interval)


def disable_system_metrics_logging() -> None:
    with _state.lock:
        _state.system_metrics = False


# ------------------------------------------------------------------ active run


class ActiveRun:
    """A run being logged to. Use as a context manager or call :meth:`end`."""

    def __init__(
        self,
        client: TrackingClient,
        info: dict[str, Any],
        *,
        log_system_metrics: bool = False,
        system_interval: float = 10.0,
        flush_interval: float = 2.0,
        max_points: int = 500,
    ) -> None:
        self.client = client
        self.info = info
        self.id: str = info["id"]
        self.experiment_id: str | None = info.get("experiment_id")
        self.status = "running"
        self._ended = False
        self._stack: list[ActiveRun] | None = None
        self._buffer = MetricBuffer(
            lambda pts: self.client.log_batch(self.id, metrics=pts),
            interval=flush_interval,
            max_points=max_points,
        )
        self._sampler: SystemMetricsSampler | None = None
        if log_system_metrics:
            self._sampler = SystemMetricsSampler(
                lambda m, step: self.log_metrics(m, step=step), system_interval
            ).start()

    # ------------------------------------------------------------- logging

    def log_param(self, key: str, value: Any) -> None:
        self.client.log_params(self.id, {key: value})

    def log_params(self, params: Mapping[str, Any]) -> None:
        if params:
            self.client.log_params(self.id, params)

    def log_metric(self, key: str, value: Any, step: int = 0, timestamp: int | None = None) -> None:
        point = metric_point(key, value, step, timestamp)
        if point is None:
            logger.warning("metric %s=%r is not a finite number; skipped", key, value)
            return
        self._buffer.add([point])

    def log_metrics(
        self, metrics: Mapping[str, Any], step: int = 0, timestamp: int | None = None
    ) -> None:
        ts = timestamp if timestamp is not None else _now_ms()
        points = []
        for k, v in metrics.items():
            p = metric_point(k, v, step, ts)
            if p is None:
                logger.warning("metric %s=%r is not a finite number; skipped", k, v)
            else:
                points.append(p)
        if points:
            self._buffer.add(points)

    def set_tag(self, key: str, value: Any) -> None:
        self.client.set_tags(self.id, {key: value})

    def set_tags(self, tags: Mapping[str, Any]) -> None:
        if tags:
            self.client.set_tags(self.id, tags)

    def flush(self) -> None:
        """Send buffered metrics now."""
        self._buffer.flush()

    # ----------------------------------------------------------- lifecycle

    def end(self, status: str = "succeeded", *, raise_errors: bool = True) -> None:
        """Stop sampling, flush metrics, set the final status. Safe to call twice.

        Upload failures are logged and, when ``raise_errors``, raised as
        :class:`TrackingFlushError` after the run was finished.
        """
        if self._ended:
            return
        self._ended = True
        self.status = status
        if self._stack is not None and self in self._stack:
            self._stack.remove(self)
        if self._sampler is not None:
            self._sampler.stop()
        errors = self._buffer.close()
        try:
            self.client.finish_run(self.id, status, _now_ms())
        except MlflowEsError as exc:
            logger.error("could not finish run %s: %s", self.id, exc)
            errors.append(exc)
        if errors and raise_errors:
            raise TrackingFlushError(errors)

    def __enter__(self) -> ActiveRun:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is None:
            self.end("succeeded")
        elif issubclass(exc_type, Exception):
            self.end("failed", raise_errors=False)
        elif issubclass(exc_type, SystemExit) and getattr(exc, "code", None) in (None, 0):
            self.end("succeeded", raise_errors=False)
        else:  # KeyboardInterrupt and friends
            self.end("cancelled", raise_errors=False)

    def __repr__(self) -> str:
        return f"ActiveRun(id={self.id!r}, status={self.status!r})"


def start_run(
    run_name: str | None = None,
    nested: bool = False,
    parent_run_id: str | None = None,
    tags: Mapping[str, Any] | None = None,
    *,
    params: Mapping[str, Any] | None = None,
    notes: str | None = None,
    log_system_metrics: bool | None = None,
    log_repro: bool | None = None,
    data_path: str | os.PathLike[str] | None = None,
) -> ActiveRun:
    """Start a run and make it the active one of this thread.

    ``nested=True`` makes the run a child of the current active run. Use the
    result in a ``with`` block to end it automatically: an exception ends it as
    ``failed``, ``KeyboardInterrupt`` as ``cancelled``.

    Top-level runs send their provenance with the run (git commit and dirty flag,
    Python, installed packages, and the sha256 of ``data_path`` when given), so the
    run page can say what it was trained with. ``log_repro=False`` (or the
    environment variable ``MLFLOW_ES_LOG_REPRO=0``) turns that off; capturing it
    never fails the run.
    """
    stack = _stack()
    if stack and not nested:
        raise MlflowEsError(
            f"run {stack[-1].id} is already active: end it with end_run() or pass nested=True"
        )
    if nested and parent_run_id is None and stack:
        parent_run_id = stack[-1].id
    client = get_client()
    extra: dict[str, Any] = {}
    if _wants_repro(log_repro, nested=bool(parent_run_id)):
        repro = _capture_repro(data_path)
        if repro:
            extra["repro"] = repro
    info = client.create_run(
        _experiment_id(),
        name=run_name,
        start_time=_now_ms(),
        params=params,
        tags=tags,
        parent_run_id=parent_run_id,
        notes=notes,
        **extra,
    )
    sysm = _state.system_metrics if log_system_metrics is None else log_system_metrics
    run = ActiveRun(
        client, info, log_system_metrics=sysm, system_interval=_state.system_interval
    )
    run._stack = stack
    stack.append(run)
    return run


def _wants_repro(flag: bool | None, *, nested: bool) -> bool:
    """Explicit flag wins; otherwise top-level runs only, unless the environment says no."""
    if flag is not None:
        return flag
    if nested:
        return False
    return os.environ.get(ENV_LOG_REPRO, "1").strip().lower() not in ("0", "false", "no", "off")


def _capture_repro(data_path: str | os.PathLike[str] | None) -> dict[str, Any] | None:
    """Provenance of this process; ``None`` when it cannot be captured (never raises)."""
    try:
        from mlflow_es.reproducibility import capture_provenance

        return capture_provenance(data_path=data_path)
    except Exception:  # noqa: BLE001 - provenance is best effort
        logger.debug("could not capture run provenance", exc_info=True)
        return None


def active_run() -> ActiveRun | None:
    """The innermost active run of this thread, or ``None``."""
    stack = _stack()
    return stack[-1] if stack else None


def end_run(status: str = "succeeded") -> None:
    """End the innermost active run (no-op when there is none)."""
    run = active_run()
    if run is not None:
        run.end(status)


def _require() -> ActiveRun:
    run = active_run()
    if run is None:
        raise MlflowEsError("no active run: use `with start_run():` first")
    return run


# ------------------------------------------------------------ logging helpers


def log_param(key: str, value: Any) -> None:
    _require().log_param(key, value)


def log_params(params: Mapping[str, Any]) -> None:
    _require().log_params(params)


def log_metric(key: str, value: Any, step: int = 0, timestamp: int | None = None) -> None:
    _require().log_metric(key, value, step, timestamp)


def log_metrics(metrics: Mapping[str, Any], step: int = 0, timestamp: int | None = None) -> None:
    _require().log_metrics(metrics, step, timestamp)


def set_tag(key: str, value: Any) -> None:
    _require().set_tag(key, value)


def set_tags(tags: Mapping[str, Any]) -> None:
    _require().set_tags(tags)


def set_notes(notes: str) -> None:
    run = _require()
    run.client.set_notes(run.id, notes)


def log_artifact(local_path: str, artifact_path: str | None = None) -> None:
    run = _require()
    run.client.log_artifact(run.id, local_path, artifact_path)


def log_artifacts(local_dir: str, artifact_path: str | None = None) -> list[str]:
    run = _require()
    return run.client.log_artifacts(run.id, local_dir, artifact_path)


def log_text(text: str, artifact_file: str) -> None:
    run = _require()
    run.client.log_text(run.id, text, artifact_file)


def log_dict(data: Mapping[str, Any], artifact_file: str) -> None:
    run = _require()
    run.client.log_dict(run.id, data, artifact_file)


def log_figure(figure: Any, artifact_file: str = "figure.png") -> None:
    run = _require()
    run.client.log_figure(run.id, figure, artifact_file)


def log_image(image: Any, artifact_file: str = "image.png") -> None:
    run = _require()
    run.client.log_image(run.id, image, artifact_file)


def log_confusion_matrix(labels: Sequence[Any], matrix: Any, name: str = "confusion_matrix") -> None:
    run = _require()
    run.client.log_confusion_matrix(run.id, labels, matrix, name)


def log_input(
    data: Any = None,
    *,
    dataset_id: str | None = None,
    name: str | None = None,
    context: str | None = None,
) -> None:
    run = _require()
    run.client.log_input(run.id, data, dataset_id=dataset_id, name=name, context=context)


def log_model(model: Any, name: str = "model", **kwargs: Any) -> dict[str, Any]:
    """Log ``model`` to the active run; see :meth:`TrackingClient.log_model`."""
    run = _require()
    return run.client.log_model(
        model, name, run_id=run.id, experiment_id=run.experiment_id, **kwargs
    )


def register_model(model_id: str, name: str, **kwargs: Any) -> dict[str, Any]:
    return get_client().register_model(model_id, name, **kwargs)


def search_runs(*args: Any, **kwargs: Any) -> Any:
    """Iterator over runs; defaults to the current experiment. See ``TrackingClient.search_runs``."""
    if not args and "experiment_ids" not in kwargs and "project_id" not in kwargs:
        kwargs["experiment_ids"] = [_experiment_id()]
    return get_client().search_runs(*args, **kwargs)
