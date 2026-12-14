"""Agent side of an optimization worker job.

The agent downloads the data like for a training job, fits the experiment and the source model's
recipe locally, builds the cross-validation objective and then loops: ask the server for the next
candidate, evaluate it (reporting intermediate values so the server can prune), tell the result.
Nothing is uploaded except numbers: the server never loads anything an agent produced.
"""

from __future__ import annotations

import io
import logging
from types import SimpleNamespace
from typing import Any

_log = logging.getLogger("pycaret.agent")

API = "/api/v1/agent"


class _NoEvents:
    """The heartbeat thread flushes engine events; a worker has none."""

    def drain(self) -> list[dict[str, Any]]:
        return []


def build_objective(job: dict[str, Any], frame: Any) -> Any:
    """``objective(params, report)`` over the data and model of the job."""
    from pycaret.core.hpo.study import parse_spec
    from pycaret.core.hpo.tabular import measured_for
    from pycaret.core.tasks import TaskType

    from pycaret_server.agents.runner import _loader
    from pycaret_server.runs.orchestrator import execute_plan

    payload = job["payload"]
    spec = parse_spec(job["study"]["spec"])
    action = SimpleNamespace(
        run_id=job["job_id"],
        experiment_id=payload.get("experiment_id"),
        task=TaskType(payload["task"]),
        target=payload.get("target"),
        setup_params=payload.get("setup_params") or {},
        sklearn_dataset=payload.get("sklearn_dataset"),
        data_inline=None,
        data_source_path=payload.get("data_source_path"),
    )
    exp = _loader(frame).prepare_experiment(action)
    outcome = execute_plan(exp, "create", model_id=str(payload["model_id"]), plan_params={})
    model = (outcome.models or [outcome.best_model])[0]
    if model is None:
        raise RuntimeError("engine returned no fitted model")
    return exp.hpo_prepare(
        model, objectives=spec.objectives, fold=spec.folds, measure=measured_for(spec), resource=spec.resource
    )


def process_hpo_job(client: Any, job: dict[str, Any], *, heartbeat_interval: float | None = None) -> str:
    """Run one worker job; returns ``succeeded`` | ``failed`` | ``cancelled``."""
    import pandas as pd
    from pycaret.core.hpo.tabular import TrialPruned

    from pycaret_server.agents.client import Heartbeat, TokenRejected, _check

    job_id = job["job_id"]
    base = f"{API}/jobs/{job_id}/hpo"
    beat = Heartbeat(client, job_id, heartbeat_interval or float(job.get("heartbeat_interval_seconds") or 15), _NoEvents())
    beat.start()
    reason: str | None = None
    error: str | None = None
    try:
        try:
            frame = None
            if job.get("data"):
                r = _check(client.call("GET", job["data"]["url"]), "download the data")
                frame = pd.read_csv(io.BytesIO(r.content))
            objective = build_objective(job, frame)
        except TokenRejected:
            raise
        except Exception as exc:  # noqa: BLE001 - tell the server why this worker cannot run
            _log.exception("hpo worker could not prepare")
            error = f"{type(exc).__name__}: {exc}"[:300]
            objective = None
        while objective is not None and not beat.cancelled.is_set():
            r = _check(client.call("POST", f"{base}/ask", json={}), "ask for a candidate")
            body = r.json()
            trial = body.get("trial")
            if trial is None:
                reason = body.get("stop_reason")
                break
            tid = trial["id"]

            def report(step: int, value: float, _tid: str = tid) -> bool:
                rr = _check(
                    client.call("POST", f"{base}/trials/{_tid}/report", json={"step": int(step), "value": float(value)}),
                    "report progress",
                )
                return bool(rr.json().get("should_prune"))

            result: dict[str, Any]
            try:
                out = objective(dict(trial["params"]), report)
                result = {"state": "complete", "values": list(out.values), "metrics": dict(out.metrics)}
            except TrialPruned:
                result = {"state": "pruned"}
            except TokenRejected:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad candidate does not end the worker
                result = {"state": "fail", "error": f"{type(exc).__name__}: {exc}"[:300]}
            _check(client.call("POST", f"{base}/trials/{tid}/tell", json=result), "send the result")
        if beat.cancelled.is_set():
            if beat.token_rejected:
                raise TokenRejected()
            reason = reason or "cancelled"
        r = client.call("POST", f"{base}/finish", json={"reason": reason, "error": error})
        if r.status_code == 404:
            return "cancelled"
        _check(r, "finish the worker job")
        return "failed" if error else ("cancelled" if reason == "cancelled" else "succeeded")
    finally:
        beat.stop()
