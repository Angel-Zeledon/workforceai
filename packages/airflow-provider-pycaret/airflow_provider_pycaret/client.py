"""Minimal HTTP client for the pipeline orchestration API (no Airflow import)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


class PyCaretRunFailed(RuntimeError):
    """The pipeline run ended as failed or cancelled."""

    def __init__(self, run: Mapping[str, Any]) -> None:
        self.run = dict(run)
        self.failed_steps = [
            s.get("key") for s in (run.get("steps") or []) if s.get("status") == "failed"
        ]
        where = f" (failed step: {', '.join(map(str, self.failed_steps))})" if self.failed_steps else ""
        super().__init__(
            f"pipeline run {run.get('id')} finished as {run.get('status')!r}{where}: "
            f"{run.get('error') or ''}".rstrip(": ")
        )


class PyCaretTimeout(TimeoutError):
    """The run did not reach a terminal state in time."""


class PyCaretApi:
    """``trigger`` / ``get_run`` / ``wait`` / ``cancel`` over ``/api/v1/orchestration``."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        api_prefix: str = "/api/v1",
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + api_prefix,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _json(self, method: str, path: str, **kw: Any) -> Any:
        r = self._http.request(method, path, **kw)
        r.raise_for_status()
        return r.json() if r.content else None

    def find_pipeline(self, workspace_id: str, name: str) -> str:
        body = self._json("GET", f"/workspaces/{workspace_id}/orchestration/pipelines", params={"q": name})
        for p in (body.get("items", []) if isinstance(body, dict) else body or []):
            if p.get("name") == name:
                return p["id"]
        raise LookupError(f"no pipeline named {name!r} in workspace {workspace_id}")

    def trigger(
        self, pipeline_id: str, params: Mapping[str, Any] | None = None, *, version: int | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"params": dict(params or {})}
        if version is not None:
            body["version"] = version
        return self._json("POST", f"/orchestration/pipelines/{pipeline_id}/runs", json=body)

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._json("GET", f"/orchestration/runs/{run_id}")

    def cancel(self, run_id: str) -> None:
        self._json("POST", f"/orchestration/runs/{run_id}/cancel")

    def wait(
        self,
        run_id: str,
        *,
        poll_interval: float = 10.0,
        timeout: float | None = 3600.0,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> dict[str, Any]:
        """Poll until terminal; raise :class:`PyCaretRunFailed` unless it succeeded."""
        deadline = None if timeout is None else monotonic() + timeout
        while True:
            run = self.get_run(run_id)
            if run.get("status") in TERMINAL:
                if run["status"] != "succeeded":
                    raise PyCaretRunFailed(run)
                return run
            if deadline is not None and monotonic() >= deadline:
                raise PyCaretTimeout(f"run {run_id} still {run.get('status')!r} after {timeout}s")
            sleep(poll_interval)
