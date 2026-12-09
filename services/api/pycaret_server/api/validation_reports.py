"""Model validation reports and ongoing-monitoring reports.

  GET    /runs/{run_id}/trials/{trial_id}/validation-reports   versions + what can be configured
  POST   /runs/{run_id}/trials/{trial_id}/validation-reports   new draft (editor)
  GET    /deployments/{deployment_id}/validation-reports       reports of the served model + monitoring
  POST   /deployments/{deployment_id}/validation-reports       new draft for the served model (editor)
  GET    /validation-reports/{report_id}                       one report
  PATCH  /validation-reports/{report_id}                       texts and settings of a draft (editor)
  DELETE /validation-reports/{report_id}                       delete a draft (editor)
  POST   /validation-reports/{report_id}/run                   queue the tests of a draft (editor) -> job
  GET    /validation-report-jobs/{job_id}                      status / progress / error of a computation
  POST   /validation-report-jobs/{job_id}/cancel               stop a computation
  POST   /validation-reports/{report_id}/finalize              freeze a draft (editor)
  GET    /validation-reports/{report_id}/report.pdf            the report as a PDF
  GET    /validation-reports/{report_id}/report.json           the report as JSON (with its hash)
  GET    /deployments/{deployment_id}/validation-monitoring    monitoring schedule settings
  PUT    /deployments/{deployment_id}/validation-monitoring    set the schedule (workspace admin)
  POST   /deployments/{deployment_id}/validation-monitoring/run  queue a monitoring report now (admin) -> job

Every number is computed by the server from the exact model file; the texts
are the validator's. Evidence for a model risk review, not a certification.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    AuditLog,
    DataSource,
    Deployment,
    Job,
    Run,
    ScheduledJob,
    Trial,
    ValidationReport,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.valreport import compute as C
from pycaret_server.valreport import jobs as J
from pycaret_server.valreport import service as S
from pycaret_server.valreport import thresholds as T

router = APIRouter(tags=["validation"])

MAX_PDF_BYTES = 4_000_000
MAX_LISTED = 100
Lang = Annotated[str, Query(pattern="^(es|en)$", description="Language of the texts: `en` or `es`.")]


class ReportTexts(BaseModel):
    """The validator's own words. Omitted fields stay as they are; an empty string clears one."""

    scope: str | None = Field(None, description="What the validation covers (portfolio, product, period).")
    purpose: str | None = Field(None, description="What the model is used for and by whom.")
    methodology_notes: str | None = Field(None, description="Anything to add about how the model was built.")
    limitations: str | None = Field(None, description="Known limits of the model or of the validation.")
    assumptions: str | None = Field(None, description="Assumptions the conclusions rest on.")
    conclusion: str | None = Field(None, description="The validator's conclusion (needed to finalize).")


class ReportConfig(BaseModel):
    """How the tests run. Omitted fields stay as they are; null clears one."""

    positive_class: str | None = Field(
        None, max_length=200, description="The class the score is the probability of (e.g. the default / fraud class)."
    )
    oot_data_source_id: str | None = Field(
        None, max_length=36, description="A labelled data source of the same workspace used as out-of-time sample."
    )
    oot_target_column: str | None = Field(
        None, max_length=200, description="Its outcome column when it is not named like the model's target."
    )
    segment_columns: list[Annotated[str, Field(max_length=200)]] | None = Field(
        None, max_length=C.MAX_SEGMENT_COLUMNS, description="Up to five columns to measure performance by group."
    )
    date_column: str | None = Field(None, max_length=200, description="Column that dates each row (for the period).")
    thresholds: dict[str, dict[str, float]] | None = Field(
        None,
        description="Per test `{green, amber}` limits replacing the defaults (see `options.thresholds`).",
    )


class ReportCreate(BaseModel):
    title: str | None = Field(None, max_length=S.MAX_TITLE, description="A short name for the report.")
    from_report_id: str | None = Field(
        None, max_length=36, description="Start from the texts and settings of this report (a new version)."
    )


class ReportPatch(BaseModel):
    title: str | None = Field(None, max_length=S.MAX_TITLE)
    texts: ReportTexts | None = None
    config: ReportConfig | None = None


class MonitoringSettings(BaseModel):
    enabled: bool = Field(True, description="Run on the schedule.")
    cadence: Literal["monthly", "quarterly"] = Field("monthly", description="On the 1st of each month or quarter, 06:00 UTC.")
    source: Literal["outcomes", "data_source"] = Field(
        "outcomes",
        description="`outcomes`: what batch / scheduled runs scored and the real outcomes sent later by id. "
        "`data_source`: a labelled data source scored with the deployed model.",
    )
    data_source_id: str | None = Field(None, max_length=36)
    target_column: str | None = Field(None, max_length=200, description="Outcome column of the data source.")
    decision_column: str | None = Field(
        None, max_length=200, description="Column with the person's final decision (yes/no), for the override rate."
    )
    positive_class: str | None = Field(None, max_length=200)
    lookback_days: int = Field(S.DEFAULT_LOOKBACK_DAYS, ge=30, le=1095, description="How far back outcomes count.")
    notify: bool = Field(True, description="Webhook + email to the owner when the report is amber or red.")
    thresholds: dict[str, dict[str, float]] | None = None


# ------------------------------------------------------------------ helpers


def _limit(request: Request, user: Any, *, export: bool = False) -> None:
    s = get_settings()
    if export:
        enforce_limit(
            request,
            "valreport-export",
            str(getattr(user, "id", "anon")),
            s.rate_limit_valreport_export,
            s.rate_limit_valreport_export_window_seconds,
        )
    else:
        enforce_limit(
            request,
            "valreport",
            str(getattr(user, "id", "anon")),
            s.rate_limit_valreport,
            s.rate_limit_valreport_window_seconds,
        )


def _deployment(db: Session, deployment_id: str) -> Deployment:
    d = db.get(Deployment, deployment_id)
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d


def _report(db: Session, user: Any, report_id: str, role: str) -> ValidationReport:
    """The report, if the caller may read (``viewer``) or change (``editor``) it."""
    from pycaret_server.api.runs import _trial_access

    r = db.get(ValidationReport, report_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_not_found", "validation report not found")
    if r.run_id and r.trial_id and db.get(Trial, r.trial_id) is not None:
        _trial_access(r.run_id, r.trial_id, user, db, role)
    elif role == "viewer":
        _require_access(user, db, r.workspace_id)
    else:
        require_workspace_writer(user, db, r.workspace_id)
    return r


def _audit(db: Session, user: Any, r: ValidationReport, request: Request, fmt: str, lang: str) -> None:
    client = request.client.host if request.client else None
    db.add(
        AuditLog(
            workspace_id=r.workspace_id,
            user_id=str(getattr(user, "id", "")) or None,
            action="validation_report.export",
            method=request.method[:8],
            path=request.url.path[:512],
            target_type="validation_report",
            target_id=r.id,
            status_code=200,
            payload={"format": fmt, "lang": lang, "version": r.version, "status": r.status},
            ip_address=client[:64] if client else None,
            user_agent=(request.headers.get("user-agent") or "")[:256] or None,
            created_at=datetime.now(UTC),
        )
    )
    db.commit()


def _data_sources(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(DataSource)
        .where(DataSource.workspace_id == workspace_id)
        .order_by(DataSource.created_at.desc())
        .limit(200)
    ).all()
    return [{"id": d.id, "name": d.name, "kind": d.kind} for d in rows]


def _options(db: Session, run: Run, trial: Trial, deployment: Deployment | None = None) -> dict[str, Any]:
    """What the validator can choose: classes, segment columns, data sources, default limits."""
    out: dict[str, Any] = {
        "supported": True,
        "reason": None,
        "thresholds": T.merged(None),
        "tests": {"classification": list(T.CLASSIFICATION_TESTS), "regression": list(T.REGRESSION_TESTS)},
        "max_segment_columns": C.MAX_SEGMENT_COLUMNS,
        "max_text": S.MAX_TEXT,
        "data_sources": _data_sources(db, trial.workspace_id),
    }
    try:
        ctx = C.load_context(db, run, trial, deployment=deployment)
    except ApiError as exc:
        out.update({"supported": False, "reason": exc.code, "reason_params": exc.params})
        return out
    df = ctx.df
    columns = []
    for c in df.columns:
        if c == ctx.target:
            continue
        s = df[c]
        n = int(s.nunique(dropna=True))
        if n < 2:
            continue
        columns.append(
            {"column": str(c), "kind": "numeric" if C.M.is_numeric(s) else "categorical", "n_unique": n, "is_input": str(c) in ctx.inputs}
        )
    out.update(
        {
            "task": ctx.task,
            "target": ctx.target,
            "classes": ctx.classes or None,
            "default_positive_class": ctx.positive,
            "decision_threshold": ctx.threshold,
            "date_column": ctx.date_column,
            "columns": columns[:300],
            "rows": int(len(df)),
        }
    )
    return out


def _list(db: Session, *conds: Any) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ValidationReport)
        .where(or_(*conds))
        .order_by(ValidationReport.created_at.desc())
        .limit(MAX_LISTED)
    ).all()
    return [S.serialise(db, r, full=False) for r in rows]


def _can_write(user: Any, db: Session, workspace_id: str) -> tuple[bool, bool]:
    from pycaret_server.api.project_access import READ_ONLY_WORKSPACE_ROLES
    from pycaret_server.api.workspaces import ADMIN_ROLES

    m = _require_access(user, db, workspace_id)
    if m is None:
        return True, True
    return m.role not in READ_ONLY_WORKSPACE_ROLES, m.role in ADMIN_ROLES


# ------------------------------------------------------------------ trial


@router.get(
    "/runs/{run_id}/trials/{trial_id}/validation-reports",
    summary="List the validation reports of a model",
)
def list_trial_reports(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Every version (drafts and final ones, newest first) and the options a new report can use:
    classes and the default class acted on, columns for segments, data sources for an
    out-of-time sample and the default traffic-light limits of every test."""
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    can_write, _ = _can_write(user, db, trial.workspace_id)
    return {
        "items": _list(db, ValidationReport.trial_id == trial.id),
        "options": _options(db, run, trial),
        "can_write": can_write,
    }


@router.post(
    "/runs/{run_id}/trials/{trial_id}/validation-reports",
    summary="Start a validation report (draft)",
    status_code=status.HTTP_201_CREATED,
)
def create_trial_report(
    run_id: str,
    trial_id: str,
    payload: ReportCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """A new draft for this model, optionally copying the texts and settings of an earlier
    version (`from_report_id`). Needs editor access."""
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "editor", loads=True)
    source = _source(db, payload.from_report_id, trial.workspace_id)
    r = S.create_validation(db, str(user.id), run, trial, title=payload.title, source=source)
    return S.serialise(db, r)


def _source(db: Session, report_id: str | None, workspace_id: str) -> ValidationReport | None:
    if not report_id:
        return None
    src = db.get(ValidationReport, report_id)
    if src is None or src.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_not_found", "validation report not found")
    return src


# ------------------------------------------------------------------ deployment


@router.get(
    "/deployments/{deployment_id}/validation-reports",
    summary="List the validation and monitoring reports of a deployment",
)
def list_deployment_reports(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Reports of the model the deployment serves now (and earlier ones made from this
    deployment), the monitoring schedule and the options for a new report."""
    d = _deployment(db, deployment_id)
    can_write, can_admin = _can_write(user, db, d.workspace_id)
    out: dict[str, Any] = {
        "monitoring": S.monitor_settings(db, d),
        "can_write": can_write,
        "can_admin": can_admin,
        "model": None,
        "options": None,
    }
    conds: list[Any] = [ValidationReport.deployment_id == d.id]
    try:
        run, trial = S.model_of(db, d)
    except ApiError:
        run = trial = None
    if trial is not None and run is not None:
        conds.append(ValidationReport.trial_id == trial.id)
        out["model"] = {"run_id": run.id, "trial_id": trial.id, "name": trial.name or trial.model_id}
        out["options"] = _options(db, run, trial, d)
    out["items"] = _list(db, *conds)
    out["monitoring_job"] = _monitoring_job(db, d.id)
    return out


def _monitoring_job(db: Session, deployment_id: str) -> dict[str, Any] | None:
    """The "make a report now" job to show: in flight, or a failure newer than the last report."""
    job = J.latest_job(db, deployment_id)
    if job is None:
        return None
    out = J.serialise(job)
    if out["status"] in J.ACTIVE:
        return out
    if out["status"] == "failed":
        last = db.scalars(
            select(ValidationReport.created_at)
            .where(ValidationReport.deployment_id == deployment_id, ValidationReport.kind == "monitoring")
            .order_by(ValidationReport.created_at.desc())
            .limit(1)
        ).first()
        if last is None or (job.created_at is not None and J._aware(job.created_at) > J._aware(last)):  # noqa: SLF001
            return out
    return None


@router.post(
    "/deployments/{deployment_id}/validation-reports",
    summary="Start a validation report of the served model (draft)",
    status_code=status.HTTP_201_CREATED,
)
def create_deployment_report(
    deployment_id: str,
    payload: ReportCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """A new draft for the model this deployment serves now, tied to the deployment and its
    model file. Needs a writing workspace role."""
    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    run, trial = S.model_of(db, d)
    source = _source(db, payload.from_report_id, d.workspace_id)
    r = S.create_validation(db, str(user.id), run, trial, deployment=d, title=payload.title, source=source)
    return S.serialise(db, r)


# ------------------------------------------------------------------ one report


@router.get("/validation-reports/{report_id}", summary="Get a validation report")
def get_report(
    report_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The texts, settings, results (every test with its light and limits) and, for a final
    report, its content hash and whether the stored content still matches it."""
    return S.serialise(db, _report(db, user, report_id, "viewer"))


@router.patch("/validation-reports/{report_id}", summary="Edit a draft validation report")
def patch_report(
    report_id: str,
    payload: ReportPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Change the title, the validator's texts or the settings of a draft. A final report
    answers 409 `valreport_final_immutable`. Results are kept until the next run."""
    r = _report(db, user, report_id, "editor")
    if r.status == "final":
        raise S.immutable()
    if "title" in payload.model_fields_set:
        r.title = (payload.title or "").strip() or None
    if payload.texts is not None:
        texts = dict(r.texts or {})
        texts.update(S.clean_texts(payload.texts.model_dump(exclude_unset=True)))
        r.texts = texts
    if payload.config is not None:
        changes = payload.config.model_dump(exclude_unset=True)
        cfg = dict(r.config or {})
        if "thresholds" in changes:
            changes["thresholds"] = T.validate(changes["thresholds"])
        if changes.get("oot_data_source_id"):
            ds = db.get(DataSource, changes["oot_data_source_id"])
            if ds is None or ds.workspace_id != r.workspace_id:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "valreport_data_source_not_found", "data source not found"
                )
        if "segment_columns" in changes and changes["segment_columns"] is not None:
            changes["segment_columns"] = list(dict.fromkeys(c.strip() for c in changes["segment_columns"] if c.strip()))
        for key, value in changes.items():
            if value is None or value == "" or value == []:
                cfg.pop(key, None)
            else:
                cfg[key] = value
        r.config = cfg
    db.commit()
    return S.serialise(db, r)


@router.delete(
    "/validation-reports/{report_id}",
    summary="Delete a draft validation report",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_report(
    report_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Drafts only: a final report is part of the record and is never deleted."""
    r = _report(db, user, report_id, "editor")
    if r.status == "final":
        raise S.immutable()
    if active := J.active_job(db, r.id):
        raise J.already_running(active)
    db.delete(r)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/validation-reports/{report_id}/run",
    summary="Run the tests of a draft report",
    status_code=status.HTTP_202_ACCEPTED,
)
def run_report(
    report_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Queue the computation and return its job; poll `GET /validation-report-jobs/{job_id}`.
    The job scores the development, holdout and (if chosen) out-of-time samples with the model
    and computes every test: AUC / Gini, KS, PR-AUC, calibration by band, rank ordering,
    PSI / CSI, segments and sensitivity, each with a green / amber / red / grey light. Up to
    20 000 rows per sample. One computation per report at a time (409
    `valreport_already_running`); rate limited per user."""
    r = _report(db, user, report_id, "editor")
    if r.status == "final":
        raise S.immutable()
    if r.trial_id:
        from pycaret_server.agents.trust import require_server_loadable

        trial = db.get(Trial, r.trial_id)
        if trial is not None:
            require_server_loadable(trial)
    if active := J.active_job(db, r.id):
        raise J.already_running(active)
    _limit(request, user)
    job = J.start(
        db,
        "validation",
        r.id,
        {"report_id": r.id, "workspace_id": r.workspace_id, "lang": lang, "created_by": str(user.id)},
    )
    return J.serialise(job)


def _job(db: Session, user: Any, job_id: str, *, write: bool) -> Job:
    """The job, if the caller may read (or, with ``write``, cancel) its report or deployment."""
    job = db.get(Job, job_id)
    if job is None or job.kind != J.JOB_KIND:
        raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_job_not_found", "computation not found")
    p = job.payload or {}
    if p.get("mode") == "monitoring":
        d = db.get(Deployment, p.get("deployment_id"))
        if d is None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_job_not_found", "computation not found")
        if write:
            _require_admin(user, db, d.workspace_id)
        else:
            _require_access(user, db, d.workspace_id)
        return job
    try:
        _report(db, user, str(p.get("report_id") or ""), "editor" if write else "viewer")
    except ApiError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_job_not_found", "computation not found") from exc
        raise
    return job


@router.get("/validation-report-jobs/{job_id}", summary="Status of a validation report computation")
def get_job(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """`status` (queued, running, succeeded, failed, cancelled), `progress` (`phase`, `done`,
    `total`), the coded `error` of a failure and, when done, `result.report_id`."""
    return J.serialise(_job(db, user, job_id, write=False))


@router.post("/validation-report-jobs/{job_id}/cancel", summary="Cancel a validation report computation")
def cancel_job(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Stop a queued or running computation: nothing is written, the report keeps its previous
    results. A finished computation is returned unchanged."""
    return J.serialise(J.cancel(db, _job(db, user, job_id, write=True)))


@router.post("/validation-reports/{report_id}/finalize", summary="Finalize a validation report")
def finalize_report(
    report_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Freeze the draft: it records who finalized it and when, and a sha256 of its whole
    content. Needs results (`valreport_not_run`) and a conclusion
    (`valreport_conclusion_required`). Nothing changes a final report again."""
    r = _report(db, user, report_id, "editor")
    if active := J.active_job(db, r.id):
        raise J.already_running(active)
    return S.serialise(db, S.finalize(db, r, str(user.id)))


@router.get(
    "/validation-reports/{report_id}/report.pdf",
    summary="Validation report (PDF)",
    responses={200: {"content": {"application/pdf": {}}}},
)
def report_pdf(
    report_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> Response:
    """The report laid out as a validation document (drafts are marked as such). Rate limited."""
    from pycaret_server.valreport import pdf as P

    r = _report(db, user, report_id, "viewer")
    _limit(request, user, export=True)
    _audit(db, user, r, request, "pdf", lang)
    body = S.serialise(db, r)
    version, kind = r.version, r.kind
    db.close()
    data = P.build(body, lang, get_settings().app_name).render()
    if len(data) > MAX_PDF_BYTES:
        raise ApiError(413, "report_too_large", "the report is too large")
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{kind}_report_v{version}_{lang}.pdf"'},
    )


@router.get("/validation-reports/{report_id}/report.json", summary="Validation report (JSON)")
def report_json(
    report_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """The full record with the disclaimer and how its content hash is computed, for archiving
    or your own tools. Rate limited."""
    r = _report(db, user, report_id, "viewer")
    _limit(request, user, export=True)
    _audit(db, user, r, request, "json", lang)
    return S.export_document(db, r, lang)


# ------------------------------------------------------------------ monitoring


@router.get(
    "/deployments/{deployment_id}/validation-monitoring",
    summary="Monitoring report schedule of a deployment",
)
def get_monitoring(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Cadence, data source and limits of the scheduled monitoring report, and its last run."""
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return S.monitor_settings(db, d)


@router.put(
    "/deployments/{deployment_id}/validation-monitoring",
    summary="Schedule monitoring reports of a deployment",
)
def put_monitoring(
    deployment_id: str,
    payload: MonitoringSettings,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Create or update the monthly / quarterly monitoring report (workspace admin). Each run
    stores a final monitoring report version; amber or red ones notify the owner."""
    from pycaret_server.billing.account_limits import check_schedule
    from pycaret_server.scheduler import schedule_job, unschedule_job

    d = _deployment(db, deployment_id)
    _require_admin(user, db, d.workspace_id)
    if payload.source == "data_source":
        if not payload.data_source_id:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "valreport_source_required",
                "choose the labelled data source to monitor with",
            )
        ds = db.get(DataSource, payload.data_source_id)
        if ds is None or ds.workspace_id != d.workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "valreport_data_source_not_found", "data source not found")
    schedule = {"cron": S.CADENCES[payload.cadence][0]}
    check_schedule(db, d.workspace_id, schedule)
    spec = payload.model_dump(exclude={"enabled"})
    spec["thresholds"] = T.validate(payload.thresholds)
    job = S.monitor_job(db, d.id)
    if job is None:
        job = ScheduledJob(
            workspace_id=d.workspace_id,
            kind=S.MONITOR_KIND,
            target_id=d.id,
            schedule=schedule,
            spec=spec,
            enabled=payload.enabled,
            created_by=str(user.id),
        )
        db.add(job)
    else:
        job.schedule, job.spec, job.enabled = schedule, spec, payload.enabled
    db.commit()
    try:
        if job.enabled:
            schedule_job(job)
        else:
            unschedule_job(job.id)
    except Exception:  # noqa: BLE001 - the row is saved; the scheduler reloads it at start
        pass
    return S.monitor_settings(db, d)


@router.post(
    "/deployments/{deployment_id}/validation-monitoring/run",
    summary="Make a monitoring report now",
    status_code=status.HTTP_202_ACCEPTED,
)
def run_monitoring(
    deployment_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Lang = "en",
) -> dict[str, Any]:
    """Queue a monitoring report with the saved settings (or the defaults: real outcomes by
    id, monthly window); it is stored as a final version. Returns the job; poll
    `GET /validation-report-jobs/{job_id}`. Workspace admin; one at a time per deployment;
    rate limited."""
    d = _deployment(db, deployment_id)
    _require_admin(user, db, d.workspace_id)
    sched = S.monitor_job(db, d.id)
    spec = dict((sched.spec if sched else None) or {})
    S.check_monitor_spec(spec)
    S.model_of(db, d)
    if active := J.active_job(db, d.id):
        raise J.already_running(active)
    _limit(request, user)
    job = J.start(
        db,
        "monitoring",
        d.id,
        {
            "deployment_id": d.id,
            "workspace_id": d.workspace_id,
            "spec": spec,
            "lang": lang,
            "created_by": str(user.id),
        },
    )
    return J.serialise(job)
