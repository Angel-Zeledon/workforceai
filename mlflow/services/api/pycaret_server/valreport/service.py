"""Validation report records: create, edit, run, finalize, serialise; monitoring reports.

A draft can be changed and re-run; a final report never changes again. Its
``content_sha256`` covers everything the report says, so a reader (or an
auditor holding the JSON export) can check that nothing was edited after it
was signed off.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, Pipeline, Run, Trial, User, ValidationReport
from pycaret_server.errors import ApiError
from pycaret_server.valreport import compute as C
from pycaret_server.valreport import thresholds as T

_log = logging.getLogger(__name__)

TEXT_KEYS = ("scope", "purpose", "methodology_notes", "limitations", "assumptions", "conclusion")
MAX_TEXT = 8000
MAX_TITLE = 200
EXPORT_FORMAT = "mymlflow.validation-report"
EXPORT_FORMAT_VERSION = 1

DISCLAIMER = {
    "en": (
        "This report helps you produce the evidence your regulator or auditor asks for. Its numbers "
        "are computed by the platform from the stored model and data; the texts and the conclusion "
        "are the validator's. It is not a certification or legal advice."
    ),
    "es": (
        "Este informe te ayuda a reunir la evidencia que pide tu regulador o auditor. Sus cifras las "
        "calcula la plataforma con el modelo y los datos guardados; los textos y la conclusión son "
        "del validador. No es una certificación ni asesoramiento jurídico."
    ),
}


def _iso(v: datetime | None) -> str | None:
    """UTC ISO text whatever the database hands back (naive on SQLite, local zone on Postgres)."""
    if v is None:
        return None
    return (v if v.tzinfo else v.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def _plain(value: Any) -> Any:
    """JSON-native copy (numpy scalars become numbers), so the stored hash reads back the same."""

    import math

    def default(o: Any) -> Any:
        if hasattr(o, "item"):
            return o.item()
        return str(o)

    def finite(v: Any) -> Any:  # NaN / inf are not JSON (Postgres refuses them): null
        if isinstance(v, float) and not math.isfinite(v):
            return None
        if isinstance(v, dict):
            return {k: finite(x) for k, x in v.items()}
        if isinstance(v, list):
            return [finite(x) for x in v]
        return v

    return finite(json.loads(json.dumps(value, default=default)))


def _name(db: Session, user_id: str | None) -> str | None:
    if not user_id:
        return None
    u = db.get(User, user_id)
    return ((u.display_name or "").strip() or "user") if u is not None else None


def _hashed_content(r: ValidationReport) -> dict[str, Any]:
    return {
        "id": r.id,
        "kind": r.kind,
        "version": r.version,
        "title": r.title,
        "workspace_id": r.workspace_id,
        "run_id": r.run_id,
        "trial_id": r.trial_id,
        "deployment_id": r.deployment_id,
        "pipeline_id": r.pipeline_id,
        "artifact_sha256": r.artifact_sha256,
        "texts": r.texts or {},
        "config": r.config or {},
        "results": r.results or {},
        "overall": r.overall,
        "computed_at": _iso(r.computed_at),
        "finalized_at": _iso(r.finalized_at),
        "finalized_by": r.finalized_by,
    }


def content_hash(r: ValidationReport) -> str:
    """sha256 of the canonical JSON of everything the report says."""
    blob = json.dumps(_hashed_content(r), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def serialise(db: Session, r: ValidationReport, *, full: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": r.id,
        "kind": r.kind,
        "status": r.status,
        "version": r.version,
        "title": r.title,
        "workspace_id": r.workspace_id,
        "run_id": r.run_id,
        "trial_id": r.trial_id,
        "deployment_id": r.deployment_id,
        "pipeline_id": r.pipeline_id,
        "artifact_sha256": r.artifact_sha256,
        "overall": r.overall,
        "computed_at": _iso(r.computed_at),
        "created_at": _iso(r.created_at),
        "created_by": _name(db, r.created_by),
        "finalized_at": _iso(r.finalized_at),
        "finalized_by": _name(db, r.finalized_by),
        "content_sha256": r.content_sha256,
    }
    if r.status == "final" and r.content_sha256:
        out["integrity_ok"] = content_hash(r) == r.content_sha256
    else:
        out["integrity_ok"] = None
    if full:
        out["texts"] = {k: (r.texts or {}).get(k) for k in TEXT_KEYS}
        out["config"] = r.config or {}
        out["results"] = r.results
        if r.status != "final":
            from pycaret_server.valreport import jobs as J

            out["job"] = J.for_report(db, r)
    else:
        tests = (r.results or {}).get("tests") or []
        out["lights"] = {
            light: sum(1 for t in tests if t.get("light") == light)
            for light in (T.GREEN, T.AMBER, T.RED, T.GREY)
        }
    return out


def export_document(db: Session, r: ValidationReport, lang: str) -> dict[str, Any]:
    """The JSON export: the full record, the disclaimer and how to check its hash."""
    return {
        "format": EXPORT_FORMAT,
        "format_version": EXPORT_FORMAT_VERSION,
        "lang": lang,
        "disclaimer": DISCLAIMER[lang],
        "report": serialise(db, r),
        "integrity": {
            "algorithm": "sha256",
            "covers": sorted(_hashed_content(r)),
            "content_sha256": r.content_sha256,
            "note": "sha256 of the JSON of these fields with sorted keys and no spaces",
        },
    }


def _next_version(db: Session, kind: str, *, trial_id: str | None, deployment_id: str | None) -> int:
    q = select(func.max(ValidationReport.version)).where(ValidationReport.kind == kind)
    if kind == "validation":
        q = q.where(ValidationReport.trial_id == trial_id)
    else:
        q = q.where(ValidationReport.deployment_id == deployment_id)
    return int(db.scalar(q) or 0) + 1


def immutable() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "valreport_final_immutable",
        "a final report cannot be changed; start a new version from it",
    )


def clean_texts(texts: dict[str, Any] | None) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for key, value in (texts or {}).items():
        if key not in TEXT_KEYS:
            continue
        if value is not None and len(str(value)) > MAX_TEXT:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "valreport_text_too_long",
                f"{key} is too long (up to {MAX_TEXT} characters)",
                field=key,
                limit=MAX_TEXT,
            )
        out[key] = (str(value).strip() or None) if value is not None else None
    return out


def create_validation(
    db: Session,
    user_id: str | None,
    run: Run,
    trial: Trial,
    *,
    deployment: Deployment | None = None,
    title: str | None = None,
    source: ValidationReport | None = None,
) -> ValidationReport:
    """A new draft for ``trial``; texts and settings copied from ``source`` when given."""
    pipe = db.get(Pipeline, deployment.pipeline_id) if deployment is not None and deployment.pipeline_id else None
    r = ValidationReport(
        workspace_id=trial.workspace_id,
        kind="validation",
        status="draft",
        version=_next_version(db, "validation", trial_id=trial.id, deployment_id=None),
        title=(title or (source.title if source is not None else None) or None),
        run_id=run.id,
        trial_id=trial.id,
        deployment_id=deployment.id if deployment is not None else (source.deployment_id if source else None),
        pipeline_id=pipe.id if pipe is not None else (source.pipeline_id if source else None),
        artifact_sha256=C.artifact_hash(trial, pipe),
        texts=dict(source.texts or {}) if source is not None else {},
        config=dict(source.config or {}) if source is not None else {},
        created_by=user_id,
    )
    db.add(r)
    db.commit()
    return r


def finalize(db: Session, r: ValidationReport, user_id: str | None) -> ValidationReport:
    if r.status == "final":
        raise immutable()
    if not r.results:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "valreport_not_run",
            "run the tests before finalizing the report",
        )
    if not (r.texts or {}).get("conclusion"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "valreport_conclusion_required",
            "write the validator's conclusion before finalizing",
        )
    r.status = "final"
    r.finalized_at = datetime.now(UTC)
    r.finalized_by = user_id
    r.content_sha256 = content_hash(r)
    db.commit()
    return r


Step = Callable[[str], None]


def _no_step(_phase: str) -> None:
    return None


def run_validation(
    db: Session, r: ValidationReport, lang: str = "en", step: Step | None = None
) -> ValidationReport:
    """Compute every test of a draft from its trial (and out-of-time source) and store it.

    ``step(phase)`` is called before each phase (``loading``, ``out_of_time``, ``tests``,
    ``saving``); the background job uses it for progress and raises there to cancel.
    """
    tick = step or _no_step
    if r.status == "final":
        raise immutable()
    run = db.get(Run, r.run_id) if r.run_id else None
    trial = db.get(Trial, r.trial_id) if r.trial_id else None
    if run is None or trial is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_model_gone", "the model of this report no longer exists")
    cfg = dict(r.config or {})
    dep = db.get(Deployment, r.deployment_id) if r.deployment_id else None
    tick("loading")
    ctx = C.load_context(
        db,
        run,
        trial,
        positive_class=cfg.get("positive_class"),
        deployment=dep,
        date_column=cfg.get("date_column"),
    )
    ctx.artifact_sha256 = r.artifact_sha256
    oot = info = None
    tick("out_of_time")
    if cfg.get("oot_data_source_id"):
        oot, info = C.labelled_source(
            db, ctx, cfg["oot_data_source_id"], r.workspace_id, target=cfg.get("oot_target_column")
        )
    tick("tests")
    results = _plain(C.validation_results(db, ctx, cfg, oot=oot, oot_info=info, lang=lang))
    tick("saving")
    db.refresh(r)
    if r.status == "final":
        raise immutable()
    r.results = results
    r.overall = results["overall"]
    r.computed_at = datetime.now(UTC)
    db.commit()
    return r


# ------------------------------------------------------------------ monitoring

MONITOR_KIND = "validation_monitor"
CADENCES = {"monthly": ("0 6 1 * *", 30), "quarterly": ("0 6 1 1,4,7,10 *", 91)}
DEFAULT_LOOKBACK_DAYS = 365


def monitor_job(db: Session, deployment_id: str) -> Any:
    from pycaret_server.db import ScheduledJob

    return db.scalars(
        select(ScheduledJob).where(
            ScheduledJob.kind == MONITOR_KIND, ScheduledJob.target_id == deployment_id
        )
    ).first()


def monitor_settings(db: Session, d: Deployment) -> dict[str, Any]:
    job = monitor_job(db, d.id)
    spec = dict((job.spec if job else None) or {})
    return {
        "enabled": bool(job and job.enabled),
        "cadence": spec.get("cadence", "monthly"),
        "source": spec.get("source", "outcomes"),
        "data_source_id": spec.get("data_source_id"),
        "target_column": spec.get("target_column"),
        "decision_column": spec.get("decision_column"),
        "positive_class": spec.get("positive_class"),
        "lookback_days": int(spec.get("lookback_days") or DEFAULT_LOOKBACK_DAYS),
        "notify": bool(spec.get("notify", True)),
        "thresholds": spec.get("thresholds") or {},
        "last_run_at": _iso(job.last_run_at) if job else None,
        "last_status": job.last_status if job else None,
        "schedule_id": job.id if job else None,
    }


def model_of(db: Session, d: Deployment) -> tuple[Run, Trial]:
    """The run and trial behind what the deployment serves now."""
    from pycaret_server.compliance.card import _find_trial

    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    trial = _find_trial(db, d, pipe)
    run = db.get(Run, trial.run_id) if trial is not None and trial.run_id else None
    if trial is None or run is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "valreport_model_gone",
            "the model of this report no longer exists",
        )
    return run, trial


def check_monitor_spec(spec: dict[str, Any]) -> None:
    """422 ``valreport_source_required`` when a data-source monitor names no source."""
    if (spec.get("source") or "outcomes") == "data_source" and not spec.get("data_source_id"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "valreport_source_required",
            "choose the labelled data source to monitor with",
        )


def run_monitoring(
    db: Session,
    d: Deployment,
    user_id: str | None,
    spec: dict[str, Any],
    lang: str = "en",
    step: Step | None = None,
) -> ValidationReport:
    """Compute a monitoring report for the deployment now and store it as a final version.

    ``step(phase)`` as in :func:`run_validation` (``loading``, ``live``, ``tests``, ``saving``).
    """
    tick = step or _no_step
    check_monitor_spec(spec)
    tick("loading")
    run, trial = model_of(db, d)
    ctx = C.load_context(db, run, trial, positive_class=spec.get("positive_class"), deployment=d)
    period = CADENCES.get(spec.get("cadence") or "monthly", CADENCES["monthly"])[1]
    tick("live")
    if (spec.get("source") or "outcomes") == "data_source":
        live = C.live_from_source(
            db,
            ctx,
            d,
            data_source_id=spec["data_source_id"],
            target_column=spec.get("target_column"),
            decision_column=spec.get("decision_column"),
        )
    else:
        from pycaret_server.action_monitor import DEFAULT_WINDOW_DAYS

        live = C.live_from_outcomes(
            db,
            ctx,
            d,
            period_days=period,
            lookback_days=int(spec.get("lookback_days") or DEFAULT_LOOKBACK_DAYS),
            window_days=DEFAULT_WINDOW_DAYS,
        )
    pipe = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    ctx.artifact_sha256 = C.artifact_hash(trial, pipe)
    config = {
        k: spec.get(k)
        for k in ("cadence", "source", "data_source_id", "target_column", "decision_column", "positive_class", "lookback_days")
        if spec.get(k) is not None
    }
    config["thresholds"] = spec.get("thresholds") or {}
    tick("tests")
    results = _plain(C.monitoring_results(ctx, live, config, lang))
    tick("saving")
    now = datetime.now(UTC)
    r = ValidationReport(
        workspace_id=d.workspace_id,
        kind="monitoring",
        status="final",
        version=_next_version(db, "monitoring", trial_id=None, deployment_id=d.id),
        title=None,
        run_id=run.id,
        trial_id=trial.id,
        deployment_id=d.id,
        pipeline_id=pipe.id if pipe is not None else None,
        artifact_sha256=ctx.artifact_sha256,
        texts={},
        config=config,
        results=results,
        overall=results["overall"],
        computed_at=now,
        created_by=user_id,
        finalized_at=now,
        finalized_by=None,
    )
    db.add(r)
    db.flush()
    r.content_sha256 = content_hash(r)
    db.commit()
    if spec.get("notify", True) and r.overall in (T.AMBER, T.RED):
        notify(db, r, d)
    return r


def notify(db: Session, r: ValidationReport, d: Deployment) -> dict[str, str]:
    """``validation.monitoring`` webhook + email to the deployment owner (best effort)."""
    from pycaret_server import notifications

    tests = (r.results or {}).get("tests") or []
    payload = {
        "workspace_id": r.workspace_id,
        "deployment_id": d.id,
        "endpoint_slug": d.endpoint_slug,
        "report_id": r.id,
        "version": r.version,
        "overall": r.overall,
        "tests": [
            {"key": t.get("key"), "light": t.get("light"), "value": t.get("value")}
            for t in tests
            if t.get("light") in (T.AMBER, T.RED)
        ],
    }
    try:
        return notifications.notify_validation_monitoring(db, payload)
    except Exception:  # noqa: BLE001 - a notification never breaks the report
        _log.exception("validation monitoring notification failed for %s", r.id)
        return {}


def run_scheduled(job_id: str) -> None:
    """Scheduler handler of ``validation_monitor`` jobs (target = deployment id)."""
    from pycaret_server.db import ScheduledJob, get_session

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        d = s.get(Deployment, (job.target_id or "").strip())
        try:
            if d is None:
                raise RuntimeError("deployment not found")
            r = run_monitoring(s, d, job.created_by, dict(job.spec or {}))
            job.last_status = "ok"
            job.last_error = None
            _log.info("validation monitoring report %s (%s) for %s", r.id, r.overall, d.id)
        except Exception as exc:  # noqa: BLE001
            _log.exception("validation_monitor job %s failed", job_id)
            s.rollback()
            job = s.get(ScheduledJob, job_id)
            if job is None:
                return
            job.last_status = "error"
            code = getattr(exc, "code", None)
            job.last_error = f"{type(exc).__name__}: {code or exc}"[:500]
        job.last_run_at = datetime.now(UTC)
        s.commit()
