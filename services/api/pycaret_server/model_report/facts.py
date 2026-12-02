"""Collect the stored facts of one trial for the plain-language report.

Everything returned is read from the database, the run's dataset or the
fitted pipeline; nothing is estimated. A part that cannot be read is left
out (``None`` or absent) and the text layer says so.
"""

from __future__ import annotations

import logging
from typing import Any

_log = logging.getLogger(__name__)

MAX_PROFILE_ROWS = 50_000
MAX_SCORED_ROWS = 20_000
MIN_GROUP_ROWS = 20
MAX_CLASSES_SHOWN = 6
TOP_FEATURES = 8
DIRECTION_MIN_CORR = 0.15


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _clean_metrics(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in (raw or {}).items():
        f = _num(v)
        if f is not None:
            out[str(k)] = f
    return out


def _target_of(snap: dict[str, Any]) -> str | None:
    target = snap.get("target")
    if not target and snap.get("sklearn_dataset"):
        try:
            from pycaret_server.runs.plans import load_sklearn_dataset

            _, target = load_sklearn_dataset(snap["sklearn_dataset"])
        except Exception:  # noqa: BLE001
            target = None
    return str(target) if target else None


def _dataset_facts(df: Any, target: str | None, setup: dict[str, Any]) -> dict[str, Any]:
    """Rows, dates, class balance and data warnings of the run's dataset."""
    facts: dict[str, Any] = {"n_rows": int(len(df)), "n_features": max(0, int(df.shape[1]) - 1)}
    if target is None or target not in df.columns:
        facts["n_features"] = int(df.shape[1])
        return facts
    sample = df if len(df) <= MAX_PROFILE_ROWS else df.sample(MAX_PROFILE_ROWS, random_state=0)
    try:
        from pycaret_server.api.data_sources import _compute_dataset_profile

        profile = _compute_dataset_profile(sample, target=target)
    except Exception:  # noqa: BLE001
        _log.warning("report: dataset profile failed", exc_info=True)
        return facts
    facts["warnings"] = [
        {"kind": w.get("kind"), "column": w.get("column"), "params": w.get("params") or {}}
        for w in profile.get("warnings", [])
        if w.get("kind")
        in ("possible_leakage", "class_imbalance", "rare_class", "duplicates", "id_like")
    ]
    balance = profile.get("class_balance")
    if balance and balance.get("classes"):
        total = max(1, sum(int(c["count"]) for c in balance["classes"]))
        facts["classes"] = [
            {"value": str(c["value"]), "count": int(c["count"]), "pct": int(c["count"]) / total}
            for c in balance["classes"]
        ]
        facts["imbalance_ratio"] = _num(balance.get("imbalance_ratio"))
    date_col = (setup or {}).get("_date_column")
    for col in profile.get("columns", []):
        stats = col.get("stats") or {}
        if col.get("kind") == "datetime" and stats.get("min") and stats.get("max"):
            if date_col in (None, col["name"]):
                facts["date_range"] = {
                    "column": str(col["name"]),
                    "min": str(stats["min"])[:10],
                    "max": str(stats["max"])[:10],
                }
                break
    return facts


def _split(df: Any, target: str, task: str, snap: dict[str, Any]) -> tuple[Any, Any]:
    from sklearn.model_selection import train_test_split

    seed = int(snap.get("session_id") or (snap.get("setup_params") or {}).get("session_id") or 0)
    train_size = float(
        (snap.get("setup_params") or {}).get("train_size") or snap.get("train_size") or 0.7
    )
    y = df[target]
    X = df.drop(columns=[target])
    try:
        stratify = y if task == "classification" else None
        _, X_test, _, y_test = train_test_split(
            X, y, train_size=train_size, random_state=seed, stratify=stratify
        )
    except Exception:  # noqa: BLE001
        _, X_test, _, y_test = train_test_split(X, y, train_size=train_size, random_state=seed)
    if len(X_test) > MAX_SCORED_ROWS:
        X_test = X_test.sample(MAX_SCORED_ROWS, random_state=seed)
        y_test = y_test.loc[X_test.index]
    return X_test, y_test


def diagnostics(
    pipeline: Any,
    df: Any,
    target: str,
    task: str,
    snap: dict[str, Any],
    top_columns: list[str],
) -> dict[str, Any]:
    """Confusion in words, weakest segment and feature direction from the holdout."""
    import numpy as np
    import pandas as pd

    from pycaret_server.api.runs import _same_label_space

    X_test, y_test = _split(df, target, task, snap)
    preds = pipeline.predict(X_test)
    out: dict[str, Any] = {"n_scored": int(len(X_test))}
    if task == "classification":
        truth, pred = _same_label_space(df[target], y_test, preds)
        pred_s = pd.Series(np.asarray(pred), index=truth.index)
        labels = sorted(set(truth.unique()) | set(pred_s.unique()))
        per_class = []
        for lab in labels:
            real = truth == lab
            said = pred_s == lab
            n_real, n_said = int(real.sum()), int(said.sum())
            hit = int((real & said).sum())
            per_class.append(
                {
                    "label": str(lab),
                    "n_real": n_real,
                    "recall": hit / n_real if n_real else None,
                    "precision": hit / n_said if n_said else None,
                }
            )
        per_class.sort(key=lambda c: c["n_real"], reverse=True)
        out["confusion"] = {"classes": per_class[:MAX_CLASSES_SHOWN], "n_labels": len(labels)}
        score = (truth == pred_s).astype(float)
        out["overall"] = float(score.mean())
        score_name = "accuracy"
        numeric_pred = None
        if len(labels) == 2:
            numeric_pred = (pred_s == labels[1]).astype(float)
            out["positive"] = str(labels[1])
    else:
        truth = pd.Series(y_test).astype(float)
        pred_f = pd.Series(np.asarray(preds, dtype=float), index=truth.index)
        score = (truth - pred_f).abs()
        out["overall"] = float(score.mean())
        score_name = "mae"
        numeric_pred = pred_f
    out["score_name"] = score_name

    # Weakest segment: first important column with at least two groups of enough rows.
    for col in top_columns:
        if col not in X_test.columns:
            continue
        series = X_test[col]
        if pd.api.types.is_numeric_dtype(series) and series.nunique(dropna=True) > 12:
            try:
                grouping = pd.qcut(series, q=4, duplicates="drop").astype(str)
            except Exception:  # noqa: BLE001
                continue
        else:
            grouping = series.astype(str)
        groups = []
        for value, idx in grouping.groupby(grouping).groups.items():
            if len(idx) >= MIN_GROUP_ROWS:
                groups.append(
                    {"value": str(value), "n": int(len(idx)), "score": float(score.loc[idx].mean())}
                )
        if len(groups) < 2:
            continue
        higher_better = score_name == "accuracy"
        groups.sort(key=lambda g: g["score"], reverse=not higher_better)
        out["segment"] = {"column": col, "groups": groups[:3], "best": groups[-1]}
        break

    # Direction of the top features: rank correlation with what the model answers.
    if numeric_pred is not None:
        directions: dict[str, str] = {}
        for col in top_columns[:TOP_FEATURES]:
            if col not in X_test.columns or not pd.api.types.is_numeric_dtype(X_test[col]):
                continue
            try:
                r = X_test[col].rank().corr(numeric_pred.rank())
            except Exception:  # noqa: BLE001
                continue
            if r is not None and r == r and abs(r) >= DIRECTION_MIN_CORR:
                directions[col] = "up" if r > 0 else "down"
        out["directions"] = directions
    return out


def gather(
    run: Any, trial: Any, db: Any, *, with_model: bool = True, timeout: float = 25.0
) -> dict[str, Any]:
    """The facts of ``trial`` (a Trial row of ``run``)."""
    from sqlalchemy import select

    from pycaret_server.api.plots import _load_pipeline_artifact, load_run_frame
    from pycaret_server.db import Experiment, Trial, TrialDecision

    snap = run.snapshot or {}
    setup = snap.get("setup_params") or {}
    task = (snap.get("task") or snap.get("task_type") or "").lower()
    if not task:
        exp = db.get(Experiment, run.experiment_id)
        task = str(getattr(exp, "task", "") or "").lower()
    target = _target_of(snap)
    explain = dict(trial.explain or {}) if trial.explain else None
    baseline = db.scalars(
        select(Trial).where(Trial.run_id == run.id, Trial.is_baseline.is_(True))
    ).first()
    when = trial.finished_at or trial.created_at
    facts: dict[str, Any] = {
        "task": task,
        "target": target,
        "model_id": trial.model_id,
        "model_name": trial.name or trial.model_id,
        "trial_id": trial.id,
        "run_id": run.id,
        "kind": trial.kind or "compare",
        "is_baseline": bool(trial.is_baseline),
        "promoted": bool(trial.fitted_pipeline_id),
        "date": when.date().isoformat() if when else None,
        "metrics": _clean_metrics(trial.metrics),
        "baseline_metrics": _clean_metrics(baseline.metrics) if baseline is not None else None,
        "folds": setup.get("fold") if isinstance(setup.get("fold"), int) else None,
        "train_size": _num(setup.get("train_size") or snap.get("train_size")),
        "steps": [
            str(s.get("type"))
            for s in (snap.get("pipeline_spec_steps") or [])
            if isinstance(s, dict) and s.get("type") and s.get("enabled", True)
        ],
        "trial_params": trial.params if isinstance(trial.params, dict) else None,
        "explain": explain,
        "fairness": dict(trial.fairness) if getattr(trial, "fairness", None) else None,
        "n_rows": int(snap.get("data_inline_rows") or 0) or None,
        "notes": [],
    }
    saved = db.scalar(select(TrialDecision).where(TrialDecision.trial_id == trial.id))
    if saved is not None:
        facts["decision"] = {
            "positive_class": saved.positive_class,
            "currency": saved.currency,
            "threshold": saved.threshold,
            "values": saved.values,
            "summary": saved.summary,
        }
    df = None
    try:
        df = load_run_frame(run, db)
    except Exception:  # noqa: BLE001
        _log.warning("report: dataset load failed", exc_info=True)
    if df is not None:
        facts.update(_dataset_facts(df, target, setup))
    if with_model and df is not None and trial.stored_path:
        _model_parts(facts, trial, run, db, df, target, task, snap, timeout)
    return facts


def _model_parts(
    facts: dict[str, Any],
    trial: Any,
    run: Any,
    db: Any,
    df: Any,
    target: str | None,
    task: str,
    snap: dict[str, Any],
    timeout: float,
) -> None:
    """Parts that need the fitted model; a failure or timeout just drops the part."""
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import select

    from pycaret_server.api.plots import _load_pipeline_artifact
    from pycaret_server.db import Trial
    from pycaret_server.model_report import facts_other

    job = None
    key = ""
    if task in ("classification", "regression") and target and target in df.columns:
        importance = (facts.get("explain") or {}).get("importance") or []
        top = [str(r["column"]) for r in importance[:TOP_FEATURES] if "column" in r]
        key, job = "diag", (diagnostics, df, target, task, snap, top)
    elif task == "anomaly":
        key, job = "anomaly", (facts_other.anomaly_facts, df, snap, trial)
    elif task == "clustering":
        key, job = "clusters", (facts_other.clustering_facts, df, snap)
    elif task == "time_series" and target and target in df.columns:
        refs: dict[str, Any] = {}
        rows = db.scalars(
            select(Trial).where(
                Trial.run_id == run.id,
                Trial.model_id.in_(("naive", "snaive")),
                Trial.status == "succeeded",
            )
        ).all()
        for r in rows:
            mae = _clean_metrics(r.metrics).get("MAE")
            if mae is not None and r.kind in (None, "compare"):
                refs[r.model_id] = mae
        key, job = "forecast", (facts_other.forecast_facts, df, target, snap, refs)
    if job is None:
        return
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        pipeline = _load_pipeline_artifact(trial.stored_path)
        fn, *args = job
        future = pool.submit(fn, pipeline, *args)
        facts[key] = future.result(timeout=timeout)
    except Exception:  # noqa: BLE001 - timeouts and odd pickles just drop the section
        _log.warning("report: model-based section failed", exc_info=True)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
