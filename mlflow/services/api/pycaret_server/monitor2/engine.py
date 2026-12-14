"""Monitoring v2: compute the windows of a deployment and keep its baseline.

Every hour / day / week of online traffic (``PredictionLog`` rows with ``source IS NULL``,
at most ``MAX_LOGS_PER_WINDOW`` per window, the logged request / response samples) becomes one
``MonitorWindow`` with a flat ``metrics`` dict and per-family ``details``:

- prediction drift (class shares or the value distribution, PSI + Jensen-Shannon, and the
  PSI of the positive-class score) against the baseline;
- input drift (PSI per feature) and data quality (missing, out of range, new categories, schema
  violations, failed calls);
- performance from real answers joined by prediction id (``<request_id>:<row>`` or a caller id
  sent as ``prediction_ids``), provisional until ``label_delay_hours`` after the window;
- feature attribution drift from the sampled production explanations;
- custom formulas.

The baseline is a compact profile of the model's holdout rows scored by the model (default) or
of a reference window of logged traffic; it is rebuilt when the deployment's model changes.
Callers run this off the event loop (scheduler thread, threadpool route).
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Deployment,
    MetricPoint,
    ModelMonitor,
    MonitorGroundTruth,
    MonitorWindow,
    PredictionExplanation,
    PredictionLog,
)
from pycaret_server.monitor2 import config as C
from pycaret_server.monitor2 import embed as E
from pycaret_server.monitor2 import formula as F
from pycaret_server.monitor2 import metrics as M
from pycaret_server.monitor2 import stats as S

_log = logging.getLogger(__name__)

MAX_LOGS_PER_WINDOW = 5000
MAX_WINDOWS_PER_RUN = 100
BASELINE_ROWS = 2000
BASELINE_ATTRIBUTION_ROWS = 40
MIN_EXPLAINED_ROWS = 20
SEGMENT_LEVELS = 8
GT_CHUNK = 500
STEP = {"hour": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(weeks=1)}


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def window_start(t: datetime, granularity: str) -> datetime:
    """Start of the window holding ``t`` (UTC hour, day, or ISO week starting Monday)."""
    t = _aware(t).astimezone(UTC)  # type: ignore[union-attr]
    if granularity == "hour":
        return t.replace(minute=0, second=0, microsecond=0)
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    if granularity == "day":
        return day
    return day - timedelta(days=day.weekday())


# ───────────────────────────────────────────────────────────── rows of a window


def _positive(dep: Deployment, baseline: dict[str, Any] | None) -> str | None:
    rule = dep.decision_rule or {}
    if rule.get("positive_class") is not None:
        return str(rule["positive_class"])
    return (baseline or {}).get("positive_class")


def log_rows(logs: list[PredictionLog], positive: str | None) -> list[dict[str, Any]]:
    """One dict per logged row: inputs, ``prediction``, ``score``, ``_pid`` / ``_ids``."""
    out: list[dict[str, Any]] = []
    for log in logs:
        req = log.request_sample or []
        resp = log.response_sample or []
        by_index = {}
        for i, r in enumerate(resp):
            if isinstance(r, dict):
                idx = r.get("index")
                by_index[idx if isinstance(idx, int) and not isinstance(idx, bool) else i] = r
            elif r is not None:
                by_index[i] = {"prediction": r}  # label-only answers
        ids = (log.meta or {}).get("ids") if isinstance(log.meta, dict) else None
        n = max(len(req), len(resp))
        for i in range(n):
            row: dict[str, Any] = {}
            inp = req[i] if i < len(req) and isinstance(req[i], dict) else None
            if inp is not None:
                row.update(inp)
            row["_has_inputs"] = inp is not None
            r = by_index.get(i)
            if r is not None:
                row["prediction"] = r.get("prediction")
                probs = r.get("probabilities")
                if isinstance(probs, dict) and positive is not None:
                    key = M.label_key(positive)
                    for k, v in probs.items():
                        if M.label_key(k) == key and isinstance(v, (int, float)):
                            row["score"] = float(v)
                            break
            row["_pid"] = f"{log.request_id}:{i}"
            if isinstance(ids, list) and i < len(ids) and ids[i] is not None:
                row["_cid"] = str(ids[i])
            if log.n_rows == 1 and i == 0:
                row["_rid"] = log.request_id
            out.append(row)
    return out


def _attach_labels(db: Session, dep_id: str, rows: list[dict[str, Any]]) -> int:
    """Set ``label`` on rows that have a real answer; returns how many."""
    keys: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        for k in ("_pid", "_cid", "_rid"):
            if r.get(k):
                keys.setdefault(r[k], []).append(r)
    found: dict[str, str] = {}
    all_keys = list(keys)
    for start in range(0, len(all_keys), GT_CHUNK):
        chunk = all_keys[start : start + GT_CHUNK]
        for pid, value in db.execute(
            select(MonitorGroundTruth.prediction_id, MonitorGroundTruth.value).where(
                MonitorGroundTruth.deployment_id == dep_id,
                MonitorGroundTruth.prediction_id.in_(chunk),
            )
        ).all():
            found[pid] = value
    n = 0
    for r in rows:
        for k in ("_cid", "_pid", "_rid"):
            v = found.get(r.get(k) or "")
            if v is not None:
                r["label"] = v
                n += 1
                break
    return n


# ───────────────────────────────────────────────────────────── baseline


def build_baseline(db: Session, dep: Deployment, cfg: dict[str, Any]) -> dict[str, Any]:
    """Profile of the reference data (training holdout scored by the model, or a reference window)."""
    base = cfg.get("baseline") or {"kind": "training"}
    if base.get("kind") == "reference_window":
        return _window_baseline(db, dep, cfg, base)
    try:
        return _training_baseline(db, dep, cfg)
    except Exception as exc:  # noqa: BLE001 - fall back to the first week of traffic
        _log.info("training baseline unavailable for %s", dep.id, exc_info=True)
        live = _aware(dep.live_since or dep.created_at) or datetime.now(UTC)
        fb = {
            "kind": "reference_window",
            "start": live.isoformat(),
            "end": (live + timedelta(days=7)).isoformat(),
        }
        out = _window_baseline(db, dep, cfg, fb)
        out["fallback"] = True
        out["fallback_reason"] = getattr(exc, "code", None) or type(exc).__name__
        return out


def _profiles(
    rows: list[dict[str, Any]], features: list[str], task: str | None, positive: str | None
) -> dict[str, Any]:
    feats = {
        f: S.column_profile([r.get(f) for r in rows if r.get("_has_inputs", True)])
        for f in features
    }
    preds = [r.get("prediction") for r in rows if r.get("prediction") is not None]
    if task == "regression" or (task is None and S.looks_numeric(preds)):
        pred = S.numeric_profile(preds)
    else:
        pred = S.choice_profile(preds)
    scores = [r.get("score") for r in rows if isinstance(r.get("score"), (int, float))]
    return {
        "features": feats,
        "prediction": pred,
        "score": S.numeric_profile(scores) if len(scores) >= 20 else None,
        "positive_rate": (sum(1 for p in preds if M.label_key(p) == M.label_key(positive)) / len(preds))
        if positive and preds
        else None,
        "rows": len(rows),
    }


def _training_baseline(db: Session, dep: Deployment, cfg: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.rai.service import deployment_model_data
    from pycaret_server.xai.context import output_fn, predict_labels

    md = deployment_model_data(db, dep)
    vals = md.values()[:BASELINE_ROWS]
    preds = predict_labels(md.ctx, vals)
    classes = md.ctx.classes or []
    positive = _positive(dep, None) or (classes[-1] if len(classes) == 2 else None)
    scores = None
    if md.task == "classification" and positive is not None:
        try:
            scores = output_fn(md.ctx, positive)(vals)
        except Exception:  # noqa: BLE001 - shares of the classes still work
            scores = None
    rows = []
    for i, r in enumerate(vals):
        row = {f: _plain(v) for f, v in zip(md.features, r, strict=True)}
        row["prediction"] = preds[i]
        if scores is not None:
            row["score"] = float(scores[i])
        rows.append(row)
    out = _profiles(rows, md.features, md.task, positive)
    out.update(
        kind="training",
        task=md.task,
        classes=classes,
        positive_class=positive,
        feature_names=md.features,
        segments=_segment_edges(rows, cfg.get("segments") or []),
        attribution=_baseline_attribution(md, positive)
        if cfg.get("explain_sample_rate", 0) > 0
        else None,
    )
    return out


def _baseline_attribution(md: Any, positive: str | None) -> dict[str, float] | None:
    from pycaret_server.config import get_settings
    from pycaret_server.xai.pdp import global_importance
    from pycaret_server.xai.shapley import Budget, ExplainError

    s = get_settings()
    try:
        imp = global_importance(
            md,
            cls=positive if md.task == "classification" else None,
            rows=BASELINE_ATTRIBUTION_ROWS,
            budget=Budget(max_evals=s.explain_max_evals * 4, max_seconds=s.explain_max_seconds * 4),
        )
    except ExplainError:
        return None
    return {f["feature"]: f["share"] for f in imp["features"]}


def _plain(v: Any) -> Any:
    from pycaret_server.whatif.engine import _clean

    return _clean(v)


def _window_baseline(
    db: Session, dep: Deployment, cfg: dict[str, Any], base: dict[str, Any]
) -> dict[str, Any]:
    start = datetime.fromisoformat(base["start"])
    end = datetime.fromisoformat(base["end"])
    logs = _logs(db, dep.id, _aware(start), _aware(end), limit=BASELINE_ROWS)  # type: ignore[arg-type]
    positive = _positive(dep, None)
    rows = log_rows(logs, positive)
    features = sorted(
        {k for r in rows for k in r if not k.startswith("_") and k not in ("prediction", "score")}
    )
    preds = [r.get("prediction") for r in rows if r.get("prediction") is not None]
    task = _dep_task(db, dep) or _guess_task(preds)
    if task == "classification" and positive is None:
        levels = sorted({M.label_key(p) for p in preds})
        positive = levels[-1] if len(levels) == 2 else None
        rows = log_rows(logs, positive)
    out = _profiles(rows, features, task, positive)
    out.update(
        kind="reference_window",
        start=base["start"],
        end=base["end"],
        task=task,
        classes=sorted({M.label_key(p) for p in preds}) if task == "classification" else None,
        positive_class=positive,
        feature_names=features,
        segments=_segment_edges(rows, cfg.get("segments") or []),
        attribution=_explained_shares(db, dep.id, _aware(start), _aware(end)),  # type: ignore[arg-type]
    )
    return out


def _dep_task(db: Session, dep: Deployment) -> str | None:
    """Task of the run behind the deployment (``None`` when it cannot be read)."""
    try:
        from pycaret_server.api.plots import _resolve_run_task
        from pycaret_server.rai.service import deployment_trial

        _, _, run = deployment_trial(db, dep)
        task = _resolve_run_task(run) if run is not None else None
    except Exception:  # noqa: BLE001 - guessed from the predictions instead
        return None
    return task if task in ("classification", "regression") else None


def _guess_task(preds: list[Any]) -> str | None:
    """Numbers with many distinct values are a regression; anything else a classification."""
    if not preds:
        return None
    if S.looks_numeric(preds) and len({M.label_key(p) for p in preds}) > 20:
        return "regression"
    return "classification"


def _segment_edges(rows: list[dict[str, Any]], segments: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in segments:
        vals = [r.get(col) for r in rows if not S.is_missing(r.get(col))]
        if vals and S.looks_numeric(vals):
            nums = sorted(x for x in (S.as_number(v) for v in vals) if x is not None)
            if nums:
                q = sorted({nums[int(p * (len(nums) - 1))] for p in (0.0, 0.25, 0.5, 0.75, 1.0)})
                out[col] = {"kind": "number", "edges": q}
                continue
        cnt = Counter(str(v) for v in vals)
        out[col] = {
            "kind": "choice",
            "levels": [
                k for k, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:SEGMENT_LEVELS]
            ],
        }
    return out


def _embed_cols(cfg: dict[str, Any]) -> list[str]:
    return sorted(
        [f"t:{c}" for c in cfg.get("text_columns") or []]
        + [f"e:{c}" for c in cfg.get("embedding_columns") or []]
    )


def _embed_baseline(db: Session, dep: Deployment, cfg: dict[str, Any]) -> dict[str, Any]:
    """Profiles of the text / embedding columns: from the reference window, else the first logged
    traffic (the training data rarely carries them in the form the model receives)."""
    base = cfg.get("baseline") or {}
    if base.get("kind") == "reference_window":
        logs = _logs(db, dep.id, _aware(datetime.fromisoformat(base["start"])), _aware(datetime.fromisoformat(base["end"])), limit=BASELINE_ROWS)  # type: ignore[arg-type]
    else:
        logs = _logs(db, dep.id, datetime(2000, 1, 1, tzinfo=UTC), datetime.now(UTC), limit=BASELINE_ROWS)
    rows = log_rows(logs, None)
    texts, embeds = E.build_profiles(rows, cfg.get("text_columns") or [], cfg.get("embedding_columns") or [])
    return {"text_profiles": texts, "embedding_profiles": embeds, "embed_cols": _embed_cols(cfg), "embed_rows": len(rows)}


def ensure_baseline(
    db: Session, mon: ModelMonitor, dep: Deployment, cfg: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    b = mon.baseline or {}
    stale = (
        force
        or not b
        or b.get("pipeline_id") != dep.pipeline_id
        or b.get("config_baseline") != cfg.get("baseline")
        or sorted(b.get("segments") or {}) != sorted(cfg.get("segments") or [])
        or (b.get("embed_cols") or []) != _embed_cols(cfg)
        # Columns with no profile yet (no traffic when the baseline was built): retry.
        or (
            _embed_cols(cfg)
            and not b.get("text_profiles")
            and not b.get("embedding_profiles")
            and (b.get("embed_rows") or 0) < int(cfg.get("min_rows", 100))
        )
        # A reference period still too thin (it may not be over yet): try again next time.
        or (b.get("kind") == "reference_window" and (b.get("rows") or 0) < int(cfg.get("min_rows", 100)))
        or (
            cfg.get("explain_sample_rate", 0) > 0
            and b.get("kind") == "training"
            and b.get("attribution") is None
            and not b.get("attribution_tried")
        )
    )
    if stale:
        b = build_baseline(db, dep, cfg)
        b["pipeline_id"] = dep.pipeline_id
        b["config_baseline"] = cfg.get("baseline")
        b["built_at"] = datetime.now(UTC).isoformat()
        b["attribution_tried"] = cfg.get("explain_sample_rate", 0) > 0
        if _embed_cols(cfg):
            try:
                b.update(_embed_baseline(db, dep, cfg))
            except Exception:  # noqa: BLE001 - text profiles are optional
                _log.warning("text / embedding baseline failed for %s", dep.id, exc_info=True)
        else:
            b["embed_cols"] = []
        mon.baseline = b
        db.commit()
    return b


# ───────────────────────────────────────────────────────────── one window


def _logs(
    db: Session, dep_id: str, start: datetime, end: datetime, *, limit: int = MAX_LOGS_PER_WINDOW
) -> list[PredictionLog]:
    return list(
        db.scalars(
            select(PredictionLog)
            .where(
                PredictionLog.deployment_id == dep_id,
                PredictionLog.status == "ok",
                PredictionLog.source.is_(None),
                PredictionLog.created_at >= start,
                PredictionLog.created_at < end,
            )
            .order_by(PredictionLog.created_at.asc(), PredictionLog.id.asc())
            .limit(limit)
        ).all()
    )


def _explained_shares(
    db: Session, dep_id: str, start: datetime, end: datetime
) -> dict[str, float] | None:
    rows = db.scalars(
        select(PredictionExplanation.contributions)
        .where(
            PredictionExplanation.deployment_id == dep_id,
            PredictionExplanation.created_at >= start,
            PredictionExplanation.created_at < end,
        )
        .limit(5000)
    ).all()
    if len(rows) < MIN_EXPLAINED_ROWS:
        return None
    acc: dict[str, float] = {}
    for c in rows:
        for f, v in (c or {}).items():
            if isinstance(v, (int, float)):
                acc[f] = acc.get(f, 0.0) + abs(float(v))
    total = sum(acc.values()) or 1.0
    return {f: v / total for f, v in acc.items()}


def _model_metric_value(db: Session, dep: Any, metric_id: str, rows: list[dict[str, Any]], task: Any, positive: Any) -> float | None:
    """A workspace custom metric (expression kind) over the labelled rows of the window."""
    from pycaret_server.modelmetrics import service as mm
    from pycaret_server.modelmetrics.models import ModelMetric

    row = db.get(ModelMetric, metric_id)
    if row is None or row.workspace_id != getattr(dep, "workspace_id", row.workspace_id):
        return None
    return mm.window_value(row, rows, task=task, positive=positive)


def _segment_of(spec: dict[str, Any], v: Any) -> str:
    if S.is_missing(v):
        return "(missing)"
    if spec["kind"] == "number":
        x = S.as_number(v)
        edges = spec.get("edges") or []
        if x is None or len(edges) < 2:
            return "(other)"
        i = S.bucket_index(x, edges)
        return f"{edges[i]:.4g} - {edges[i + 1]:.4g}"
    s = str(v)
    return s if s in spec.get("levels", []) else "(other)"


def compute_window(
    db: Session,
    dep: Deployment,
    cfg: dict[str, Any],
    baseline: dict[str, Any],
    start: datetime,
    *,
    now: datetime,
) -> MonitorWindow:
    """Compute (and upsert) the window of ``cfg['granularity']`` starting at ``start``."""
    gran = cfg["granularity"]
    end = start + STEP[gran]
    logs = _logs(db, dep.id, start, end)
    errors = (
        db.scalar(
            select(func.count())
            .select_from(PredictionLog)
            .where(
                PredictionLog.deployment_id == dep.id,
                PredictionLog.status == "error",
                PredictionLog.source.is_(None),
                PredictionLog.created_at >= start,
                PredictionLog.created_at < end,
            )
        )
        or 0
    )
    positive = _positive(dep, baseline)
    task = baseline.get("task")
    rows = log_rows(logs, positive)
    n_labelled = _attach_labels(db, dep.id, rows)
    metrics: dict[str, Any] = {
        "predictions": float(sum(log.n_rows for log in logs)),
        "error_rate": round(errors / (errors + len(logs)), 6) if errors + len(logs) else None,
    }
    details: dict[str, Any] = {"rows": len(rows), "positive_class": positive}
    enough = len(rows) >= int(cfg.get("min_rows", 100))

    # Prediction drift
    preds = [r.get("prediction") for r in rows if r.get("prediction") is not None]
    pdet: dict[str, Any] = {"n": len(preds)}
    if preds:
        if task == "regression" or (task is None and S.looks_numeric(preds)):
            nums = [x for x in (S.as_number(p) for p in preds) if x is not None]
            if nums:
                metrics["prediction_mean"] = round(sum(nums) / len(nums), 6)
                pdet["mean"] = metrics["prediction_mean"]
                pdet["baseline_mean"] = (baseline.get("prediction") or {}).get("mean")
        else:
            cnt = Counter(M.label_key(p) for p in preds)
            pdet["shares"] = {k: round(v / len(preds), 6) for k, v in cnt.most_common(20)}
            pdet["baseline_shares"] = {
                k: round(v, 6)
                for k, v in list(((baseline.get("prediction") or {}).get("levels") or {}).items())[
                    :20
                ]
            }
            if positive is not None:
                metrics["positive_rate"] = round(cnt.get(M.label_key(positive), 0) / len(preds), 6)
        if enough and baseline.get("prediction"):
            psi, js = S.drift(baseline["prediction"], preds)
            metrics["prediction_psi"] = None if psi is None else round(psi, 6)
            metrics["prediction_js"] = None if js is None else round(js, 6)
        scores = [r["score"] for r in rows if isinstance(r.get("score"), (int, float))]
        if enough and baseline.get("score") and len(scores) >= int(cfg.get("min_rows", 100)):
            psi, _ = S.drift(baseline["score"], scores)
            metrics["score_psi"] = None if psi is None else round(psi, 6)
    details["prediction"] = pdet

    # Input drift + data quality
    feats = list(baseline.get("feature_names") or (baseline.get("features") or {}).keys())
    with_inputs = [r for r in rows if r.get("_has_inputs")]
    fdet: dict[str, Any] = {}
    missing_cols: Counter = Counter()
    unknown_cols: Counter = Counter()
    violating = 0
    known = set(feats) | {"prediction", "score", "label"}
    for r in with_inputs:
        bad = False
        for f in feats:
            if f not in r:
                missing_cols[f] += 1
                bad = True
        for k in r:
            if not k.startswith("_") and k not in known:
                unknown_cols[k] += 1
        if bad:
            violating += 1
    psis = []
    worst = {"dq_missing_rate": 0.0, "dq_out_of_range_rate": 0.0, "dq_new_category_rate": 0.0}
    type_bad_rows = 0
    for f in feats:
        prof = (baseline.get("features") or {}).get(f)
        if prof is None:
            continue
        vals = [r.get(f) for r in with_inputs if f in r]
        q = S.quality(prof, vals, len(vals))
        if enough:
            psi, _ = S.drift(prof, vals)
            if psi is not None:
                q["psi"] = round(psi, 6)
                psis.append((psi, f))
        worst["dq_missing_rate"] = max(worst["dq_missing_rate"], q.get("missing_increase", 0.0))
        worst["dq_out_of_range_rate"] = max(
            worst["dq_out_of_range_rate"], q.get("out_of_range_rate", 0.0)
        )
        worst["dq_new_category_rate"] = max(
            worst["dq_new_category_rate"], q.get("new_category_rate", 0.0)
        )
        type_bad_rows = max(
            type_bad_rows, int(round(q.get("type_violation_rate", 0.0) * len(vals)))
        )
        fdet[f] = q
    if with_inputs:
        metrics.update({k: round(v, 6) for k, v in worst.items()})
        metrics["dq_schema_violation_rate"] = round(
            min(1.0, (violating + type_bad_rows) / len(with_inputs)), 6
        )
    if psis:
        metrics["feature_psi_max"] = round(max(psis)[0], 6)
    details["features"] = fdet
    details["top_drift"] = [f for _, f in sorted(psis, reverse=True)[:5]]
    details["schema"] = {
        "rows_with_inputs": len(with_inputs),
        "missing_columns": dict(missing_cols.most_common(10)),
        "unknown_columns": dict(unknown_cols.most_common(10)),
    }

    # Performance
    labelled = [r for r in rows if r.get("label") is not None and r.get("prediction") is not None]
    perf: dict[str, Any] = {"n_labelled": len(labelled)}
    if labelled and len(labelled) >= int(cfg.get("min_labelled", 30)):
        perf.update(_performance(task, positive, baseline, labelled))
        metrics.update({k: v for k, v in perf.items() if k in C.PERF_METRICS})
    if rows:
        metrics["label_coverage"] = round(n_labelled / len(rows), 6)
    final_at = end + timedelta(hours=int(cfg.get("label_delay_hours", 0)))
    if not labelled:
        perf_status = "none" if now >= final_at else "provisional"
    elif len(labelled) < int(cfg.get("min_labelled", 30)):
        perf_status = "insufficient" if now >= final_at else "provisional"
    else:
        perf_status = "final" if now >= final_at else "provisional"
    perf["status"] = perf_status
    perf["final_at"] = final_at.isoformat()
    details["performance"] = perf

    # Segments
    seg_specs = baseline.get("segments") or {}
    segs: dict[str, Any] = {}
    for col in cfg.get("segments") or []:
        spec = seg_specs.get(col)
        if not spec:
            continue
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in with_inputs:
            groups.setdefault(_segment_of(spec, r.get(col)), []).append(r)
        out = []
        for level, rs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            item: dict[str, Any] = {"level": level, "n": len(rs)}
            ps = [r.get("prediction") for r in rs if r.get("prediction") is not None]
            if task == "classification" and positive is not None and ps:
                item["positive_rate"] = round(sum(1 for p in ps if M.label_key(p) == M.label_key(positive)) / len(ps), 6)
            elif ps:
                nums = [x for x in (S.as_number(p) for p in ps) if x is not None]
                item["prediction_mean"] = round(sum(nums) / len(nums), 6) if nums else None
            lab = [r for r in rs if r.get("label") is not None and r.get("prediction") is not None]
            item["n_labelled"] = len(lab)
            if len(lab) >= int(cfg.get("min_labelled", 30)):
                m = _performance(task, positive, baseline, lab)
                item["metric"] = M.main_metric(task or "classification")
                item["value"] = m.get(item["metric"])
            out.append(item)
        segs[col] = out[: SEGMENT_LEVELS + 2]
    details["segments"] = segs

    # Attribution drift
    ref_attr = baseline.get("attribution")
    cur_attr = _explained_shares(db, dep.id, start, end)
    if ref_attr and cur_attr:
        nd = S.ndcg(ref_attr, cur_attr)
        shift = max(
            abs(cur_attr.get(f, 0.0) - ref_attr.get(f, 0.0)) for f in set(ref_attr) | set(cur_attr)
        )
        metrics["attribution_ndcg"] = None if nd is None else round(nd, 6)
        metrics["attribution_shift_max"] = round(shift, 6)
        details["attribution"] = {
            "current": {
                f: round(v, 6) for f, v in sorted(cur_attr.items(), key=lambda kv: -kv[1])[:15]
            },
            "baseline": {
                f: round(v, 6) for f, v in sorted(ref_attr.items(), key=lambda kv: -kv[1])[:15]
            },
        }

    # Text and embedding drift
    if baseline.get("text_profiles") or baseline.get("embedding_profiles"):
        if enough:
            try:
                e_metrics, e_details = E.window_drift(baseline, rows)
            except Exception:  # noqa: BLE001 - never lose a window to an odd column
                _log.warning("text / embedding drift failed for %s", dep.id, exc_info=True)
                e_metrics, e_details = {}, {}
            metrics.update(e_metrics)
            details.update(e_details)

    # Custom metrics
    custom: dict[str, Any] = {}
    env_rows = [F.row_env({k: v for k, v in r.items() if not k.startswith("_")}) for r in rows]
    for c in cfg.get("custom_metrics") or []:
        if c.get("metric_id"):
            v = _model_metric_value(db, dep, c["metric_id"], rows, task, positive)
            custom[c["name"]] = v
            metrics[f"custom:{c['name']}"] = v
            continue
        try:
            tree = F.parse(c["formula"])
        except F.FormulaError:
            custom[c["name"]] = None
            continue
        v = F.evaluate(tree, metrics, env_rows)
        custom[c["name"]] = v
        metrics[f"custom:{c['name']}"] = v
    details["custom"] = custom

    status_ = "closed" if end <= now else "open"
    w = db.scalar(
        select(MonitorWindow).where(
            MonitorWindow.deployment_id == dep.id,
            MonitorWindow.granularity == gran,
            MonitorWindow.window_start == start,
        )
    )
    if w is None:
        w = MonitorWindow(
            workspace_id=dep.workspace_id,
            deployment_id=dep.id,
            granularity=gran,
            window_start=start,
            window_end=end,
        )
        db.add(w)
    w.status = status_
    w.perf_status = perf_status
    w.n_logs = len(logs)
    w.n_rows = len(rows)
    w.n_labelled = n_labelled
    w.metrics = {k: v for k, v in metrics.items()}
    w.details = details
    db.flush()
    if status_ == "closed":
        _metric_points(db, dep, start, metrics)
    return w


def _performance(
    task: str | None, positive: str | None, baseline: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    y = [r["label"] for r in rows]
    p = [r["prediction"] for r in rows]
    if task == "regression":
        return M.regression(y, p)
    classes = baseline.get("classes") or []
    multiclass = len(classes) > 2
    scores = [r.get("score") for r in rows] if positive and not multiclass else None
    if scores is not None and any(s is None for s in scores):
        scores = None
    return M.classification(
        y, p, positive=None if multiclass else positive, scores=scores, multiclass=multiclass
    )


def _metric_points(db: Session, dep: Deployment, start: datetime, metrics: dict[str, Any]) -> None:
    """Mirror a closed window into ``MetricPoint`` (``m2:<metric>``) for the existing charts and rules."""
    names = [f"m2:{k}" for k, v in metrics.items() if isinstance(v, (int, float))]
    if not names:
        return
    db.execute(
        delete(MetricPoint).where(
            MetricPoint.deployment_id == dep.id,
            MetricPoint.ts_bucket == start,
            MetricPoint.metric.in_(names),
        )
    )
    for k, v in metrics.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            db.add(
                MetricPoint(
                    workspace_id=dep.workspace_id,
                    deployment_id=dep.id,
                    metric=f"m2:{k}"[:64],
                    ts_bucket=start,
                    value=float(v),
                    count=1,
                )
            )


# ───────────────────────────────────────────────────────────── a tick


def get_monitor(db: Session, deployment_id: str) -> ModelMonitor | None:
    return db.scalar(select(ModelMonitor).where(ModelMonitor.deployment_id == deployment_id))


def due_windows(
    db: Session, mon: ModelMonitor, dep: Deployment, cfg: dict[str, Any], now: datetime
) -> list[datetime]:
    """Window starts to (re)compute: new ones, the open one, and provisional ones."""
    gran = cfg["granularity"]
    step = STEP[gran]
    current = window_start(now, gran)
    first = current - step * (int(cfg["lookback_windows"]) - 1)
    live = _aware(dep.live_since or dep.created_at)
    if live is not None:
        first = max(first, window_start(live, gran))
    stored = {
        _aware(w.window_start): w
        for w in db.scalars(
            select(MonitorWindow).where(
                MonitorWindow.deployment_id == dep.id,
                MonitorWindow.granularity == gran,
                MonitorWindow.window_start >= first,
            )
        ).all()
    }
    out = []
    t = first
    while t <= current:
        w = stored.get(t)
        if w is None or w.status == "open" or w.perf_status == "provisional" or t == current:
            out.append(t)
        t += step
    return out[-MAX_WINDOWS_PER_RUN:]


def run_monitor(
    db: Session, deployment_id: str, *, now: datetime | None = None, force_baseline: bool = False
) -> dict[str, Any]:
    """Compute every due window and evaluate the alert rules; returns a summary."""
    from pycaret_server.monitor2 import alerts as A

    now = _aware(now) or datetime.now(UTC)
    dep = db.get(Deployment, deployment_id)
    mon = get_monitor(db, deployment_id)
    if dep is None or mon is None:
        return {"status": "skipped", "reason": "no_monitor", "computed": 0}
    cfg = C.merged(mon.config)
    try:
        baseline = ensure_baseline(db, mon, dep, cfg, force=force_baseline)
        starts = due_windows(db, mon, dep, cfg, now)
        computed = [compute_window(db, dep, cfg, baseline, s, now=now) for s in starts]
        db.commit()
        fired = A.evaluate(db, mon, dep, cfg, now=now)
        mon.last_run_at = now
        mon.last_status = "ok"
        mon.last_error = None
        db.commit()
        return {
            "status": "ok",
            "computed": len(computed),
            "alerts_opened": fired["opened"],
            "alerts_resolved": fired["resolved"],
        }
    except Exception as exc:
        db.rollback()
        mon = get_monitor(db, deployment_id)
        if mon is not None:
            mon.last_run_at = now
            mon.last_status = "error"
            mon.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            db.commit()
        raise


def window_series(
    db: Session, deployment_id: str, granularity: str, limit: int = 90
) -> list[MonitorWindow]:
    """Stored windows, oldest first (thin interface for VALREPORT's monitoring report)."""
    rows = db.scalars(
        select(MonitorWindow)
        .where(
            MonitorWindow.deployment_id == deployment_id, MonitorWindow.granularity == granularity
        )
        .order_by(MonitorWindow.window_start.desc())
        .limit(limit)
    ).all()
    return list(reversed(rows))
