"""Feature store rules shared by the REST routes, the scheduler and the MCP/SDK surface.

Access: a view inside a project follows the project roles (read = viewer,
write = editor); a workspace-wide view (no project) is readable by every
member and writable by every member whose workspace role is not read-only.
A caller who cannot see a view gets the same 404 as for a missing one.
Demo accounts are refused writes centrally (``demo.RESTRICTED_ROUTES``).

Versioning: a definition change (source, keys, timestamp, features,
lookback) creates version N+1 of the same name; the older versions stay
readable and keep serving what is pinned to them.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import (
    READ_ONLY_WORKSPACE_ROLES,
    effective_role,
    role_at_least,
    visible_project_ids,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.db import (
    DataSource,
    Deployment,
    DeploymentFeatureLookup,
    FeatureMaterialization,
    FeatureOnlineRow,
    FeatureTrainingSet,
    FeatureView,
    Project,
    ScheduledJob,
    User,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError
from pycaret_server.featstore import definition, offline, online, stores, warehouse
from pycaret_server.featstore.lineage import record_edge

_log = logging.getLogger(__name__)

SCHEDULE_KIND = "feature_materialize"
#: Feature views one training set may join.
MAX_VIEWS_PER_SET = 20
#: Join engines of a training set.
ENGINES = ("auto", "local", "warehouse")
#: Rows a training-set preview returns.
PREVIEW_ROWS = 20
#: Without a schedule, values older than this count as stale.
DEFAULT_STALE_SECONDS = 24 * 3600


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def check_store(kind: str | None) -> str:
    """``db`` or ``redis`` (409 when Redis is not available on this server)."""
    kind = kind or "db"
    if kind not in stores.KINDS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_store_invalid",
            "the online store is db or redis",
        )
    if kind == "redis" and not stores.redis_status()["available"]:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_redis_unavailable",
            "Redis is not available for the online store on this server (no Redis address configured, "
            "or the redis package is missing)",
        )
    return kind


def view_not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "featstore_view_not_found", "feature view not found")


# ------------------------------------------------------------------ access


def _member(db: Session, user: Any, workspace_id: str) -> WorkspaceMember | None | bool:
    """Membership row, ``True`` for a superuser, ``None`` for an outsider."""
    if user.is_superuser:
        return True
    return db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )


def check_scope(
    db: Session, user: Any, workspace_id: str, project_id: str | None, *, write: bool
) -> None:
    """Raise unless ``user`` may read (or write) feature-store objects in this scope."""
    m = _member(db, user, workspace_id)
    if m is None:
        raise view_not_found()
    if project_id:
        p = db.get(Project, project_id)
        if p is None or p.workspace_id != workspace_id:
            raise view_not_found()
        role = effective_role(db, user, p)
        if role is None:
            raise view_not_found()
        if write and not role_at_least(role, "editor"):
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "featstore_write_forbidden",
                "you need the editor role to change the feature store here",
            )
        return
    if write and isinstance(m, WorkspaceMember) and m.role in READ_ONLY_WORKSPACE_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "featstore_write_forbidden",
            "you need the editor role to change the feature store here",
        )


def require_view(db: Session, user: Any, view_id: str, *, write: bool = False) -> FeatureView:
    v = db.get(FeatureView, view_id)
    if v is None:
        raise view_not_found()
    check_scope(db, user, v.workspace_id, v.project_id, write=write)
    return v


def require_workspace(db: Session, user: Any, workspace_id: str, *, write: bool) -> None:
    """Workspace-level routes: outsiders get 403 like every workspace route."""
    _require_access(user, db, workspace_id)
    if write:
        check_scope(db, user, workspace_id, None, write=True)


def visible_views_query(db: Session, user: Any, workspace_id: str) -> Any:
    q = select(FeatureView).where(FeatureView.workspace_id == workspace_id)
    visible = visible_project_ids(db, user, workspace_id)
    if visible is not None:
        q = q.where((FeatureView.project_id.is_(None)) | (FeatureView.project_id.in_(visible)))
    return q


# ---------------------------------------------------------------- schedule


def schedule_of(db: Session, view: FeatureView) -> ScheduledJob | None:
    if not view.schedule_job_id:
        return None
    job = db.get(ScheduledJob, view.schedule_job_id)
    return job if job is not None and job.kind == SCHEDULE_KIND else None


def schedule_dict(spec: dict[str, Any] | None) -> dict[str, Any] | None:
    """API schedule (``every_minutes`` or ``cron``) as a ``ScheduledJob.schedule``."""
    if not spec:
        return None
    if spec.get("cron"):
        cron = str(spec["cron"]).strip()
        try:
            from apscheduler.triggers.cron import CronTrigger

            CronTrigger.from_crontab(cron, timezone="UTC")
        except Exception as exc:  # noqa: BLE001
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "featstore_schedule_invalid",
                "the schedule needs every_minutes (5 to 10080) or a valid cron expression",
            ) from exc
        return {"cron": cron}
    minutes = spec.get("every_minutes")
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        minutes = 0
    if not 5 <= minutes <= 7 * 24 * 60:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_schedule_invalid",
            "the schedule needs every_minutes (5 to 10080) or a valid cron expression",
        )
    return {"interval_seconds": minutes * 60}


def set_schedule(db: Session, view: FeatureView, spec: dict[str, Any] | None, user_id: str) -> None:
    """Create, change or remove the view's materialization schedule (not yet live: see ``apply_schedule``)."""
    sched = schedule_dict(spec)
    job = schedule_of(db, view)
    if sched is None:
        if job is not None:
            db.delete(job)
        view.schedule_job_id = None
        return
    from pycaret_server.billing.account_limits import check_schedule

    check_schedule(db, view.workspace_id, sched)
    if job is None:
        job = ScheduledJob(
            workspace_id=view.workspace_id,
            kind=SCHEDULE_KIND,
            target_id=view.id,
            schedule=sched,
            enabled=True,
            created_by=user_id,
        )
        db.add(job)
        db.flush()
        view.schedule_job_id = job.id
    else:
        job.schedule = sched
        job.target_id = view.id
        job.enabled = True


def apply_schedule(db: Session, job_id: str | None, removed: str | None = None) -> None:
    """Mirror a committed schedule row into the live scheduler (never fails a request)."""
    from pycaret_server.scheduler import schedule_job, unschedule_job

    try:
        if removed:
            unschedule_job(removed)
        if job_id:
            job = db.get(ScheduledJob, job_id)
            if job is not None:
                schedule_job(job)
    except Exception:  # noqa: BLE001
        _log.exception("could not (re)schedule feature materialization %s", job_id)


def _expected_seconds(db: Session, view: FeatureView) -> float | None:
    job = schedule_of(db, view)
    if job is None or not job.enabled:
        return None
    sched = job.schedule or {}
    if sched.get("interval_seconds"):
        return float(sched["interval_seconds"])
    try:
        from pycaret_server.billing.account_limits import _shortest_gap

        return _shortest_gap(sched)
    except Exception:  # noqa: BLE001
        return None


def freshness(db: Session, view: FeatureView, now: datetime | None = None) -> dict[str, Any]:
    """``off`` (online serving off) / ``never`` / ``fresh`` / ``stale`` plus the times behind it."""
    now = now or datetime.now(UTC)
    every = _expected_seconds(db, view)
    last = view.last_materialized_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if not view.online_enabled:
        state = "off"
    elif last is None:
        state = "never"
    else:
        allowed = 2 * every if every else DEFAULT_STALE_SECONDS
        state = "fresh" if (now - last).total_seconds() <= allowed else "stale"
    return {
        "state": state,
        "last_materialized_at": _iso(last),
        "newest_event_at": _iso(view.newest_event_at),
        "age_seconds": int((now - last).total_seconds()) if last else None,
        "expected_every_seconds": int(every) if every else None,
        "last_status": view.last_materialization_status,
        "last_error_code": view.last_error_code,
        "last_error_params": view.last_error_params,
    }


# -------------------------------------------------------------- serialise


def _schedule_out(db: Session, view: FeatureView) -> dict[str, Any] | None:
    job = schedule_of(db, view)
    if job is None:
        return None
    sched = job.schedule or {}
    out: dict[str, Any] = {"job_id": job.id, "enabled": job.enabled}
    if sched.get("interval_seconds"):
        out["every_minutes"] = int(sched["interval_seconds"]) // 60
    if sched.get("cron"):
        out["cron"] = sched["cron"]
    out["last_run_at"] = _iso(job.last_run_at)
    out["last_status"] = job.last_status
    return out


def serialise(db: Session, view: FeatureView, *, detail: bool = False) -> dict[str, Any]:
    ds = db.get(DataSource, view.data_source_id) if view.data_source_id else None
    owner = db.get(User, view.owner_id) if view.owner_id else None
    st = view.stats or {}
    drift = st.get("drift") or {}
    out: dict[str, Any] = {
        "id": view.id,
        "workspace_id": view.workspace_id,
        "project_id": view.project_id,
        "name": view.name,
        "version": view.version,
        "is_latest": view.is_latest,
        "description": view.description,
        "owner_id": view.owner_id,
        "owner_name": (owner.display_name or owner.email) if owner else None,
        "tags": list(view.tags or []),
        "data_source_id": view.data_source_id,
        "data_source_name": ds.name if ds is not None else None,
        "entity_keys": list(view.entity_keys or []),
        "timestamp_column": view.timestamp_column,
        "features": list(view.features or []),
        "ttl_seconds": view.ttl_seconds,
        "online_enabled": view.online_enabled,
        "online_store": view.online_store,
        "status": view.status,
        "online_row_count": view.online_row_count,
        "freshness": freshness(db, view),
        "schedule": _schedule_out(db, view),
        "drifted_features": list(drift.get("drifted") or []),
        "created_by": view.created_by,
        "created_at": _iso(view.created_at),
        "updated_at": _iso(view.updated_at),
    }
    if detail:
        out["stats"] = st or None
    return out


def serialise_run(r: FeatureMaterialization) -> dict[str, Any]:
    return {
        "id": r.id,
        "feature_view_id": r.feature_view_id,
        "trigger": r.trigger,
        "status": r.status,
        "rows_read": r.rows_read,
        "rows_written": r.rows_written,
        "rows_deleted": r.rows_deleted,
        "error_code": r.error_code,
        "error_params": r.error_params,
        "started_at": _iso(r.started_at),
        "finished_at": _iso(r.finished_at),
        "drift": r.drift,
    }


def serialise_set(t: FeatureTrainingSet) -> dict[str, Any]:
    return {
        "id": t.id,
        "workspace_id": t.workspace_id,
        "project_id": t.project_id,
        "name": t.name,
        "label_data_source_id": t.label_data_source_id,
        "data_source_id": t.output_data_source_id,
        "key_map": dict(t.key_map or {}),
        "timestamp_column": t.timestamp_column,
        "features": list(t.feature_refs or []),
        "row_count": t.row_count,
        "summary": t.summary,
        "created_by": t.created_by,
        "created_at": _iso(t.created_at),
    }


# ------------------------------------------------------------ definitions


def source_columns(db: Session, workspace_id: str, data_source_id: str) -> tuple[DataSource, Any, dict[str, str]]:
    """The data source (of this workspace), its table and ``{column: feature type}``."""
    ds = db.get(DataSource, data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    from pycaret_server.api.data_sources import read_source_frame

    frame = read_source_frame(db, ds)
    frame.columns = [str(c) for c in frame.columns]
    return ds, frame, {c: definition.infer_dtype(frame[c]) for c in frame.columns}


def check_owner(db: Session, workspace_id: str, owner_id: str | None) -> str | None:
    if not owner_id:
        return None
    ok = db.scalar(
        select(WorkspaceMember.id).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == owner_id
        )
    )
    if ok is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_owner_not_member",
            "the owner must be a member of this workspace",
        )
    return owner_id


def name_taken(db: Session, workspace_id: str, name: str) -> bool:
    return (
        db.scalar(
            select(func.count())
            .select_from(FeatureView)
            .where(FeatureView.workspace_id == workspace_id, FeatureView.name == name)
        )
        or 0
    ) > 0


def new_version(db: Session, current: FeatureView, changes: dict[str, Any], user_id: str) -> FeatureView:
    """Version N+1 of ``current`` with ``changes`` to its definition."""
    if not current.is_latest:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_not_latest",
            "only the newest version of a feature view can be changed",
        )
    ds_id = changes.get("data_source_id") or current.data_source_id
    if not ds_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_source_missing",
            "the data source of this feature view was deleted; point a new version at another one",
        )
    _ds, _frame, cols = source_columns(db, current.workspace_id, ds_id)
    keys = changes.get("entity_keys") or current.entity_keys
    ts = changes["timestamp_column"] if "timestamp_column" in changes else current.timestamp_column
    feats = changes["features"] if changes.get("features") is not None else current.features
    feats = definition.validate(cols, entity_keys=keys, timestamp_column=ts or None, features=feats)
    ttl = changes["ttl_seconds"] if "ttl_seconds" in changes else current.ttl_seconds
    nv = FeatureView(
        workspace_id=current.workspace_id,
        project_id=current.project_id,
        name=current.name,
        version=current.version + 1,
        is_latest=True,
        description=current.description,
        owner_id=current.owner_id,
        tags=list(current.tags or []),
        data_source_id=ds_id,
        entity_keys=list(keys),
        timestamp_column=ts or None,
        features=feats,
        ttl_seconds=definition.check_ttl(ttl),
        online_enabled=current.online_enabled,
        online_store=current.online_store,
        status="active",
        created_by=user_id,
    )
    current.is_latest = False
    db.add(nv)
    db.flush()
    # The schedule follows the newest version; the old version's online rows stay
    # until it is archived, so deployments pinned to it keep serving.
    job = schedule_of(db, current)
    if job is not None:
        job.target_id = nv.id
        nv.schedule_job_id = job.id
        current.schedule_job_id = None
    return nv


def delete_views(db: Session, views: list[FeatureView]) -> list[str]:
    """Delete every listed version (and what hangs off it); returns removed schedule ids."""
    ids = [v.id for v in views]
    in_use = db.scalar(
        select(func.count())
        .select_from(DeploymentFeatureLookup)
        .where(DeploymentFeatureLookup.feature_view_id.in_(ids))
    )
    if in_use:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_view_in_use",
            "a deployment reads this feature view; remove its feature lookups first",
        )
    removed = [v.schedule_job_id for v in views if v.schedule_job_id]
    from pycaret_server.featstore.models import FeatureStreamIngest

    for v in views:
        if v.online_store == "redis":
            online.clear_online(db, v)
    # Explicit deletes: SQLite does not enforce the FK cascades.
    db.execute(delete(FeatureStreamIngest).where(FeatureStreamIngest.feature_view_id.in_(ids)))
    db.execute(delete(FeatureOnlineRow).where(FeatureOnlineRow.feature_view_id.in_(ids)))
    db.execute(delete(FeatureMaterialization).where(FeatureMaterialization.feature_view_id.in_(ids)))
    if removed:
        db.execute(delete(ScheduledJob).where(ScheduledJob.id.in_(removed)))
    for v in views:
        db.delete(v)
    return removed


# ------------------------------------------------------------ training sets


def _resolve_views(
    db: Session, user: Any, workspace_id: str, features: list[dict[str, Any]]
) -> list[tuple[FeatureView, list[str]]]:
    """The requested views (access checked) with the features wanted from each."""
    if not features or len(features) > MAX_VIEWS_PER_SET:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_set_views_count",
            f"pick 1 to {MAX_VIEWS_PER_SET} feature views",
            max=MAX_VIEWS_PER_SET,
        )
    out: list[tuple[FeatureView, list[str]]] = []
    seen: set[str] = set()
    for ref in features:
        vid = str((ref or {}).get("feature_view_id") or "")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        view = require_view(db, user, vid)
        if view.workspace_id != workspace_id:
            raise view_not_found()
        names = [f["name"] for f in view.features]
        wanted = [f for f in (ref.get("features") or names) if f in names]
        unknown = [f for f in (ref.get("features") or []) if f not in names]
        if unknown:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "featstore_feature_unknown",
                f"the feature view {view.name} has no feature named {unknown[0]}",
                view=view.name,
                feature=unknown[0],
            )
        out.append((view, wanted))
    if not out:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_set_views_count",
            f"pick 1 to {MAX_VIEWS_PER_SET} feature views",
            max=MAX_VIEWS_PER_SET,
        )
    return out


def _check_label_columns(
    label_cols: Any, key_map: dict[str, str], timestamp_column: str | None, views: list[tuple[FeatureView, list[str]]]
) -> None:
    if timestamp_column and timestamp_column not in label_cols:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_columns_missing",
            f"these columns are not in the data source: {timestamp_column}",
            columns=timestamp_column,
        )
    for view, _wanted in views:
        missing_keys = [key_map.get(k, k) for k in view.entity_keys if key_map.get(k, k) not in label_cols]
        if missing_keys:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "featstore_label_keys_missing",
                f"the label table has no column for the key(s): {', '.join(missing_keys[:5])}",
                columns=", ".join(missing_keys[:5]),
            )


def _refs_of(views: list[tuple[FeatureView, list[str]]]) -> list[dict[str, Any]]:
    return [
        {"feature_view_id": v.id, "name": v.name, "version": v.version, "features": wanted}
        for v, wanted in views
    ]


def _warehouse_plan(
    db: Session,
    workspace_id: str,
    label_data_source_id: str,
    key_map: dict[str, str],
    timestamp_column: str | None,
    views: list[tuple[FeatureView, list[str]]],
) -> tuple[Any, Any]:
    """``(label data source, PitSql)`` or raises :class:`warehouse.NotPushable`."""
    label_ds = db.get(DataSource, label_data_source_id)
    if label_ds is None or label_ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    pairs = []
    for view, _w in views:
        vds = db.get(DataSource, view.data_source_id) if view.data_source_id else None
        if vds is None or vds.workspace_id != workspace_id:
            raise warehouse.NotPushable("warehouse_source_invalid", "a feature view's data source is gone")
        pairs.append((view, vds))
    label_spec, view_specs = warehouse.specs_of(db, label_ds, pairs)
    label_cols = warehouse.label_columns_of(db, label_ds)
    _check_label_columns(label_cols, key_map, timestamp_column, views)
    inputs = [
        (
            offline.ViewInput(
                view_id=v.id,
                name=v.name,
                entity_keys=list(v.entity_keys),
                timestamp_column=v.timestamp_column,
                ttl_seconds=v.ttl_seconds,
                frame=None,
                features=wanted,
            ),
            spec,
        )
        for (v, wanted), spec in zip(views, view_specs, strict=True)
    ]
    plan = warehouse.build_sql(
        dialect=warehouse.DIALECT_OF[label_spec.kind],
        label=label_spec,
        label_columns=label_cols,
        key_map=key_map,
        label_time_column=timestamp_column or None,
        views=inputs,
    )
    return label_ds, plan


def plan_sql(
    db: Session,
    user: Any,
    workspace_id: str,
    *,
    label_data_source_id: str,
    key_map: dict[str, str] | None,
    timestamp_column: str | None,
    features: list[dict[str, Any]],
) -> dict[str, Any]:
    """The warehouse statement a training set would run (nothing is executed), or why it cannot."""
    views = _resolve_views(db, user, workspace_id, features)
    km = {str(k): str(v) for k, v in (key_map or {}).items() if v}
    try:
        _ds, plan = _warehouse_plan(db, workspace_id, label_data_source_id, km, timestamp_column, views)
    except warehouse.NotPushable as exc:
        return {"pushable": False, "reason": exc.code, "detail": str(exc)[:200], "sql": None, "dialect": None}
    return {"pushable": True, "reason": None, "detail": None, "sql": plan.sql, "dialect": plan.dialect}


def _warehouse_join(
    db: Session,
    label_ds: Any,
    plan: Any,
    key_map: dict[str, str],
    timestamp_column: str | None,
    views: list[tuple[FeatureView, list[str]]],
) -> offline.JoinResult:
    import pandas as pd

    frame = warehouse.run(db, label_ds, plan)
    frame.columns = [str(c) for c in frame.columns]
    if plan.row_id in frame.columns:
        frame = frame.sort_values(plan.row_id, kind="mergesort")
    matched = {
        vid: int(pd.to_numeric(frame[col], errors="coerce").fillna(0).sum()) if col in frame.columns else 0
        for vid, col in plan.match_columns.items()
    }
    drop = [c for c in plan.helper_columns if c in frame.columns]
    frame = frame.drop(columns=drop).reset_index(drop=True)
    key_cols = sorted({key_map.get(k, k) for v, _w in views for k in v.entity_keys})
    no_key = int(frame[[c for c in key_cols if c in frame.columns]].isna().any(axis=1).sum()) if key_cols else 0
    no_time = int(frame[timestamp_column].isna().sum()) if timestamp_column and timestamp_column in frame.columns else 0
    renamed = {
        v.id: {f: c for f, c in plan.names[v.id].items() if f != c} for v, _w in views
    }
    return offline.JoinResult(
        frame=frame, matched=matched, renamed=renamed, rows_without_time=no_time, rows_without_key=no_key, engine="warehouse"
    )


def build_training_set(
    db: Session,
    user: Any,
    workspace_id: str,
    *,
    label_data_source_id: str,
    key_map: dict[str, str] | None,
    timestamp_column: str | None,
    features: list[dict[str, Any]],
    engine: str = "auto",
) -> tuple[Any, offline.JoinResult, list[dict[str, Any]], list[FeatureView]]:
    """Join the label table with the requested views, as of each label row's time.

    ``engine``: ``local`` reads the tables here, ``warehouse`` runs one SQL statement in the
    warehouse that holds them (409 when it cannot), ``auto`` picks the warehouse when it can.
    """
    if engine not in ENGINES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "featstore_engine_invalid",
            "engine must be auto, local or warehouse",
        )
    views = _resolve_views(db, user, workspace_id, features)
    km = {str(k): str(v) for k, v in (key_map or {}).items() if v}
    refs = _refs_of(views)
    view_objs = [v for v, _w in views]
    if engine in ("auto", "warehouse"):
        try:
            label_ds, plan = _warehouse_plan(db, workspace_id, label_data_source_id, km, timestamp_column, views)
            result = _warehouse_join(db, label_ds, plan, km, timestamp_column, views)
            return None, result, refs, view_objs
        except warehouse.NotPushable as exc:
            if engine == "warehouse":
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "featstore_warehouse_unavailable",
                    f"this join cannot run in the warehouse: {str(exc)[:160]}",
                    reason=exc.code,
                ) from exc
            _log.info("training set join stays local: %s", exc.code)
    _ds, labels, label_cols = source_columns(db, workspace_id, label_data_source_id)
    _check_label_columns(label_cols, km, timestamp_column, views)
    inputs: list[offline.ViewInput] = []
    for view, wanted in views:
        frame = online.read_view_source(db, view)
        inputs.append(
            offline.ViewInput(
                view_id=view.id,
                name=view.name,
                entity_keys=list(view.entity_keys),
                timestamp_column=view.timestamp_column,
                ttl_seconds=view.ttl_seconds,
                frame=frame,
                features=wanted,
            )
        )
    result = offline.point_in_time_join(
        labels, key_map=km, label_time_column=timestamp_column or None, views=inputs
    )
    return labels, result, refs, view_objs


def summary_of(result: offline.JoinResult, refs: list[dict[str, Any]]) -> dict[str, Any]:
    rows = int(len(result.frame))
    return {
        "engine": result.engine,
        "rows": rows,
        "rows_without_time": result.rows_without_time,
        "rows_without_key": result.rows_without_key,
        "views": [
            {
                "feature_view_id": r["feature_view_id"],
                "name": r["name"],
                "version": r["version"],
                "matched": result.matched.get(r["feature_view_id"], 0),
                "renamed": result.renamed.get(r["feature_view_id"], {}),
            }
            for r in refs
        ],
    }


def save_training_set(
    db: Session,
    user: Any,
    workspace_id: str,
    *,
    name: str,
    project_id: str | None,
    label_data_source_id: str,
    key_map: dict[str, str],
    timestamp_column: str | None,
    result: offline.JoinResult,
    refs: list[dict[str, Any]],
) -> FeatureTrainingSet:
    """Store the joined table as a new CSV dataset and record the training set."""
    from pycaret_server.frame_store import save_frame_as_source

    frame = result.frame
    ds = save_frame_as_source(
        db,
        user_id=user.id,
        workspace_id=workspace_id,
        name=f"{name} (training set)",
        frame=frame,
        description=f"Training set {name} built from the feature store",
        source_format="feature_store",
    )
    t = FeatureTrainingSet(
        workspace_id=workspace_id,
        project_id=project_id,
        name=name,
        label_data_source_id=label_data_source_id,
        output_data_source_id=ds.id,
        key_map=key_map,
        timestamp_column=timestamp_column or None,
        feature_refs=refs,
        row_count=int(len(frame)),
        summary=summary_of(result, refs),
        created_by=user.id,
    )
    db.add(t)
    db.flush()
    for r in refs:
        record_edge(
            db,
            workspace_id,
            ("feature_view", r["feature_view_id"]),
            ("training_set", t.id),
            "feeds",
            {"features": r["features"], "version": r["version"]},
        )
    record_edge(db, workspace_id, ("training_set", t.id), ("data_source", ds.id), "produced")
    record_edge(db, workspace_id, ("data_source", label_data_source_id), ("training_set", t.id), "labels")
    return t


def stale_cutoff(view: FeatureView) -> datetime | None:
    if not view.ttl_seconds:
        return None
    return datetime.now(UTC) - timedelta(seconds=view.ttl_seconds)


def deployment_for_lookups(db: Session, user: Any, deployment_id: str, *, write: bool) -> Deployment:
    """A deployment of a workspace the caller belongs to (writers for changes)."""
    d = db.get(Deployment, deployment_id)
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    m = _member(db, user, d.workspace_id)
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    if write and isinstance(m, WorkspaceMember) and m.role in READ_ONLY_WORKSPACE_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "featstore_write_forbidden",
            "you need the editor role to change the feature store here",
        )
    return d
