"""Apply a bias mitigation to a trial's model and compare it with the original on the labelled holdout.

Two methods (:mod:`pycaret_server.fairness.mitigation`):

``reweighing``
    refits the final estimator of the model on the training rows with fairness weights; a new
    ``mitigated`` trial is saved in the same run, and the fairness numbers are shown before and after.
``threshold_optimizer``
    picks a cut-off per group on half of the holdout and measures on the other half; optionally saved
    as a new ``mitigated`` trial (needs the group column to be a model input).

Nothing is deployed and no decision rule changes: the user compares and chooses.
"""

from __future__ import annotations

import hashlib
import inspect
import uuid
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.fairness import decision_level as D
from pycaret_server.fairness import lending as L
from pycaret_server.fairness import metrics as M
from pycaret_server.fairness import mitigation as MIT

MAX_TRAIN_ROWS = 200_000
MIN_FIT_ROWS = 400  # below this the optimizer is fitted and measured on the same rows


def _bad(code: str, message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT, **params: Any) -> ApiError:
    return ApiError(status_code, code, message, **params)


def _yes(pipe: Any, X: pd.DataFrame, positive: str, thr: float | None) -> np.ndarray:  # noqa: N803
    if thr is not None:
        got = L._yes_at(pipe, X, positive, float(thr))  # noqa: SLF001
        if got is not None:
            return got
    return np.asarray([str(v) == positive for v in np.asarray(pipe.predict(X))], dtype=bool)


def _score(pipe: Any, X: pd.DataFrame, positive: str) -> np.ndarray:  # noqa: N803
    if not hasattr(pipe, "predict_proba"):
        raise _bad("mitigation_needs_probabilities", "this model gives no probabilities, so cut-offs cannot be set per group")
    proba = np.asarray(pipe.predict_proba(X), dtype=float)
    names = [str(c) for c in getattr(pipe, "classes_", [])]
    if positive not in names or proba.ndim != 2 or proba.shape[1] != len(names):
        raise _bad("mitigation_needs_probabilities", "this model gives no probabilities, so cut-offs cannot be set per group")
    return proba[:, names.index(positive)]


def _summary(labels: np.ndarray, yes: np.ndarray, y_pos: np.ndarray, min_rows: int) -> dict[str, Any]:
    table = MIT.group_table(labels, y_pos, yes)
    return {
        "rows": int(len(labels)),
        "accuracy": float((yes == y_pos).mean()) if len(y_pos) else None,
        "selection_rate": float(yes.mean()) if len(yes) else None,
        "groups": table,
        "selection_gap": MIT.disparity(table, "selection_rate", min_rows),
        "tpr_gap": MIT.disparity(table, "tpr", min_rows),
        "fpr_gap": MIT.disparity(table, "fpr", min_rows),
        "decision": D.decision_metrics(labels, yes, y_pos, min_rows=min_rows),
    }


def _stable_grouping(series: pd.Series, column: str, bins: list[float] | None) -> None:
    numeric = pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)
    if numeric and not bins and not M.looks_like_age(column) and series.nunique(dropna=True) > M.MAX_GROUPS:
        raise _bad("mitigation_needs_bins", f"give cut points for {column}: it has too many different values to group", column=column)


def run(
    db: Session,
    user: Any,
    *,
    run_row: Any,
    trial: Any,
    ctx: tuple[pd.DataFrame, str, str, dict[str, Any], set[str]],
    pipeline: Any,
    body: dict[str, Any],
    cutoff: dict[str, Any],
    classes: list[str],
    positive: str,
) -> dict[str, Any]:
    """Compute the mitigation, store it, and (when it makes a model) the new trial."""
    from pycaret_server.api.runs import _same_label_space
    from pycaret_server.runs.holdout import holdout_split

    df, target, task, snap, inputs = ctx
    method = body["method"]
    column = body["column"]
    bins = body.get("bins") or None
    min_rows = int(body.get("min_group_rows") or D.MIN_GROUP_ROWS)
    if column == target or column not in df.columns:
        raise _bad("fairness_unknown_column", f"unknown column {column!r}", status.HTTP_400_BAD_REQUEST, column=column)
    _stable_grouping(df[column], column, bins)
    X_train, X_test, y_train, y_test, _period = holdout_split(df, target, task, snap)  # noqa: N806
    if len(X_test) > 20_000:
        X_test = X_test.sample(20_000, random_state=0)  # noqa: N806
        y_test = y_test.loc[X_test.index]
    truth, _p = _same_label_space(df[target], y_test, np.asarray(pipeline.predict(X_test)))
    y_pos = np.asarray(truth.to_numpy(dtype=object) == positive, dtype=bool)
    labels = M.assign_groups(X_test[column], column, bins)[0].to_numpy(dtype=object)
    thr = cutoff.get("threshold")
    warnings: list[str] = []
    result: dict[str, Any] = {
        "method": method,
        "column": column,
        "bins": bins,
        "positive_class": positive,
        "cutoff": {"source": cutoff.get("source"), "threshold": thr},
        "min_group_rows": min_rows,
    }
    new_pipe: Any = None
    if method == "reweighing":
        new_pipe = _reweigh(pipeline, X_train, y_train, column, bins)
        before = _summary(labels, _yes(pipeline, X_test, positive, thr), y_pos, min_rows)
        after = _summary(labels, _yes(new_pipe, X_test, positive, thr), y_pos, min_rows)
        result["weights"] = _weight_table(X_train[column], y_train, column, bins)
    else:
        criterion = body.get("criterion") or "demographic_parity"
        if criterion not in MIT.CRITERIA:
            raise _bad("mitigation_criterion_invalid", "criterion must be demographic_parity or equal_opportunity")
        result["criterion"] = criterion
        score = _score(pipeline, X_test, positive)
        default = float(thr) if thr is not None else 0.5
        idx = np.arange(len(score))
        rng = np.random.default_rng(0)
        rng.shuffle(idx)
        if len(idx) >= MIN_FIT_ROWS:
            fit_i, eval_i = idx[: len(idx) // 2], idx[len(idx) // 2 :]
            result["evaluated_on_fit_rows"] = False
        else:
            fit_i = eval_i = idx
            result["evaluated_on_fit_rows"] = True
            warnings.append("mitigation_small_holdout")
        plan = MIT.optimize_thresholds(
            labels[fit_i], y_pos[fit_i], score[fit_i], criterion=criterion, default=default, min_rows=max(10, min_rows // 2)
        )
        if not plan["feasible"]:
            raise _bad("mitigation_not_enough_groups", "at least two groups with enough rows are needed to set cut-offs")
        result["thresholds"] = {k: round(v, 6) for k, v in plan["thresholds"].items()}
        result["default_threshold"] = default
        before_yes = score[eval_i] >= default
        after_yes = MIT.apply_thresholds(labels[eval_i], score[eval_i], plan["thresholds"], default)
        before = _summary(labels[eval_i], before_yes, y_pos[eval_i], min_rows)
        after = _summary(labels[eval_i], after_yes, y_pos[eval_i], min_rows)
        warnings.append("mitigation_uses_protected_attribute")
        if body.get("save_model", True):
            if column in inputs:
                new_pipe = MIT.ThresholdOptimizerPipeline(
                    pipeline, column, bins, plan["thresholds"], default, positive, classes
                )
            else:
                warnings.append("mitigation_column_not_input")
    result["before"], result["after"] = before, after
    result["warnings"] = warnings
    result["improved"] = _improved(before, after, method, result.get("criterion"))
    new_trial_id = _save_trial(db, run_row, trial, new_pipe, method, X_test, truth, positive) if new_pipe is not None else None
    result["new_trial_id"] = new_trial_id
    from pycaret_server.modelmetrics.models import FairnessMitigation

    row = FairnessMitigation(
        workspace_id=trial.workspace_id,
        trial_id=trial.id,
        new_trial_id=new_trial_id,
        method=method,
        criterion=result.get("criterion"),
        attribute={"column": column, "bins": bins},
        result=result,
        created_by=getattr(user, "id", None),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    result["id"] = row.id
    return result


def _improved(before: dict[str, Any], after: dict[str, Any], method: str, criterion: str | None) -> bool | None:
    key = "tpr_gap" if criterion == "equal_opportunity" else "selection_gap"
    b, a = before.get(key), after.get(key)
    if b is None or a is None:
        return None
    return bool(a < b)


def _weight_table(col: pd.Series, y: pd.Series, column: str, bins: list[float] | None) -> list[dict[str, Any]]:
    g = M.assign_groups(col, column, bins)[0].to_numpy(dtype=object)
    w = MIT.reweighing_weights(g, np.asarray(y, dtype=object))
    out = []
    for gv in sorted(set(g.tolist())):
        for yv in sorted({str(v) for v in np.asarray(y, dtype=object)}):
            cell = (g == gv) & (np.asarray([str(v) for v in np.asarray(y, dtype=object)]) == yv)
            if cell.any():
                out.append({"group": str(gv), "label": yv, "rows": int(cell.sum()), "weight": round(float(w[cell][0]), 4)})
    return out[:60]


def _reweigh(pipeline: Any, X_train: pd.DataFrame, y_train: pd.Series, column: str, bins: list[float] | None) -> Any:  # noqa: N803
    """The pipeline with its final estimator refitted on reweighed training rows."""
    from sklearn.base import clone
    from sklearn.pipeline import Pipeline

    from pycaret.core.label_pipeline import LabelPipeline, _as, without_labels

    if len(X_train) > MAX_TRAIN_ROWS:
        raise _bad("mitigation_too_many_rows", f"reweighing refits on at most {MAX_TRAIN_ROWS} rows", max=MAX_TRAIN_ROWS)
    base = without_labels(pipeline)
    if not isinstance(base, Pipeline) or len(base.steps) < 1:
        raise _bad("mitigation_model_unsupported", "this model cannot be refitted with weights")
    name, est = base.steps[-1]
    if "sample_weight" not in inspect.signature(est.fit).parameters:
        raise _bad("mitigation_no_sample_weight", "this model type does not accept row weights; try the threshold optimizer", model=type(est).__name__)
    labels_arr = getattr(pipeline, "target_labels_", None) if isinstance(pipeline, LabelPipeline) else None
    y_arr = np.asarray(y_train)
    if labels_arr is not None:
        lookup = {str(v): i for i, v in enumerate(np.asarray(labels_arr))}
        y_enc = np.asarray([lookup[str(v)] for v in y_arr])
    else:
        y_enc = y_arr
    groups = M.assign_groups(X_train[column], column, bins)[0].to_numpy(dtype=object)
    w = MIT.reweighing_weights(groups, y_arr.astype(object))
    pre = base[:-1] if len(base.steps) > 1 else None
    Xt = pre.transform(X_train) if pre is not None else X_train  # noqa: N806
    new_est = clone(est)
    new_est.fit(Xt, y_enc, sample_weight=w)
    import copy

    steps = [*copy.deepcopy(base.steps[:-1]), (name, new_est)]
    new = Pipeline(steps=steps)
    if labels_arr is not None:
        out = _as(LabelPipeline, new)
        out.target_labels_ = labels_arr
        return out
    return new


def _save_trial(db: Session, run_row: Any, trial: Any, pipe: Any, method: str, X_test: pd.DataFrame, truth: pd.Series, positive: str) -> str:  # noqa: N803
    from sklearn.metrics import accuracy_score, roc_auc_score

    from pycaret_server.api.runs import _same_label_space  # noqa: F401
    from pycaret_server.db import Trial
    from pycaret_server.storage import get_object_store

    try:
        import cloudpickle
    except ImportError:  # pragma: no cover
        import pickle as cloudpickle  # type: ignore[no-redef]
    metrics: dict[str, Any] = {}
    try:
        pred = [str(v) for v in np.asarray(pipe.predict(X_test))]
        metrics["Accuracy"] = float(accuracy_score(truth.astype(str), pred))
        if hasattr(pipe, "predict_proba") and truth.nunique() == 2:
            metrics["AUC"] = float(roc_auc_score(truth.astype(str) == positive, _score(pipe, X_test, positive)))
    except Exception:  # noqa: BLE001 - the model is still saved; metrics are a convenience
        metrics = {k: v for k, v in metrics.items() if v is not None}
    blob = cloudpickle.dumps(pipe)
    new_id = str(uuid.uuid4())
    uri = get_object_store().put_bytes(f"runs/{run_row.id}/trials/mitigated-{new_id}.pkl", blob)
    now = datetime.now(UTC)
    suffix = "rw" if method == "reweighing" else "thr"
    db.add(
        Trial(
            id=new_id,
            run_id=trial.run_id,
            experiment_id=trial.experiment_id,
            workspace_id=trial.workspace_id,
            name=f"{trial.name or trial.model_id} ({suffix})"[:128],
            model_id=f"{trial.model_id}_{suffix}"[:64],
            kind="mitigated",
            status="succeeded",
            started_at=now,
            finished_at=now,
            duration_ms=0.0,
            metrics=metrics,
            stored_path=uri,
            sha256=hashlib.sha256(blob).hexdigest(),
            size_bytes=len(blob),
            params={"_mitigation": {"method": method, "source_trial_id": trial.id}},
            parent_trial_ids=[trial.id],
        )
    )
    db.flush()
    return new_id
