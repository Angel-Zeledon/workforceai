"""Train one job on the agent's machine.

This is the hosted worker's trial path (``runs.orchestrator._execute_trial_job``)
without a database: the same data loading, preflight, engine call, tuning,
metric clean-up and explanation, so a run trained here ranks and charts like a
hosted one. What differs is the sink: the result is returned as plain data
(plus the pickle bytes) for the agent to upload.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from pycaret.logging import BaseLogger

_log = logging.getLogger("pycaret.agent")


class BufferLogger(BaseLogger):
    """Collects engine events; the agent sends them to the server in batches."""

    def __init__(self, experiment_id: str | None = None) -> None:
        super().__init__(experiment_id=experiment_id)
        self._buf: list[dict[str, Any]] = []

    def emit(self, event: Any) -> None:  # noqa: D401
        d = event.to_dict()
        self._buf.append(
            {
                "kind": str(d.get("kind") or event.kind),
                "message": d.get("message"),
                "payload": d.get("payload"),
                "duration_ms": d.get("duration_ms"),
                "timestamp": d.get("timestamp"),
            }
        )
        del self._buf[:-2000]  # never grow without bound if the server is unreachable

    def drain(self, n: int = 200) -> list[dict[str, Any]]:
        out, self._buf = self._buf[:n], self._buf[n:]
        return out


@dataclass
class TrainResult:
    """What one job produced. ``body`` is the ``finish`` request (minus artifact ids)."""

    body: dict[str, Any]
    model_bytes: bytes | None = None
    onnx_bytes: bytes | None = None
    notes: list[str] = field(default_factory=list)


def _loader(frame: Any):
    """A data loader that serves the downloaded frame where the server read a stored file."""
    from pycaret_server.runs.orchestrator import RunOrchestrator

    class _FrameLoader(RunOrchestrator):
        def __init__(self) -> None:  # no thread pool on an agent
            self._frame = frame

        def _load_raw_data(self, spec: Any):  # noqa: ANN202
            if spec.data_source_path:
                return self._frame.copy(), spec.target_override
            return super()._load_raw_data(spec)

    return _FrameLoader()


def train_job(job: dict[str, Any], frame: Any, logger: BufferLogger, *, want_onnx: bool = True) -> TrainResult:
    """Run the job's trial. Never raises for a training failure: it is returned as a failed result."""
    started = time.perf_counter()
    payload: dict[str, Any] = dict(job["payload"])
    snap = job.get("snapshot") or {}
    model_id = str(job.get("model_id") or payload.get("model_id"))
    run = SimpleNamespace(
        id=job["run_id"], snapshot=snap, experiment_id=payload.get("experiment_id")
    )
    task_name = payload.get("task") or payload.get("task_type") or snap.get("task")
    state = {"fitted": False}  # a failure before the fit is the data's / a step's, not the model's
    try:
        return _train(job, payload, snap, run, model_id, bool(job.get("is_baseline")), frame,
                      logger, started, want_onnx, state)
    except Exception as exc:  # noqa: BLE001
        _log.exception("job %s failed", job.get("job_id"))
        return TrainResult(
            _failure(exc, payload, model_id, task_name, started, state["fitted"])
        )


def _failure(exc: BaseException, payload: dict, model_id: str, task: Any,
             started: float, fitted_data: bool) -> dict[str, Any]:
    from pycaret_server.errors import coded_params
    from pycaret_server.runs.model_failures import coded_model_failure
    from pycaret_server.runs.orchestrator import _payload_rows
    from pycaret_server.runs.step_failures import coded_step_failure

    coded = coded_model_failure(
        exc if fitted_data else coded_step_failure(exc),
        model_id=model_id,
        rows=_payload_rows(payload),
        time_series=task == "time_series",
    )
    code, params = coded_params(coded)
    body: dict[str, Any] = {
        "status": "failed",
        "error": f"{type(exc).__name__}: {exc}"[:2000],
        "duration_ms": (time.perf_counter() - started) * 1000,
    }
    if code is not None:
        body["error_code"] = code
        body["error_params"] = params
    return body


def _train(job, payload, snap, run, model_id, is_baseline, frame, logger, started, want_onnx,
           state):  # noqa: ANN001, ANN202
    from pycaret.core.label_pipeline import with_original_labels

    from pycaret_server.runs.orchestrator import (
        DEFAULT_TUNING_ITER,
        DEFAULT_TUNING_TIMEOUT_S,
        DEFAULT_TUNING_TRIALS,
        MAX_GRID_COMBINATIONS,
        OPTUNA_MISSING,
        _configured_metric,
        _cv_mean_metrics,
        _extract_params,
        _fit_experiment_from_payload,
        _jsonable_dict,
        _recipe_record,
        _safe_explain,
        _shrink_cv_history,
        _tuning_folds,
        execute_plan,
        optuna_available,
    )
    from pycaret_server.runs.preflight import sanitize_metrics
    from pycaret_server.runs.result_checks import drop_absurd_metrics, result_notes

    tuning = payload.get("tuning") or {}
    if tuning.get("method") == "optuna" and not is_baseline and not optuna_available():
        raise RuntimeError(OPTUNA_MISSING)
    exp, spec = _fit_experiment_from_payload(payload, run, loader=_loader(frame), logger=logger)
    state["fitted"] = True
    outcome = execute_plan(
        exp, "create", model_id=str(spec.model_id or model_id), plan_params=spec.plan_params
    )
    model = (outcome.models or [None])[0]
    if model is None and outcome.best_model is not None:
        model = outcome.best_model
    if model is None:
        raise RuntimeError("engine returned no fitted model")

    tuned_info = None
    tuning_skipped = None
    cv_history = None
    tuned_metrics = None
    if tuning.get("method") == "hpo" and not is_baseline:
        from pycaret_server.hpo import inline as _hpo_inline

        model, tuned_info, tuned_metrics = _hpo_inline.apply(
            exp,
            model,
            {**tuning, "fixed_params": list(payload.get("fixed_params") or [])},
            optimize=_configured_metric(snap.get("plan_params"), spec.plan_params),
            task=spec.task.value,
        )
    elif tuning.get("method") in ("random", "grid", "optuna") and not is_baseline:
        kw: dict[str, Any] = {
            "search_algorithm": tuning["method"],
            "fold": _tuning_folds(tuning, spec),
            "fixed_params": list(payload.get("fixed_params") or []),
            "max_grid_size": MAX_GRID_COMBINATIONS,
            "optimize": _configured_metric(snap.get("plan_params"), spec.plan_params),
        }
        if tuning["method"] == "random":
            kw["n_iter"] = int(tuning.get("n_iter") or DEFAULT_TUNING_ITER)
        elif tuning["method"] == "optuna":
            kw["n_iter"] = int(tuning.get("n_trials") or DEFAULT_TUNING_TRIALS)
            kw["timeout"] = float(tuning.get("timeout") or DEFAULT_TUNING_TIMEOUT_S)
        tr = exp.tune_model(model, **kw)
        if getattr(tr, "search", None) is None:
            tuning_skipped = "no search space"
        else:
            model = tr.pipeline
            tuned_info = {
                "method": tuning["method"],
                "folds": kw["fold"],
                "n_iter": kw.get("n_iter"),
                "fixed_params": kw["fixed_params"],
                "best_params": _jsonable_dict(tr.best_params),
            }
            if isinstance(tuning.get("fallback"), dict):
                tuned_info["fallback"] = tuning["fallback"]
            if tuning["method"] == "optuna":
                search = tr.search
                tuned_info["n_iter"] = None
                tuned_info["n_trials"] = kw["n_iter"]
                tuned_info["timeout"] = kw["timeout"]
                tuned_info["trials_run"] = len(getattr(search, "history", []) or [])
                tuned_info["stopped_by_timeout"] = bool(getattr(search, "stopped_by_timeout", False))
            cvr = getattr(tr, "cv_results", None)
            if cvr is not None:
                cv_history = _shrink_cv_history(cvr)
            tm = getattr(tr, "metrics", None)
            if tm is not None and hasattr(tm, "index") and "Mean" in tm.index:
                tuned_metrics = {
                    k: (float(v) if isinstance(v, (int, float)) else v)
                    for k, v in tm.loc["Mean"].to_dict().items()
                }

    warnings = list(outcome.extra.get("warnings") or [])
    raw = tuned_metrics or _cv_mean_metrics(outcome.leaderboard)
    if not raw and warnings:
        raise ValueError(str(warnings[0].get("params", {}).get("reason") or ""))
    metrics, mnotes = sanitize_metrics(raw, spec.task.value)
    metrics, absurd = drop_absurd_metrics(metrics)
    notes = [*mnotes, *absurd, *warnings,
             *result_notes(exp, model, spec.task.value, metrics, is_baseline=is_baseline)]

    labelled = with_original_labels(model, exp)
    params = dict(_extract_params(labelled) or {})
    if spec.preflight_notes or notes:
        params["_notes"] = [*spec.preflight_notes, *notes]
    if tuning_skipped is not None:
        params["_tuning_skipped"] = tuning_skipped
    if isinstance(payload.get("recipe"), dict):
        params["_recipe"] = _recipe_record(payload["recipe"], model)
    if isinstance(tuning.get("fallback"), dict):
        params["_tuning_fallback"] = {"code": "tuning_grid_fallback_random", "params": tuning["fallback"]}
    if tuned_info is not None:
        params["_tuning"] = tuned_info
        params["_best_params"] = tuned_info["best_params"]
        if cv_history:
            params["_cv_history"] = cv_history

    explain = _safe_explain(exp, model, spec.task, _configured_metric(snap.get("plan_params"), spec.plan_params))

    import cloudpickle

    model_bytes = cloudpickle.dumps(labelled)
    onnx_bytes = _try_onnx(model_id, spec, labelled, metrics, params, frame, job) if want_onnx else None
    body = {
        "status": "succeeded",
        "metrics": metrics,
        "params": params,
        "explain": explain,
        "duration_ms": (time.perf_counter() - started) * 1000,
    }
    return TrainResult(body, model_bytes, onnx_bytes, notes)


def _try_onnx(model_id, spec, model, metrics, params, frame, job):  # noqa: ANN001, ANN202
    """Best-effort ONNX export with the server's own exporter; ``None`` when it cannot."""
    try:
        if spec.task.value not in ("classification", "regression"):
            return None
        from pycaret_server.exports.common import FRAME_ROWS, ExportContext, _jsonable
        from pycaret_server.exports.onnx_export import render

        target = spec.target
        feat = frame.drop(columns=[target]) if target in frame.columns else frame
        row = {}
        if len(feat):
            first = feat.iloc[0]
            row = {str(c): _jsonable(first[c]) for c in feat.columns}
        ctx = ExportContext(
            run_id=job["run_id"], trial_id=job["trial_id"], model_id=model_id,
            task=spec.task.value, target=target, metrics=dict(metrics), params=dict(params),
            pipeline=model,
            columns=[{"name": str(c), "dtype": str(feat[c].dtype)} for c in feat.columns],
            sample_row=row,
            frame=feat.head(FRAME_ROWS).reset_index(drop=True),
        )
        return render(ctx)
    except Exception:  # noqa: BLE001 - ONNX is optional; the trial stands without it
        _log.info("no ONNX export for %s", model_id, exc_info=True)
        return None
