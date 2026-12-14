"""Automated drift detection on top of ``prediction_logs``.

Algorithm:

1. **Reference window, pinned.** The first ``reference_rows`` successful
   prediction logs after the deployment's current model went live
   (``Deployment.live_since``; ``created_at`` when unset). While fewer than
   ``2 * reference_rows`` logs exist it is the older half of them, so it only
   grows until it is full and then never slides: a sustained shift keeps
   showing up instead of becoming the new normal. With too few logs for that
   (but at least ``MIN_ROWS_FOR_CHECK``), the training data of the run that
   produced the model is used as the reference when it can be loaded.
2. **Current window.** The latest ``window_rows`` logs after the reference.
3. **Per feature** (both sides need ``min_samples`` values, else the feature
   is reported as ``insufficient_data`` and not scored):
   numeric features get a quantile-bucket PSI, except low-cardinality ones
   (``<= PSI_BINS`` distinct reference values: flags, one-hot columns,
   small integer codes), which get a category-frequency PSI because
   deduplicated quantile edges would collapse them into one bucket.
   Categorical features get Cramer's V as ``score`` plus a frequency PSI.
   In both frequency PSIs a level has its own bucket only when it holds at
   least ``MIN_LEVEL_SHARE`` (5%) of the reference, at most ``PSI_BINS`` of
   them; all other levels share one "other" bucket, and bucket shares are
   smoothed (+``LEVEL_SMOOTHING`` per bucket) rather than floored.
   A categorical feature with no such level (every reference level under 5%)
   is reported as ``not_monitored`` with ``psi`` ``None`` and is not scored:
   pooled into one bucket its PSI would be 0 by construction, which reads as
   "stable" for something that cannot be measured this way.
4. ``drift_score`` is the mean of the scored features' ``score`` (capped at
   1), bucketed by ``bucket_status``.

Sample sizes. With no drift, PSI over ``k`` buckets is approximately
``(1/n_ref + 1/n_cur) * chi2(k - 1)``. At 200 values per side a 10-bucket
PSI crosses 0.2 about 2% of the time per feature, so a 30-feature model
breaches on about half of all checks. At the defaults (500 per side) a null
breach needs ``chi2(9) > 50`` (about 1e-7 per feature) and a clean check
(every PSI below 0.16) fails about 1e-5 of the time for numeric features.
Categoricals need the pooling above: with one bucket per level (or the top
levels by reference count), rare or noise-selected levels that are missing
from one window inflate PSI whatever the sample size, so a flat
high-cardinality column (zip codes, SKUs) breached on almost every check.
Pooled, such a column is one bucket and stays quiet; the price is that a
shift *among* rare levels (each under 5%) is not detected, only a change in
how much of the traffic the common levels carry. A column with no common
level at all (a flat ID-like column) is therefore not monitored, including a
collapse of its traffic onto one value; it is reported as ``not_monitored``
rather than as a PSI of 0.

The training-data fallback reads the training CSV synchronously. Every caller
runs off the event loop: the ``POST .../drift-check`` route is a plain ``def``
(FastAPI runs it in its threadpool) and the scheduler calls
:func:`check_drift` from an APScheduler ``BackgroundScheduler`` thread. Keep
it that way; an ``async`` caller must wrap it in ``run_in_threadpool``.

Persists one ``DriftReport`` row per check that scored at least one feature.
A check where every feature is below ``min_samples`` is not stored (it would
read as "no drift" for something never measured); its reason is returned
instead. The caller (the scheduler) decides cadence.
:func:`evaluate_drift_report` then compares each feature's ``psi`` with the
deployment's thresholds (all knobs on the deployment's ``drift_monitor``
schedule spec, see :class:`DriftConfig`) and opens, updates
or (after ``resolve_after`` consecutive clean checks below
``resolve_ratio x threshold``) resolves a ``DriftAlert``. External
deployments share ``prediction_logs`` storage, so they get the same path.

Limitations: no prediction-distribution drift yet (needs ground truth), and
features missing from one window are not scored.
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.drift import bucket_status
from pycaret_server.db import (
    Deployment,
    DriftAlert,
    DriftReport,
    Pipeline,
    PredictionLog,
    Run,
    ScheduledJob,
)

_log = logging.getLogger(__name__)

BASELINE_ROWS = 500
WINDOW_ROWS = 500
MIN_ROWS_FOR_CHECK = 50
PSI_BINS = 10
TRAINING_SAMPLE_ROWS = 5000
DEFAULT_PSI_THRESHOLD = 0.2
DEFAULT_MIN_SAMPLES = 500
# Categorical PSI: a level needs this reference share for its own bucket;
# bucket counts get this additive smoothing (see _psi_categorical).
MIN_LEVEL_SHARE = 0.05
LEVEL_SMOOTHING = 0.5
DEFAULT_RESOLVE_RATIO = 0.8
DEFAULT_RESOLVE_AFTER = 2
OPEN_ALERT_STATUSES = ("open", "acknowledged")


@dataclass(frozen=True)
class DriftConfig:
    """Drift knobs read from a ``drift_monitor`` schedule spec (with defaults)."""

    psi_threshold: float = DEFAULT_PSI_THRESHOLD
    feature_thresholds: dict[str, float] = field(default_factory=dict)
    min_samples: int = DEFAULT_MIN_SAMPLES
    reference_rows: int = BASELINE_ROWS
    window_rows: int = WINDOW_ROWS
    resolve_ratio: float = DEFAULT_RESOLVE_RATIO
    resolve_after: int = DEFAULT_RESOLVE_AFTER

    def threshold_for(self, feature: str) -> float:
        return self.feature_thresholds.get(feature, self.psi_threshold)


def _num(value: Any, default: float, *, cast: type = float) -> Any:
    if isinstance(value, bool) or value is None:
        return default
    try:
        out = cast(value)
    except (TypeError, ValueError):
        return default
    return out if out > 0 else default


def drift_config(spec: dict[str, Any] | None) -> DriftConfig:
    spec = spec or {}
    overrides: dict[str, float] = {}
    for name, value in dict(spec.get("feature_thresholds") or {}).items():
        v = _num(value, -1.0)
        if v > 0:
            overrides[str(name)] = float(v)
    return DriftConfig(
        psi_threshold=float(_num(spec.get("psi_threshold"), DEFAULT_PSI_THRESHOLD)),
        feature_thresholds=overrides,
        min_samples=int(_num(spec.get("min_samples"), DEFAULT_MIN_SAMPLES, cast=int)),
        reference_rows=int(_num(spec.get("reference_rows"), BASELINE_ROWS, cast=int)),
        window_rows=int(_num(spec.get("window_rows"), WINDOW_ROWS, cast=int)),
        resolve_ratio=min(1.0, float(_num(spec.get("resolve_ratio"), DEFAULT_RESOLVE_RATIO))),
        resolve_after=int(_num(spec.get("resolve_after"), DEFAULT_RESOLVE_AFTER, cast=int)),
    )


def drift_schedule_for(db: Session, deployment_id: str) -> ScheduledJob | None:
    """The deployment's ``drift_monitor`` schedule (newest wins), if any."""
    return db.scalars(
        select(ScheduledJob)
        .where(ScheduledJob.kind == "drift_monitor", ScheduledJob.target_id == deployment_id)
        .order_by(ScheduledJob.created_at.desc())
        .limit(1)
    ).first()


def config_for(db: Session, deployment_id: str) -> DriftConfig:
    sched = drift_schedule_for(db, deployment_id)
    return drift_config(sched.spec if sched else None)


def thresholds_from_spec(spec: dict[str, Any] | None) -> tuple[float, dict[str, float]]:
    """Read ``(psi_threshold, feature_thresholds)`` from a schedule spec."""
    cfg = drift_config(spec)
    return cfg.psi_threshold, dict(cfg.feature_thresholds)


@dataclass(frozen=True)
class DriftCheckResult:
    """Outcome of one drift check: the stored report, or why there is none."""

    report: DriftReport | None
    reason: str | None = None
    #: Stable code for ``reason`` (the web app shows a translated sentence for
    #: it): ``drift_not_enough_logs``, ``drift_no_monitorable_feature`` or
    #: ``drift_too_few_values``. ``reason`` stays the English text.
    reason_code: str | None = None
    reason_params: dict[str, Any] = field(default_factory=dict)


def min_logs_for_check(cfg: DriftConfig) -> int:
    """Prediction logs needed since go-live before one-row traffic is scored.

    The reference is at most half of the logs and both sides need
    ``min_samples`` values. Batch requests carry several values per log and
    can get there sooner.
    """
    return max(MIN_ROWS_FOR_CHECK * 2, 2 * cfg.min_samples)


def _log_filter(dep: Deployment) -> tuple[list[Any], datetime | None]:
    # External deployments may backfill records stamped before registration,
    # so only an explicit go-live instant bounds them.
    live_since = dep.live_since or (None if dep.status == "external" else dep.created_at)
    conds: list[Any] = [
        PredictionLog.deployment_id == dep.id,
        PredictionLog.status == "ok",
        PredictionLog.request_sample.isnot(None),
        # Batch files and scheduled runs are checked one run at a time
        # (``check_run_drift``), never mixed into the online windows.
        PredictionLog.source.is_(None),
    ]
    if live_since is not None:
        conds.append(PredictionLog.created_at >= live_since)
    return conds, live_since


def logs_since_live(db: Session, dep: Deployment) -> int:
    """Successful prediction logs (with a request sample) since ``dep`` went live."""
    conds, _ = _log_filter(dep)
    return db.scalar(select(func.count()).select_from(PredictionLog).where(*conds)) or 0


def run_drift_check(
    db: Session,
    deployment_id: str,
    user_id: str | None,
) -> DriftReport | None:
    """Snapshot drift for ``deployment_id`` and persist a ``DriftReport``.

    Returns the new row, or ``None`` if no feature could be scored.
    """
    return check_drift(db, deployment_id, user_id).report


def check_drift(db: Session, deployment_id: str, user_id: str | None) -> DriftCheckResult:
    """Run one drift check (see the module docstring) and say why when nothing is stored."""
    dep = db.get(Deployment, deployment_id)
    if dep is None:
        raise ValueError(f"deployment {deployment_id!r} not found")
    cfg = config_for(db, dep.id)
    conds, live_since = _log_filter(dep)
    total = db.scalar(select(func.count()).select_from(PredictionLog).where(*conds)) or 0
    not_enough = (
        f"Not enough logged predictions since this model went live: {total} of "
        f"{min_logs_for_check(cfg)} needed with one-row requests "
        f"({cfg.min_samples} values per feature on each side). Nothing was recorded."
    )

    not_enough_code = (
        "drift_not_enough_logs",
        {"total": total, "needed": min_logs_for_check(cfg), "min_samples": cfg.min_samples},
    )

    reference: dict[str, list[Any]] | None = None
    current_logs: list[PredictionLog] = []
    window_start = live_since or datetime.now(UTC)
    if total >= MIN_ROWS_FOR_CHECK * 2:
        ref_n = min(cfg.reference_rows, total // 2)
        reference_logs = db.scalars(
            select(PredictionLog)
            .where(*conds)
            .order_by(PredictionLog.created_at.asc(), PredictionLog.id.asc())
            .limit(ref_n)
        ).all()
        current_logs = list(
            db.scalars(
                select(PredictionLog)
                .where(*conds)
                .order_by(PredictionLog.created_at.desc(), PredictionLog.id.desc())
                .limit(min(cfg.window_rows, total - ref_n))
            ).all()
        )
        reference = _flatten_request_samples(list(reference_logs))
        window_start = reference_logs[0].created_at
    elif total >= MIN_ROWS_FOR_CHECK:
        current_logs = list(
            db.scalars(
                select(PredictionLog)
                .where(*conds)
                .order_by(PredictionLog.created_at.desc(), PredictionLog.id.desc())
                .limit(cfg.window_rows)
            ).all()
        )
        # Loading the training data only pays off when the current side can
        # be scored at all (batch requests; one-row traffic cannot be yet).
        flat = _flatten_request_samples(current_logs)
        if max((len(v) for v in flat.values()), default=0) >= cfg.min_samples:
            reference = _training_reference(db, dep)
    if not reference:
        _log.info(
            "drift_check skipped for deployment %s: only %d logs since it went live",
            deployment_id,
            total,
        )
        return DriftCheckResult(None, not_enough, *not_enough_code)

    current = _flatten_request_samples(current_logs)
    if not current:
        return DriftCheckResult(None, not_enough, *not_enough_code)

    def enough(n_ref: int, n_cur: int) -> bool:
        return n_ref >= cfg.min_samples and n_cur >= cfg.min_samples

    feature_drift, scores = _score_features(reference, current, enough)

    if not scores:
        # Nothing was measured: a stored 0.0 / "none" would read as "no drift".
        short = sum(1 for e in feature_drift.values() if e["kind"] == "insufficient_data")
        unmonitored = sum(1 for e in feature_drift.values() if e["kind"] == "not_monitored")
        _log.info(
            "drift_check for deployment %s scored no feature "
            "(%d below min_samples, %d not monitored)",
            deployment_id,
            short,
            unmonitored,
        )
        if unmonitored and not short:
            return DriftCheckResult(
                None,
                f"No feature can be scored: {unmonitored} feature(s) have no level with "
                f"{MIN_LEVEL_SHARE:.0%} of the reference values, so PSI cannot monitor "
                "them. Nothing was recorded.",
                "drift_no_monitorable_feature",
                {"unmonitored": unmonitored, "min_share": round(MIN_LEVEL_SHARE * 100)},
            )
        not_monitored = (
            f" {unmonitored} other feature(s) are not monitored (no level with "
            f"{MIN_LEVEL_SHARE:.0%} of the reference values)."
            if unmonitored
            else ""
        )
        return DriftCheckResult(
            None,
            f"No feature has {cfg.min_samples} values on both sides yet: {short} "
            f"feature(s) below the minimum after {total} logged predictions since this "
            f"model went live.{not_monitored} Nothing was recorded.",
            "drift_too_few_values",
            {
                "min_samples": cfg.min_samples,
                "short": short,
                "total": total,
                "unmonitored": unmonitored,
                "min_share": round(MIN_LEVEL_SHARE * 100),
            },
        )

    drift_score = round(sum(scores) / len(scores), 4)
    window_end = current_logs[0].created_at if current_logs else datetime.now(UTC)

    row = DriftReport(
        deployment_id=deployment_id,
        baseline_artifact_id=None,
        window_start=window_start,
        window_end=window_end,
        drift_score=drift_score,
        drift_status=bucket_status(drift_score),
        feature_drift_json=feature_drift,
        prediction_drift_json=None,
        sample_size=len(current_logs),
        created_by=user_id or _system_user_id(db),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    try:
        evaluate_drift_report(db, row)
    except Exception:  # noqa: BLE001 — alerting must never lose the report
        _log.exception("drift alert evaluation failed for %s", deployment_id)
        db.rollback()

    return DriftCheckResult(row)


def _score_features(
    reference: dict[str, list[Any]],
    current: dict[str, list[Any]],
    enough: Any,
) -> tuple[dict[str, dict[str, Any]], list[float]]:
    """Score every feature present on both sides; ``enough(n_ref, n_cur)`` gates each one."""
    feature_drift: dict[str, dict[str, Any]] = {}
    scores: list[float] = []
    for name in sorted(set(current) & set(reference)):
        base_vals = reference[name]
        cur_vals = current[name]
        n_ref, n_cur = len(base_vals), len(cur_vals)
        if not enough(n_ref, n_cur):
            feature_drift[name] = {
                "score": 0.0,
                "kind": "insufficient_data",
                "psi": None,
                "n_reference": n_ref,
                "n_current": n_cur,
            }
            continue
        if _looks_numeric(cur_vals) and _looks_numeric(base_vals):
            b = _to_floats(base_vals)
            c = _to_floats(cur_vals)
            # Few distinct levels: quantile edges would dedupe into a single
            # bucket and hide any shift, so compare level frequencies.
            psi = _psi_categorical(b, c) if len(set(b)) <= PSI_BINS else _psi(b, c)
            score = psi
            kind = "psi"
        elif not _common_levels(base_vals):
            # Every level is pooled into "other": PSI is 0 by construction and
            # Cramer's V over hundreds of rare levels is sampling noise.
            # (Low-cardinality numerics never get here: with at most PSI_BINS
            # levels one holds at least 10% of the reference.)
            feature_drift[name] = {
                "score": 0.0,
                "kind": "not_monitored",
                "psi": None,
                "reason": "no_common_level",
                "n_reference": n_ref,
                "n_current": n_cur,
            }
            continue
        else:
            score = _chi2_categorical(base_vals, cur_vals)
            psi = _psi_categorical(base_vals, cur_vals)
            kind = "chi2"
        score = max(0.0, min(1.0, score))
        feature_drift[name] = {
            "score": round(score, 4),
            "kind": kind,
            "psi": round(psi, 4),
            "n_reference": n_ref,
            "n_current": n_cur,
        }
        scores.append(score)

    return feature_drift, scores


def run_rows_needed(n_reference: int, min_samples: int) -> int | None:
    """Rows a run needs against a reference of ``n_reference`` values (``None``: never enough).

    A feature is scored when ``1/n_ref + 1/n_cur <= 2/min_samples``: the PSI
    noise of ``min_samples`` values on each side (see the module docstring), so
    a run checked against a large reference (the training data) needs far
    fewer rows than one-row online traffic, at the same false-alarm rate.
    """
    budget = 2.0 / max(1, min_samples) - 1.0 / max(1, n_reference)
    if budget <= 0:
        return None
    return max(MIN_ROWS_FOR_CHECK, math.ceil(1.0 / budget - 1e-9))


def check_run_drift(
    db: Session, deployment_id: str, source_id: str, user_id: str | None
) -> DriftCheckResult:
    """Drift of one batch file / scheduled run against the training data of the model.

    The run's sampled rows (its ``PredictionLog`` with ``source`` set) are the
    current side; the training data is the reference, or the first run since
    the model went live when the training data cannot be read. Stores a
    ``DriftReport`` and evaluates alerts like an online check.
    """
    dep = db.get(Deployment, deployment_id)
    if dep is None:
        raise ValueError(f"deployment {deployment_id!r} not found")
    cfg = config_for(db, dep.id)
    base = [
        PredictionLog.deployment_id == dep.id,
        PredictionLog.status == "ok",
        PredictionLog.request_sample.isnot(None),
        PredictionLog.source.isnot(None),
    ]
    log = db.scalar(
        select(PredictionLog)
        .where(*base, PredictionLog.request_id == source_id)
        .order_by(PredictionLog.created_at.desc())
        .limit(1)
    )
    if log is None:
        return DriftCheckResult(
            None, "This run kept no rows to compare.", "drift_run_not_logged", {}
        )
    current = _flatten_request_samples([log])
    reference = _training_reference(db, dep)
    if not reference:
        live_since = dep.live_since or dep.created_at
        conds = [*base, PredictionLog.id != log.id]
        if live_since is not None:
            conds.append(PredictionLog.created_at >= live_since)
        first = db.scalar(
            select(PredictionLog)
            .where(*conds)
            .order_by(PredictionLog.created_at.asc(), PredictionLog.id.asc())
            .limit(1)
        )
        reference = _flatten_request_samples([first]) if first is not None else None
    if not reference:
        return DriftCheckResult(
            None,
            "There is nothing to compare this run with yet: the training data cannot be "
            "read and this is the first run of this model. Nothing was recorded.",
            "drift_run_no_reference",
            {},
        )
    limit = 2.0 / max(1, cfg.min_samples)

    def enough(n_ref: int, n_cur: int) -> bool:
        return (
            n_ref >= MIN_ROWS_FOR_CHECK
            and n_cur >= MIN_ROWS_FOR_CHECK
            and 1.0 / n_ref + 1.0 / n_cur <= limit + 1e-12
        )

    feature_drift, scores = _score_features(reference, current, enough)
    if not scores:
        n_ref = max((len(v) for v in reference.values()), default=0)
        n_cur = max((len(v) for v in current.values()), default=0)
        needed = run_rows_needed(n_ref, cfg.min_samples)
        return DriftCheckResult(
            None,
            f"This run has {n_cur} rows to compare; about {needed} are needed against a "
            f"reference of {n_ref} rows. Nothing was recorded.",
            "drift_run_too_few_rows",
            {"rows": n_cur, "needed": needed, "reference": n_ref},
        )
    drift_score = round(sum(scores) / len(scores), 4)
    row = DriftReport(
        deployment_id=deployment_id,
        baseline_artifact_id=None,
        window_start=log.created_at,
        window_end=log.created_at,
        drift_score=drift_score,
        drift_status=bucket_status(drift_score),
        feature_drift_json=feature_drift,
        prediction_drift_json={"source": log.source, "source_id": source_id, "rows": log.n_rows},
        sample_size=max((len(v) for v in current.values()), default=0),
        created_by=user_id or _system_user_id(db),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    try:
        evaluate_drift_report(db, row)
    except Exception:  # noqa: BLE001 - alerting must never lose the report
        _log.exception("drift alert evaluation failed for %s", deployment_id)
        db.rollback()
    return DriftCheckResult(row)


def _training_reference(db: Session, dep: Deployment) -> dict[str, list[Any]] | None:
    """Feature columns from the training data of the run behind ``dep``.

    Fallback reference for deployments with too few logs since going live.
    ``None`` when the run or its data cannot be loaded (external deployments,
    deleted data sources, ...).
    """
    run: Run | None = None
    if dep.pipeline_id:
        pipe = db.get(Pipeline, dep.pipeline_id)
        if pipe is not None and pipe.origin_run_id:
            run = db.get(Run, pipe.origin_run_id)
    if run is None and dep.run_id:
        run = db.get(Run, dep.run_id)
    if run is None and dep.pipeline_id:
        # A model imported from a file: the sample uploaded with it is the reference.
        from pycaret_server.model_upload.service import reference, upload_for_pipeline

        up = upload_for_pipeline(db, dep.pipeline_id)
        if up is not None:
            return reference(up)
    return run_reference(db, run, dep.workspace_id)


def run_reference(db: Session, run: Run | None, workspace_id: str) -> dict[str, list[Any]] | None:
    """Feature columns (a sample) of the data ``run`` trained on, or ``None``."""
    snap = dict((run.snapshot if run else None) or {})
    if not snap:
        return None
    try:
        from pycaret_server.runs.plans import load_csv, load_inline, load_sklearn_dataset

        target = snap.get("target")
        if snap.get("data_source_path"):
            df = load_csv(snap["data_source_path"], workspace_id=workspace_id, db=db)
        elif snap.get("sklearn_dataset"):
            df, target = load_sklearn_dataset(snap["sklearn_dataset"])
        elif snap.get("data_inline"):
            df = load_inline(snap["data_inline"])
        else:
            return None
        if target and target in df.columns:
            df = df.drop(columns=[target])
        if len(df) > TRAINING_SAMPLE_ROWS:
            df = df.sample(n=TRAINING_SAMPLE_ROWS, random_state=0)
        return {str(c): df[c].tolist() for c in df.columns}
    except Exception:  # noqa: BLE001
        _log.info("training reference unavailable for run %s", getattr(run, "id", None), exc_info=True)
        return None


def frame_drift(
    reference: dict[str, list[Any]], current: dict[str, list[Any]], min_samples: int
) -> dict[str, Any]:
    """Drift of a file's inputs against a training reference (nothing is stored).

    Same per-feature scores and the same minimum-rows rule as
    :func:`check_run_drift`. ``status`` is ``not_enough_rows`` (with ``rows``,
    ``needed``, ``reference``) when no feature had enough values on both sides.
    """
    limit = 2.0 / max(1, min_samples)

    def enough(n_ref: int, n_cur: int) -> bool:
        return (
            n_ref >= MIN_ROWS_FOR_CHECK
            and n_cur >= MIN_ROWS_FOR_CHECK
            and 1.0 / n_ref + 1.0 / n_cur <= limit + 1e-12
        )

    feature_drift, scores = _score_features(reference, current, enough)
    n_ref = max((len(v) for v in reference.values()), default=0)
    n_cur = max((len(v) for v in current.values()), default=0)
    if not scores:
        return {
            "status": "not_enough_rows",
            "rows": n_cur,
            "needed": run_rows_needed(n_ref, min_samples),
            "reference": n_ref,
            "score": None,
            "features": [],
        }
    score = round(sum(scores) / len(scores), 4)
    ranked = sorted(
        (
            {"name": k, "score": v["score"], "psi": v.get("psi"), "kind": v["kind"]}
            for k, v in feature_drift.items()
            if v["kind"] in ("psi", "chi2")
        ),
        key=lambda f: f["score"],
        reverse=True,
    )
    return {
        "status": bucket_status(score),
        "score": score,
        "rows": n_cur,
        "reference": n_ref,
        "features": ranked[:10],
    }


# ----------------------------------------------------------------- alerts


def feature_psi(entry: Any) -> float | None:
    """PSI for one ``feature_drift_json`` entry, or ``None`` when not scored.

    Reports computed here carry ``psi`` (``None`` for features with too few
    samples); reports POSTed by external tools may only have ``score`` with
    ``kind="psi"``, which is accepted too.
    """
    if not isinstance(entry, dict):
        return None
    value = entry.get("psi")
    if value is None and entry.get("kind") == "psi":
        value = entry.get("score")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def evaluate_drift_report(db: Session, report: DriftReport) -> DriftAlert | None:
    """Open, update or resolve the deployment's drift alert for ``report``.

    - No feature with a PSI (all ``insufficient_data``, or a report that only
      carries other scores): no-op, the open alert (if any) is untouched.
    - A feature breaches when its PSI reaches its threshold (``psi >= threshold``). A new
      breach opens an alert and notifies; while it persists the open (or
      acknowledged) alert is updated in place and nobody is re-notified.
    - Hysteresis: a check with no breach counts as *clean* only when every
      scored feature is below ``resolve_ratio x threshold``; the alert
      resolves after ``resolve_after`` consecutive clean checks. A check in
      between resets the streak, so noise around the threshold cannot make
      the alert flap.

    Returns the alert that is open after this report, or ``None``.
    """
    dep = db.get(Deployment, report.deployment_id)
    if dep is None:
        return None
    cfg = config_for(db, dep.id)

    evaluated: list[tuple[str, float, float]] = []
    for name, entry in dict(report.feature_drift_json or {}).items():
        psi = feature_psi(entry)
        if psi is not None:
            evaluated.append((name, psi, cfg.threshold_for(name)))

    current = db.scalars(
        select(DriftAlert)
        .where(
            DriftAlert.deployment_id == dep.id,
            DriftAlert.status.in_(OPEN_ALERT_STATUSES),
        )
        .order_by(DriftAlert.created_at.desc())
        .limit(1)
    ).first()
    if not evaluated:
        return current

    breached = [
        {"feature": name, "psi": round(psi, 4), "threshold": thr}
        for name, psi, thr in evaluated
        if psi >= thr
    ]
    breached.sort(key=lambda b: b["psi"], reverse=True)
    now = datetime.now(UTC)

    if not breached:
        if current is None:
            return None
        clean = all(psi < cfg.resolve_ratio * thr for _, psi, thr in evaluated)
        current.clean_streak = (current.clean_streak or 0) + 1 if clean else 0
        if current.clean_streak >= cfg.resolve_after:
            current.status = "resolved"
            current.resolved_at = now
            db.commit()
            return None
        db.commit()
        return current

    max_psi = breached[0]["psi"]
    if current is not None:
        current.occurrences = (current.occurrences or 1) + 1
        current.clean_streak = 0
        current.last_seen_at = now
        current.drift_report_id = report.id
        current.breached_features = breached
        current.max_psi = max_psi
        current.psi_threshold = cfg.psi_threshold
        db.commit()
        return current

    alert = DriftAlert(
        workspace_id=dep.workspace_id,
        deployment_id=dep.id,
        drift_report_id=report.id,
        status="open",
        psi_threshold=cfg.psi_threshold,
        breached_features=breached,
        max_psi=max_psi,
        occurrences=1,
        clean_streak=0,
        first_seen_at=now,
        last_seen_at=now,
    )
    # Opening is idempotent: a partial unique index allows one live alert per
    # deployment. Two checks racing past the lookup above both reach this
    # insert; only the winner notifies, the loser folds into the winner's row.
    try:
        with db.begin_nested():
            db.add(alert)
            db.flush()
    except IntegrityError:
        db.expire_all()
        existing = db.scalars(
            select(DriftAlert)
            .where(
                DriftAlert.deployment_id == dep.id,
                DriftAlert.status.in_(OPEN_ALERT_STATUSES),
            )
            .order_by(DriftAlert.created_at.desc())
            .limit(1)
        ).first()
        if existing is None:  # the winner resolved in between: let the next check reopen
            db.commit()
            return None
        existing.occurrences = (existing.occurrences or 1) + 1
        existing.clean_streak = 0
        existing.last_seen_at = now
        existing.drift_report_id = report.id
        existing.breached_features = breached
        existing.max_psi = max_psi
        existing.psi_threshold = cfg.psi_threshold
        db.commit()
        return existing
    from pycaret_server.notifications import notify_drift_alert

    notify_drift_alert(db, alert, report)
    db.commit()
    db.refresh(alert)
    try:
        from pycaret_server.pipedag import triggers as pipedag_triggers

        pipedag_triggers.on_drift_alert(db, alert)
    except Exception:  # noqa: BLE001 - a pipeline problem never blocks drift monitoring
        db.rollback()
    return alert


# ----------------------------------------------------------------- helpers


def _flatten_request_samples(logs: list[PredictionLog]) -> dict[str, list[Any]]:
    """Flatten ``request_sample`` lists across logs into per-feature columns."""
    cols: dict[str, list[Any]] = {}
    for log in logs:
        sample = log.request_sample or []
        for record in sample:
            if not isinstance(record, dict):
                continue
            for k, v in record.items():
                cols.setdefault(k, []).append(v)
    return cols


def _looks_numeric(values: list[Any]) -> bool:
    """At least 80% of entries should be int/float for a 'numeric' classification."""
    if not values:
        return False
    n_num = sum(1 for v in values if isinstance(v, (int, float)) and not isinstance(v, bool))
    return (n_num / len(values)) >= 0.8


def _to_floats(values: list[Any]) -> list[float]:
    out: list[float] = []
    for v in values:
        try:
            out.append(float(v))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
    return out


def _psi(baseline: list[float], current: list[float], bins: int = 10) -> float:
    """Population Stability Index across ``bins`` quantile buckets.

    Robust to identical baseline + current and to empty bins.
    """
    if not baseline or not current:
        return 0.0
    quantiles = [i / bins for i in range(bins + 1)]
    sorted_baseline = sorted(baseline)
    edges = [_quantile(sorted_baseline, q) for q in quantiles]
    edges = sorted(set(edges))
    if len(edges) < 2:
        return 0.0
    base_counts = _bucketize(baseline, edges)
    cur_counts = _bucketize(current, edges)
    base_total = sum(base_counts) or 1
    cur_total = sum(cur_counts) or 1
    psi = 0.0
    for b, c in zip(base_counts, cur_counts, strict=False):
        b_pct = max(b / base_total, 1e-6)
        c_pct = max(c / cur_total, 1e-6)
        psi += (c_pct - b_pct) * math.log(c_pct / b_pct)
    return abs(psi)


def _quantile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    idx = max(0, min(len(sorted_values) - 1, int(q * (len(sorted_values) - 1))))
    return sorted_values[idx]


def _bucketize(values: list[float], edges: list[float]) -> list[int]:
    counts = [0] * (len(edges) - 1)
    for v in values:
        for i in range(len(edges) - 1):
            if v <= edges[i + 1]:
                counts[i] += 1
                break
        else:
            counts[-1] += 1
    return counts


_OTHER_LEVEL = object()


def _common_levels(baseline: list[Any]) -> set[str]:
    """Reference levels that get their own frequency-PSI bucket.

    At most ``PSI_BINS`` levels, each holding at least ``MIN_LEVEL_SHARE`` of
    ``baseline``. Empty means every level is pooled into "other", so a
    frequency PSI cannot see any change in the column.
    """
    base_all = Counter(str(v) for v in baseline)
    base_n = sum(base_all.values())
    if not base_n:
        return set()
    ranked = sorted(base_all.items(), key=lambda kv: (-kv[1], kv[0]))
    return {level for level, n in ranked[:PSI_BINS] if n / base_n >= MIN_LEVEL_SHARE}


def _psi_categorical(baseline: list[Any], current: list[Any]) -> float:
    """PSI over category frequencies, with rare levels pooled and smoothing.

    A level gets its own bucket only when it holds at least
    ``MIN_LEVEL_SHARE`` of the reference (at most ``PSI_BINS`` such levels);
    every other level, including levels new in the current window, shares one
    "other" bucket. Bucket shares use additive smoothing
    (``LEVEL_SMOOTHING`` per bucket on both sides) instead of a 1e-6 floor.

    Why: in a flat high-cardinality column (zip codes, SKUs) the most frequent
    reference levels are noise winners that are often absent from the next
    window, and a floored empty bucket alone adds ~0.05 PSI, so per-level
    buckets alert on every check with no drift. Pooling keeps such a column in
    one bucket (no false alarm), while a level that becomes or stops being
    common still moves its own bucket or "other" (when the column has at
    least one level above 5%; with none there is one bucket and the result
    is 0, see :func:`_common_levels`).
    """
    if not baseline or not current:
        return 0.0
    keep = _common_levels(baseline)

    def bucket(value: Any) -> Any:
        level = str(value)
        return level if level in keep else _OTHER_LEVEL

    base = Counter(bucket(v) for v in baseline)
    cur = Counter(bucket(v) for v in current)
    buckets = set(base) | set(cur)
    if len(buckets) < 2:
        return 0.0
    k = len(buckets)
    base_total = sum(base.values()) + LEVEL_SMOOTHING * k
    cur_total = sum(cur.values()) + LEVEL_SMOOTHING * k
    psi = 0.0
    for c in buckets:
        b_pct = (base.get(c, 0) + LEVEL_SMOOTHING) / base_total
        c_pct = (cur.get(c, 0) + LEVEL_SMOOTHING) / cur_total
        psi += (c_pct - b_pct) * math.log(c_pct / b_pct)
    return abs(psi)


def _chi2_categorical(baseline: list[Any], current: list[Any]) -> float:
    """Normalised chi-square for categorical drift, mapped to [0, 1].

    Uses Cramer's V capped at 1.0. Empty / single-category inputs return 0.
    """
    base = Counter(str(v) for v in baseline)
    cur = Counter(str(v) for v in current)
    cats = sorted(set(base) | set(cur))
    if len(cats) < 2:
        return 0.0
    n = sum(base.values()) + sum(cur.values()) or 1
    chi2 = 0.0
    for c in cats:
        observed_b = base.get(c, 0)
        observed_c = cur.get(c, 0)
        row_total_b = sum(base.values())
        row_total_c = sum(cur.values())
        col_total = observed_b + observed_c
        if col_total == 0:
            continue
        exp_b = row_total_b * col_total / n
        exp_c = row_total_c * col_total / n
        if exp_b > 0:
            chi2 += (observed_b - exp_b) ** 2 / exp_b
        if exp_c > 0:
            chi2 += (observed_c - exp_c) ** 2 / exp_c
    cramers_v = math.sqrt(chi2 / max(n, 1))
    return min(1.0, cramers_v)


def _system_user_id(db: Session) -> str:
    """Pick any superuser as the 'system' actor for unattended drift writes."""
    from pycaret_server.db import User

    u = db.scalars(
        select(User).where(User.is_superuser.is_(True), User.is_active.is_(True)).limit(1)
    ).first()
    if u is None:
        raise RuntimeError("no superuser found to attribute scheduled drift report to")
    return u.id
