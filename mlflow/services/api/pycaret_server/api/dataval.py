"""Data validation, dataset versions and lineage.

Validation suites (rules a data source's data must satisfy):
  GET    /validation/rule-types
  GET    /data-sources/{id}/validation/suites           POST same path (writer)
  POST   /data-sources/{id}/validation/suggest          propose rules from today's data
  GET    /validation/suites/{id}                        PUT, DELETE same path (writer)
  POST   /validation/suites/{id}/run                    run now (writer)
  GET    /validation/suites/{id}/runs                   history
  PUT    /validation/suites/{id}/schedule               hourly / daily / weekly / off (writer)
  GET    /validation/runs/{id}
  GET    /workspaces/{ws}/validation/summary            latest status per suite + caps in use
  POST   /data-sources/{id}/validation/import           suite from a Great Expectations / pandera file (writer)
  GET    /validation/suites/{id}/quarantine             rows set aside by the suite (filter by status)
  POST   /validation/suites/{id}/quarantine/resolve     release or discard rows (writer)
  POST   /validation/suites/{id}/clean-copy             new data source without the bad rows (writer)
Dataset versions (immutable, with parent):
  GET    /data-sources/{id}/versions
  GET    /data-sources/{id}/versions/diff?from=&to=&key=
  GET    /data-sources/{id}/versions/{dataset_id}
Lineage:
  GET    /workspaces/{ws}/lineage/graph?node_kind=&node_id=&direction=&depth=
  GET    /workspaces/{ws}/lineage/impact?node_kind=&node_id=

Viewers read everything; a workspace writer edits suites and runs them. Demo accounts cannot write.
A suite runs by itself when new data arrives (ingest, refresh), before a training run, before
batch or scheduled scoring, and on its own schedule; each stage has a policy: off, warn or block.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import data_refresh
from pycaret_server.api.data_refresh import AutoRefreshBody, next_run_at, schedule_for
from pycaret_server.api.data_sources import _require_profile_access
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import check_schedule
from pycaret_server.config import get_settings
from pycaret_server.dataval import frames, importers, lineage, quarantine, rules, service, versions
from pycaret_server.dataval.models import DataSuite, DataSuiteRun, QuarantinedRow
from pycaret_server.db import Dataset, DataSource, ScheduledJob, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.scheduler import schedule_job, unschedule_job

router = APIRouter()
validation_router = APIRouter(tags=["data-validation"])
versions_router = APIRouter(tags=["data-versions"])
lineage_router = APIRouter(tags=["lineage-graph"])

HISTORY_LIMIT = 50


# ------------------------------------------------------------------ schemas


class SuiteWrite(BaseModel):
    name: str = Field(min_length=1, max_length=service.MAX_NAME)
    description: str | None = Field(default=None, max_length=500)
    rules: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=rules.MAX_RULES,
        description="Rules: `{type, severity: warn|fail, ...params}`. See GET /validation/rule-types.",
    )
    policy: dict[str, str] | None = Field(
        default=None,
        description="Per stage (`ingest`, `refresh`, `train`, `batch_score`, `schedule`): `off`, `warn` or `block`. Default `warn`.",
    )
    reference_dataset_id: str | None = Field(
        default=None, description="Version that `distribution` rules compare with (default: the previous version)."
    )
    enabled: bool = True
    quarantine_enabled: bool = Field(
        default=False,
        description="Keep the rows that break a `fail` row-level rule (with the reasons) instead of only counting them.",
    )


class SuitePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=service.MAX_NAME)
    description: str | None = Field(default=None, max_length=500)
    rules: list[dict[str, Any]] | None = Field(default=None, max_length=rules.MAX_RULES)
    policy: dict[str, str] | None = None
    reference_dataset_id: str | None = None
    enabled: bool | None = None
    quarantine_enabled: bool | None = None


class ImportBody(BaseModel):
    content: str = Field(
        min_length=2,
        max_length=importers.MAX_DOCUMENT_CHARS,
        description="The text of a Great Expectations expectation suite (JSON) or a pandera schema (YAML or JSON).",
    )
    format: Literal["auto", "great_expectations", "pandera"] = "auto"
    create: bool = Field(default=False, description="Save the converted rules as a new suite (otherwise a preview).")
    name: str | None = Field(default=None, max_length=service.MAX_NAME, description="Suite name when `create` is set.")
    policy: dict[str, str] | None = None
    quarantine_enabled: bool = False


class ResolveBody(BaseModel):
    status: Literal["released", "discarded"]
    ids: list[str] | None = Field(default=None, max_length=1000, description="Rows to resolve (default: every open row).")


class CleanCopyBody(BaseModel):
    dataset_id: str | None = Field(default=None, description="Version to copy (default: the active data).")
    name: str | None = Field(default=None, max_length=service.MAX_NAME)


class RunBody(BaseModel):
    dataset_id: str | None = Field(default=None, description="Version to check (default: the active data).")


class ScheduleBody(BaseModel):
    frequency: Literal["hourly", "daily", "weekly", "off"]
    hour: int | None = Field(default=None, ge=0, le=23)
    weekday: int | None = Field(default=None, ge=0, le=6)


# ------------------------------------------------------------------ helpers


def _source(db: Session, data_source_id: str) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds


def _suite(db: Session, suite_id: str) -> DataSuite:
    s = db.get(DataSuite, suite_id)
    if s is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "validation_suite_not_found", "validation suite not found")
    return s


def _check_rules(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        return rules.normalize_rules(raw)
    except rules.RuleInvalid as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "validation_rule_invalid",
            f"A rule is not valid: {str(exc)[:200]}",
            reason=str(exc)[:200],
        ) from exc


def _check_policy(raw: dict[str, str] | None) -> dict[str, str]:
    try:
        return service.normalize_policy(raw)
    except rules.RuleInvalid as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "validation_policy_invalid",
            f"The stage policy is not valid: {str(exc)[:200]}",
            reason=str(exc)[:200],
        ) from exc


def _own_version(db: Session, ds: DataSource, dataset_id: str | None) -> Dataset | None:
    if not dataset_id:
        return None
    v = db.get(Dataset, dataset_id)
    if v is None or v.data_source_id != ds.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "dataset_version_not_found", "version not found")
    return v


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def run_read(r: DataSuiteRun, *, full: bool = True) -> dict[str, Any]:
    out = {
        "id": r.id,
        "suite_id": r.suite_id,
        "data_source_id": r.data_source_id,
        "dataset_id": r.dataset_id,
        "stage": r.stage,
        "status": r.status,
        "passed": r.passed,
        "warned": r.warned,
        "failed": r.failed,
        "rows_checked": r.rows_checked,
        "sampled": r.sampled,
        "blocked": r.blocked,
        "quarantined": r.quarantined or 0,
        "error": r.error,
        "duration_ms": r.duration_ms,
        "created_at": _iso(r.created_at),
    }
    if full:
        out["results"] = r.results or []
    return out


def _schedule_job(db: Session, suite: DataSuite) -> ScheduledJob | None:
    return db.scalar(
        select(ScheduledJob).where(ScheduledJob.kind == "data_validation", ScheduledJob.target_id == suite.id)
    )


def suite_read(db: Session, s: DataSuite) -> dict[str, Any]:
    last = db.scalars(
        select(DataSuiteRun).where(DataSuiteRun.suite_id == s.id).order_by(DataSuiteRun.created_at.desc()).limit(1)
    ).first()
    job = _schedule_job(db, s)
    spec = (job.spec or {}) if job else {}
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "data_source_id": s.data_source_id,
        "name": s.name,
        "description": s.description,
        "rules": s.rules or [],
        "policy": {**service.default_policy(), **(s.policy or {})},
        "reference_dataset_id": s.reference_dataset_id,
        "enabled": s.enabled,
        "quarantine_enabled": bool(s.quarantine_enabled),
        "quarantined_open": int(
            db.scalar(
                select(func.count())
                .select_from(QuarantinedRow)
                .where(QuarantinedRow.suite_id == s.id, QuarantinedRow.status == "open")
            )
            or 0
        ),
        "schedule": {
            "frequency": spec.get("frequency", "off") if job and job.enabled else "off",
            "hour": spec.get("hour"),
            "weekday": spec.get("weekday"),
            "next_run_at": next_run_at(job.schedule, job.enabled) if job else None,
            "last_status": job.last_status if job else None,
        },
        "last_run": run_read(last, full=False) if last else None,
        "created_at": _iso(s.created_at),
        "updated_at": _iso(s.updated_at),
    }


# ------------------------------------------------------------------ suites


@validation_router.get("/validation/rule-types")
def rule_types(user: CurrentUser) -> dict:
    """The rule types, their parameters, the stages and the stage policies."""
    return {
        "rule_types": [{"type": t, "params": list(rules.PARAMS[t])} for t in rules.RULE_TYPES],
        "severities": list(rules.SEVERITIES),
        "column_types": list(rules.COLUMN_TYPES),
        "operators": list(rules.OPS),
        "aggregate_stats": list(rules.AGGREGATE_STATS),
        "row_level_types": list(rules.ROW_LEVEL),
        "import_formats": list(importers.FORMATS),
        "stages": list(service.STAGES),
        "policies": list(service.POLICIES),
    }


@validation_router.get("/data-sources/{data_source_id}/validation/suites")
def list_suites(
    data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """The validation suites of a data source with their latest result."""
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    return {"suites": [suite_read(db, s) for s in service.suites_of(db, ds.id, enabled_only=False)]}


@validation_router.post("/data-sources/{data_source_id}/validation/suites", status_code=201)
def create_suite(
    data_source_id: str,
    body: SuiteWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create a suite. Writers only; the evaluation caps the number of suites per workspace."""
    ds = _source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    service.check_suite_create(db, ds.workspace_id)
    clean = _check_rules(body.rules)
    policy = _check_policy(body.policy)
    _own_version(db, ds, body.reference_dataset_id)
    suite = DataSuite(
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        name=body.name.strip(),
        description=body.description,
        rules=clean,
        policy=policy,
        reference_dataset_id=body.reference_dataset_id,
        enabled=body.enabled,
        quarantine_enabled=body.quarantine_enabled,
        created_by=user.id,
    )
    db.add(suite)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT, "validation_suite_exists", "this data source already has a suite with that name"
        ) from exc
    db.refresh(suite)
    return suite_read(db, suite)


@validation_router.post("/data-sources/{data_source_id}/validation/suggest")
def suggest(
    data_source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Propose a starting suite from the current data (nothing is saved)."""
    ds = _source(db, data_source_id)
    _require_profile_access(user, db, ds)
    enforce_limit(request, "validation_suggest", user.id, get_settings().validation_runs_per_minute, 60)
    snap = data_refresh.active_snapshot(db, ds)
    df, sampled = frames.read_current(db, ds, snap)
    if len(df) == 0:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "validation_no_data", "the data source has no rows")
    suggested: list[dict[str, Any]] = []
    for r in rules.suggest_rules(df, has_reference=bool(snap and snap.parent_id)):
        try:
            suggested.append(rules.normalize_rule(r))
        except rules.RuleInvalid:
            continue
    suggested = rules.normalize_rules(suggested)
    return {"rows": int(len(df)), "sampled": sampled, "rules": suggested, "policy": service.default_policy()}


@validation_router.get("/validation/suites/{suite_id}")
def get_suite(suite_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    s = _suite(db, suite_id)
    _require_access(user, db, s.workspace_id)
    return suite_read(db, s)


@validation_router.put("/validation/suites/{suite_id}")
def update_suite(
    suite_id: str,
    body: SuitePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Change a suite (any field). Writers only."""
    s = _suite(db, suite_id)
    require_workspace_writer(user, db, s.workspace_id)
    ds = _source(db, s.data_source_id)
    fields = body.model_fields_set
    if "name" in fields and body.name:
        s.name = body.name.strip()
    if "description" in fields:
        s.description = body.description
    if "rules" in fields and body.rules is not None:
        s.rules = _check_rules(body.rules)
    if "policy" in fields:
        s.policy = _check_policy({**(s.policy or {}), **(body.policy or {})})
    if "reference_dataset_id" in fields:
        _own_version(db, ds, body.reference_dataset_id)
        s.reference_dataset_id = body.reference_dataset_id
    if "enabled" in fields and body.enabled is not None:
        s.enabled = body.enabled
    if "quarantine_enabled" in fields and body.quarantine_enabled is not None:
        s.quarantine_enabled = body.quarantine_enabled
    s.updated_at = datetime.now(UTC)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT, "validation_suite_exists", "this data source already has a suite with that name"
        ) from exc
    return suite_read(db, s)


@validation_router.delete("/validation/suites/{suite_id}", status_code=204)
def delete_suite(suite_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    """Delete a suite with its history and schedule. Writers only."""
    s = _suite(db, suite_id)
    require_workspace_writer(user, db, s.workspace_id)
    job = _schedule_job(db, s)
    if job is not None:
        unschedule_job(job.id)
        db.delete(job)
    for r in db.scalars(select(DataSuiteRun).where(DataSuiteRun.suite_id == s.id)).all():
        db.delete(r)
    for q in db.scalars(select(QuarantinedRow).where(QuarantinedRow.suite_id == s.id)).all():
        db.delete(q)
    db.delete(s)
    db.commit()


@validation_router.post("/validation/suites/{suite_id}/run")
def run_suite(
    suite_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: RunBody | None = None,
) -> dict:
    """Run the suite now on the active data or on one version. Writers only; counts toward the daily cap."""
    s = _suite(db, suite_id)
    require_workspace_writer(user, db, s.workspace_id)
    ds = _source(db, s.data_source_id)
    _require_profile_access(user, db, ds)
    enforce_limit(request, "validation_run", user.id, get_settings().validation_runs_per_minute, 60)
    service.check_daily_runs(db, s.workspace_id)
    snap = _own_version(db, ds, body.dataset_id if body else None)
    df = None
    sampled = False
    if snap is not None:
        got = frames.read_version(db, ds, snap)
        if got is None:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "dataset_version_file_gone",
                "the file of this version was removed to save space, so it cannot be checked",
            )
        df, sampled = got
    run = service.evaluate_suite(
        db, s, ds, stage="manual", df=df, sampled=sampled, snap=snap, user_id=user.id, notify=False
    )
    return run_read(run)


@validation_router.get("/validation/suites/{suite_id}/runs")
def suite_runs(
    suite_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=20, ge=1, le=HISTORY_LIMIT),
) -> dict:
    """Run history of a suite, newest first (without the per-rule detail)."""
    s = _suite(db, suite_id)
    _require_access(user, db, s.workspace_id)
    rows = db.scalars(
        select(DataSuiteRun).where(DataSuiteRun.suite_id == s.id).order_by(DataSuiteRun.created_at.desc()).limit(limit)
    ).all()
    return {"runs": [run_read(r, full=False) for r in rows]}


@validation_router.get("/validation/runs/{run_id}")
def get_run(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """One run with the result of every rule (pass, warn or fail)."""
    r = db.get(DataSuiteRun, run_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "validation_run_not_found", "validation run not found")
    _require_access(user, db, r.workspace_id)
    return run_read(r)


@validation_router.put("/validation/suites/{suite_id}/schedule")
def put_schedule(
    suite_id: str,
    body: ScheduleBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run the suite every hour, day or week (UTC), or turn the schedule off. Writers only."""
    s = _suite(db, suite_id)
    require_workspace_writer(user, db, s.workspace_id)
    job = _schedule_job(db, s)
    spec = {"frequency": body.frequency, "hour": 3 if body.hour is None else body.hour,
            "weekday": 0 if body.weekday is None else body.weekday}
    if body.frequency == "off":
        if job is not None:
            job.enabled = False
            job.spec = spec
            db.commit()
            unschedule_job(job.id)
        return suite_read(db, s)
    schedule = schedule_for(
        s.id, AutoRefreshBody(frequency=body.frequency, hour=body.hour, weekday=body.weekday)
    )
    check_schedule(db, s.workspace_id, schedule)
    if job is None:
        job = ScheduledJob(
            workspace_id=s.workspace_id,
            kind="data_validation",
            target_id=s.id,
            schedule=schedule,
            spec=spec,
            enabled=True,
            created_by=user.id,
        )
        db.add(job)
    else:
        job.schedule, job.spec, job.enabled = schedule, spec, True
    db.commit()
    db.refresh(job)
    schedule_job(job)
    return suite_read(db, s)


@validation_router.get("/workspaces/{workspace_id}/validation/summary")
def workspace_summary(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Every suite of the workspace with its latest status, and the evaluation caps in use."""
    _require_access(user, db, workspace_id)
    suites = db.scalars(select(DataSuite).where(DataSuite.workspace_id == workspace_id).order_by(DataSuite.name)).all()
    names = {d.id: d.name for d in db.scalars(select(DataSource).where(DataSource.workspace_id == workspace_id)).all()}
    rows = []
    for s in suites:
        r = suite_read(db, s)
        r["data_source_name"] = names.get(s.data_source_id)
        rows.append(r)
    counts = {"pass": 0, "warn": 0, "fail": 0, "error": 0, "never": 0}
    for r in rows:
        counts[(r["last_run"] or {}).get("status", "never")] += 1
    limits = service._limits(db, workspace_id)  # noqa: SLF001
    return {
        "suites": rows,
        "counts": counts,
        "usage": {
            "suites": len(rows),
            "suites_max": getattr(limits, "max_validation_suites", None) if limits else None,
            "runs_today": service.runs_today(db, workspace_id),
            "runs_per_day_max": getattr(limits, "max_validation_runs_per_day", None) if limits else None,
            "quarantined_rows": quarantine.open_count(db, workspace_id),
            "quarantined_rows_max": quarantine.cap(db, workspace_id),
        },
    }


# ------------------------------------------------- import, quarantine, clean copy


@validation_router.post("/data-sources/{data_source_id}/validation/import")
def import_suite(
    data_source_id: str,
    body: ImportBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Convert a Great Expectations suite or a pandera schema into rules (own parser, nothing is executed).

    Without `create` this is a preview. Expectations with no equivalent are listed under `skipped`
    with a code. With `create` the rules become a new suite of this data source (writers only).
    """
    ds = _source(db, data_source_id)
    if body.create:
        require_workspace_writer(user, db, ds.workspace_id)
    else:
        _require_access(user, db, ds.workspace_id)
    enforce_limit(request, "validation_import", user.id, get_settings().validation_runs_per_minute, 60)
    try:
        res = importers.import_suite(body.content, body.format)
    except importers.ImportFailed as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_import_failed",
            f"The file could not be imported: {str(exc)[:200]}",
            reason=str(exc)[:200],
        ) from exc
    out: dict[str, Any] = {
        "format": res.format,
        "name": res.name,
        "rules": res.rules,
        "skipped": res.skipped,
        "total": res.total,
        "imported": len(res.rules),
        "suite": None,
    }
    if body.create:
        if not res.rules:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "validation_import_empty",
                "none of the expectations in this file has an equivalent rule, so no suite was created",
            )
        service.check_suite_create(db, ds.workspace_id)
        suite = DataSuite(
            workspace_id=ds.workspace_id,
            data_source_id=ds.id,
            name=(body.name or res.name or "Imported suite").strip()[: service.MAX_NAME],
            description=f"Imported from {res.format.replace('_', ' ')}",
            rules=res.rules,
            policy=_check_policy(body.policy),
            enabled=True,
            quarantine_enabled=body.quarantine_enabled,
            created_by=user.id,
        )
        db.add(suite)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ApiError(
                status.HTTP_409_CONFLICT, "validation_suite_exists", "this data source already has a suite with that name"
            ) from exc
        db.refresh(suite)
        out["suite"] = suite_read(db, suite)
    return out


@validation_router.get("/validation/suites/{suite_id}/quarantine")
def list_quarantine(
    suite_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[Literal["open", "released", "discarded", "all"], Query(alias="status")] = "open",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Rows set aside by this suite, with the rules each one broke. Viewers can read."""
    s = _suite(db, suite_id)
    _require_access(user, db, s.workspace_id)
    q = select(QuarantinedRow).where(QuarantinedRow.suite_id == s.id)
    if status_filter != "all":
        q = q.where(QuarantinedRow.status == status_filter)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(QuarantinedRow.created_at.desc(), QuarantinedRow.id).limit(limit).offset(offset)).all()
    counts = dict(
        db.execute(
            select(QuarantinedRow.status, func.count()).where(QuarantinedRow.suite_id == s.id).group_by(QuarantinedRow.status)
        ).all()
    )
    return {
        "items": [quarantine.serialise(r) for r in rows],
        "total": total,
        "counts": {k: int(counts.get(k, 0)) for k in quarantine.STATUSES},
        "cap": quarantine.cap(db, s.workspace_id),
        "open_in_workspace": quarantine.open_count(db, s.workspace_id),
    }


@validation_router.post("/validation/suites/{suite_id}/quarantine/resolve")
def resolve_quarantine(
    suite_id: str, body: ResolveBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Mark rows as released (judged fine) or discarded. Both free room under the evaluation cap. Writers only."""
    s = _suite(db, suite_id)
    require_workspace_writer(user, db, s.workspace_id)
    q = select(QuarantinedRow).where(QuarantinedRow.suite_id == s.id, QuarantinedRow.status == "open")
    if body.ids:
        q = q.where(QuarantinedRow.id.in_(body.ids))
    n = 0
    for r in db.scalars(q).all():
        r.status = body.status
        r.resolved_by = user.id
        n += 1
    db.commit()
    return {"resolved": n, "status": body.status}


@validation_router.post("/validation/suites/{suite_id}/clean-copy", status_code=201)
def clean_copy(
    suite_id: str,
    body: CleanCopyBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Save a copy of the data without the rows that break the suite's `fail` row-level rules.

    The copy is a new data source (counts toward the dataset limits) you can train on.
    """
    s = _suite(db, suite_id)
    require_workspace_writer(user, db, s.workspace_id)
    ds = _source(db, s.data_source_id)
    _require_profile_access(user, db, ds)
    enforce_limit(request, "validation_run", user.id, get_settings().validation_runs_per_minute, 60)
    snap = _own_version(db, ds, body.dataset_id)
    if snap is None:
        snap = data_refresh.active_snapshot(db, ds)
    if snap is None:
        df, sampled = frames.read_current(db, ds, None)
    else:
        got = frames.read_version(db, ds, snap)
        df, sampled = got if got is not None else (None, False)
    if df is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "dataset_version_file_gone",
            "the file of this version was removed to save space, so it cannot be checked",
        )
    quarantine.check_clean_size(sampled)
    clean, removed = quarantine.clean_frame(df, s)
    from pycaret_server.frame_store import save_frame_as_source

    new = save_frame_as_source(
        db,
        user_id=user.id,
        workspace_id=s.workspace_id,
        name=(body.name or f"{ds.name} (clean)")[:120],
        frame=clean,
        description=f"{ds.name} without the rows that break the suite {s.name}",
        source_format="validation_clean",
    )
    db.commit()
    return {"data_source_id": new.id, "name": new.name, "rows": int(len(clean)), "removed": removed}


# ------------------------------------------------------------------ versions


@versions_router.get("/data-sources/{data_source_id}/versions")
def list_versions(
    data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Every stored version of a data source, newest first. Versions never change once written."""
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    active = data_refresh.active_snapshot(db, ds)
    return {
        "data_source_id": ds.id,
        "active_id": active.id if active else None,
        "versions": [versions.serialise(v) for v in versions.list_versions(db, ds)],
    }


@versions_router.get("/data-sources/{data_source_id}/versions/diff")
def diff_versions(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    from_id: str = Query(alias="from", description="Version id (older)."),
    to_id: str = Query(alias="to", description="Version id (newer)."),
    key: str | None = Query(default=None, description="Comma-separated key columns to match rows on."),
) -> dict:
    """Compare two versions: columns, row counts, column statistics and, with a key, rows added, removed and changed."""
    ds = _source(db, data_source_id)
    _require_profile_access(user, db, ds)
    a, b = _own_version(db, ds, from_id), _own_version(db, ds, to_id)
    cols = [c.strip() for c in (key or "").split(",") if c.strip()]
    if len(cols) > 5:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "version_diff_key_invalid", "the key can have at most 5 columns"
        )
    assert a is not None and b is not None
    return versions.diff_versions(db, ds, a, b, cols or None)


@versions_router.get("/data-sources/{data_source_id}/versions/{dataset_id}")
def get_version(
    data_source_id: str,
    dataset_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    v = _own_version(db, ds, dataset_id)
    assert v is not None
    out = versions.serialise(v)
    out["sample_rows"] = (v.schema_json or {}).get("sample_rows") or []
    return out


# ------------------------------------------------------------------ lineage


def _node(kind: str, ident: str) -> lineage.Node:
    if kind not in lineage.KINDS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "lineage_node_kind_invalid",
            f"unknown node kind {kind[:40]!r}",
            kind=kind[:40],
        )
    return kind, ident


def _visible_graph(db: Session, user: Any, workspace_id: str) -> lineage.Graph:
    """The workspace graph with the names of entities in projects the caller cannot read hidden."""
    from pycaret_server.api.project_access import visible_project_ids
    from pycaret_server.entities import graph as entity_graph

    g = lineage.build(db, workspace_id)
    from pycaret_server.perms import service as perms

    entity_graph.apply_visibility(
        g, visible_project_ids(db, user, workspace_id), perms.hidden_nodes(db, user, workspace_id)
    )
    return g


@lineage_router.get("/workspaces/{workspace_id}/lineage/graph")
def lineage_graph(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    node_kind: str | None = Query(default=None, description=f"One of {', '.join(lineage.KINDS)}."),
    node_id: str | None = None,
    direction: Literal["up", "down", "both"] = "both",
    depth: int = Query(default=4, ge=1, le=12),
) -> dict:
    """The lineage graph with labelled nodes; rooted at a node (up = where it came from, down = what depends on it)."""
    _require_access(user, db, workspace_id)
    g = _visible_graph(db, user, workspace_id)
    if not node_kind or not node_id:
        return {"root": None, **lineage._serialise(g)}  # noqa: SLF001
    start = _node(node_kind, node_id)
    if start not in g.nodes:
        raise ApiError(status.HTTP_404_NOT_FOUND, "lineage_node_not_found", "that item is not in the lineage graph")
    return lineage.subgraph(g, start, direction, depth)


@lineage_router.get("/workspaces/{workspace_id}/lineage/impact")
def lineage_impact(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    node_kind: str = Query(description=f"One of {', '.join(lineage.KINDS)}."),
    node_id: str = Query(),
) -> dict:
    """What depends on this item: the runs, models, deployments and predictions affected if it changes."""
    _require_access(user, db, workspace_id)
    g = _visible_graph(db, user, workspace_id)
    start = _node(node_kind, node_id)
    if start not in g.nodes:
        raise ApiError(status.HTTP_404_NOT_FOUND, "lineage_node_not_found", "that item is not in the lineage graph")
    return lineage.impact(g, start)


router.include_router(validation_router)
router.include_router(versions_router)
router.include_router(lineage_router)
