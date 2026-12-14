"""``trigger_pipeline`` / ``wait_for_run`` tasks and the ``run_pipeline`` flow.

Prefect is optional at import time: without it the functions are plain callables with the
same names (``.fn`` is the undecorated function either way).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from prefect_mymlflow.client import PyCaretApi

try:
    from prefect import flow, task
except ImportError:  # pragma: no cover - exercised when Prefect is absent

    def _identity(*dargs: Any, **dkwargs: Any) -> Callable[..., Any]:
        def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
            fn.fn = fn  # type: ignore[attr-defined]
            return fn

        return wrap(dargs[0]) if dargs and callable(dargs[0]) else wrap

    flow = task = _identity  # type: ignore[assignment]


@dataclass
class PyCaretCredentials:
    """Where the control plane is and which token to use (defaults: ``PYCARET_URL`` / ``PYCARET_TOKEN``)."""

    base_url: str | None = None
    token: str | None = None
    api_prefix: str = "/api/v1"
    transport: Any = None  # httpx transport, for tests

    def api(self) -> PyCaretApi:
        url = self.base_url or os.environ.get("PYCARET_URL")
        token = self.token or os.environ.get("PYCARET_TOKEN")
        if not url or not token:
            raise ValueError("set PYCARET_URL and PYCARET_TOKEN, or pass PyCaretCredentials(...)")
        return PyCaretApi(url, token, api_prefix=self.api_prefix, transport=self.transport)


def _trigger(
    pipeline_id: str | None = None,
    params: Mapping[str, Any] | None = None,
    *,
    workspace_id: str | None = None,
    pipeline_name: str | None = None,
    version: int | None = None,
    credentials: PyCaretCredentials | None = None,
) -> str:
    """Start a run (by id, or workspace id + name) and return the run id."""
    if not pipeline_id and not (workspace_id and pipeline_name):
        raise ValueError("give pipeline_id, or workspace_id and pipeline_name")
    api = (credentials or PyCaretCredentials()).api()
    try:
        pid = pipeline_id or api.find_pipeline(workspace_id, pipeline_name)  # type: ignore[arg-type]
        return api.trigger(pid, params, version=version)["id"]
    finally:
        api.close()


def _wait(
    run_id: str,
    *,
    poll_interval: float = 10.0,
    timeout: float | None = 3600.0,
    credentials: PyCaretCredentials | None = None,
) -> dict[str, Any]:
    """Block until the run succeeds; raises ``PyCaretRunFailed`` (with the failing step) otherwise."""
    api = (credentials or PyCaretCredentials()).api()
    try:
        return api.wait(run_id, poll_interval=poll_interval, timeout=timeout)
    finally:
        api.close()


def _run(
    pipeline_id: str | None = None,
    params: Mapping[str, Any] | None = None,
    *,
    workspace_id: str | None = None,
    pipeline_name: str | None = None,
    version: int | None = None,
    poll_interval: float = 10.0,
    timeout: float | None = 3600.0,
    credentials: PyCaretCredentials | None = None,
) -> dict[str, Any]:
    run_id = trigger_pipeline(
        pipeline_id,
        params,
        workspace_id=workspace_id,
        pipeline_name=pipeline_name,
        version=version,
        credentials=credentials,
    )
    return wait_for_run(run_id, poll_interval=poll_interval, timeout=timeout, credentials=credentials)


trigger_pipeline = task(name="pycaret-trigger-pipeline")(_trigger)
wait_for_run = task(name="pycaret-wait-for-run")(_wait)
run_pipeline = flow(name="pycaret-run-pipeline")(_run)
