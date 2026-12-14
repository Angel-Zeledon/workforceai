"""Key drivers ("why did this metric change") and saved narrated summaries.

Routes (all under ``/api/v1``):

- ``GET  /data-sources/{id}/drivers/schema``      - columns and the sensible choices for each role.
- ``POST /data-sources/{id}/drivers/analyze``     - deterministic analysis + template text (no LLM).
- ``POST /llm/data-sources/{id}/drivers/narrate`` - same analysis, text written by the workspace's LLM
  (advisory; the numbers still come from the analysis; falls back to the template).
- ``GET|POST /workspaces/{id}/driver-digests``    - saved summaries that refresh on a timetable.
- ``GET|PATCH|DELETE /driver-digests/{id}``, ``POST /driver-digests/{id}/run-now``.

Any workspace member may analyse and read. Saving, changing, deleting and running a
saved summary needs a writer role; demo accounts cannot save or use the LLM.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.connections import SQL_SOURCE_KINDS, _can_run_sql
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, DriverDigest, get_db
from pycaret_server.drivers import analysis, digest, narrative
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.llm.language import request_language
from pycaret_server.pred_schedules import timetable
from pycaret_server.pred_schedules.errors import RunError
from pycaret_server.ratelimit import enforce_limit

log = logging.getLogger(__name__)

router = APIRouter(tags=["drivers"])


# ------------------------------------------------------------------ schemas


class AnalyzeBody(BaseModel):
    config: dict[str, Any] = Field(
        description=(
            'What to compare: {"metric": {"column": "amount", "agg": "sum"}, "date_column": '
            '"date", "compare": {"mode": "last_period", "unit": "month"}, "dimensions": '
            '["region", "channel"], "max_depth": 2, "min_support": 0.01, "top": 10}. '
            'compare.mode is "last_period" (unit week|month|quarter), "trailing" (days) or '
            '"custom" ({"baseline": {"date_from", "date_to", "equals": {"store": "A"}}, '
            '"current": {...}}). agg is "sum" (of a numeric column), "count" (rows) or "ratio" '
            '(column / metric.denominator, or the average per row; split into rate and mix). '
            'compare.basis is "auto" (default: same period last year when the data holds 13+ months), '
            '"previous" or "year_ago". pvm {"quantity": col, "product": col} adds a '
            'price-volume-mix bridge to a sum of revenue.'
        )
    )


class DigestCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    data_source_id: str
    config: dict[str, Any] = Field(description="Same shape as the analysis configuration.")
    timetable: dict[str, Any] = Field(
        description=(
            '{"frequency": "weekly", "weekday": 0, "hour": 8, "minute": 0} '
            "(daily, weekly or monthly; weekday 0 = Monday)."
        )
    )
    timezone: str = Field(default="UTC", description="IANA name, e.g. Europe/Madrid.")
    language: str | None = Field(default=None, description="Language of the text: en or es.")
    use_llm: bool = Field(
        default=False,
        description="Let the workspace's LLM write the text (needs an enabled provider; else a template is used).",
    )
    delivery: dict[str, Any] | None = Field(
        default=None,
        description='{"email": {"enabled": true, "user_ids": ["<member id>"]}} (verified workspace members only).',
    )
    enabled: bool = True


class DigestPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None
    timetable: dict[str, Any] | None = None
    timezone: str | None = None
    language: str | None = None
    use_llm: bool | None = None
    delivery: dict[str, Any] | None = None
    enabled: bool | None = None


# ------------------------------------------------------------------ helpers


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def _get_source(db: Session, user: Any, data_source_id: str) -> DataSource:
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role

    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _require_access(user, db, ds.workspace_id)
    if ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, ds.workspace_id)
    return ds


def _read(db: Session, ds: DataSource):
    from pycaret_server.pred_schedules import runner

    try:
        df = runner.read_source(db, ds)
    except RunError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "drivers_data_unreadable",
            "the data source could not be read",
        ) from exc
    cap = get_settings().drivers_max_rows
    if len(df) > cap:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "drivers_too_many_rows",
            "the data has too many rows to analyse",
            max=cap,
        )
    return df


def _limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request, "drivers", user.id, s.rate_limit_drivers_user, s.rate_limit_drivers_window_seconds
    )


def _lang(request: Request, given: str | None = None) -> str:
    return narrative.norm_lang(given or request_language(request))


def _serialise(db: Session, d: DriverDigest) -> dict[str, Any]:
    ds = db.get(DataSource, d.data_source_id)
    try:
        nxt = timetable.next_fire(d.timetable, d.timezone) if d.enabled else None
    except Exception:  # noqa: BLE001
        nxt = None
    return {
        "id": d.id,
        "workspace_id": d.workspace_id,
        "data_source_id": d.data_source_id,
        "data_source_name": ds.name if ds else None,
        "name": d.name,
        "enabled": d.enabled,
        "config": dict(d.config or {}),
        "timetable": dict(d.timetable or {}),
        "timezone": d.timezone,
        "language": d.language,
        "use_llm": d.use_llm,
        "delivery": dict(d.delivery or {}),
        "latest": d.latest,
        "next_run_at": _iso(nxt),
        "last_run_at": _iso(d.last_run_at),
        "last_status": d.last_status,
        "last_error_code": d.last_error_code,
        "last_error_params": dict(d.last_error_params or {}),
        "consecutive_failures": d.consecutive_failures,
        "created_at": _iso(d.created_at),
        "created_by": d.created_by,
    }


def _get_digest(db: Session, digest_id: str) -> DriverDigest:
    d = db.get(DriverDigest, digest_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "drivers_digest_not_found", "saved summary not found")
    return d


# ------------------------------------------------------------- analysis


@router.get(
    "/data-sources/{data_source_id}/drivers/schema",
    summary="Columns and choices for a why-did-it-change analysis",
)
def drivers_schema(
    data_source_id: str, user: CurrentUser, request: Request, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Which columns can be added up, which are dates, which can break the change down."""
    ds = _get_source(db, user, data_source_id)
    _limit(request, user)
    df = _read(db, ds)
    out = analysis.describe_columns(df)
    out["rows"] = int(len(df))
    out["llm_available"] = _llm_available(db, ds.workspace_id)
    out["limits"] = {
        "max_depth": analysis.MAX_DEPTH,
        "max_dimensions": analysis.MAX_DIMS,
        "max_top": analysis.MAX_TOP,
        "aggs": list(analysis.AGGS),
        "units": list(analysis.UNITS),
    }
    return out


def _llm_available(db: Session, workspace_id: str) -> bool:
    from pycaret_server.llm.router import get_router

    s = get_router().get_active_setting(db, workspace_id)
    return bool(s is not None and s.api_key_encrypted)


def _run_analysis(db: Session, ds: DataSource, config: dict[str, Any]) -> tuple[dict, dict]:
    from pycaret_server.metrics import drivers_bridge
    from pycaret_server.metrics.spec import MetricError

    cfg = analysis.normalise_config(config)
    df = _read(db, ds)
    try:
        df, run_cfg, info = drivers_bridge.apply(db, ds.workspace_id, ds.id, df, cfg)
    except MetricError as exc:
        slug = str(exc.params.get("slug", ""))[:48]
        if exc.kind == "unsupported":
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "drivers_metric_unsupported",
                f"{slug!r} cannot be broken down by segment (use a sum, count, average or ratio of sums)",
                slug=slug,
            ) from exc
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "drivers_metric_unavailable",
            f"{slug!r} is not an approved metric of this data source",
            slug=slug,
        ) from exc
    result = analysis.analyze(df, run_cfg, deadline_seconds=get_settings().drivers_time_limit_seconds)
    if info is not None:
        result["metric_definition"] = info
    return cfg, result


@router.post(
    "/data-sources/{data_source_id}/drivers/analyze",
    summary="Why did this metric change? (deterministic, no LLM)",
)
def analyze(
    data_source_id: str,
    body: AnalyzeBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Compare two periods (or two segments) of a table and rank the segments that moved the metric.

    The segments are combinations of up to three columns; the result is where the change
    happened, not proof of why. ``narrative`` is a template text built from the numbers.
    """
    ds = _get_source(db, user, data_source_id)
    _limit(request, user)
    cfg, result = _run_analysis(db, ds, body.config)
    return {
        "config": cfg,
        "analysis": result,
        "narrative": narrative.template_narrative(result, _lang(request)),
        "llm_fallback": None,
    }


@router.post(
    "/llm/data-sources/{data_source_id}/drivers/narrate",
    summary="Why did this metric change? Text written by your LLM (advisory)",
)
def narrate(
    data_source_id: str,
    body: AnalyzeBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Same analysis as ``/analyze``; the text is written by the workspace's own LLM key.

    The model only sees the computed numbers and every number in its answer is checked
    against them. If no LLM is configured, it fails, or it invents a number, the template
    text is returned and ``llm_fallback`` says why (``no_llm``, ``llm_failed``,
    ``numbers_unverified``). Editors only (it spends the workspace's LLM budget).
    """
    from pycaret_server.api.llm import _require_llm_caller

    ds = _get_source(db, user, data_source_id)
    _require_llm_caller(request, user, db, ds.workspace_id)
    _limit(request, user)
    cfg, result = _run_analysis(db, ds, body.config)
    text, fallback = narrative.llm_narrative(
        db,
        analysis=result,
        lang=_lang(request),
        workspace_id=ds.workspace_id,
        user_id=user.id,
    )
    return {"config": cfg, "analysis": result, "narrative": text, "llm_fallback": fallback}


# --------------------------------------------------------------- digests


@router.get(
    "/workspaces/{workspace_id}/driver-digests",
    summary="Saved why-did-it-change summaries of a workspace",
)
def list_digests(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    data_source_id: str | None = None,
) -> dict:
    m = _require_access(user, db, workspace_id)
    q = select(DriverDigest).where(DriverDigest.workspace_id == workspace_id)
    if data_source_id:
        q = q.where(DriverDigest.data_source_id == data_source_id)
    rows = db.scalars(q.order_by(DriverDigest.created_at.desc())).all()
    can_sql = _can_run_sql(user, m)
    sql_ids = {
        i
        for i in db.scalars(
            select(DataSource.id).where(
                DataSource.workspace_id == workspace_id, DataSource.kind.in_(SQL_SOURCE_KINDS)
            )
        ).all()
    }
    rows = [d for d in rows if can_sql or d.data_source_id not in sql_ids]
    return {"items": [_serialise(db, d) for d in rows], "max": get_settings().drivers_max_digests_per_workspace}


@router.get("/driver-digests/{digest_id}", summary="One saved summary, with its latest result")
def get_digest(digest_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    d = _get_digest(db, digest_id)
    _get_source(db, user, d.data_source_id)  # same read rule as the analysis (SQL role)
    return _serialise(db, d)


def _language(request: Request, given: str | None) -> str:
    if given is not None and given not in narrative.LANGS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "drivers_language_invalid",
            "language must be en or es",
        )
    return _lang(request, given)


def _first_result(db: Session, d: DriverDigest) -> None:
    """Compute the first result so a broken setup is refused now, not on Monday."""
    try:
        d.latest = {**digest.compute(db, d), "trigger": "manual", "delivery": {"email": {"status": "off", "sent": 0}}}
    except RunError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    d.last_status = "succeeded"
    d.last_run_at = datetime.now(UTC)


@router.post(
    "/workspaces/{workspace_id}/driver-digests",
    status_code=status.HTTP_201_CREATED,
    summary="Save a summary that refreshes on a timetable",
)
def create_digest(
    workspace_id: str,
    body: DigestCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    require_workspace_writer(user, db, workspace_id)
    ds = _get_source(db, user, body.data_source_id)
    if ds.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "drivers_source_not_in_workspace",
            "that data source is not in this workspace",
        )
    _limit(request, user)
    cfg = analysis.normalise_config(body.config)
    tt, tz = digest.normalise_timetable(body.timetable, body.timezone)
    delivery = digest.normalise_delivery(db, workspace_id, body.delivery)
    digest.check_count(db, workspace_id)
    d = DriverDigest(
        workspace_id=workspace_id,
        data_source_id=ds.id,
        name=body.name.strip(),
        enabled=body.enabled,
        config=cfg,
        timetable=tt,
        timezone=tz,
        language=_language(request, body.language),
        use_llm=body.use_llm,
        delivery=delivery,
        created_by=user.id,
    )
    db.add(d)
    db.flush()
    _first_result(db, d)
    db.commit()
    db.refresh(d)
    digest.schedule(d)
    return _serialise(db, d)


@router.patch("/driver-digests/{digest_id}", summary="Change a saved summary")
def patch_digest(
    digest_id: str,
    body: DigestPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _get_digest(db, digest_id)
    require_workspace_writer(user, db, d.workspace_id)
    _get_source(db, user, d.data_source_id)
    changed_config = False
    if body.name is not None:
        d.name = body.name.strip()
    if body.config is not None:
        d.config = analysis.normalise_config(body.config)
        changed_config = True
    if body.timetable is not None or body.timezone is not None:
        d.timetable, d.timezone = digest.normalise_timetable(
            body.timetable if body.timetable is not None else d.timetable,
            body.timezone if body.timezone is not None else d.timezone,
        )
    if body.language is not None:
        d.language = _language(request, body.language)
    if body.use_llm is not None:
        d.use_llm = body.use_llm
    if body.delivery is not None:
        d.delivery = digest.normalise_delivery(db, d.workspace_id, body.delivery)
    if body.enabled is not None:
        if body.enabled and not d.enabled:
            # Turning it back on takes it over: runs act as this person from now on.
            d.created_by = user.id
            d.consecutive_failures = 0
            d.failure_notified_at = None
        d.enabled = body.enabled
    if changed_config:
        _limit(request, user)
        _first_result(db, d)
    db.commit()
    db.refresh(d)
    digest.schedule(d)
    return _serialise(db, d)


@router.delete(
    "/driver-digests/{digest_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a saved summary"
)
def delete_digest(digest_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    d = _get_digest(db, digest_id)
    require_workspace_writer(user, db, d.workspace_id)
    _get_source(db, user, d.data_source_id)
    digest.unschedule(d.id)
    db.delete(d)
    db.commit()


@router.post("/driver-digests/{digest_id}/run-now", summary="Refresh a saved summary now")
def run_now(
    digest_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run it now (mail goes to the chosen recipients, as on schedule). Needs a writer role."""
    d = _get_digest(db, digest_id)
    require_workspace_writer(user, db, d.workspace_id)
    _get_source(db, user, d.data_source_id)
    s = get_settings()
    enforce_limit(
        request,
        "drivers-run-now",
        user.id,
        s.rate_limit_drivers_run_now_user,
        s.rate_limit_drivers_run_now_window_seconds,
    )
    digest.run(db, d, "manual")
    db.refresh(d)
    return _serialise(db, d)
