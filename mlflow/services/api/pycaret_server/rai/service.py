"""Load a model's explanation context (trial or deployment) and assemble the RAI overview and scorecard."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.xai import context as xc

TASKS = ("classification", "regression")


def _task(run: Any) -> str:
    from pycaret_server.api.plots import _resolve_run_task

    if run is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_needs_training_data",
            "the data this model was trained on is no longer available",
        )
    task = _resolve_run_task(run)
    if task not in TASKS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "explain_not_available_for_task",
            f"explanations and the Responsible AI tools cover classification and regression, not {task!r}",
            task=task,
        )
    return task


def _build(run: Any, trial: Any, pipe: Any, task: str, db: Session, key: str) -> xc.ModelData:
    from pycaret_server.api.impact import _classes, _holdout_frame, _split

    df, target, snap = _holdout_frame(run, db)
    X_train, X_test, y_train, y_test = _split(task, df, target, snap)
    classes = _classes(pipe, df[target]) if task == "classification" else None
    priority: list[str] = []
    imp = (trial.explain or {}).get("importance") if trial is not None else None
    if isinstance(imp, list):
        priority = [str(r.get("column")) for r in imp if isinstance(r, dict)]
    md = xc.build_model_data(
        pipe=pipe,
        task=task,
        df=df,
        target=target,
        X_train=X_train,
        X_test=X_test,
        y_train=y_train,
        y_test=y_test,
        classes=classes,
        priority=priority,
        key=key,
    )
    md.ctx.target = target
    return md


def trial_model_data(run: Any, trial: Any, db: Session) -> xc.ModelData:
    """ModelData of a trained trial (the caller has checked access)."""
    from pycaret_server.api.impact import _load_pipe
    from pycaret_server.api.runs import _trial_stored_path

    task = _task(run)
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    key = f"trial:{trial.id}:{trial.sha256 or stored}"
    return xc.cached(key, lambda: _build(run, trial, _load_pipe(stored), task, db, key))


def deployment_trial(db: Session, d: Any) -> tuple[Any, Any, Any]:
    """``(pipeline row, trial or None, run or None)`` behind a deployment."""
    from pycaret_server.db import Pipeline, Run, Trial

    pipe_row = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    if pipe_row is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "underlying_pipeline_row_missing_deployment_is_or",
            "underlying pipeline row missing — deployment is orphaned",
        )
    trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == pipe_row.id).limit(1))
    run_id = trial.run_id if trial is not None else pipe_row.origin_run_id
    run = db.get(Run, run_id) if run_id else None
    return pipe_row, trial, run


def deployment_model_data(db: Session, d: Any) -> xc.ModelData:
    """ModelData of the model a deployment serves (its loaded pipeline)."""
    from pycaret_server.serving import get_registry

    pipe_row, trial, run = deployment_trial(db, d)
    task = _task(run)
    key = f"pipeline:{pipe_row.id}:{pipe_row.sha256 or pipe_row.stored_path}"

    def build() -> xc.ModelData:
        pipe = get_registry().get(d.endpoint_slug, pipe_row.stored_path)
        return _build(run, trial, pipe, task, db, key)

    return xc.cached(key, build)


# ───────────────────────────────────────────────────────────── overview


def features_info(md: xc.ModelData) -> list[dict[str, Any]]:
    out = []
    for f in md.features:
        p = md.ctx.profiles[f]
        out.append(
            {
                "name": f,
                "kind": p["kind"],
                "blocked": p.get("blocked"),
                "changeable": bool(p.get("changeable")),
                **({"min": p["min"], "max": p["max"]} if p["kind"] == "number" else {}),
                **({"choices": p.get("choices")} if p["kind"] == "choice" else {}),
            }
        )
    return out


def holdout_performance(md: xc.ModelData, budget: Any) -> dict[str, Any]:
    """Main metrics of the model on its holdout rows (recomputed, not the stored CV scores)."""
    from pycaret_server.monitor2 import metrics as M
    from pycaret_server.xai.context import output_fn, predict_labels

    vals = md.values()
    budget.spend(len(vals))
    preds = predict_labels(md.ctx, vals)
    y = list(md.y)
    if md.task == "classification":
        classes = md.ctx.classes or []
        multiclass = len(classes) > 2
        positive = classes[-1] if classes and not multiclass else None
        scores = None
        if positive is not None:
            budget.spend(len(vals))
            scores = [float(s) for s in output_fn(md.ctx, positive)(vals)]
        out = M.classification(y, preds, positive=positive, scores=scores, multiclass=multiclass)
        return {"rows": len(y), "positive_class": positive, "metrics": out}
    return {"rows": len(y), "metrics": M.regression(y, preds)}


def overview(run: Any, trial: Any, db: Session, md: xc.ModelData) -> dict[str, Any]:
    from pycaret_server.api.impact import _holdout_frame
    from pycaret_server.rai import balance as B
    from pycaret_server.rai import interfaces as I

    try:
        df, target, _ = _holdout_frame(run, db)
        uplift = I.uplift_note(run, df, target)
    except ApiError:
        uplift = {"available": False, "columns": [], "run_id": run.id, "route": None}
    return {
        "task": md.task,
        "target": md.ctx.target,
        "classes": md.ctx.classes,
        "holdout_rows": len(md.X),
        "features": features_info(md),
        "samples": md.ctx.samples[:20],
        "data_balance": B.balance(md),
        "fairness": I.fairness_summary(db, trial),
        "uplift": uplift,
        "monitoring": I.monitoring_snapshot(db, trial),
        "stored_importance": (trial.explain or {}).get("importance") if trial is not None else None,
    }


def scorecard_facts(
    run: Any,
    trial: Any,
    db: Session,
    md: xc.ModelData,
    budget: Any,
    *,
    importance: dict[str, Any] | None,
) -> dict[str, Any]:
    """Everything the scorecard shows, as JSON (the PDF is rendered from this)."""
    from pycaret_server.rai import error_analysis as EA
    from pycaret_server.xai.shapley import ExplainError

    ov = overview(run, trial, db, md)
    perf = holdout_performance(md, budget)
    try:
        errors = EA.analyze(md, budget=budget, max_depth=3)
        errors["cohorts"] = errors["cohorts"][:5]
        errors.pop("nodes", None)
    except ExplainError as exc:
        errors = {"skipped": exc.code}
    not_assessed = []
    if ov["fairness"].get("status") == "not_assessed":
        not_assessed.append("fairness")
    if importance is None:
        not_assessed.append("explanations")
    if not ov["monitoring"]:
        not_assessed.append("monitoring")
    return {
        "schema": "mymlflow.rai.scorecard",
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": {
            "trial_id": trial.id,
            "run_id": run.id,
            "model_id": trial.model_id,
            "name": trial.name or trial.model_id,
            "task": md.task,
            "target": md.ctx.target,
            "trained_at": trial.finished_at.isoformat() if trial.finished_at else None,
            "cv_metrics": dict(trial.metrics or {}),
        },
        "performance": perf,
        "fairness": ov["fairness"],
        "explanations": importance,
        "error_analysis": errors,
        "data_balance": ov["data_balance"],
        "monitoring": ov["monitoring"],
        "treatment_effect": ov["uplift"],
        "not_assessed": not_assessed,
    }
