"""Model monitoring v2 of a deployment: settings, windows, alerts and real answers (ground truth).

  GET  /deployments/{id}/model-monitor                    settings (defaults when none), metric catalogue, last run
  PUT  /deployments/{id}/model-monitor                    save settings (workspace admin); schedules the job
  POST /deployments/{id}/model-monitor/run                compute pending windows and evaluate the rules now
  GET  /deployments/{id}/model-monitor/windows            windows (oldest first) with metrics and details
  GET  /deployments/{id}/model-monitor/alerts             alerts of the rules (open, acknowledged, resolved)
  POST /monitor-alerts/{id}/acknowledge                   mark an open alert as seen
  POST /deployments/{id}/model-monitor/validate-formula   check a custom-metric formula
  POST /deployments/{id}/ground-truth                     send real answers by prediction id (<= 5,000 per call)
  GET  /deployments/{id}/ground-truth/summary             how many answers arrived and how many match logged rows
  GET  /deployments/{id}/explanations                     the stored sample of explained production rows
  POST /deployments/{id}/explain                          explain rows with the deployed model (nothing logged)

A prediction id is ``<request_id>:<row index>`` of a /predict response, or the caller's own id sent
as ``prediction_ids`` with the rows. Only the first 50 rows of a call are logged, so only they
can be matched.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Deployment,
    ModelMonitor,
    MonitorAlert,
    MonitorGroundTruth,
    MonitorWindow,
    PredictionExplanation,
    PredictionLog,
    ScheduledJob,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.monitor2 import config as C
from pycaret_server.monitor2 import engine as E
from pycaret_server.monitor2 import formula as F
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["model-monitoring"])
xrouter = APIRouter(tags=["explanations"])

_READ_ONLY = {"viewer", "service_account"}
_GT_READ_ONLY = {"viewer"}
SCHEDULE_KIND = "model_monitor"
MAX_VALUE_LENGTH = 200


def _deployment(db: Session, deployment_id: str) -> Deployment:
    d = db.get(Deployment, deployment_id)
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d


def _writer(user: Any, db: Session, workspace_id: str, read_only: set[str] = _READ_ONLY) -> None:
    m = _require_access(user, db, workspace_id)
    if m is not None and m.role in read_only:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "read_only_role_cannot_change_monitoring",
            "this role can read monitoring but not change it",
        )


def _key_check(request: Request, db: Session, workspace_id: str) -> None:
    from pycaret_server.api.deployments import _key_workspace_mismatch

    if _key_workspace_mismatch(request, db, workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_api_key_is_bound_to_another",
            "this API key is bound to another workspace",
        )


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def _task(db: Session, d: Deployment) -> str | None:
    from pycaret_server.api.plots import _resolve_run_task
    from pycaret_server.rai.service import deployment_trial

    try:
        _, _, run = deployment_trial(db, d)
        return _resolve_run_task(run) if run is not None else None
    except Exception:  # noqa: BLE001 - settings still work without it
        return None


def _features(db: Session, d: Deployment) -> list[str] | None:
    from pycaret_server.db import Pipeline
    from pycaret_server.serving import get_registry

    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    if pipe is None:
        return None
    try:
        cols = get_registry().input_columns(d.endpoint_slug, pipe.stored_path)
    except Exception:  # noqa: BLE001
        return None
    return list(cols) if cols else None


def _schedule(db: Session, d: Deployment) -> ScheduledJob | None:
    return db.scalar(
        select(ScheduledJob)
        .where(ScheduledJob.kind == SCHEDULE_KIND, ScheduledJob.target_id == d.id)
        .limit(1)
    )


def _sync_schedule(
    db: Session, d: Deployment, cfg: dict[str, Any], user_id: str
) -> ScheduledJob | None:
    from pycaret_server.scheduler import schedule_job, unschedule_job

    sched = _schedule(db, d)
    if not cfg["enabled"]:
        if sched is not None:
            sched.enabled = False
            db.commit()
            unschedule_job(sched.id)
        return sched
    if sched is None:
        sched = ScheduledJob(
            workspace_id=d.workspace_id, kind=SCHEDULE_KIND, target_id=d.id, created_by=user_id
        )
        db.add(sched)
    sched.schedule = {"interval_seconds": C.CADENCE_SECONDS[cfg["granularity"]]}
    sched.spec = {}
    sched.enabled = True
    db.commit()
    db.refresh(sched)
    try:
        schedule_job(sched)
    except Exception:  # noqa: BLE001 - "run now" still works; the next start registers it
        pass
    return sched


def _monitor_payload(
    db: Session, d: Deployment, mon: ModelMonitor | None, task: str | None
) -> dict[str, Any]:
    cfg = C.merged(mon.config if mon else None)
    sched = _schedule(db, d)
    base = (mon.baseline or {}) if mon else {}
    open_alerts = (
        db.scalar(
            select(func.count())
            .select_from(MonitorAlert)
            .where(
                MonitorAlert.deployment_id == d.id,
                MonitorAlert.status.in_(("open", "acknowledged")),
            )
        )
        or 0
    )
    return {
        "deployment_id": d.id,
        "configured": mon is not None,
        "config": cfg,
        "task": task,
        "catalog": C.catalog_for(task, cfg.get("custom_metrics") or []),
        "limits": {
            "max_segments": C.MAX_SEGMENTS,
            "max_custom_metrics": C.MAX_CUSTOM,
            "max_rules": C.MAX_RULES,
            "max_lookback_windows": C.MAX_LOOKBACK,
            "max_label_delay_hours": C.MAX_LABEL_DELAY_HOURS,
            "max_explain_sample_rate": C.MAX_EXPLAIN_RATE,
            "max_explain_per_day": C.MAX_EXPLAIN_PER_DAY,
            "max_logs_per_window": E.MAX_LOGS_PER_WINDOW,
            "ground_truth_max_per_call": get_settings().ground_truth_max_per_call,
            "formula_max_length": F.MAX_LENGTH,
        },
        "baseline": {
            "kind": base.get("kind"),
            "rows": base.get("rows"),
            "built_at": base.get("built_at"),
            "fallback": bool(base.get("fallback")),
            "has_attribution": bool(base.get("attribution")),
        }
        if base
        else None,
        "schedule": {
            "id": sched.id,
            "enabled": sched.enabled,
            "interval_seconds": (sched.schedule or {}).get("interval_seconds"),
        }
        if sched
        else None,
        "last_run_at": _iso(mon.last_run_at) if mon else None,
        "last_status": mon.last_status if mon else None,
        "last_error": mon.last_error if mon else None,
        "open_alerts": open_alerts,
    }


@router.get(
    "/deployments/{deployment_id}/model-monitor",
    summary="Model monitoring settings of a deployment",
)
def get_model_monitor(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Settings (defaults when never saved), the metrics a rule can watch, limits, baseline and last run."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return _monitor_payload(db, d, E.get_monitor(db, d.id), _task(db, d))


@router.put(
    "/deployments/{deployment_id}/model-monitor", summary="Save the model monitoring settings"
)
def put_model_monitor(
    deployment_id: str, payload: dict, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Body: the settings object (see GET). Workspace admins only (rules can notify and retrain).
    Saving with ``enabled`` schedules the check (hourly windows: every hour; daily: every 3 h;
    weekly: every 12 h)."""
    from pycaret_server.billing.account_limits import check_schedule

    d = _deployment(db, deployment_id)
    _require_admin(user, db, d.workspace_id)
    task = _task(db, d)
    cfg = C.validate(payload, features=_features(db, d), task=task)
    # Same egress / recipient rules as the existing alert destinations.
    from pycaret_server.api.monitoring import _check_destination

    for rule in cfg["rules"]:
        for ch in rule["channels"]:
            _check_destination(db, d.workspace_id, ch["kind"], ch["config"])
    if cfg["enabled"]:
        check_schedule(
            db, d.workspace_id, {"interval_seconds": C.CADENCE_SECONDS[cfg["granularity"]]}
        )
    mon = E.get_monitor(db, d.id)
    if mon is None:
        mon = ModelMonitor(
            workspace_id=d.workspace_id, deployment_id=d.id, created_by=user.id, config={}
        )
        db.add(mon)
    old = C.merged(mon.config)
    if old.get("granularity") != cfg["granularity"]:
        # Rule streaks count windows of one size; a new size starts them again.
        mon.state = {}
    mon.config = cfg
    mon.enabled = cfg["enabled"]
    db.commit()
    db.refresh(mon)
    _sync_schedule(db, d, cfg, user.id)
    return _monitor_payload(db, d, mon, task)


@router.post(
    "/deployments/{deployment_id}/model-monitor/run", summary="Compute monitoring windows now"
)
async def run_model_monitor(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    rebuild_baseline: bool = Query(False, description="Rebuild the reference profile first."),
) -> dict[str, Any]:
    """Compute every window that is new, still open or waiting for real answers, then evaluate the rules."""
    d = _deployment(db, deployment_id)
    _writer(user, db, d.workspace_id)
    s = get_settings()
    enforce_limit(request, "monitor-run", str(user.id), s.rate_limit_monitor_run, 60)
    if E.get_monitor(db, d.id) is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "monitor_not_configured",
            "save the monitoring settings of this deployment first",
        )

    def work() -> dict[str, Any]:
        from pycaret_server.db import get_session

        with get_session() as s2:
            try:
                return E.run_monitor(s2, d.id, force_baseline=rebuild_baseline)
            except ApiError:
                raise
            except Exception as exc:  # noqa: BLE001 - stored on the monitor, reported here
                return {
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}"[:500],
                    "computed": 0,
                }

    return await run_in_threadpool(work)


def window_payload(w: MonitorWindow, *, details: bool = True) -> dict[str, Any]:
    out = {
        "id": w.id,
        "granularity": w.granularity,
        "window_start": _iso(w.window_start),
        "window_end": _iso(w.window_end),
        "status": w.status,
        "perf_status": w.perf_status,
        "n_logs": w.n_logs,
        "n_rows": w.n_rows,
        "n_labelled": w.n_labelled,
        "metrics": w.metrics or {},
    }
    if details:
        out["details"] = w.details or {}
    return out


@router.get(
    "/deployments/{deployment_id}/model-monitor/windows",
    summary="Monitoring windows of a deployment",
)
def list_windows(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    granularity: str | None = Query(
        None, description="hour, day or week (default: the configured one)."
    ),
    limit: int = Query(60, ge=1, le=200),
    details: bool = Query(
        True, description="Include per-feature, segment and attribution details."
    ),
) -> dict[str, Any]:
    """Windows oldest first; each has a flat ``metrics`` object and ``details`` per family."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    mon = E.get_monitor(db, d.id)
    gran = granularity or C.merged(mon.config if mon else None)["granularity"]
    if gran not in C.GRANULARITIES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "monitor_config_out_of_range",
            "granularity must be hour, day or week",
            key="granularity",
            min="hour",
            max="week",
        )
    rows = E.window_series(db, d.id, gran, limit)
    return {"granularity": gran, "windows": [window_payload(w, details=details) for w in rows]}


def alert_payload(a: MonitorAlert) -> dict[str, Any]:
    return {
        "id": a.id,
        "deployment_id": a.deployment_id,
        "rule_id": a.rule_id,
        "rule_name": a.rule_name,
        "metric": a.metric,
        "comparator": a.comparator,
        "threshold": a.threshold,
        "status": a.status,
        "last_value": a.last_value,
        "occurrences": a.occurrences,
        "first_window_start": _iso(a.first_window_start),
        "last_window_start": _iso(a.last_window_start),
        "first_seen_at": _iso(a.first_seen_at),
        "last_seen_at": _iso(a.last_seen_at),
        "acknowledged_at": _iso(a.acknowledged_at),
        "resolved_at": _iso(a.resolved_at),
        "notifications": a.notifications or {},
        "retrain": a.retrain,
    }


@router.get(
    "/deployments/{deployment_id}/model-monitor/alerts", summary="Monitoring alerts of a deployment"
)
def list_alerts(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_: str | None = Query(
        None, alias="status", description="open, acknowledged or resolved."
    ),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    q = select(MonitorAlert).where(MonitorAlert.deployment_id == d.id)
    if status_:
        q = q.where(MonitorAlert.status == status_)
    rows = db.scalars(q.order_by(MonitorAlert.last_seen_at.desc()).limit(limit)).all()
    return {"alerts": [alert_payload(a) for a in rows]}


@router.post("/monitor-alerts/{alert_id}/acknowledge", summary="Acknowledge a monitoring alert")
def acknowledge_alert(
    alert_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """An open alert becomes acknowledged (it still resolves on its own when the metric recovers)."""
    a = db.get(MonitorAlert, alert_id)
    if a is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "monitor_alert_not_found", "monitoring alert not found"
        )
    _writer(user, db, a.workspace_id)
    if a.status == "resolved":
        raise ApiError(
            status.HTTP_409_CONFLICT, "alert_is_already_resolved", "alert is already resolved"
        )
    if a.status == "open":
        a.status = "acknowledged"
        a.acknowledged_at = datetime.now(UTC)
        a.acknowledged_by = user.id
        db.commit()
        db.refresh(a)
    return alert_payload(a)


@router.post(
    "/deployments/{deployment_id}/model-monitor/validate-formula",
    summary="Check a custom-metric formula",
)
def validate_formula(
    deployment_id: str, payload: dict, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Body ``{"formula": "..."}``. Returns ``ok``, the window metrics and row columns it uses, and
    its value on the latest window when there is one; a coded 422 when it cannot be used."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    try:
        tree = F.parse(payload.get("formula"))
    except F.FormulaError as exc:
        code = exc.code  # FormulaError carries a literal, scanned code
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, str(exc), **exc.params) from exc
    metrics, columns = F.names(tree)
    unknown = sorted(
        m for m in metrics if m not in C.CATALOG and m not in ("True", "False", "None")
    )
    if unknown:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "monitor_formula_unknown_metric",
            f"{unknown[0]!r} is not a window metric (inside an aggregate it would be a column)",
            name=unknown[0],
        )
    latest = db.scalar(
        select(MonitorWindow)
        .where(MonitorWindow.deployment_id == d.id)
        .order_by(MonitorWindow.window_start.desc())
        .limit(1)
    )
    preview = None
    if latest is not None:
        preview = F.evaluate(tree, latest.metrics or {}, [])
    return {
        "ok": True,
        "metrics": sorted(metrics),
        "columns": sorted(columns),
        "uses_labels": F.uses_labels(tree, C.PERF_METRICS),
        "preview": preview,
        "preview_window_start": _iso(latest.window_start) if latest is not None else None,
    }


# ───────────────────────────────────────────────────────────── ground truth


def _gt_value(v: Any) -> str | None:
    if v is None or isinstance(v, (dict, list)):
        return None
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v)
    return s if 0 < len(s) <= MAX_VALUE_LENGTH else None


@router.post(
    "/deployments/{deployment_id}/ground-truth", summary="Send real answers for predictions"
)
def post_ground_truth(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"items": [{"prediction_id": "...", "value": ..., "observed_at"?: ISO time}]}``.

    ``prediction_id`` is ``<request_id>:<row index>`` of a /predict response or your own id sent as
    ``prediction_ids``. A second answer for the same id replaces the first. Performance windows
    use them on the next monitoring run."""
    d = _deployment(db, deployment_id)
    _writer(user, db, d.workspace_id, _GT_READ_ONLY)
    _key_check(request, db, d.workspace_id)
    items = payload.get("items")
    cap = get_settings().ground_truth_max_per_call
    if not isinstance(items, list) or not items:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "ground_truth_items_required",
            "send a non-empty items list",
        )
    if len(items) > cap:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "ground_truth_too_many_items",
            f"at most {cap} answers per call",
            max=cap,
        )
    clean: dict[str, tuple[str, datetime | None]] = {}
    rejected = []
    for i, it in enumerate(items):
        pid = it.get("prediction_id") if isinstance(it, dict) else None
        value = _gt_value(it.get("value")) if isinstance(it, dict) else None
        if (
            not isinstance(pid, (str, int))
            or isinstance(pid, bool)
            or not 0 < len(str(pid)) <= 200
            or value is None
        ):
            rejected.append(i)
            continue
        observed = None
        raw = it.get("observed_at")
        if isinstance(raw, str):
            try:
                observed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                rejected.append(i)
                continue
        # The column is required: an answer without a time was observed now.
        if observed is not None and observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        clean[str(pid)] = (value, observed or datetime.now(UTC))
    existing = {}
    keys = list(clean)
    for start in range(0, len(keys), 500):
        for row in db.scalars(
            select(MonitorGroundTruth).where(
                MonitorGroundTruth.deployment_id == d.id,
                MonitorGroundTruth.prediction_id.in_(keys[start : start + 500]),
            )
        ).all():
            existing[row.prediction_id] = row
    created = updated = 0
    for pid, (value, observed) in clean.items():
        row = existing.get(pid)
        if row is None:
            db.add(
                MonitorGroundTruth(
                    workspace_id=d.workspace_id,
                    deployment_id=d.id,
                    prediction_id=pid,
                    value=value,
                    observed_at=observed,
                    created_by=user.id,
                )
            )
            created += 1
        else:
            row.value = value
            row.observed_at = observed
            updated += 1
    db.commit()
    return {
        "accepted": created + updated,
        "created": created,
        "updated": updated,
        "rejected": len(rejected),
        "rejected_indexes": rejected[:50],
    }


@router.get(
    "/deployments/{deployment_id}/ground-truth/summary",
    summary="Real answers received for a deployment",
)
def ground_truth_summary(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """How many answers arrived, the latest arrival, and the label coverage of recent windows."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    total = (
        db.scalar(
            select(func.count())
            .select_from(MonitorGroundTruth)
            .where(MonitorGroundTruth.deployment_id == d.id)
        )
        or 0
    )
    last = db.scalar(
        select(func.max(MonitorGroundTruth.created_at)).where(
            MonitorGroundTruth.deployment_id == d.id
        )
    )
    mon = E.get_monitor(db, d.id)
    gran = C.merged(mon.config if mon else None)["granularity"]
    recent = E.window_series(db, d.id, gran, 10)
    logged = (
        db.scalar(
            select(func.count())
            .select_from(PredictionLog)
            .where(
                PredictionLog.deployment_id == d.id,
                PredictionLog.status == "ok",
                PredictionLog.source.is_(None),
            )
        )
        or 0
    )
    return {
        "total": total,
        "last_received_at": _iso(last),
        "logged_calls": logged,
        "recent_windows": [
            {
                "window_start": _iso(w.window_start),
                "n_rows": w.n_rows,
                "n_labelled": w.n_labelled,
                "label_coverage": (w.metrics or {}).get("label_coverage"),
                "perf_status": w.perf_status,
            }
            for w in recent
        ],
        "id_format": "<request_id>:<row index>",
    }


# ───────────────────────────────────────────────────────────── explanations


@xrouter.get(
    "/deployments/{deployment_id}/explanations", summary="Sampled explanations of production rows"
)
def list_explanations(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(50, ge=1, le=500),
) -> dict[str, Any]:
    """The newest stored explanations (``explain_sample_rate`` in the monitoring settings) and the
    mean absolute contribution per input over them."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(PredictionExplanation)
        .where(PredictionExplanation.deployment_id == d.id)
        .order_by(PredictionExplanation.created_at.desc())
        .limit(limit)
    ).all()
    acc: dict[str, float] = {}
    for r in rows:
        for f, v in (r.contributions or {}).items():
            if isinstance(v, (int, float)):
                acc[f] = acc.get(f, 0.0) + abs(float(v))
    n = len(rows) or 1
    return {
        "items": [
            {
                "id": r.id,
                "prediction_id": r.prediction_id,
                "method": r.method,
                "class": r.explained_class,
                "base_value": r.base_value,
                "value": r.value,
                "contributions": r.contributions or {},
                "created_at": _iso(r.created_at),
            }
            for r in rows
        ],
        "mean_abs": [
            {"feature": f, "mean_abs": v / n} for f, v in sorted(acc.items(), key=lambda kv: -kv[1])
        ],
    }


@xrouter.post("/deployments/{deployment_id}/explain", summary="Explain rows with a deployed model")
async def explain_rows(
    deployment_id: str,
    payload: dict,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Body ``{"rows": [...], "class"?: c, "method"?: "auto"|"kernel"|"permutation"|"tree", "top"?: n}``.
    At most ``explain_max_rows`` rows; nothing is logged; counts against the daily explained rows."""
    from pycaret_server.billing.account_limits import require_explained_rows
    from pycaret_server.rai.service import deployment_model_data
    from pycaret_server.xai import service as XS
    from pycaret_server.xai.shapley import ExplainError

    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    _key_check(request, db, d.workspace_id)
    _explain_limit(request, user)
    rows = payload.get("rows")
    s = get_settings()
    if not isinstance(rows, list) or not rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "explain_rows_required",
            "send a non-empty rows list",
            max=s.explain_max_rows,
        )
    if len(rows) > s.explain_max_rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "explain_too_many_rows",
            f"at most {s.explain_max_rows} rows per call",
            max=s.explain_max_rows,
        )
    cls = payload.get("class")
    method = payload.get("method") or "auto"
    top = payload.get("top")
    top = (
        int(top) if isinstance(top, int) and not isinstance(top, bool) and 1 <= top <= 200 else None
    )

    def work() -> dict[str, Any]:
        md = deployment_model_data(db, d)
        from pycaret_server.whatif.engine import coerce_row

        coerced = [
            coerce_row(md.ctx, {k: v for k, v in r.items() if k in md.ctx.profiles})
            if isinstance(r, dict)
            else None
            for r in rows
        ]
        if any(r is None for r in coerced):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "explain_rows_required",
                "every row must be an object",
                max=s.explain_max_rows,
            )
        require_explained_rows(db, d.workspace_id, len(coerced))
        db.commit()
        try:
            items = XS.explain_dicts(
                md, coerced, cls=str(cls) if cls is not None else None, method=method, top=top
            )
        except ExplainError as exc:
            raise XS.as_api_error(exc) from exc
        return {"explanations": XS.public(items), "features": md.features, "task": md.task}

    return await run_in_threadpool(work)


def _explain_limit(request: Request, user: Any) -> None:
    from pycaret_server import demo

    s = get_settings()
    limit = s.rate_limit_explain_demo if demo.is_demo(user) else s.rate_limit_explain
    enforce_limit(request, "explain", str(user.id), limit, 60)
