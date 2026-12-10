"""Thin interface for sweeps over custom training jobs.

A study does not care how a trial is computed. Anything that can "launch a job
with these hyperparameters and read back a metric" implements
:class:`TrialLauncher`; :func:`run_launched_trial` drives it (forwarding
intermediate values so the pruner can cancel it). Custom code jobs (the
DLTRAIN branch) register a launcher factory for their job kind in
:data:`LAUNCHERS`; until then the callable launcher below and the REST
``ask`` / ``report`` / ``tell`` protocol cover scripts and compute agents.

``poll`` returns a dict::

    {"state": "running" | "complete" | "failed" | "cancelled",
     "intermediate": {step: value, ...},        # everything reported so far
     "values": [..] | number,                    # when complete
     "metrics": {"latency_ms": ..., ...}}        # optional secondary metrics
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

from pycaret.core.hpo.tabular import Evaluation, TrialPruned


class TrialLauncher(Protocol):
    def launch(self, params: dict[str, Any]) -> Any:
        """Start a job with ``params``; return an opaque handle."""

    def poll(self, handle: Any) -> dict[str, Any]:
        """Current state of the job (see the module docstring)."""

    def cancel(self, handle: Any) -> None:
        """Stop the job (best effort)."""


class CallableLauncher:
    """Runs ``fn(params) -> number | list | dict`` synchronously, for tests and scripts."""

    def __init__(self, fn: Callable[[dict[str, Any]], Any]) -> None:
        self.fn = fn
        self._done: dict[int, dict[str, Any]] = {}

    def launch(self, params: dict[str, Any]) -> int:
        handle = len(self._done)
        try:
            out = self.fn(dict(params))
            if isinstance(out, dict):
                self._done[handle] = {
                    "state": "complete", "values": out.get("values", out.get("value")),
                    "metrics": out.get("metrics", {}), "intermediate": out.get("intermediate", {}),
                }
            else:
                self._done[handle] = {"state": "complete", "values": out, "intermediate": {}}
        except Exception as exc:  # noqa: BLE001
            self._done[handle] = {"state": "failed", "error": str(exc)[:200], "intermediate": {}}
        return handle

    def poll(self, handle: int) -> dict[str, Any]:
        return self._done[handle]

    def cancel(self, handle: int) -> None:
        return None


#: job kind -> factory ``(workspace_id, study_spec_dict, config_dict) -> TrialLauncher``
LAUNCHERS: dict[str, Callable[..., TrialLauncher]] = {}


def register_launcher(kind: str, factory: Callable[..., TrialLauncher]) -> None:
    LAUNCHERS[kind] = factory


def run_launched_trial(
    launcher: TrialLauncher,
    params: dict[str, Any],
    report: Callable[[int, float], bool],
    *,
    poll_interval: float = 2.0,
    timeout: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    n_values: int = 1,
) -> Evaluation:
    """Launch, poll, forward new intermediate values, cancel on prune, return the outcome."""
    handle = launcher.launch(params)
    started = time.monotonic()
    seen: dict[int, float] = {}
    while True:
        st = launcher.poll(handle)
        for step, value in sorted((int(k), float(v)) for k, v in (st.get("intermediate") or {}).items()):
            if step not in seen:
                seen[step] = value
                if report(step, value):
                    launcher.cancel(handle)
                    raise TrialPruned
        state = st.get("state")
        if state == "complete":
            vals = st.get("values")
            vals = [vals] if isinstance(vals, (int, float)) else list(vals or [])
            if len(vals) != n_values:
                raise ValueError("the job returned the wrong number of values")
            return Evaluation(values=[float(v) for v in vals], metrics=dict(st.get("metrics") or {}), reported=seen)
        if state in ("failed", "cancelled"):
            raise RuntimeError(st.get("error") or f"job {state}")
        if timeout is not None and time.monotonic() - started > timeout:
            launcher.cancel(handle)
            raise TimeoutError("trial timed out")
        sleep(poll_interval)
