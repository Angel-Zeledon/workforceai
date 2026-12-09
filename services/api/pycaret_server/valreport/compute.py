"""Compute the results of a validation report or a monitoring report.

Samples
-------
* development: the training split of the run's data (the rows the model learnt from);
* holdout: the run's held-out rows (same seed and share as training; the
  newest rows when the run used a time holdout);
* out-of-time (optional): a labelled data source the validator picks;
* current (monitoring): what the deployment scored recently, with the real
  outcomes that arrived since, or a labelled data source scored now.

Everything is deterministic (fixed seeds, fixed bins). A test that cannot be
measured is grey with a reason code; the report is still stored.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.valreport import metrics as M
from pycaret_server.valreport import thresholds as T

_log = logging.getLogger(__name__)

RESULTS_VERSION = 1
#: Rows per sample (a fixed-seed sample above this).
MAX_ROWS = 20_000
#: Rows of a labelled data source read before sampling.
MAX_SOURCE_ROWS = 200_000
#: Rows the sensitivity test re-scores.
SENSITIVITY_ROWS = 5_000
SENSITIVITY_DRIVERS = 5
SENSITIVITY_SHIFT = 0.10
MAX_SEGMENT_COLUMNS = 5
MAX_CSI_COLUMNS = 200
CSI_TABLES = 10
MISSING_SHOWN = 15
#: Outcomes needed before performance is measured on live data.
MIN_OUTCOME_ROWS = 100
MIN_CLASS_ROWS = 5
MIN_STABILITY_ROWS = 50
MAX_SCORED_ROWS_READ = 50_000
MAX_LOGS_READ = 500
_DATE_WORDS = ("date", "fecha", "time", "period", "periodo", "month", "mes", "day", "dia")


def _txt(v: Any) -> str:
    """A label as text, with ``1.0`` read as ``1``."""
    if isinstance(v, bool | np.bool_):
        return "1" if v else "0"
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _labels(series: pd.Series) -> pd.Series:
    return series.map(_txt)


def _sample(df: pd.DataFrame, n: int = MAX_ROWS, seed: int = 0) -> pd.DataFrame:
    return df.sample(n, random_state=seed) if len(df) > n else df


@dataclass
class ModelContext:
    """A trained model, its data and what the report needs to know about it."""

    run: Any
    trial: Any
    pipeline: Any
    task: str
    target: str
    snap: dict[str, Any]
    df: pd.DataFrame
    rows_without_target: int
    inputs: list[str]
    classes: list[str] = field(default_factory=list)
    positive: str | None = None
    threshold: float | None = None
    date_column: str | None = None
    artifact_sha256: str | None = None


# ----------------------------------------------------------------- loading


def artifact_hash(trial: Any, pipeline_row: Any = None) -> str | None:
    """sha256 of the model file: stored on the trial or pipeline, else read from storage."""
    for row in (trial, pipeline_row):
        sha = getattr(row, "sha256", None) if row is not None else None
        if sha:
            return str(sha)
    path = getattr(trial, "stored_path", None) or getattr(pipeline_row, "stored_path", None)
    if not path:
        return None
    try:
        if "://" in path and not path.startswith("file://"):
            from pycaret_server.storage import get_object_store

            return hashlib.sha256(get_object_store().get_bytes(path)).hexdigest()
        from pycaret_server.api.runs import _uri_to_local_path

        h = hashlib.sha256()
        with open(_uri_to_local_path(path), "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:  # noqa: BLE001 - the report then says the hash is unknown
        _log.info("valreport: could not hash the model file", exc_info=True)
        return None


def _task(run: Any, db: Session) -> str:
    from pycaret_server.api.plots import _resolve_run_task

    return str(_resolve_run_task(run) or "").lower()


def default_positive(classes: list[str], y: pd.Series, *candidates: str | None) -> str:
    """The class acted on: a known candidate, else the rarer of two uneven classes, else the last."""
    for c in candidates:
        if c is not None and str(c) in classes:
            return str(c)
    counts = y.value_counts(normalize=True)
    rare = min(classes, key=lambda c: float(counts.get(c, 0.0)))
    return rare if float(counts.get(rare, 0.0)) < 0.4 else classes[-1]


def _decision_hint(db: Session, trial: Any, deployment: Any) -> tuple[str | None, float | None]:
    """Positive class and cut-off of the action rule (deployment) or the saved decision (trial)."""
    rule = (getattr(deployment, "decision_rule", None) or {}) if deployment is not None else {}
    if rule.get("positive_class") is not None and isinstance(rule.get("threshold"), int | float):
        return str(rule["positive_class"]), float(rule["threshold"])
    from pycaret_server.db import TrialDecision

    saved = db.scalar(select(TrialDecision).where(TrialDecision.trial_id == trial.id))
    if saved is not None:
        return str(saved.positive_class), float(saved.threshold)
    return None, None


def _find_date_column(df: pd.DataFrame, snap: dict[str, Any], wanted: str | None) -> str | None:
    setup = snap.get("setup_params") or {}
    for c in (wanted, setup.get("time_column"), setup.get("_date_column")):
        if c and c in df.columns:
            return str(c)
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            return str(c)
        if df[c].dtype == object and any(w in str(c).lower() for w in _DATE_WORDS):
            parsed = pd.to_datetime(df[c].head(200), errors="coerce", format="mixed")
            if parsed.notna().mean() >= 0.8:
                return str(c)
    return None


def load_context(
    db: Session,
    run: Any,
    trial: Any,
    *,
    positive_class: str | None = None,
    deployment: Any = None,
    date_column: str | None = None,
) -> ModelContext:
    """The model, its repaired data and the class acted on; coded errors when unusable."""
    from pycaret_server.api.plots import _load_pipeline_artifact, _repaired_frame, load_run_frame
    from pycaret_server.model_report import facts as report_facts
    from pycaret_server.model_report.facts_other import dropped_columns

    task = _task(run, db)
    if task not in ("classification", "regression"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "valreport_task_not_supported",
            f"validation reports cover classification and regression models, not {task!r}",
            task=task,
        )
    if not trial.stored_path:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "valreport_no_model_file", "this model has no stored file"
        )
    snap = dict(run.snapshot or {})
    raw = load_run_frame(run, db)
    if raw is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "valreport_data_unavailable",
            "the training data of this model can no longer be loaded",
        )
    target = report_facts._target_of(snap)
    if not target or target not in raw.columns:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "valreport_data_unavailable",
            "the training data of this model can no longer be loaded",
        )
    df = _repaired_frame(task, raw, target, snap)
    df = df[df[target].notna()]
    try:
        pipe = _load_pipeline_artifact(trial.stored_path)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "valreport_model_unreadable",
            "the model file could not be read",
        ) from exc
    gone = dropped_columns(snap)
    names = getattr(pipe, "feature_names_in_", None)
    if names is not None:
        inputs = [str(c) for c in names if str(c) in df.columns and str(c) not in gone]
    else:
        inputs = [str(c) for c in df.columns if c != target and str(c) not in gone]
    inputs = [c for c in inputs if c != target]
    ctx = ModelContext(
        run=run,
        trial=trial,
        pipeline=pipe,
        task=task,
        target=str(target),
        snap=snap,
        df=df,
        rows_without_target=int(len(raw) - len(df)),
        inputs=inputs,
        date_column=_find_date_column(df, snap, date_column),
    )
    rule_pos, rule_thr = _decision_hint(db, trial, deployment)
    if task == "classification":
        y = _labels(df[target])
        ctx.classes = sorted(y.unique().tolist())
        if len(ctx.classes) != 2:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "valreport_needs_two_classes",
                "the credit-risk tests need a yes/no target (two classes)",
                classes=len(ctx.classes),
            )
        if positive_class is not None and positive_class not in ctx.classes:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "valreport_unknown_class",
                f"{positive_class!r} is not a class of this model",
                positive_class=positive_class,
            )
        ctx.positive = default_positive(ctx.classes, y, positive_class, rule_pos)
        ctx.threshold = rule_thr if rule_pos == ctx.positive else None
    else:
        ctx.threshold = None
    return ctx


def split(ctx: ModelContext) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Development and holdout rows, the way the run split them.

    A ``time_holdout`` run keeps its newest rows out (ties on one side); any
    other run uses the seeded random split of training. Integration note:
    evalfix's ``runs/holdout.py`` can replace this once merged.
    """
    from sklearn.model_selection import train_test_split

    snap, df, target = ctx.snap, ctx.df, ctx.target
    setup = snap.get("setup_params") or {}
    seed = int(snap.get("session_id") or setup.get("session_id") or 0)
    train_size = float(setup.get("train_size") or snap.get("train_size") or 0.7)
    info: dict[str, Any] = {"kind": "random", "train_size": train_size, "seed": seed}
    time_col = setup.get("time_column")
    if setup.get("fold_strategy") == "time_holdout" and time_col in df.columns:
        dates = pd.to_datetime(df[time_col], errors="coerce", format="mixed")
        order = np.argsort(dates.to_numpy(), kind="stable")
        n_train = max(1, min(len(df) - 1, int(round(len(df) * train_size))))
        cut = dates.iloc[order[n_train - 1]]
        if pd.notna(cut):
            dev, hold = df[dates <= cut], df[dates > cut]
            if len(hold):
                info.update(
                    {"kind": "time", "column": str(time_col), "test_from": str(dates[dates > cut].min())[:10]}
                )
                return _sample(dev, seed=seed), _sample(hold, seed=seed), info
    y = df[target]
    try:
        dev, hold = train_test_split(
            df,
            train_size=train_size,
            random_state=seed,
            stratify=y if ctx.task == "classification" else None,
        )
    except ValueError:
        dev, hold = train_test_split(df, train_size=train_size, random_state=seed)
    return _sample(dev, seed=seed), _sample(hold, seed=seed), info


def score(ctx: ModelContext, X: pd.DataFrame) -> np.ndarray:
    """Probability of the positive class (classification) or the prediction (regression)."""
    fitted = getattr(ctx.pipeline, "feature_names_in_", None)
    if fitted is not None and all(str(c) in X.columns for c in fitted):
        X = X[[str(c) for c in fitted]]  # extra columns (dates, segments) never reach the model
    try:
        if ctx.task == "regression":
            return np.asarray(ctx.pipeline.predict(X), dtype=float)
        proba = np.asarray(ctx.pipeline.predict_proba(X), dtype=float)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "valreport_scoring_failed",
            f"the model could not score the rows: {type(exc).__name__}",
            error_type=type(exc).__name__,
        ) from exc
    names = [_txt(c) for c in getattr(ctx.pipeline, "classes_", ctx.classes)]
    if not set(ctx.classes) <= set(names) and len(names) == len(ctx.classes):
        names = list(ctx.classes)
    if proba.ndim != 2 or ctx.positive not in names:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "valreport_no_probabilities",
            "the model gives no probability for the class acted on",
        )
    return proba[:, names.index(ctx.positive)]


def outcome(ctx: ModelContext, series: pd.Series) -> np.ndarray:
    """1 / 0 for the positive class (classification) or the numbers (regression)."""
    if ctx.task == "regression":
        return pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    return (_labels(series) == ctx.positive).to_numpy(dtype=float)


def X_of(ctx: ModelContext, df: pd.DataFrame) -> pd.DataFrame:
    return df.drop(columns=[ctx.target], errors="ignore")


# ----------------------------------------------------------------- sections


def performance(ctx: ModelContext, y: np.ndarray, s: np.ndarray) -> dict[str, Any]:
    if ctx.task == "regression":
        ok = np.isfinite(y) & np.isfinite(s)
        y, s = y[ok], s[ok]
        err = s - y
        nz = y != 0
        return {
            "rows": int(len(y)),
            "r2": M.r2(y, s),
            "mae": M.num(np.abs(err).mean()) if len(y) else None,
            "rmse": M.num(np.sqrt((err**2).mean())) if len(y) else None,
            "mape": M.num(np.abs(err[nz] / y[nz]).mean()) if nz.any() else None,
            "mean_actual": M.num(y.mean()) if len(y) else None,
            "mean_predicted": M.num(s.mean()) if len(y) else None,
        }
    a = M.auc(y, s)
    k = M.ks(y, s)
    pr = M.pr_auc(y, s)
    return {
        "rows": int(len(y)),
        "positives": int(np.sum(y)),
        "auc": a,
        "gini": M.gini(a),
        "ks": k["ks"],
        "ks_score": k["score_at_max"],
        "pr_auc": pr["pr_auc"],
        "base_rate": pr["base_rate"],
        "pr_auc_lift": pr["lift"],
        "brier": M.num(np.mean((s - y) ** 2)) if len(y) else None,
    }


def _summary(ctx: ModelContext, name: str, df: pd.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {"sample": name, "rows": int(len(df))}
    if ctx.target in df.columns and len(df):
        y = outcome(ctx, df[ctx.target])
        key = "target_mean" if ctx.task == "regression" else "target_rate"
        out[key] = M.num(np.nanmean(y)) if np.isfinite(y).any() else None
    if ctx.date_column and ctx.date_column in df.columns and len(df):
        d = pd.to_datetime(df[ctx.date_column], errors="coerce", format="mixed").dropna()
        if len(d):
            out["period"] = {"column": ctx.date_column, "from": str(d.min())[:10], "to": str(d.max())[:10]}
    return out


def missing_rates(ctx: ModelContext, dev: pd.DataFrame) -> list[dict[str, Any]]:
    rows = []
    for c in ctx.inputs:
        share = float(dev[c].isna().mean()) if len(dev) else 0.0
        if share > 0:
            rows.append({"column": c, "missing": M.num(share, 4)})
    rows.sort(key=lambda r: -r["missing"])
    return rows[:MISSING_SHOWN]


def stability(ctx: ModelContext, dev: pd.DataFrame, cur: pd.DataFrame, s_dev: np.ndarray, s_cur: np.ndarray) -> dict[str, Any]:
    score_psi = M.psi_numeric(s_dev, s_cur) if len(s_cur) >= MIN_STABILITY_ROWS else None
    variables = csi(ctx, dev, cur)
    return {"score": score_psi, "variables": variables, "rows_current": int(len(s_cur))}


def csi(ctx: ModelContext, dev: pd.DataFrame, cur: pd.DataFrame) -> list[dict[str, Any]]:
    if len(cur) < MIN_STABILITY_ROWS:
        return []
    out = []
    for c in ctx.inputs[:MAX_CSI_COLUMNS]:
        if c not in cur.columns or c not in dev.columns:
            continue
        try:
            res = M.psi_column(dev[c], cur[c])
        except Exception:  # noqa: BLE001 - an odd column is skipped, not fatal
            continue
        if res is None or res["psi"] is None:
            continue
        out.append({"column": c, "psi": res["psi"], "bins": res["bins"]})
    out.sort(key=lambda r: -r["psi"])
    for r in out[CSI_TABLES:]:
        r.pop("bins", None)
    return out


def segments(ctx: ModelContext, hold: pd.DataFrame, y: np.ndarray, s: np.ndarray, columns: list[str]) -> list[dict[str, Any]]:
    out = []
    for col in columns[:MAX_SEGMENT_COLUMNS]:
        if col not in hold.columns:
            continue
        labels, kind = M.segment_groups(hold[col].reset_index(drop=True))
        if ctx.task == "regression":
            groups = M.regression_segments(labels, y, s)
        else:
            groups = M.classification_segments(labels, y, s)
        out.append({"column": col, "grouping": kind, "groups": groups})
    return out


def _drivers(ctx: ModelContext, X: pd.DataFrame, s: np.ndarray) -> list[str]:
    numeric = [
        c
        for c in ctx.inputs
        if c in X.columns and M.is_numeric(X[c]) and X[c].nunique(dropna=True) > 2
    ]
    ranked: list[str] = []
    explain = ctx.trial.explain if isinstance(ctx.trial.explain, dict) else {}
    for r in explain.get("importance") or []:
        c = str(r.get("column")) if isinstance(r, dict) else None
        if c in numeric and c not in ranked:
            ranked.append(c)
    if len(ranked) < SENSITIVITY_DRIVERS:
        corr = []
        for c in numeric:
            if c in ranked:
                continue
            try:
                r = pd.Series(X[c].to_numpy()).rank().corr(pd.Series(s).rank())
            except Exception:  # noqa: BLE001
                continue
            if r == r:
                corr.append((abs(float(r)), c))
        ranked += [c for _, c in sorted(corr, reverse=True)]
    return ranked[:SENSITIVITY_DRIVERS]


def sensitivity(ctx: ModelContext, hold: pd.DataFrame) -> dict[str, Any]:
    """Mean change of the score when one top numeric driver moves +/-10% (others fixed)."""
    X = X_of(ctx, _sample(hold, SENSITIVITY_ROWS)).reset_index(drop=True)
    base = score(ctx, X)
    spread = float(np.std(base)) if ctx.task == "regression" else 1.0
    rows = []
    for col in _drivers(ctx, X, base):
        entry: dict[str, Any] = {"column": col}
        for sign, factor in (("up", 1 + SENSITIVITY_SHIFT), ("down", 1 - SENSITIVITY_SHIFT)):
            X2 = X.copy()
            X2[col] = pd.to_numeric(X2[col], errors="coerce").astype(float) * factor
            try:
                moved = score(ctx, X2)
            except ApiError:
                entry[f"mean_change_{sign}"] = None
                continue
            delta = moved - base
            entry[f"mean_change_{sign}"] = M.num(delta.mean())
            entry[f"mean_abs_change_{sign}"] = M.num(np.abs(delta).mean())
            if ctx.threshold is not None:
                flips = (base >= ctx.threshold) != (moved >= ctx.threshold)
                entry[f"decision_flips_{sign}"] = M.num(flips.mean(), 4)
        worst = max(
            (entry.get(f"mean_abs_change_{k}") or 0.0 for k in ("up", "down")), default=0.0
        )
        entry["effect"] = M.num(worst / spread) if spread > 0 else None
        rows.append(entry)
    effects = [r["effect"] for r in rows if r.get("effect") is not None]
    return {
        "shift": SENSITIVITY_SHIFT,
        "rows": int(len(X)),
        "relative_to": "prediction_sd" if ctx.task == "regression" else "probability",
        "threshold": ctx.threshold,
        "drivers": rows,
        "max_effect": max(effects) if effects else None,
    }


def model_facts(ctx: ModelContext, split_info: dict[str, Any], lang: str = "en") -> dict[str, Any]:
    from pycaret_server.model_report.names import algorithm_name

    trial = ctx.trial
    params = trial.params if isinstance(trial.params, dict) else {}
    clean = {str(k)[:80]: (v if isinstance(v, int | float | bool | str) or v is None else str(v)[:200]) for k, v in list(params.items())[:60]}
    steps = [
        str(s.get("type"))
        for s in (ctx.snap.get("pipeline_spec_steps") or [])
        if isinstance(s, dict) and s.get("type") and s.get("enabled", True)
    ]
    return {
        "name": trial.name or trial.model_id,
        "model_id": trial.model_id,
        "algorithm": algorithm_name(ctx.task, str(trial.model_id or ""), lang) or trial.model_id,
        "task": ctx.task,
        "target": ctx.target,
        "positive_class": ctx.positive,
        "decision_threshold": ctx.threshold,
        "inputs": ctx.inputs[:300],
        "n_inputs": len(ctx.inputs),
        "hyperparameters": clean,
        "preparation_steps": steps[:30],
        "split": split_info,
        "trial_id": trial.id,
        "run_id": ctx.run.id,
        "artifact_sha256": ctx.artifact_sha256,
        "trained_at": (trial.finished_at or trial.created_at).isoformat() if (trial.finished_at or trial.created_at) else None,
    }


# ------------------------------------------------------------------- tests


def _tests(
    ctx: ModelContext,
    keys: tuple[str, ...],
    table: dict[str, dict[str, Any]],
    *,
    perf: dict[str, Any] | None,
    reference: dict[str, Any] | None,
    calib: dict[str, Any] | None,
    rank: dict[str, Any] | None,
    stab: dict[str, Any],
    segs: list[dict[str, Any]],
    sens: dict[str, Any] | None,
    override: dict[str, Any] | None,
    perf_reason: str,
) -> list[dict[str, Any]]:
    rows = []
    unmeasured = "one_class_only" if ctx.task == "classification" else "not_measurable"
    for key in keys:
        value: float | None = None
        reason: str | None = None
        extra: dict[str, Any] = {}
        if key in ("auc", "ks", "pr_auc_lift", "r2"):
            value = (perf or {}).get(key)
            reason = perf_reason if perf is None else unmeasured
            if key == "auc":
                extra["gini"] = (perf or {}).get("gini")
        elif key in ("auc_drop", "r2_drop"):
            base = (reference or {}).get(key[:-5])
            now = (perf or {}).get(key[:-5])
            if reference is None:
                reason = "no_out_of_time_sample"
            elif base is None or now is None:
                reason = perf_reason if perf is None else unmeasured
            else:
                value = M.num(base - now)
                extra.update({"reference": base, "current": now})
        elif key == "calibration":
            value = (calib or {}).get("hl_p")
            reason = perf_reason if calib is None else "not_enough_bands"
        elif key == "calibration_ratio":
            value = (calib or {}).get("ratio_gap")
            reason = perf_reason if calib is None else "no_expected_rate"
            extra["ratio"] = (calib or {}).get("ratio")
        elif key == "rank_ordering":
            value = float(rank["breaks"]) if rank and rank.get("deciles") else None
            reason = perf_reason
        elif key == "psi_score":
            value = (stab.get("score") or {}).get("psi")
            reason = "not_enough_rows"
        elif key == "csi_max":
            worst = stab["variables"][0] if stab["variables"] else None
            value = worst["psi"] if worst else None
            extra["column"] = worst["column"] if worst else None
            reason = "not_enough_rows" if stab.get("rows_current", 0) < MIN_STABILITY_ROWS else "no_inputs_compared"
        elif key == "segment_auc_min":
            found = [(g["auc"], s["column"], g["group"]) for s in segs for g in s["groups"] if g.get("auc") is not None]
            if found:
                value, col, grp = min(found)
                extra.update({"column": col, "group": grp})
            reason = "no_segments_chosen" if not segs else "segments_too_small"
        elif key == "segment_mae_ratio":
            overall = (perf or {}).get("mae")
            found = [(g["mae"], s["column"], g["group"]) for s in segs for g in s["groups"] if g.get("measured") and g.get("mae") is not None]
            if found and overall:
                mae, col, grp = max(found)
                value = M.num(mae / overall)
                extra.update({"column": col, "group": grp})
            reason = "no_segments_chosen" if not segs else "segments_too_small"
        elif key == "sensitivity_max":
            value = (sens or {}).get("max_effect")
            reason = "no_numeric_drivers"
            if sens:
                top = max(sens["drivers"], key=lambda d: d.get("effect") or 0.0, default=None)
                extra["column"] = top["column"] if top else None
        elif key == "override_rate":
            value = (override or {}).get("rate")
            reason = (override or {}).get("reason") or "no_override_data"
        rows.append(T.summary_row(key, value, table, reason=reason, **extra))
    return rows


def _measure(ctx: ModelContext, y: np.ndarray, s: np.ndarray) -> tuple[dict | None, dict | None, dict | None]:
    """Performance, calibration and rank ordering of one labelled sample."""
    ok = np.isfinite(y) & np.isfinite(s)
    y, s = y[ok], s[ok]
    if len(y) == 0:
        return None, None, None
    perf = performance(ctx, y, s)
    if ctx.task == "regression":
        mean_y, mean_s = float(y.mean()), float(s.mean())
        sd = float(np.std(y)) or 1.0
        calib = {
            "expected_rate": M.num(mean_s),
            "observed_rate": M.num(mean_y),
            "ratio": M.num(mean_y / mean_s) if mean_s else None,
            "ratio_gap": M.num(abs(mean_s - mean_y) / sd),
            "bands": [],
        }
        return perf, calib, M.rank_ordering(y, s)
    return perf, M.calibration(y, s), M.rank_ordering(y, s)


def validation_results(
    db: Session,
    ctx: ModelContext,
    config: dict[str, Any],
    *,
    oot: pd.DataFrame | None = None,
    oot_info: dict[str, Any] | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Every section and test of a validation report."""
    table = T.merged(config.get("thresholds"))
    dev, hold, split_info = split(ctx)
    s_dev = score(ctx, X_of(ctx, dev))
    s_hold = score(ctx, X_of(ctx, hold))
    y_hold = outcome(ctx, hold[ctx.target])
    perf_h, calib_h, rank_h = _measure(ctx, y_hold, s_hold)
    samples = [_summary(ctx, "development", dev), _summary(ctx, "holdout", hold)]
    exclusions: dict[str, Any] = {"rows_without_target": ctx.rows_without_target}
    perf_o = None
    comparison, cur, s_cur = "holdout", hold, s_hold
    if oot is not None:
        s_oot = score(ctx, X_of(ctx, oot))
        y_oot = outcome(ctx, oot[ctx.target])
        perf_o, calib_o, rank_o = _measure(ctx, y_oot, s_oot)
        samples.append({**_summary(ctx, "out_of_time", oot), **(oot_info or {})})
        exclusions["out_of_time_rows_without_target"] = (oot_info or {}).get("rows_without_target", 0)
        comparison, cur, s_cur = "out_of_time", oot, s_oot
    stab = stability(ctx, dev, cur, s_dev, s_cur)
    stab["comparison"] = comparison
    seg_cols = [c for c in (config.get("segment_columns") or []) if c in hold.columns][:MAX_SEGMENT_COLUMNS]
    segs = segments(ctx, hold.reset_index(drop=True), y_hold, s_hold, seg_cols)
    sens = sensitivity(ctx, hold)
    if not sens["drivers"]:
        sens = None
    keys = T.CLASSIFICATION_TESTS if ctx.task == "classification" else T.REGRESSION_TESTS
    tests = _tests(
        ctx,
        keys,
        table,
        perf=perf_h,
        reference=None,
        calib=calib_h,
        rank=rank_h,
        stab=stab,
        segs=segs,
        sens=sens,
        override=None,
        perf_reason="no_holdout_rows",
    )
    if perf_o is not None:  # the drop test compares holdout with the out-of-time sample
        drop_key = "auc_drop" if ctx.task == "classification" else "r2_drop"
        fixed = _tests(
            ctx, (drop_key,), table, perf=perf_o, reference=perf_h, calib=None, rank=None,
            stab=stab, segs=[], sens=None, override=None, perf_reason="no_out_of_time_rows",
        )[0]
        tests = [fixed if t["key"] == drop_key else t for t in tests]
    return {
        "version": RESULTS_VERSION,
        "kind": "validation",
        "computed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "task": ctx.task,
        "model": model_facts(ctx, split_info, lang),
        "data": {"samples": samples, "missing": missing_rates(ctx, dev), "exclusions": exclusions},
        "performance": {"holdout": perf_h, "out_of_time": perf_o},
        "calibration": calib_h,
        "rank_ordering": rank_h,
        "stability": stab,
        "segments": segs,
        "sensitivity": sens,
        "override": None,
        "thresholds": table,
        "tests": tests,
        "overall": T.worst([t["light"] for t in tests]),
    }


# --------------------------------------------------------------- data sources


def labelled_source(
    db: Session, ctx: ModelContext, data_source_id: str, workspace_id: str, *, target: str | None = None
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """A labelled data source of the same workspace, checked against the model's inputs."""
    from pycaret_server.api.data_sources import read_source_frame
    from pycaret_server.db import DataSource

    ds = db.get(DataSource, data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_data_source_not_found", "data source not found")
    df = read_source_frame(db, ds)
    if len(df) > MAX_SOURCE_ROWS:
        df = df.head(MAX_SOURCE_ROWS)
    col = target or ctx.target
    if col not in df.columns:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "valreport_source_missing_target",
            f"the data source has no {col!r} column with the real outcome",
            column=col,
        )
    missing = [c for c in ctx.inputs if c not in df.columns]
    if missing:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "valreport_source_missing_columns",
            f"the data source lacks model columns: {', '.join(missing[:20])}",
            columns=missing[:20],
        )
    if col != ctx.target:
        df = df.rename(columns={col: ctx.target})
    n = len(df)
    df = df[df[ctx.target].notna()]
    info = {"data_source_id": ds.id, "name": ds.name, "rows_without_target": int(n - len(df))}
    return _sample(df), info


# ----------------------------------------------------------------- monitoring


@dataclass
class LiveSample:
    """What a deployment scored recently and the outcomes that matured."""

    scores_period: np.ndarray
    scores_matured: np.ndarray
    outcomes_matured: np.ndarray
    inputs_period: pd.DataFrame
    info: dict[str, Any]
    override: dict[str, Any] | None = None


def live_from_outcomes(
    db: Session, ctx: ModelContext, deployment: Any, *, period_days: int, lookback_days: int, window_days: int
) -> LiveSample:
    """Scored ids of batch / scheduled runs and the real outcomes sent later by the same id."""
    from collections import defaultdict

    from pycaret_server.action_monitor import id_forms, same_label
    from pycaret_server.db import PredictionLog, PredictionOutcome, ScoredRow
    from pycaret_server.drift_monitor import _flatten_request_samples

    now = datetime.now(UTC)
    since = now - timedelta(days=lookback_days)
    period_from = now - timedelta(days=period_days)
    rows = db.execute(
        select(ScoredRow.business_id, ScoredRow.score, ScoredRow.predicted, ScoredRow.scored_at)
        .where(ScoredRow.deployment_id == deployment.id, ScoredRow.scored_at >= since)
        .order_by(ScoredRow.scored_at.desc())
        .limit(MAX_SCORED_ROWS_READ)
    ).all()
    by_id: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for bid, value, when in db.execute(
        select(PredictionOutcome.business_id, PredictionOutcome.value, PredictionOutcome.observed_at)
        .where(PredictionOutcome.deployment_id == deployment.id, PredictionOutcome.observed_at >= since)
        .order_by(PredictionOutcome.observed_at.asc())
    ):
        when = _aware(when)
        for form in id_forms(bid):
            by_id[form].append((when, value))
    window = timedelta(days=window_days)
    # A stored score is the probability of the action rule's class: flip it when the
    # report measures the other class of a yes/no model.
    rule_pos = (getattr(deployment, "decision_rule", None) or {}).get("positive_class")
    flip = ctx.task == "classification" and rule_pos is not None and not same_label(rule_pos, ctx.positive)
    period, matured_s, matured_y = [], [], []
    without_score = 0
    for bid, sc, predicted, scored_at in rows:
        scored_at = _aware(scored_at)
        value_s = _float(sc) if ctx.task == "classification" else _float(predicted)
        if value_s is None:
            without_score += 1
            continue
        if flip:
            value_s = 1.0 - value_s
        if scored_at >= period_from:
            period.append(float(value_s))
        value = next((v for w, v in by_id.get(bid, ()) if scored_at <= w <= scored_at + window), None)
        if value is None:
            continue
        if ctx.task == "classification":
            matured_y.append(1.0 if same_label(value, ctx.positive) else 0.0)
        else:
            f = _float(value)
            if f is None:
                continue
            matured_y.append(f)
        matured_s.append(float(value_s))
    logs = db.scalars(
        select(PredictionLog)
        .where(
            PredictionLog.deployment_id == deployment.id,
            PredictionLog.created_at >= period_from,
            PredictionLog.status == "ok",
        )
        .order_by(PredictionLog.created_at.desc())
        .limit(MAX_LOGS_READ)
    ).all()
    # Logged request rows, per column (samples can be ragged: CSI compares columns, not rows).
    cols = _flatten_request_samples(list(logs)) if logs else {}
    info = {
        "source": "outcomes",
        "period_days": period_days,
        "lookback_days": lookback_days,
        "window_days": window_days,
        "scored_rows": len(rows),
        "scored_rows_without_score": without_score,
        "scored_rows_period": len(period),
        "matured_rows": len(matured_y),
        "logged_rows_period": max((len(v) for v in cols.values()), default=0),
    }
    inputs = pd.DataFrame({k: pd.Series(v) for k, v in cols.items() if k in ctx.inputs})
    return LiveSample(
        scores_period=np.asarray(period, dtype=float),
        scores_matured=np.asarray(matured_s, dtype=float),
        outcomes_matured=np.asarray(matured_y, dtype=float),
        inputs_period=inputs,
        info=info,
        override={"rate": None, "reason": "no_override_data"},
    )


def live_from_source(
    db: Session,
    ctx: ModelContext,
    deployment: Any,
    *,
    data_source_id: str,
    target_column: str | None,
    decision_column: str | None,
) -> LiveSample:
    """A labelled data source scored with the deployed model now."""
    from pycaret_server.action_monitor import _FALSE, _TRUE, same_label

    df, info = labelled_source(db, ctx, data_source_id, deployment.workspace_id, target=target_column)
    s = score(ctx, X_of(ctx, df.drop(columns=[decision_column], errors="ignore") if decision_column else df))
    y = outcome(ctx, df[ctx.target])
    override: dict[str, Any] = {"rate": None, "reason": "no_override_data"}
    if decision_column:
        if decision_column not in df.columns:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "valreport_source_missing_columns",
                f"the data source lacks model columns: {decision_column}",
                columns=[decision_column],
            )
        if ctx.threshold is None:
            override = {"rate": None, "reason": "no_decision_rule"}
        else:

            def acted(v: Any) -> bool | None:
                """Did the person act (the rule's "yes")? yes/no, 1/0, true/false or the class name."""
                if v is None or (isinstance(v, float) and v != v):
                    return None
                text = str(v).strip().casefold()
                if text in _FALSE:
                    return False
                return text in _TRUE or same_label(v, ctx.positive)

            human = df[decision_column].map(acted).astype(object)
            known = human.notna().to_numpy()
            model_yes = s >= ctx.threshold
            n = int(known.sum())
            if n:
                diff = human[known].astype(bool).to_numpy() != model_yes[known]
                override = {
                    "rate": M.num(diff.mean(), 4),
                    "rows": n,
                    "column": decision_column,
                    "threshold": ctx.threshold,
                    "overrode_yes": int((diff & model_yes[known]).sum()),
                    "overrode_no": int((diff & ~model_yes[known]).sum()),
                    "reason": None,
                }
    info.update({"source": "data_source", "scored_rows": int(len(df)), "matured_rows": int(len(df))})
    return LiveSample(
        scores_period=s,
        scores_matured=s,
        outcomes_matured=y,
        inputs_period=df,
        info=info,
        override=override,
    )


def _float(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def monitoring_results(ctx: ModelContext, live: LiveSample, config: dict[str, Any], lang: str = "en") -> dict[str, Any]:
    """Every section and test of a monitoring report."""
    table = T.merged(config.get("thresholds"))
    dev, hold, split_info = split(ctx)
    s_dev = score(ctx, X_of(ctx, dev))
    s_hold = score(ctx, X_of(ctx, hold))
    perf_ref, _c, _r = _measure(ctx, outcome(ctx, hold[ctx.target]), s_hold)
    y, s = live.outcomes_matured, live.scores_matured
    enough = len(y) >= MIN_OUTCOME_ROWS and (
        ctx.task == "regression" or min(int(np.sum(y)), int(len(y) - np.sum(y))) >= MIN_CLASS_ROWS
    )
    perf = calib = rank = None
    if enough:
        perf, calib, rank = _measure(ctx, y, s)
    cur_inputs = live.inputs_period
    n_cur_inputs = int(max((cur_inputs[c].notna().sum() for c in cur_inputs.columns), default=0)) if len(cur_inputs.columns) else 0
    stab = {
        "score": M.psi_numeric(s_dev, live.scores_period) if len(live.scores_period) >= MIN_STABILITY_ROWS else None,
        "variables": csi(ctx, dev, cur_inputs) if n_cur_inputs >= MIN_STABILITY_ROWS else [],
        "rows_current": int(len(live.scores_period)),
        "comparison": "current",
    }
    keys = T.MONITORING_CLASSIFICATION_TESTS if ctx.task == "classification" else T.MONITORING_REGRESSION_TESTS
    tests = _tests(
        ctx,
        keys,
        table,
        perf=perf,
        reference=perf_ref,
        calib=calib,
        rank=rank,
        stab=stab,
        segs=[],
        sens=None,
        override=live.override,
        perf_reason="not_enough_outcomes",
    )
    return {
        "version": RESULTS_VERSION,
        "kind": "monitoring",
        "computed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "task": ctx.task,
        "model": model_facts(ctx, split_info, lang),
        "data": {
            "samples": [_summary(ctx, "development", dev)],
            "live": live.info,
            "missing": [],
            "exclusions": {},
        },
        "performance": {"holdout": perf_ref, "current": perf},
        "calibration": calib,
        "rank_ordering": rank,
        "stability": stab,
        "segments": [],
        "sensitivity": None,
        "override": live.override,
        "thresholds": table,
        "tests": tests,
        "overall": T.worst([t["light"] for t in tests]),
    }
