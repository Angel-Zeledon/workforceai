"""Custom model metrics: validation, storage, and use in runs, tuning and monitoring.

One definition serves three places:

* AutoML leaderboards: the definition is frozen into the run's snapshot and added to every trial's
  experiment with ``add_metric``; the engine computes it on each fold and can rank by it;
* tuning objectives: the same metric name is accepted by ``tune_model`` and hyperparameter studies;
* monitoring: a monitor's custom metric may point at the definition (``metric_id``).

An ``expression`` metric is a safe expression (:mod:`pycaret_server.modelmetrics.expr`), evaluated
anywhere. A ``python`` metric is a function of a dltrain environment: it is never imported by the API
server; it runs on a compute agent (agent training runs, or a check job).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.modelmetrics import expr as X
from pycaret_server.modelmetrics.models import ModelMetric

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
ENTRY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$")
KINDS = ("expression", "python")
TASKS = ("classification", "regression", "any")
MAX_PER_WORKSPACE = 50
MAX_PER_RUN = 5
#: Names the engine already uses for its own metrics (case-insensitive): a custom one never shadows them.
RESERVED = frozenset(
    n.lower()
    for n in (
        "Accuracy", "AUC", "Recall", "Prec", "F1", "Kappa", "MCC", "PR-AUC", "LogLoss", "R2", "MAE", "MSE",
        "RMSE", "RMSLE", "MAPE", "TT", "Model", "Silhouette", "Mean", "Std", "auto", "fit_time_s",
        "latency_ms", "model_size_mb",
    )
)  # fmt: skip


def _bad(code: str, message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT, **params: Any) -> ApiError:
    return ApiError(status_code, code, message, **params)


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "model_metric_not_found", "custom metric not found")


def get_metric(db: Session, ws_id: str, metric_id: str) -> ModelMetric:
    row = db.get(ModelMetric, metric_id)
    if row is None or row.workspace_id != ws_id:
        raise not_found()
    return row


def clean_input(body: Any, *, partial: bool = False, current: ModelMetric | None = None) -> dict[str, Any]:
    """The checked fields of a definition (create, or edit when ``current`` is given)."""
    if not isinstance(body, dict):
        raise _bad("model_metric_invalid", "send a JSON object", field="body")
    out: dict[str, Any] = {}
    if "name" in body or current is None:
        name = str(body.get("name") or "")
        if not NAME_RE.match(name):
            raise _bad("model_metric_name_invalid", "a metric name is a letter followed by letters, digits or _ (max 40)")
        if name.lower() in RESERVED:
            raise _bad("model_metric_name_reserved", f"{name} is the name of a built-in metric", name=name)
        out["name"] = name
    kind = body.get("kind", current.kind if current else None)
    if kind not in KINDS:
        raise _bad("model_metric_kind_invalid", "the kind must be expression or python")
    out["kind"] = kind
    task = body.get("task", current.task if current else "any")
    if task not in TASKS:
        raise _bad("model_metric_task_invalid", "the task must be classification, regression or any")
    out["task"] = task
    if "description" in body or current is None:
        d = body.get("description")
        out["description"] = str(d).strip()[:400] if d else None
    gib = body.get("greater_is_better", current.greater_is_better if current else True)
    if not isinstance(gib, bool):
        raise _bad("model_metric_invalid", "greater_is_better must be true or false", field="greater_is_better")
    out["greater_is_better"] = gib
    target = body.get("target", current.target if current else "pred")
    if target not in ("pred", "proba"):
        raise _bad("model_metric_invalid", "target must be pred or proba", field="target")
    if kind == "expression":
        expression = str(body.get("expression", current.expression if current else "") or "").strip()
        try:
            tree = X.parse(expression)
        except X.MetricExprError as exc:
            code = exc.code  # a literal at its raise site in expr.py, scanned there
            raise _bad(code, str(exc), **exc.params) from exc
        out.update(expression=expression, entrypoint=None, environment_id=None)
        target = "proba" if X.uses_scores(tree) else "pred"
    else:
        entry = str(body.get("entrypoint", current.entrypoint if current else "") or "").strip()
        if not ENTRY_RE.match(entry) or len(entry) > 200:
            raise _bad("model_metric_entrypoint_invalid", "the entry point is package.module:function")
        env = body.get("environment_id", current.environment_id if current else None)
        out.update(expression=None, entrypoint=entry, environment_id=str(env) if env else None)
    out["target"] = target
    return out


def serialise(m: ModelMetric) -> dict[str, Any]:
    return {
        "id": m.id,
        "name": m.name,
        "description": m.description,
        "kind": m.kind,
        "task": m.task,
        "expression": m.expression,
        "entrypoint": m.entrypoint,
        "environment_id": m.environment_id,
        "greater_is_better": bool(m.greater_is_better),
        "target": m.target,
        "version": int(m.version or 1),
        "runs_on": "server_and_agent" if m.kind == "expression" else "agent",
        "last_check": m.last_check,
        "archived": m.archived_at is not None,
        "created_at": m.created_at.isoformat() if m.created_at else None,
        "updated_at": m.updated_at.isoformat() if m.updated_at else None,
    }


def create(db: Session, user: Any, ws_id: str, body: Any) -> ModelMetric:
    fields = clean_input(body)
    live = db.scalar(
        select(func.count()).select_from(ModelMetric).where(ModelMetric.workspace_id == ws_id, ModelMetric.archived_at.is_(None))
    )
    if int(live or 0) >= MAX_PER_WORKSPACE:
        raise _bad("model_metric_limit", f"at most {MAX_PER_WORKSPACE} custom metrics", status.HTTP_409_CONFLICT, max=MAX_PER_WORKSPACE)
    clash = db.scalar(
        select(ModelMetric.id).where(ModelMetric.workspace_id == ws_id, func.lower(ModelMetric.name) == fields["name"].lower())
    )
    if clash:
        raise _bad("model_metric_exists", "a custom metric with this name already exists", status.HTTP_409_CONFLICT, name=fields["name"])
    row = ModelMetric(workspace_id=ws_id, created_by=getattr(user, "id", None), version=1, **fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update(db: Session, row: ModelMetric, body: Any) -> ModelMetric:
    body = dict(body) if isinstance(body, dict) else body
    if isinstance(body, dict):
        body.pop("name", None)  # a name is how runs and monitors refer to it
    fields = clean_input(body, partial=True, current=row)
    changed = any(getattr(row, k) != v for k, v in fields.items())
    for k, v in fields.items():
        setattr(row, k, v)
    if changed:
        row.version = int(row.version or 1) + 1
        row.last_check = None
        row.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return row


def archive(db: Session, row: ModelMetric) -> None:
    row.archived_at = datetime.now(UTC)
    db.commit()


# ------------------------------------------------------------------ preview


def preview(expression: str, y_true: list[Any], y_pred: list[Any], y_score: list[Any] | None) -> float | None:
    """Evaluate on a few typed-in rows, so the form can show what an expression gives."""
    try:
        tree = X.parse(expression)
    except X.MetricExprError as exc:
        code = exc.code
        raise _bad(code, str(exc), **exc.params) from exc
    if not (1 <= len(y_true) <= 1000) or len(y_true) != len(y_pred) or (y_score is not None and len(y_score) != len(y_true)):
        raise _bad("model_metric_preview_rows", "send between 1 and 1000 rows, the same number in each list")
    try:
        return X.evaluate(tree, y_true, y_pred, y_score)
    except (TypeError, ValueError) as exc:
        raise _bad("model_metric_preview_rows", "the rows must be numbers") from exc


# --------------------------------------------------------- use in a run


def freeze_for_run(db: Session, ws_id: str, ids: Any, task: str, *, on_agent: bool) -> list[dict[str, Any]]:
    """The definitions a run uses, copied into its snapshot (a later edit never changes a finished run)."""
    if ids is None:
        return []
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise _bad("model_metric_invalid", "custom_metrics is a list of metric ids", field="custom_metrics")
    if len(ids) > MAX_PER_RUN:
        raise _bad("model_metric_run_limit", f"a run can use at most {MAX_PER_RUN} custom metrics", max=MAX_PER_RUN)
    if task not in ("classification", "regression"):
        raise _bad("model_metric_task_unsupported", "custom metrics are for classification and regression runs", task=task)
    out: list[dict[str, Any]] = []
    for mid in dict.fromkeys(ids):
        row = get_metric(db, ws_id, mid)
        if row.archived_at is not None:
            raise _bad("model_metric_archived", f"{row.name} is archived", status.HTTP_409_CONFLICT, name=row.name)
        if row.task not in ("any", task):
            raise _bad("model_metric_task_mismatch", f"{row.name} is for {row.task} runs", name=row.name, task=row.task)
        if row.kind == "python" and not on_agent:
            raise _bad(
                "model_metric_needs_agent",
                f"{row.name} is a Python metric: it runs only on a compute agent",
                status.HTTP_409_CONFLICT,
                name=row.name,
            )
        out.append(
            {
                "id": row.id,
                "name": row.name,
                "kind": row.kind,
                "expression": row.expression,
                "entrypoint": row.entrypoint,
                "greater_is_better": bool(row.greater_is_better),
                "target": row.target,
                "version": int(row.version or 1),
            }
        )
    return out


def apply_to_experiment(exp: Any, defs: list[dict[str, Any]] | None, *, on_agent: bool) -> list[str]:
    """Register the frozen metrics on a fitted experiment; returns the names added.

    Expressions are compiled by this module; a Python metric is imported only when ``on_agent`` (the
    agent's interpreter has the user's environment). The API server never imports it.
    """
    added: list[str] = []
    for d in defs or []:
        name = str(d["name"])
        proba = d.get("target") == "proba"
        if d.get("kind") == "python":
            if not on_agent:
                raise _bad("model_metric_needs_agent", f"{name} runs only on a compute agent", status.HTTP_409_CONFLICT, name=name)
            func_ = _import_entry(str(d["entrypoint"]))
            score_func = _wrap_python(func_)
        else:
            score_func = X.make_score_func(str(d["expression"]), probabilities=proba)
        exp.add_metric(
            id=name,
            name=name,
            score_func=score_func,
            target="pred_proba" if proba else "pred",
            greater_is_better=bool(d.get("greater_is_better", True)),
        )
        added.append(name)
    return added


def _import_entry(entry: str) -> Any:
    import importlib

    module, func_ = entry.split(":", 1)
    return getattr(importlib.import_module(module), func_)


def _wrap_python(fn: Any) -> Any:
    def score(y_true: Any, y_pred: Any, **_kw: Any) -> float:
        try:
            return float(fn(y_true, y_pred))
        except Exception:  # noqa: BLE001 - a failing fold scores nan, the trial stands
            return float("nan")

    return score


# ----------------------------------------------------------- monitoring


def window_value(row: ModelMetric | dict[str, Any], rows: list[dict[str, Any]], *, task: str | None, positive: Any) -> float | None:
    """Value of an expression metric over the labelled rows of a monitoring window (``None`` for Python metrics)."""
    kind = row["kind"] if isinstance(row, dict) else row.kind
    if kind != "expression":
        return None
    expression = row["expression"] if isinstance(row, dict) else row.expression
    labelled = [r for r in rows if r.get("label") is not None and r.get("prediction") is not None]
    if not labelled:
        return None
    try:
        tree = X.parse(expression)
        if task == "classification":
            pos = str(positive)
            if positive is not None:
                t = [1.0 if str(r["label"]) == pos else 0.0 for r in labelled]
                p = [1.0 if str(r["prediction"]) == pos else 0.0 for r in labelled]
            else:
                classes = sorted({str(r["label"]) for r in labelled} | {str(r["prediction"]) for r in labelled})
                idx = {c: float(i) for i, c in enumerate(classes)}
                t = [idx[str(r["label"])] for r in labelled]
                p = [idx[str(r["prediction"])] for r in labelled]
            sc = [float(r["score"]) if isinstance(r.get("score"), (int, float)) else None for r in labelled]
            scores = None if any(s is None for s in sc) else sc
            if scores is None and X.uses_scores(tree):
                return None
        else:
            t = [float(r["label"]) for r in labelled]
            p = [float(r["prediction"]) for r in labelled]
            scores = None
        return X.evaluate(tree, t, p, scores)
    except (X.MetricExprError, TypeError, ValueError):
        return None
