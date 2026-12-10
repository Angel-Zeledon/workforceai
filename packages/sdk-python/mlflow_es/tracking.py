"""Log params, metrics, tags and files from code running inside a training job.

A training job sets three environment variables for your command:

* ``MLFLOW_TRACKING_URL``   the platform address (with or without ``/api/v1``)
* ``MLFLOW_RUN_ID``         the run the job owns
* ``MLFLOW_TRACKING_TOKEN`` a short-lived key limited to logging into that run

:meth:`JobRun.from_env` reads them::

    from mlflow_es.tracking import JobRun

    run = JobRun.from_env()
    run.log_params({"lr": 0.001, "epochs": 10})
    for epoch in range(10):
        run.log_metric("loss", loss, step=epoch)
    run.log_file("confusion.png", "plots")
    run.close()          # also done at interpreter exit

Metric points are buffered and sent in batches (``log-batch``), so logging
every step of a training loop costs few requests. In a distributed job only
rank 0 logs by default (``RANK`` / ``NODE_RANK`` are 0 or unset); every other
process gets a run whose methods do nothing, so the same script runs on every
rank without an ``if``.
"""

from __future__ import annotations

import atexit
import logging
import math
import os
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from mlflow_es._http import HTTPTransport
from mlflow_es._version import __version__
from mlflow_es.errors import ConfigurationError, MlflowEsError

ENV_TRACKING_URL = "MLFLOW_TRACKING_URL"
ENV_RUN_ID = "MLFLOW_RUN_ID"
ENV_TRACKING_TOKEN = "MLFLOW_TRACKING_TOKEN"

#: Server caps of one ``log-batch`` request.
MAX_BATCH_METRICS = 1000
MAX_BATCH_PARAMS = 100
MAX_BATCH_TAGS = 100

_log = logging.getLogger("mlflow_es.tracking")


def is_main_process(environ: Mapping[str, str] | None = None) -> bool:
    """True on rank 0: ``RANK`` and ``NODE_RANK`` are both 0 or unset."""
    env = os.environ if environ is None else environ
    for key in ("RANK", "NODE_RANK"):
        raw = (env.get(key) or "").strip()
        if not raw:
            continue
        try:
            if int(raw) != 0:
                return False
        except ValueError:
            return False
    return True


def _split_url(url: str) -> tuple[str, str]:
    """``(origin_and_path, api_prefix)``: ``/api/v1`` is added unless the URL has an ``/api/`` path."""
    clean = url.rstrip("/")
    path = httpx.URL(clean).path.rstrip("/")
    if "/api/" in path + "/":
        return clean, ""
    return clean, "/api/v1"


def _clean_artifact_path(path: str) -> str:
    p = path.replace("\\", "/").strip("/")
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts) or len(p) > 512:
        raise ValueError(f"file path {path!r} must be relative and stay inside the run")
    return "/".join(parts)


class JobRun:
    """The tracking run of a training job.

    Parameters
    ----------
    tracking_url, run_id, token
        Usually from :meth:`from_env`.
    enabled
        ``False`` turns every method into a no-op (other ranks).
    flush_every
        Send buffered metric points once this many are waiting (max 1000).
    flush_interval
        ... or once this many seconds passed since the last send.
    strict
        Raise when the platform refuses a batch. By default a refused batch
        is logged as a warning and dropped, so a logging problem never stops
        a long training.
    """

    def __init__(
        self,
        tracking_url: str,
        run_id: str,
        token: str,
        *,
        enabled: bool = True,
        flush_every: int = 200,
        flush_interval: float = 10.0,
        strict: bool = False,
        timeout: float = 30.0,
        max_retries: int = 3,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.run_id = run_id
        self.enabled = bool(enabled)
        self.flush_every = max(1, min(int(flush_every), MAX_BATCH_METRICS))
        self.flush_interval = float(flush_interval)
        self.strict = strict
        self._lock = threading.RLock()
        self._metrics: list[dict[str, Any]] = []
        self._params: dict[str, Any] = {}
        self._tags: dict[str, Any] = {}
        self._last_flush = time.monotonic()
        self._closed = False
        self._http: HTTPTransport | None = None
        if not self.enabled:
            return
        if not (tracking_url and run_id and token):
            raise ConfigurationError(
                f"{ENV_TRACKING_URL}, {ENV_RUN_ID} and {ENV_TRACKING_TOKEN} are needed to log"
            )
        base, prefix = _split_url(tracking_url)
        header = (
            {"X-API-Key": token}
            if token.startswith("pck_")
            else {"Authorization": f"Bearer {token}"}
        )
        self._http = HTTPTransport(
            base,
            api_prefix=prefix,
            headers={
                "User-Agent": f"mlflow-es-python/{__version__} (training job)",
                "Accept": "application/json",
                **header,
            },
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        atexit.register(self._at_exit)

    # ------------------------------------------------------------ construction

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        all_ranks: bool = False,
        **kwargs: Any,
    ) -> JobRun:
        """The run of the current training job.

        On ranks other than 0 (and with ``all_ranks=False``) the run is
        disabled. Raises :class:`~mlflow_es.errors.ConfigurationError` on
        rank 0 when the job variables are missing (not inside a job).
        """
        env = os.environ if environ is None else environ
        enabled = all_ranks or is_main_process(env)
        return cls(
            env.get(ENV_TRACKING_URL, ""),
            env.get(ENV_RUN_ID, ""),
            env.get(ENV_TRACKING_TOKEN, ""),
            enabled=enabled,
            **kwargs,
        )

    # ------------------------------------------------------------ logging

    def log_param(self, key: str, value: Any) -> None:
        self.log_params({key: value})

    def log_params(self, params: Mapping[str, Any]) -> None:
        """Params are sent with the next batch (they are fixed once logged)."""
        if not self.enabled:
            return
        with self._lock:
            self._params.update({str(k): v for k, v in params.items()})
            self._maybe_flush()

    def set_tag(self, key: str, value: Any) -> None:
        self.set_tags({key: value})

    def set_tags(self, tags: Mapping[str, Any]) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._tags.update({str(k): v for k, v in tags.items()})
            self._maybe_flush()

    def log_metric(
        self, key: str, value: float, step: int | None = None, *, timestamp: int | None = None
    ) -> None:
        """Buffer one metric point; non-finite values (NaN, inf) are skipped with a warning."""
        if not self.enabled:
            return
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = math.nan
        if isinstance(value, bool) or not math.isfinite(number):
            _log.warning("metric %s skipped: %r is not a finite number", key, value)
            return
        point = {
            "key": str(key),
            "value": number,
            "step": int(step) if step is not None else 0,
            "timestamp": int(timestamp) if timestamp is not None else int(time.time() * 1000),
        }
        with self._lock:
            self._metrics.append(point)
            self._maybe_flush()

    def log_metrics(self, metrics: Mapping[str, float], step: int | None = None) -> None:
        if not self.enabled:
            return
        ts = int(time.time() * 1000)
        for key, value in metrics.items():
            self.log_metric(key, value, step, timestamp=ts)

    def log_file(self, local_path: str | os.PathLike[str], artifact_path: str | None = None) -> dict[str, Any] | None:
        """Upload a file to the run (``artifact_path`` = folder inside the run).

        The same path replaces an earlier file. Returns the server's file
        record (``None`` on other ranks).
        """
        if not self.enabled or self._http is None:
            return None
        src = Path(local_path)
        if not src.is_file():
            raise FileNotFoundError(f"no such file: {src}")
        name = _clean_artifact_path(f"{artifact_path}/{src.name}" if artifact_path else src.name)
        self.flush()
        size = src.stat().st_size

        def stream() -> Any:
            with src.open("rb") as fh:
                while True:
                    block = fh.read(1024 * 1024)
                    if not block:
                        return
                    yield block

        # Small files go from memory; big ones stream from disk on every attempt.
        body: Any = src.read_bytes() if size <= 16 * 1024 * 1024 else stream
        try:
            out = self._http.json(
                "PUT",
                f"/tracking/runs/{self.run_id}/files/{name}",
                content=body,
                headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
                timeout=600.0,
            )
        except MlflowEsError:
            if self.strict:
                raise
            _log.warning("could not upload %s to run %s", src, self.run_id, exc_info=True)
            return None
        return dict(out or {})

    # ------------------------------------------------------------ sending

    def _maybe_flush(self) -> None:
        if len(self._metrics) >= self.flush_every or (
            time.monotonic() - self._last_flush >= self.flush_interval
        ):
            self.flush()

    def flush(self) -> None:
        """Send everything buffered now, in batches within the server's caps."""
        if not self.enabled or self._http is None:
            return
        with self._lock:
            self._last_flush = time.monotonic()
            params = list(self._params.items())
            tags = list(self._tags.items())
            metrics = self._metrics
            self._params, self._tags, self._metrics = {}, {}, []
            while params or tags or metrics:
                body = {
                    "params": dict(params[:MAX_BATCH_PARAMS]),
                    "tags": dict(tags[:MAX_BATCH_TAGS]),
                    "metrics": metrics[:MAX_BATCH_METRICS],
                }
                params = params[MAX_BATCH_PARAMS:]
                tags = tags[MAX_BATCH_TAGS:]
                metrics = metrics[MAX_BATCH_METRICS:]
                try:
                    self._http.json("POST", f"/tracking/runs/{self.run_id}/log-batch", json=body)
                except MlflowEsError:
                    if self.strict:
                        raise
                    _log.warning(
                        "run %s refused a batch of %d metric points; dropped",
                        self.run_id,
                        len(body["metrics"]),
                        exc_info=True,
                    )

    def close(self) -> None:
        """Send what is buffered and release the connection (safe to call twice)."""
        if self._closed:
            return
        try:
            self.flush()
        finally:
            self._closed = True
            if self._http is not None:
                self._http.close()
            atexit.unregister(self._at_exit)

    def _at_exit(self) -> None:
        try:
            self.close()
        except Exception:  # noqa: BLE001 - never fail interpreter shutdown
            _log.warning("could not send the last metrics of run %s", self.run_id, exc_info=True)

    def __enter__(self) -> JobRun:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        state = "enabled" if self.enabled else "disabled (not rank 0)"
        return f"JobRun(run_id={self.run_id!r}, {state})"


__all__ = ["JobRun", "is_main_process"]
