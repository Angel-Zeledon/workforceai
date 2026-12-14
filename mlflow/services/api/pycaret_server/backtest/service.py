"""Check a model on new data: create, run and read a backtest.

A backtest is a ``jobs`` row of kind ``backtest`` (no table of its own). The
payload carries the request, the progress and, when done, the result; the
``correlation_id`` is the workspace id so "one at a time per workspace" is one
query. The job only reads: it scores the new file with the stored model and
writes aggregates (never the rows).
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pycaret.core.errors import ConfigurationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.backtest import scoring
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    Deployment,
    Experiment,
    Job,
    Pipeline,
    Project,
    Run,
    Trial,
)
from pycaret_server.db.session import get_session
from pycaret_server.errors import coded_params
from pycaret_server.safe_json import finite

_log = logging.getLogger(__name__)

JOB_KIND = "backtest"
ACTIVE = ("queued", "running")
TASKS = ("classification", "regression", "time_series")
#: Most rows scored at once (a bigger file is sampled, and the result says so).
MAX_ROWS = 50_000
_executor: ThreadPoolExecutor | None = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-backtest")
    return _executor


def limits() -> dict[str, Any]:
    return {
        "max_rows": MAX_ROWS,
        "min_rows": dict(scoring.MIN_ROWS),
        "min_per_class": scoring.MIN_PER_CLASS,
        "margin_pct": scoring.MARGIN * 100,
        "tasks": list(TASKS),
    }


# --------------------------------------------------------------- the model


@dataclass
class Subject:
    """The model being checked and everything known about how it was trained."""

    kind: str  # "trial" | "deployment"
    workspace_id: str
    task: str
    target: str | None
    stored_path: str
    run: Run | None
    trial: Trial | None
    deployment: Deployment | None
    metrics: dict[str, Any]
    name: str | None

    def ids(self) -> dict[str, Any]:
        return {
            "run_id": self.run.id if self.run is not None else None,
            "trial_id": self.trial.id if self.trial is not None else None,
            "deployment_id": self.deployment.id if self.deployment is not None else None,
        }


def _numeric(metrics: dict[str, Any] | None) -> dict[str, Any]:
    return {
        k: v
        for k, v in (metrics or {}).items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }


def _run_target(db: Session, run: Run | None) -> str | None:
    if run is None:
        return None
    snap = run.snapshot or {}
    if snap.get("target"):
        return str(snap["target"])
    exp = db.get(Experiment, run.experiment_id)
    return str(exp.target) if exp is not None and exp.target else None


def _run_task(db: Session, run: Run | None) -> str | None:
    if run is None:
        return None
    snap = run.snapshot or {}
    task = str(snap.get("task") or snap.get("task_type") or "").lower()
    if task:
        return task
    exp = db.get(Experiment, run.experiment_id)
    return str(exp.task).lower() if exp is not None and exp.task else None


def workspace_of_run(db: Session, run: Run) -> str:
    exp = db.get(Experiment, run.experiment_id)
    proj = db.get(Project, exp.project_id) if exp is not None else None
    return proj.workspace_id if proj is not None else ""


def subject_for_trial(db: Session, run: Run, trial: Trial) -> Subject:
    return Subject(
        kind="trial",
        workspace_id=workspace_of_run(db, run),
        task=_run_task(db, run) or "",
        target=_run_target(db, run),
        stored_path=trial.stored_path or "",
        run=run,
        trial=trial,
        deployment=None,
        metrics=_numeric(trial.metrics),
        name=trial.name or trial.model_id,
    )


def subject_for_deployment(db: Session, d: Deployment) -> Subject:
    """The model a deployment serves right now (its pipeline, and the trial it came from)."""
    from pycaret_server import batch_predictions as bp
    from pycaret_server.retraining import current_model_metrics, deployment_task

    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    trial: Trial | None = None
    if pipe is not None:
        trial = db.scalars(
            select(Trial).where(Trial.fitted_pipeline_id == pipe.id).limit(1)
        ).first()
    if trial is None and d.trial_id:
        trial = db.get(Trial, d.trial_id)
    run_id = (pipe.origin_run_id if pipe is not None else None) or d.run_id
    if run_id is None and trial is not None:
        run_id = trial.run_id
    run = db.get(Run, run_id) if run_id else None
    try:
        stored = bp._artifact_uri(db, d)  # noqa: SLF001
    except bp.BatchError:
        stored = ""
    task = (deployment_task(db, d) or _run_task(db, run) or "").lower()
    return Subject(
        kind="deployment",
        workspace_id=d.workspace_id,
        task=task,
        target=_run_target(db, run),
        stored_path=stored,
        run=run,
        trial=trial,
        deployment=d,
        metrics=_numeric(current_model_metrics(db, d)),
        name=d.endpoint_slug,
    )


def subject_from_payload(db: Session, p: dict[str, Any]) -> Subject:
    """Rebuild the subject a stored job names (ids only: the payload is never trusted for paths)."""
    ws = p.get("workspace_id")
    if p.get("deployment_id"):
        d = db.get(Deployment, p["deployment_id"])
        if d is None or d.workspace_id != ws:
            raise ConfigurationError("the deployment is gone", code="backtest_model_gone")
        return subject_for_deployment(db, d)
    run = db.get(Run, p.get("run_id")) if p.get("run_id") else None
    trial = db.get(Trial, p.get("trial_id")) if p.get("trial_id") else None
    if run is None or trial is None or trial.run_id != run.id or workspace_of_run(db, run) != ws:
        raise ConfigurationError("the model is gone", code="backtest_model_gone")
    return subject_for_trial(db, run, trial)


# --------------------------------------------------------------- job rows


def active_job(db: Session, workspace_id: str) -> Job | None:
    """A queued or running backtest of the workspace that is not stale."""
    from pycaret_server.billing import plans

    cutoff = plans._fresh_cutoff()  # noqa: SLF001
    return db.scalars(
        select(Job)
        .where(
            Job.kind == JOB_KIND,
            Job.correlation_id == workspace_id,
            Job.status.in_(ACTIVE),
            Job.updated_at >= cutoff,
        )
        .limit(1)
    ).first()


def new_job(db: Session, payload: dict[str, Any]) -> Job:
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload=payload,
        max_attempts=1,
        correlation_id=payload["workspace_id"],
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def submit(job_id: str) -> None:
    """Redis queue when configured, else the in-process pool."""
    settings = get_settings()
    if settings.runs_backend == "redis":
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    _get_executor().submit(_run_inprocess, job_id)


def _run_inprocess(job_id: str) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None or job.status != "queued":
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        job.attempts += 1
        session.commit()
        try:
            handle_job(job, session)
            final, error = "succeeded", None
        except Exception as exc:  # noqa: BLE001
            final, error = "failed", f"{type(exc).__name__}: {exc}"
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status != "cancelled")
            .values(status=final, error=error, finished_at=datetime.now(UTC))
            .execution_options(synchronize_session=False)
        )
        session.commit()
    finally:
        session.close()


def _save(session: Session, job: Job, **changes: Any) -> None:
    job.payload = {**(job.payload or {}), **changes}
    session.commit()


def _clean(value: Any) -> Any:
    import numpy as np

    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, np.generic):
        return _clean(value.item())
    return finite(value)


# ------------------------------------------------------------- execution


def _read_new_data(session: Session, p: dict[str, Any]) -> Any:
    """The new file as a DataFrame (the source must be of the job's workspace)."""
    from fastapi import HTTPException

    from pycaret_server.api.data_sources import read_source_frame

    ds = session.get(DataSource, p.get("data_source_id"))
    if ds is None or ds.workspace_id != p.get("workspace_id"):
        raise ConfigurationError(
            "the new data is no longer available",
            code="backtest_file_unreadable",
            reason="data source not found",
        )
    try:
        return read_source_frame(session, ds)
    except HTTPException as exc:
        raise ConfigurationError(
            "the new data could not be read",
            code="backtest_file_unreadable",
            reason=str(getattr(exc, "detail", ""))[:200],
        ) from exc


def _load_model(subject: Subject) -> Any:
    from pycaret_server.serving import get_registry

    if not subject.stored_path:
        raise ConfigurationError("this model has no saved file", code="backtest_no_model_file")
    # Trial artifacts are joblib files; the serving registry reads plain pickles.
    # joblib reads both, so try it first and fall back to the registry.
    from pycaret_server.api.plots import _load_pipeline_artifact

    errors: list[BaseException] = []
    for loader in (_load_pipeline_artifact, get_registry()._load):  # noqa: SLF001
        try:
            return get_registry()._checked(loader(subject.stored_path))  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    _log.warning("backtest could not load the model", exc_info=errors[0])
    raise ConfigurationError(
        "the model could not be loaded", code="backtest_no_model_file"
    ) from errors[0]


def _decision_for(session: Session, subject: Subject) -> tuple[dict[str, Any] | None, Any]:
    """``(rule, saved decision row)`` of the model: the deployment's rule wins."""
    from pycaret_server.api.decision import active_rule
    from pycaret_server.api.decision import load as load_decision

    row = load_decision(session, subject.trial.id) if subject.trial is not None else None
    rule = active_rule(subject.deployment) if subject.deployment is not None else None
    if rule is not None:
        if (row is None or row.trial_id != rule.get("trial_id")) and rule.get("trial_id"):
            row = load_decision(session, rule["trial_id"])
        return (
            {
                "positive_class": str(rule["positive_class"]),
                "threshold": float(rule["threshold"]),
                "source": "deployment_rule",
            },
            row,
        )
    if row is not None:
        return (
            {
                "positive_class": str(row.positive_class),
                "threshold": float(row.threshold),
                "source": "saved_decision",
            },
            row,
        )
    return None, None


def _drift(session: Session, subject: Subject, current_df: Any) -> dict[str, Any]:
    """Inputs of the new file against the training data (not stored, no alerts)."""
    from pycaret_server import drift_monitor as dm

    try:
        cfg = (
            dm.config_for(session, subject.deployment.id)
            if subject.deployment is not None
            else dm.DriftConfig()
        )
        ref = dm.run_reference(session, subject.run, subject.workspace_id)
        if not ref:
            return {"status": "unavailable", "reason": "no_training_data"}
        cols = [c for c in current_df.columns if str(c) in ref]
        cur = {str(c): current_df[c].tolist() for c in cols}
        return dm.frame_drift(ref, cur, cfg.min_samples)
    except Exception:  # noqa: BLE001 - drift is context, never a reason to lose the result
        _log.info("backtest drift unavailable", exc_info=True)
        return {"status": "unavailable", "reason": "failed"}


def _expected_columns(
    pipe: Any, session: Session, subject: Subject, df_cols: list[str]
) -> list[str]:
    from pycaret_server.serving import pipeline_input_columns

    cols = pipeline_input_columns(pipe)
    if cols:
        return cols
    if subject.run is not None:
        try:
            from pycaret_server.api.runs import _input_schema_for_run

            schema = _input_schema_for_run(subject.run, session)
            if schema and schema.get("columns"):
                return [c["name"] for c in schema["columns"]]
        except Exception:  # noqa: BLE001
            _log.info("backtest could not read the training schema", exc_info=True)
    return [c for c in df_cols if c != subject.target]


def _check_columns(expected: list[str], have: list[str], target: str) -> list[str]:
    """Raise on missing model inputs; return the extra columns (ignored)."""
    cols = {str(c) for c in have}
    missing = [c for c in expected if c not in cols]
    if missing:
        raise ConfigurationError(
            "the new data lacks columns the model needs: " + ", ".join(missing[:20]),
            code="backtest_missing_columns",
            columns=missing[:50],
            count=len(missing),
        )
    return [str(c) for c in have if str(c) not in expected and str(c) != target]


def _warning(code: str, **params: Any) -> dict[str, Any]:
    return {"code": code, "params": params}


def run_backtest(session: Session, p: dict[str, Any]) -> dict[str, Any]:
    """Score the new data with the model and build the result."""
    subject = subject_from_payload(session, p)
    if subject.task not in TASKS:
        raise ConfigurationError(
            f"checking on new data does not cover {subject.task!r} models",
            code="backtest_not_supported_for_task",
            task=subject.task,
        )
    target = (p.get("target") or subject.target or "").strip()
    df = _read_new_data(session, p)
    if not target or target not in df.columns:
        raise ConfigurationError(
            f"the new data has no column {target!r}",
            code="backtest_target_missing",
            target=target,
        )
    pipe = _load_model(subject)
    if subject.task == "time_series":
        body = _forecast(session, subject, pipe, df, target)
    else:
        body = _tabular(session, subject, pipe, df, target, p)
    return {
        "task": subject.task,
        "target": target,
        "subject": {"kind": subject.kind, "name": subject.name, **subject.ids()},
        **body,
    }


def _tabular(
    session: Session, subject: Subject, pipe: Any, df: Any, target: str, p: dict[str, Any]
) -> dict[str, Any]:
    import numpy as np
    import pandas as pd

    from pycaret_server.api.impact import _classes
    from pycaret_server.holdout import _label
    from pycaret_server.serving import conform_input, predict_typed

    task = subject.task
    labelled = df[df[target].notna()]
    if task == "regression":
        num = pd.to_numeric(labelled[target], errors="coerce")
        labelled = labelled[num.notna()].copy()
        labelled[target] = num[num.notna()]
    dropped = int(len(df) - len(labelled))
    if labelled.empty:
        raise ConfigurationError(
            "the outcome column has no values", code="backtest_target_empty", target=target
        )
    total = int(len(labelled))
    if total > MAX_ROWS:
        labelled = labelled.sample(n=MAX_ROWS, random_state=0)
    expected = _expected_columns(pipe, session, subject, [str(c) for c in df.columns])
    extra = _check_columns(expected, [str(c) for c in labelled.columns], target)
    features = labelled.drop(columns=[target])
    try:
        model_input = conform_input(pipe, features)
        y_pred = np.asarray(predict_typed(pipe, model_input))
    except Exception as exc:  # noqa: BLE001
        code, _params = coded_params(exc)
        if code:
            raise
        _log.warning("backtest scoring failed", exc_info=True)
        raise ConfigurationError(
            "the model could not score this data",
            code="backtest_scoring_failed",
            reason=type(exc).__name__,
        ) from exc
    n = int(len(labelled))
    warnings: list[dict[str, Any]] = []
    if extra:
        warnings.append(_warning("extra_columns_ignored", columns=extra[:30], count=len(extra)))
    if dropped:
        warnings.append(_warning("rows_without_outcome", count=dropped))
    if total > n:
        warnings.append(_warning("sampled", rows=n, total=total))
    needed = scoring.MIN_ROWS[task]
    business: dict[str, Any] | None = None
    positive: str | None = None
    n_min_class: int | None = None
    if task == "classification":
        y_true = [_label(v) for v in labelled[target]]
        classes = _classes(pipe, labelled[target])
        labels_pred = [_label(v) for v in y_pred]
        proba = None
        if hasattr(pipe, "predict_proba"):
            try:
                proba = np.asarray(pipe.predict_proba(model_input), dtype=float)
            except Exception:  # noqa: BLE001
                proba = None
        rule, row = _decision_for(session, subject)
        from pycaret_server.api.impact import default_positive

        run_positive = ((subject.run.snapshot or {}).get("setup_params") or {}).get("positive_class") if (
            subject.run is not None
        ) else None
        run_positive = str(run_positive) if run_positive is not None else None
        positive = p.get("positive_class") or (rule or {}).get("positive_class") or None
        if positive is None and len(classes) == 2:
            # Same default as impact and gains (evalfix): the run's positive_class, else the
            # rarer of two clearly uneven classes, else the second sorted label.
            positive = default_positive(classes, pd.Series(y_true), run_positive)
        if positive is not None and positive not in classes:
            raise ConfigurationError(
                f"{positive!r} is not a class of this model",
                code="backtest_unknown_class",
                positive_class=positive,
            )
        unseen = sorted(set(y_true) - set(classes))
        if unseen:
            warnings.append(_warning("unseen_classes", classes=unseen[:10], count=len(unseen)))
        metrics = scoring.classification_metrics(
            y_true, labels_pred, proba, classes, positive, pr_auc_positive=run_positive
        )
        counts = pd.Series(y_true).value_counts()
        if len(classes) == 2 and positive is not None:
            n_pos = int(counts.get(positive, 0))
            n_min_class = min(n_pos, n - n_pos)
            if n_min_class < scoring.MIN_PER_CLASS:
                rate = max(1, n_min_class) / max(1, n)
                needed = min(1_000_000, max(needed, int(np.ceil(scoring.MIN_PER_CLASS / rate))))
        if len(counts) < 2:
            warnings.append(_warning("one_class_only", label=str(counts.index[0])))
        business = _business(rule, row, y_true, proba, classes)
        order = ["AUC", "PR-AUC", "Accuracy", "F1", "Recall", "Prec."]
        baseline: dict[str, Any] = {
            "metric": "Accuracy",
            "value": float(counts.max()) / n if n else None,
        }
    else:
        y_arr = labelled[target].to_numpy(dtype=float)
        metrics = scoring.regression_metrics(y_arr, y_pred)
        order = ["R2", "MAE", "RMSE", "MSE", "MAPE"]
        baseline = {"metric": "MAE", "value": float(np.abs(y_arr - y_arr.mean()).mean())}
    return _result(
        subject,
        metrics,
        order,
        n,
        needed,
        n_min_class,
        warnings,
        baseline,
        business,
        _drift(session, subject, features),
        {
            "rows_total": int(len(df)),
            "rows_scored": n,
            "rows_without_outcome": dropped,
            "ignored_columns": extra[:50],
        },
        positive,
    )


def _business(
    rule: dict[str, Any] | None, row: Any, y_true: list[str], proba: Any, classes: list[str]
) -> dict[str, Any]:
    import numpy as np

    if rule is None:
        return {"available": False, "reason": "no_decision_rule"}
    if len(classes) != 2 or proba is None or rule["positive_class"] not in classes:
        return {"available": False, "reason": "needs_two_class_probabilities"}
    cls = rule["positive_class"]
    score = proba[:, classes.index(cls)]
    is_pos = np.asarray([v == cls for v in y_true])
    same = row is not None and row.positive_class == cls
    return scoring.business_view(
        is_pos,
        score,
        positive_class=cls,
        threshold=rule["threshold"],
        source=rule["source"],
        values=row.values if same else None,
        currency=row.currency if same else None,
        summary=row.summary if same else None,
    )


def _result(
    subject: Subject,
    metrics: dict[str, float | None],
    order: list[str],
    n: int,
    needed: int,
    n_min_class: int | None,
    warnings: list[dict[str, Any]],
    baseline: dict[str, Any] | None,
    business: dict[str, Any] | None,
    drift: dict[str, Any] | None,
    data: dict[str, Any],
    positive: str | None,
) -> dict[str, Any]:
    from pycaret_server.retraining import pick_primary_metric

    primary = pick_primary_metric(None, subject.metrics, subject.task)
    if primary is None or metrics.get(primary) is None:
        primary = next(
            (
                m
                for m in order
                if metrics.get(m) is not None
                and scoring.original_value(subject.metrics, m) is not None
            ),
            None,
        )
    verdict = scoring.verdict(
        primary,
        scoring.original_value(subject.metrics, primary) if primary else None,
        metrics.get(primary) if primary else None,
        n,
        n_min_class=n_min_class,
        needed=needed,
    )
    small = n < needed
    if small:
        warnings.append(_warning("small_file", rows=n, needed=needed))
    return {
        "metrics": scoring.compare(metrics, subject.metrics, order, primary),
        "primary_metric": primary,
        "verdict": verdict,
        "baseline": baseline,
        "business": business,
        "drift": drift,
        "positive_class": positive,
        "data": {**data, "needed": needed, "small": small},
        "warnings": warnings,
    }


# --------------------------------------------------------------- forecasts


def _forecast(
    session: Session, subject: Subject, pipe: Any, df: Any, target: str
) -> dict[str, Any]:
    """Score a forecast against the actuals that arrived after the series the run used."""
    import numpy as np
    import pandas as pd

    from pycaret_server.api.model_selection import time_series_choices
    from pycaret_server.api.plots import load_run_frame
    from pycaret_server.runs.time_series import (
        TIME_INDEX_ROW_ORDER,
        TimeSeriesDataError,
        prepare_time_series_frame,
        resolve_date_column,
    )

    train_df = load_run_frame(subject.run, session) if subject.run is not None else None
    if train_df is None:
        raise ConfigurationError(
            "the training data of this forecast is not available",
            code="backtest_ts_no_training_data",
        )
    setup = (subject.run.snapshot or {}).get("setup_params") or {}
    choices = time_series_choices(setup)
    try:
        date_col = choices.get("date_column") or resolve_date_column(train_df, target)
    except TimeSeriesDataError as exc:
        raise ConfigurationError(str(exc), code="backtest_ts_needs_dates") from exc
    if not date_col or date_col not in df.columns:
        raise ConfigurationError(
            f"the new data has no date column {date_col!r}",
            code="backtest_ts_date_column_missing",
            column=date_col or "",
        )
    new_dates = pd.to_datetime(df[date_col], errors="coerce")
    last_known = pd.to_datetime(train_df[date_col], errors="coerce").max()
    keep = new_dates.notna() & (new_dates > last_known) & df[target].notna()
    fresh = df[keep].copy()
    already = int(len(df) - len(fresh))
    if fresh.empty:
        raise ConfigurationError(
            "the new data has no rows after the last date the model knows",
            code="backtest_ts_no_new_rows",
            last_date=str(last_known)[:10],
        )
    cols = [c for c in train_df.columns if c in fresh.columns]
    combined = pd.concat([train_df[cols], fresh[cols]], ignore_index=True)
    try:
        frame = prepare_time_series_frame(combined, target, **choices)
        train_frame = prepare_time_series_frame(train_df, target, **choices)
    except TimeSeriesDataError as exc:
        raise ConfigurationError(str(exc), code="backtest_ts_irregular_dates") from exc
    if frame.attrs.get("time_index") == TIME_INDEX_ROW_ORDER or not isinstance(
        frame.index, pd.PeriodIndex
    ):
        raise ConfigurationError(
            "the dates are not regular enough to line the new rows up with the forecast",
            code="backtest_ts_irregular_dates",
        )
    observed = pd.PeriodIndex(pd.to_datetime(fresh[date_col]).dt.to_period(frame.index.freq))
    end = train_frame.index[-1]
    periods = frame.index[(frame.index > end) & frame.index.isin(observed)]
    if len(periods) == 0:
        raise ConfigurationError(
            "the new data has no rows after the last date the model knows",
            code="backtest_ts_no_new_rows",
            last_date=str(last_known)[:10],
        )
    try:
        from sktime.forecasting.base import ForecastingHorizon

        kwargs: dict[str, Any] = {"fh": ForecastingHorizon(periods, is_relative=False)}
        exog_cols = [c for c in train_frame.columns if c != target]
        if exog_cols:
            missing = [c for c in exog_cols if c not in frame.columns]
            if missing:
                raise ConfigurationError(
                    "the new data lacks columns the forecast needs",
                    code="backtest_missing_columns",
                    columns=missing[:50],
                    count=len(missing),
                )
            kwargs["X"] = frame.loc[periods, exog_cols]
        pred = pipe.predict(**kwargs)
        if isinstance(pred, pd.DataFrame):
            pred = pred.iloc[:, 0]
        predicted = np.asarray(pred, dtype=float)
    except ConfigurationError:
        raise
    except Exception as exc:  # noqa: BLE001
        _log.warning("backtest forecast failed", exc_info=True)
        raise ConfigurationError(
            "the forecast could not be made",
            code="backtest_scoring_failed",
            reason=type(exc).__name__,
        ) from exc
    actual = frame.loc[periods, target].to_numpy(dtype=float)
    try:
        sp = int(setup.get("seasonal_period") or 1)
    except (TypeError, ValueError):
        sp = 1
    metrics = scoring.forecast_metrics(
        actual, predicted, train_frame[target].to_numpy(dtype=float), sp
    )
    n = int(len(periods))
    warnings: list[dict[str, Any]] = []
    if already:
        warnings.append(_warning("rows_not_after_cutoff", count=already))
    out = _result(
        subject,
        metrics,
        ["MASE", "MAE", "RMSE", "MAPE", "SMAPE"],
        n,
        scoring.MIN_ROWS["time_series"],
        None,
        warnings,
        None,
        None,
        None,
        {
            "rows_total": int(len(df)),
            "rows_scored": n,
            "rows_without_outcome": 0,
            "ignored_columns": [],
        },
        None,
    )
    out["series"] = [
        {"period": str(pr), "actual": float(a), "forecast": float(f)}
        for pr, a, f in zip(periods[:200], actual[:200], predicted[:200], strict=False)
    ]
    out["data"]["last_known"] = str(end)
    return out


# ------------------------------------------------------ pre-flight (sync)


def _coded(exc: BaseException) -> dict[str, Any]:
    code, params = coded_params(exc)
    return {"code": code or "backtest_file_unreadable", "params": params}


def preflight(session: Session, subject: Subject, p: dict[str, Any]) -> dict[str, Any]:
    """Does this file fit the model? The same checks as the job, without scoring.

    Returns ``ok`` plus coded ``errors`` (what would stop the check), coded
    ``warnings``, the row count and the missing / extra columns, so the screen
    can say so before anything starts.
    """
    import pandas as pd

    out: dict[str, Any] = {
        "ok": False,
        "rows": 0,
        "rows_labelled": 0,
        "needed": scoring.MIN_ROWS.get(subject.task, 30),
        "small": False,
        "target": "",
        "missing_columns": [],
        "extra_columns": [],
        "errors": [],
        "warnings": [],
    }
    if subject.task not in TASKS:
        out["errors"].append(
            {"code": "backtest_not_supported_for_task", "params": {"task": subject.task}}
        )
        return out
    target = (p.get("target") or subject.target or "").strip()
    out["target"] = target
    try:
        df = _read_new_data(session, p)
    except ConfigurationError as exc:
        out["errors"].append(_coded(exc))
        return out
    out["rows"] = int(len(df))
    cols = [str(c) for c in df.columns]
    if not target or target not in cols:
        out["errors"].append({"code": "backtest_target_missing", "params": {"target": target}})
        return out
    if subject.task == "time_series":
        return _preflight_forecast(session, subject, df, target, out)
    labelled = df[df[target].notna()]
    if subject.task == "regression":
        labelled = labelled[pd.to_numeric(labelled[target], errors="coerce").notna()]
    out["rows_labelled"] = int(len(labelled))
    if labelled.empty:
        out["errors"].append({"code": "backtest_target_empty", "params": {"target": target}})
        return out
    try:
        pipe = _load_model(subject)
        expected = _expected_columns(pipe, session, subject, cols)
    except ConfigurationError as exc:
        out["errors"].append(_coded(exc))
        return out
    have = set(cols)
    missing = [c for c in expected if c not in have]
    extra = [c for c in cols if c not in expected and c != target]
    out["missing_columns"], out["extra_columns"] = missing[:50], extra[:50]
    if missing:
        out["errors"].append(
            {
                "code": "backtest_missing_columns",
                "params": {"columns": missing[:50], "count": len(missing)},
            }
        )
    if extra:
        out["warnings"].append(_warning("extra_columns_ignored", columns=extra[:30], count=len(extra)))
    return _preflight_rows(out)


def _preflight_rows(out: dict[str, Any]) -> dict[str, Any]:
    n = out["rows_labelled"]
    if n < out["needed"]:
        out["small"] = True
        out["warnings"].append(_warning("small_file", rows=n, needed=out["needed"]))
    out["ok"] = not out["errors"]
    return out


def _date_column(subject: Subject, train_df: Any, target: str) -> str | None:
    from pycaret_server.api.model_selection import time_series_choices
    from pycaret_server.runs.time_series import TimeSeriesDataError, resolve_date_column

    setup = ((subject.run.snapshot if subject.run is not None else None) or {}).get("setup_params") or {}
    try:
        return time_series_choices(setup).get("date_column") or resolve_date_column(train_df, target)
    except TimeSeriesDataError:
        return None


def _preflight_forecast(
    session: Session, subject: Subject, df: Any, target: str, out: dict[str, Any]
) -> dict[str, Any]:
    import pandas as pd

    from pycaret_server.api.plots import load_run_frame

    train_df = load_run_frame(subject.run, session) if subject.run is not None else None
    if train_df is None:
        out["errors"].append({"code": "backtest_ts_no_training_data", "params": {}})
        return out
    date_col = _date_column(subject, train_df, target)
    if not date_col or date_col not in df.columns:
        out["errors"].append(
            {"code": "backtest_ts_date_column_missing", "params": {"column": date_col or ""}}
        )
        return out
    last_known = pd.to_datetime(train_df[date_col], errors="coerce").max()
    dates = pd.to_datetime(df[date_col], errors="coerce")
    fresh = int((dates.notna() & (dates > last_known) & df[target].notna()).sum())
    out["rows_labelled"] = fresh
    if fresh == 0:
        out["errors"].append(
            {"code": "backtest_ts_no_new_rows", "params": {"last_date": str(last_known)[:10]}}
        )
        return out
    ignored = int(len(df)) - fresh
    if ignored:
        out["warnings"].append(_warning("rows_not_after_cutoff", count=ignored))
    return _preflight_rows(out)


# ------------------------------------------------------------- retrain data


def original_training_frame(session: Session, run: Run | None) -> Any:
    """The data the checked model was trained on (target included), or ``None``."""
    if run is None:
        return None
    from pycaret_server.api.plots import load_run_frame

    try:
        return load_run_frame(run, session)
    except Exception:  # noqa: BLE001 - the retrain says the history is unavailable
        _log.info("backtest could not load the original training data", exc_info=True)
        return None


def combine_frames(
    original: Any, new: Any, target: str, *, date_col: str | None = None
) -> tuple[Any, dict[str, int]]:
    """Original rows plus the new labelled rows, same columns, exact duplicates dropped.

    Only new rows are ever dropped as duplicates (of an original row or of an
    earlier new row). For forecasts only periods after the last original date
    are appended and the result is sorted by date.
    """
    import pandas as pd

    cols = [str(c) for c in original.columns]
    fresh = new[new[target].notna()]
    if date_col and date_col in fresh.columns and date_col in original.columns:
        last = pd.to_datetime(original[date_col], errors="coerce").max()
        d = pd.to_datetime(fresh[date_col], errors="coerce")
        fresh = fresh[d.notna() & (d > last)]
    rows_new = int(len(fresh))
    fresh = fresh.reindex(columns=cols)
    both = pd.concat([original, fresh], ignore_index=True)
    n0 = int(len(original))
    dup = both.duplicated(keep="first").to_numpy()
    dup[:n0] = False
    both = both[~dup]
    if date_col and date_col in both.columns:
        both = both.sort_values(date_col, kind="stable")
    both = both.reset_index(drop=True)
    return both, {
        "rows_original": n0,
        "rows_new": rows_new,
        "duplicates_removed": int(dup.sum()),
        "rows_combined": int(len(both)),
    }


def retrain_plan(session: Session, p: dict[str, Any], mode: str) -> dict[str, Any]:
    """Row counts of what a retrain would use; the combined frame when ``mode`` asks for it."""
    subject = subject_from_payload(session, p)
    result = p.get("result") or {}
    target = str(result.get("target") or subject.target or "")
    rows_new = int((result.get("data") or {}).get("rows_scored") or 0)
    plan: dict[str, Any] = {"mode": mode, "rows_new": rows_new, "frame": None}
    if mode == "new_only":
        plan.update(rows_used=rows_new, rows_original=None, duplicates_removed=0, rows_combined=None)
        return plan
    original = original_training_frame(session, subject.run)
    if original is None or target not in original.columns:
        raise ConfigurationError(
            "the data the model was trained on is not available to combine",
            code="backtest_retrain_original_unavailable",
        )
    new = _read_new_data(session, p)
    if target not in new.columns:
        raise ConfigurationError(
            f"the new data has no column {target!r}",
            code="backtest_target_missing",
            target=target,
        )
    date_col = _date_column(subject, original, target) if subject.task == "time_series" else None
    frame, counts = combine_frames(original, new, target, date_col=date_col)
    plan.update(counts)
    plan.update(rows_used=counts["rows_combined"], frame=frame)
    return plan


def save_retrain_source(
    session: Session, user_id: str, workspace_id: str, frame: Any, name: str
) -> str:
    """Store the combined table as a dataset of the workspace; return its id."""
    import hashlib
    import tempfile
    import uuid
    from pathlib import Path

    from pycaret_server.api.data_sources import _check_name_available, _store_upload
    from pycaret_server.billing.plans import check_dataset_count, check_dataset_upload
    from pycaret_server.datasources.uploads import upload_key

    data = frame.to_csv(index=False).encode("utf-8")
    check_dataset_count(session, workspace_id)
    check_dataset_upload(session, workspace_id, len(data))
    name = _check_name_available(session, workspace_id, name)
    file_id = str(uuid.uuid4())
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"{file_id}.csv"
        path.write_bytes(data)
        uri = _store_upload(upload_key(workspace_id, file_id, ".csv"), path)
    ds = DataSource(
        workspace_id=workspace_id,
        name=name,
        kind="csv_upload",
        description="Original training data plus the new rows (check on new data)",
        config={
            "path": uri,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
            "rows": int(len(frame)),
            "columns": [str(c) for c in frame.columns],
            "uploaded_at": datetime.now(UTC).isoformat(),
        },
        created_by=user_id,
    )
    session.add(ds)
    session.commit()
    session.refresh(ds)
    return ds.id


# --------------------------------------------------------------- the job


def handle_job(job: Job, session: Session) -> None:
    """Run the backtest of ``job`` (worker handler and in-process path)."""
    p = dict(job.payload or {})
    try:
        _save(session, job, progress={"phase": "scoring"})
        result = _clean(run_backtest(session, p))
        _save(session, job, result=result, progress={"phase": "done"})
    except Exception as exc:  # noqa: BLE001
        code, params = coded_params(exc)
        if not code:
            _log.exception("backtest job %s failed", job.id)
            code, params = "backtest_scoring_failed", {"reason": type(exc).__name__}
        _save(session, job, error={"code": code, "message": str(exc)[:500], "params": params})
        raise


# --------------------------------------------------------------- reading


def serialise(job: Job, *, with_result: bool = True) -> dict[str, Any]:
    p = job.payload or {}
    out: dict[str, Any] = {
        "id": job.id,
        "kind": "deployment" if p.get("deployment_id") else "trial",
        "run_id": p.get("run_id"),
        "trial_id": p.get("trial_id"),
        "deployment_id": p.get("deployment_id"),
        "data_source_id": p.get("data_source_id"),
        "target": p.get("target"),
        "positive_class": p.get("positive_class"),
        "status": job.status,
        "progress": p.get("progress") or {"phase": "queued"},
        "error": p.get("error"),
        "retrain": p.get("retrain"),
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "created_by": p.get("created_by"),
    }
    r = p.get("result")
    if with_result:
        out["result"] = r
    elif r:
        v = r.get("verdict") or {}
        out["summary"] = {
            "verdict": v.get("status"),
            "metric": v.get("metric"),
            "original": v.get("original"),
            "new": v.get("new"),
            "rows": (r.get("data") or {}).get("rows_scored"),
        }
    return out
