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
2. **Current window.** The latest ``WINDOW_ROWS`` logs after the reference.
3. **Per feature** (both sides need ``min_samples`` values, default 200, else
   the feature is reported as ``insufficient_data`` and not scored):
   numeric features get a quantile-bucket PSI, except low-cardinality ones
   (``<= PSI_BINS`` distinct reference values: flags, one-hot columns,
   small integer codes), which get a category-frequency PSI because
   deduplicated quantile edges would collapse them into one bucket.
   Categorical features get Cramer's V as ``score`` plus a frequency PSI.
4. ``drift_score`` is the mean of the scored features' ``score`` (capped at
   1), bucketed by ``bucket_status``.

Persists one ``DriftReport`` row per call; the caller (the scheduler)
decides cadence. :func:`evaluate_drift_report` then compares each feature's
``psi`` with the deployment's thresholds (all knobs on the deployment's
``drift_monitor`` schedule spec, see :class:`DriftConfig`) and opens, updates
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

BASELINE_ROWS = 200
WINDOW_ROWS = 200
MIN_ROWS_FOR_CHECK = 50
PSI_BINS = 10
TRAINING_SAMPLE_ROWS = 5000
DEFAULT_PSI_THRESHOLD = 0.2
DEFAULT_MIN_SAMPLES = 200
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


def run_drift_check(
    db: Session,
    deployment_id: str,
    user_id: str | None,
) -> DriftReport | None:
    """Snapshot drift for ``deployment_id`` and persist a ``DriftReport``.

    Returns the new row, or ``None`` if there isn't enough data to compare.
    """
    dep = db.get(Deployment, deployment_id)
    if dep is None:
        raise ValueError(f"deployment {deployment_id!r} not found")
    cfg = config_for(db, dep.id)
    # External deployments may backfill records stamped before registration,
    # so only an explicit go-live instant bounds them.
    live_since = dep.live_since or (None if dep.status == "external" else dep.created_at)

    conds = [
        PredictionLog.deployment_id == deployment_id,
        PredictionLog.status == "ok",
        PredictionLog.request_sample.isnot(None),
    ]
    if live_since is not None:
        conds.append(PredictionLog.created_at >= live_since)
    total = db.scalar(select(func.count()).select_from(PredictionLog).where(*conds)) or 0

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
                .limit(min(WINDOW_ROWS, total - ref_n))
            ).all()
        )
        reference = _flatten_request_samples(list(reference_logs))
        window_start = reference_logs[0].created_at
    elif total >= MIN_ROWS_FOR_CHECK:
        reference = _training_reference(db, dep)
        current_logs = list(
            db.scalars(
                select(PredictionLog)
                .where(*conds)
                .order_by(PredictionLog.created_at.desc(), PredictionLog.id.desc())
                .limit(WINDOW_ROWS)
            ).all()
        )
    if not reference:
        _log.info(
            "drift_check skipped for deployment %s: only %d logs since it went live",
            deployment_id,
            total,
        )
        return None

    current = _flatten_request_samples(current_logs)
    if not current:
        return None

    feature_drift: dict[str, dict[str, Any]] = {}
    scores: list[float] = []
    for name in sorted(set(current) & set(reference)):
        base_vals = reference[name]
        cur_vals = current[name]
        n_ref, n_cur = len(base_vals), len(cur_vals)
        if n_ref < cfg.min_samples or n_cur < cfg.min_samples:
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

    drift_score = round(sum(scores) / len(scores), 4) if scores else 0.0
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

    return row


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
    snap = dict((run.snapshot if run else None) or {})
    if not snap:
        return None
    try:
        from pycaret_server.runs.plans import load_csv, load_inline, load_sklearn_dataset

        target = snap.get("target")
        if snap.get("data_source_path"):
            df = load_csv(snap["data_source_path"])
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
        _log.info("training reference unavailable for deployment %s", dep.id, exc_info=True)
        return None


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
    - A feature breaches when its PSI is strictly above its threshold. A new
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
        if psi > thr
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
    db.add(alert)
    db.flush()
    from pycaret_server.notifications import notify_drift_alert

    notify_drift_alert(db, alert, report)
    db.commit()
    db.refresh(alert)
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


def _psi_categorical(baseline: list[Any], current: list[Any]) -> float:
    """PSI over category frequencies (empty categories floored at 1e-6)."""
    base = Counter(str(v) for v in baseline)
    cur = Counter(str(v) for v in current)
    base_total = sum(base.values())
    cur_total = sum(cur.values())
    if not base_total or not cur_total:
        return 0.0
    psi = 0.0
    for c in set(base) | set(cur):
        b_pct = max(base.get(c, 0) / base_total, 1e-6)
        c_pct = max(cur.get(c, 0) / cur_total, 1e-6)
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
