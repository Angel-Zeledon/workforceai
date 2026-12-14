"""Feature store REST routes (tag ``feature-store``), all under ``/api/v1``.

- ``GET|POST /workspaces/{workspace_id}/feature-views``      catalogue (search) / create
- ``GET|PATCH|DELETE /feature-views/{view_id}``              one view (PATCH of a definition = new version)
- ``GET  /feature-views/{view_id}/versions``                 every version of the name
- ``POST /feature-views/{view_id}/materialize``              refresh the online store now
- ``GET  /feature-views/{view_id}/materializations``         refresh history (counts, drift)
- ``GET  /feature-views/{view_id}/stats``                    per-feature statistics + drift
- ``POST /feature-views/{view_id}/online``                   online values for entity keys
- ``GET  /feature-views/{view_id}/lineage``                  training sets, models, deployments using it
- ``GET|POST /workspaces/{workspace_id}/training-sets``      point-in-time training sets
- ``POST /workspaces/{workspace_id}/training-sets/preview``  first rows of a join, nothing saved
- ``GET  /training-sets/{set_id}``
- ``GET|PUT /deployments/{deployment_id}/feature-lookups``   features a deployment reads at prediction time

Rules (access, versions, limits) live in ``pycaret_server.featstore.service``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    DeploymentFeatureLookup,
    FeatureMaterialization,
    FeatureTrainingSet,
    FeatureView,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.featstore import definition, online, service
from pycaret_server.featstore.lineage import lineage as view_lineage
from pycaret_server.featstore.lineage import record_edge
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["feature-store"])

DbSession = Annotated[Session, Depends(get_db)]


# ------------------------------------------------------------------ schemas


class FeatureSpec(BaseModel):
    name: str = Field(min_length=1, max_length=200, description="A column of the data source.")
    dtype: str | None = Field(
        default=None, description="int, float, string, bool or timestamp (inferred when empty)."
    )
    description: str | None = Field(default=None, max_length=500)


class ScheduleSpec(BaseModel):
    every_minutes: int | None = Field(default=None, description="Refresh every N minutes (5 to 10080).")
    cron: str | None = Field(default=None, description='Cron expression in UTC, e.g. "0 * * * *".')


class FeatureViewCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    project_id: str | None = Field(default=None, description="Empty = workspace-wide.")
    owner_id: str | None = Field(default=None, description="A workspace member; defaults to you.")
    tags: list[str] | None = None
    data_source_id: str
    entity_keys: list[str] = Field(description="Columns that identify the entity, e.g. customer_id.")
    timestamp_column: str | None = Field(
        default=None, description="When each value was true. Empty = a static table."
    )
    features: list[FeatureSpec] | None = Field(
        default=None, description="Empty = every other column of the source."
    )
    ttl_seconds: int | None = Field(
        default=None, description="Lookback: a value older than this is not used (60 s to 10 years)."
    )
    online_enabled: bool = True
    online_store: str = Field(
        default="db",
        description="Where the online values live: `db` (the application database) or `redis` (low latency).",
    )
    schedule: ScheduleSpec | None = None
    materialize: bool = Field(default=False, description="Publish to the online store right away.")


class FeatureViewPatch(BaseModel):
    description: str | None = Field(default=None, max_length=4000)
    owner_id: str | None = None
    tags: list[str] | None = None
    online_enabled: bool | None = None
    online_store: str | None = Field(
        default=None,
        description="`db` or `redis`. Changing it empties the old store; refresh (materialize) to fill the new one.",
    )
    schedule: ScheduleSpec | None = None
    clear_schedule: bool = False
    status: str | None = Field(default=None, description="active or archived.")
    reset_baseline: bool = Field(
        default=False, description="Measure drift against the next refresh instead of the first one."
    )
    # Definition changes: any of these creates a new version.
    data_source_id: str | None = None
    entity_keys: list[str] | None = None
    timestamp_column: str | None = Field(default=None, description='"" removes the timestamp.')
    features: list[FeatureSpec] | None = None
    ttl_seconds: int | None = Field(default=None, description="0 removes the lookback.")
    materialize: bool = False


class OnlineRequest(BaseModel):
    entities: list[dict[str, Any]] = Field(
        description='Key values per entity, e.g. [{"customer_id": "C1"}].', min_length=1
    )
    features: list[str] | None = None


class FeatureRef(BaseModel):
    feature_view_id: str
    features: list[str] | None = Field(default=None, description="Empty = every feature of the view.")


class TrainingSetBody(BaseModel):
    name: str = Field(default="training set", min_length=1, max_length=120)
    project_id: str | None = None
    label_data_source_id: str = Field(description="The table with the entity keys, time and target.")
    key_map: dict[str, str] | None = Field(
        default=None,
        description="Entity key -> label column when the names differ, e.g. {\"customer_id\": \"client\"}.",
    )
    timestamp_column: str | None = Field(
        default=None, description="When each label was observed. Empty = as of now."
    )
    features: list[FeatureRef] = Field(min_length=1)
    engine: str = Field(
        default="auto",
        description="`auto` joins in the warehouse when the tables are there, `local` reads them here, "
        "`warehouse` requires the warehouse (409 otherwise).",
    )


class LookupSpec(BaseModel):
    feature_view_id: str
    features: list[str] | None = None
    key_map: dict[str, str] | None = Field(
        default=None, description="Entity key -> request field when the names differ."
    )


class LookupsBody(BaseModel):
    lookups: list[LookupSpec] = Field(default_factory=list, max_length=20)


# ------------------------------------------------------------------ helpers


def _limit_build(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "featstore-build",
        user.id,
        s.rate_limit_featstore_build,
        s.rate_limit_featstore_build_window_seconds,
    )


def _check_project(db: Session, user: Any, workspace_id: str, project_id: str | None) -> str | None:
    if not project_id:
        return None
    service.check_scope(db, user, workspace_id, project_id, write=True)
    return project_id


def _materialize_or_raise(db: Session, view: FeatureView, user: Any) -> dict[str, Any]:
    if view.status != "active" or not view.online_enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_online_disabled",
            "online serving is off for this feature view (or it is archived)",
        )
    outcome = online.materialize(db, view, trigger="manual", user_id=user.id)
    if outcome.error is not None:
        raise outcome.error
    return service.serialise_run(outcome.run)


def _matches(v: dict[str, Any], q: str) -> bool:
    q = q.lower()
    hay = [v["name"], v.get("description") or "", *v.get("tags", [])]
    hay += [f["name"] for f in v.get("features", [])]
    hay += [f.get("description") or "" for f in v.get("features", [])]
    return any(q in str(h).lower() for h in hay)


# ------------------------------------------------------------ feature views


@router.get("/workspaces/{workspace_id}/feature-views", summary="List and search feature views")
def list_feature_views(
    workspace_id: str,
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=200, description="Search names, descriptions, features, tags.")] = None,
    tag: str | None = None,
    project_id: str | None = None,
    include_archived: bool = False,
) -> dict[str, Any]:
    """The catalogue: newest version of every feature view the caller can see."""
    service.require_workspace(db, user, workspace_id, write=False)
    query = service.visible_views_query(db, user, workspace_id).where(FeatureView.is_latest.is_(True))
    if not include_archived:
        query = query.where(FeatureView.status == "active")
    if project_id:
        query = query.where(FeatureView.project_id == project_id)
    views = db.scalars(query.order_by(FeatureView.name)).all()
    items = [service.serialise(db, v) for v in views]
    if tag:
        items = [v for v in items if tag in v["tags"]]
    if q and q.strip():
        items = [v for v in items if _matches(v, q.strip())]
    return {"items": items}


@router.post(
    "/workspaces/{workspace_id}/feature-views",
    status_code=status.HTTP_201_CREATED,
    summary="Create a feature view",
)
def create_feature_view(
    workspace_id: str,
    body: FeatureViewCreate,
    request: Request,
    user: CurrentUser,
    db: DbSession,
) -> dict[str, Any]:
    """Define features over a data source: entity keys, optional event time, types, lookback."""
    from pycaret_server.billing.account_limits import check_feature_view_create

    service.require_workspace(db, user, workspace_id, write=True)
    project_id = _check_project(db, user, workspace_id, body.project_id)
    name = definition.check_name(body.name)
    if service.name_taken(db, workspace_id, name):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_name_taken",
            "a feature view with this name already exists; change it to make a new version",
        )
    check_feature_view_create(db, workspace_id)
    online_store = service.check_store(body.online_store)
    _ds, _frame, cols = service.source_columns(db, workspace_id, body.data_source_id)
    feats = definition.validate(
        cols,
        entity_keys=body.entity_keys,
        timestamp_column=body.timestamp_column or None,
        features=[f.model_dump() for f in body.features] if body.features else None,
    )
    view = FeatureView(
        workspace_id=workspace_id,
        project_id=project_id,
        name=name,
        version=1,
        is_latest=True,
        description=(body.description or "").strip() or None,
        owner_id=service.check_owner(db, workspace_id, body.owner_id) or user.id,
        tags=definition.clean_tags(body.tags),
        data_source_id=body.data_source_id,
        entity_keys=[str(k).strip() for k in body.entity_keys],
        timestamp_column=body.timestamp_column or None,
        features=feats,
        ttl_seconds=definition.check_ttl(body.ttl_seconds),
        online_enabled=body.online_enabled,
        online_store=online_store,
        created_by=user.id,
    )
    db.add(view)
    db.flush()
    if body.schedule is not None and body.online_enabled:
        service.set_schedule(db, view, body.schedule.model_dump(), user.id)
    db.commit()
    service.apply_schedule(db, view.schedule_job_id)
    out = service.serialise(db, view, detail=True)
    if body.materialize and body.online_enabled:
        _limit_build(request, user)
        out["materialization"] = _materialize_or_raise(db, view, user)
        db.refresh(view)
        out.update({k: v for k, v in service.serialise(db, view, detail=True).items() if k != "materialization"})
    return out


@router.get("/feature-views/{view_id}", summary="Get a feature view")
def get_feature_view(view_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Definition, freshness, schedule and the latest statistics of one version."""
    view = service.require_view(db, user, view_id)
    return service.serialise(db, view, detail=True)


@router.patch("/feature-views/{view_id}", summary="Update a feature view (new version on definition change)")
def update_feature_view(
    view_id: str,
    body: FeatureViewPatch,
    request: Request,
    user: CurrentUser,
    db: DbSession,
) -> dict[str, Any]:
    """Description, owner, tags, online flag, schedule and status change in place.

    A change of source, keys, timestamp, features or lookback creates the next
    version (returned); the previous one stays for what is pinned to it.
    """
    view = service.require_view(db, user, view_id, write=True)
    fields = body.model_fields_set
    removed_job: str | None = None
    definition_keys = {"data_source_id", "entity_keys", "timestamp_column", "features", "ttl_seconds"}
    changes: dict[str, Any] = {}
    for key in definition_keys & fields:
        value = getattr(body, key)
        if key == "features":
            value = [f.model_dump() for f in value] if value else None
            if value is None:
                continue
        if key == "ttl_seconds":
            value = value or None
        if key == "timestamp_column":
            value = value or None
        if key in ("data_source_id", "entity_keys") and not value:
            continue
        current = getattr(view, key)
        if key == "features":
            if [f["name"] for f in value] == [f["name"] for f in current or []] and all(
                (f.get("dtype") or c.get("dtype")) == c.get("dtype")
                for f, c in zip(value, current or [], strict=False)
            ):
                # Same columns and types: only descriptions change, in place.
                view.features = [
                    {**c, "description": (str(f.get("description") or "").strip()[:500] or None)}
                    for f, c in zip(value, current or [], strict=False)
                ]
                continue
        elif value == current:
            continue
        changes[key] = value
    if changes:
        view = service.new_version(db, view, changes, user.id)
    if "description" in fields:
        view.description = (body.description or "").strip() or None
    if "owner_id" in fields and body.owner_id:
        view.owner_id = service.check_owner(db, view.workspace_id, body.owner_id)
    if "tags" in fields:
        view.tags = definition.clean_tags(body.tags)
    if body.reset_baseline:
        view.baseline = None
    if body.status is not None and body.status != view.status:
        if body.status not in ("active", "archived"):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "featstore_status_invalid",
                "status must be active or archived",
            )
        if body.status == "active":
            from pycaret_server.billing.account_limits import check_feature_view_create

            if view.is_latest:
                check_feature_view_create(db, view.workspace_id)
        else:
            online.clear_online(db, view)
            removed_job = view.schedule_job_id
            service.set_schedule(db, view, None, user.id)
        view.status = body.status
    if body.online_store is not None and body.online_store != view.online_store:
        new_store = service.check_store(body.online_store)
        online.clear_online(db, view)
        view.online_store = new_store
        view.redis_generation = 0
        view.last_materialized_at = None
        view.last_materialization_status = None
    if body.online_enabled is not None and body.online_enabled != view.online_enabled:
        view.online_enabled = body.online_enabled
        if not body.online_enabled:
            online.clear_online(db, view)
            removed_job = removed_job or view.schedule_job_id
            service.set_schedule(db, view, None, user.id)
    if body.clear_schedule:
        removed_job = removed_job or view.schedule_job_id
        service.set_schedule(db, view, None, user.id)
    elif body.schedule is not None:
        if not view.online_enabled or view.status != "active":
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "featstore_online_disabled",
                "online serving is off for this feature view (or it is archived)",
            )
        service.set_schedule(db, view, body.schedule.model_dump(), user.id)
    db.commit()
    service.apply_schedule(db, view.schedule_job_id, removed=removed_job)
    out = service.serialise(db, view, detail=True)
    if body.materialize and view.online_enabled and view.status == "active":
        _limit_build(request, user)
        out["materialization"] = _materialize_or_raise(db, view, user)
        db.refresh(view)
        out.update({k: v for k, v in service.serialise(db, view, detail=True).items() if k != "materialization"})
    return out


@router.delete(
    "/feature-views/{view_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a feature view (every version)",
)
def delete_feature_view(view_id: str, user: CurrentUser, db: DbSession) -> Response:
    """Removes every version of the name and its online values. Refused while a deployment reads it."""
    view = service.require_view(db, user, view_id, write=True)
    versions = db.scalars(
        select(FeatureView).where(
            FeatureView.workspace_id == view.workspace_id, FeatureView.name == view.name
        )
    ).all()
    removed = service.delete_views(db, list(versions))
    db.commit()
    for job_id in removed:
        service.apply_schedule(db, None, removed=job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/feature-views/{view_id}/versions", summary="List the versions of a feature view")
def list_versions(view_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    view = service.require_view(db, user, view_id)
    rows = db.scalars(
        select(FeatureView)
        .where(FeatureView.workspace_id == view.workspace_id, FeatureView.name == view.name)
        .order_by(FeatureView.version.desc())
    ).all()
    return {"items": [service.serialise(db, v) for v in rows]}


@router.post("/feature-views/{view_id}/materialize", summary="Refresh the online store of a feature view")
def materialize_feature_view(
    view_id: str, request: Request, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """Reads the source, publishes the newest values per entity, records statistics and drift."""
    view = service.require_view(db, user, view_id, write=True)
    _limit_build(request, user)
    run = _materialize_or_raise(db, view, user)
    db.refresh(view)
    return {"materialization": run, "feature_view": service.serialise(db, view, detail=True)}


@router.get("/feature-views/{view_id}/materializations", summary="Refresh history of a feature view")
def list_materializations(
    view_id: str,
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    view = service.require_view(db, user, view_id)
    rows = db.scalars(
        select(FeatureMaterialization)
        .where(FeatureMaterialization.feature_view_id == view.id)
        .order_by(FeatureMaterialization.started_at.desc())
        .limit(limit)
    ).all()
    return {"items": [service.serialise_run(r) for r in rows]}


@router.get("/feature-views/{view_id}/stats", summary="Feature statistics and drift")
def feature_stats(view_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Statistics of the values in the online store and drift per feature against the baseline."""
    view = service.require_view(db, user, view_id)
    st = dict(view.stats or {})
    drift = st.pop("drift", None)
    baseline = view.baseline or {}
    return {
        "feature_view_id": view.id,
        "computed_at": service._iso(view.last_materialized_at),  # noqa: SLF001
        "stats": st or None,
        "drift": drift,
        "baseline_values": {k: len(v) for k, v in baseline.items()},
    }


@router.post("/feature-views/{view_id}/online", summary="Read online feature values")
def online_features(
    view_id: str, body: OnlineRequest, request: Request, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """The newest published values for each entity (``found``, ``missing``, ``expired``, ``no_key``)."""
    view = service.require_view(db, user, view_id)
    s = get_settings()
    enforce_limit(
        request,
        "featstore-online",
        user.id,
        s.rate_limit_featstore_online,
        s.rate_limit_featstore_online_window_seconds,
    )
    if len(body.entities) > online.MAX_ENTITIES:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "featstore_too_many_entities",
            f"ask for at most {online.MAX_ENTITIES} entities at once",
            max=online.MAX_ENTITIES,
        )
    results = online.get_online(db, view, body.entities, body.features)
    return {
        "feature_view_id": view.id,
        "name": view.name,
        "version": view.version,
        "freshness": service.freshness(db, view),
        "results": results,
    }


@router.get("/feature-views/{view_id}/lineage", summary="What uses a feature view")
def feature_view_lineage(view_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Training sets built from it, the experiments, runs and models trained on them, and deployments."""
    from pycaret_server.api.project_access import visible_project_ids

    view = service.require_view(db, user, view_id)
    return view_lineage(db, view, visible_project_ids(db, user, view.workspace_id))


# ----------------------------------------------------------- training sets


@router.get("/workspaces/{workspace_id}/training-sets", summary="List training sets")
def list_training_sets(workspace_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    from pycaret_server.api.project_access import visible_project_ids

    service.require_workspace(db, user, workspace_id, write=False)
    q = select(FeatureTrainingSet).where(FeatureTrainingSet.workspace_id == workspace_id)
    visible = visible_project_ids(db, user, workspace_id)
    if visible is not None:
        q = q.where(
            (FeatureTrainingSet.project_id.is_(None)) | (FeatureTrainingSet.project_id.in_(visible))
        )
    rows = db.scalars(q.order_by(FeatureTrainingSet.created_at.desc()).limit(500)).all()
    return {"items": [service.serialise_set(t) for t in rows]}


def _build(db: Session, user: Any, workspace_id: str, body: TrainingSetBody):  # noqa: ANN202
    return service.build_training_set(
        db,
        user,
        workspace_id,
        label_data_source_id=body.label_data_source_id,
        key_map=body.key_map,
        timestamp_column=body.timestamp_column,
        features=[f.model_dump() for f in body.features],
        engine=body.engine,
    )


@router.post("/workspaces/{workspace_id}/training-sets/preview", summary="Preview a training set")
def preview_training_set(
    workspace_id: str, body: TrainingSetBody, request: Request, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """The first rows of the point-in-time join and how many rows found values. Nothing is saved."""
    service.require_workspace(db, user, workspace_id, write=False)
    _limit_build(request, user)
    _labels, result, refs, _views = _build(db, user, workspace_id, body)
    head = result.frame.head(service.PREVIEW_ROWS)
    rows = [{str(k): definition.jsonable(v) for k, v in r.items()} for r in head.to_dict("records")]
    return {
        "columns": [str(c) for c in result.frame.columns],
        "rows": rows,
        "summary": service.summary_of(result, refs),
    }


@router.post(
    "/workspaces/{workspace_id}/training-sets",
    status_code=status.HTTP_201_CREATED,
    summary="Build a training set",
)
def create_training_set(
    workspace_id: str, body: TrainingSetBody, request: Request, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """Join the label table with feature views as of each label's time and save it as a dataset.

    The new dataset (``data_source_id``) can be used by experiments and the
    pipeline builder like any upload.
    """
    service.require_workspace(db, user, workspace_id, write=True)
    project_id = _check_project(db, user, workspace_id, body.project_id)
    _limit_build(request, user)
    _labels, result, refs, _views = _build(db, user, workspace_id, body)
    t = service.save_training_set(
        db,
        user,
        workspace_id,
        name=body.name.strip(),
        project_id=project_id,
        label_data_source_id=body.label_data_source_id,
        key_map={str(k): str(v) for k, v in (body.key_map or {}).items() if v},
        timestamp_column=body.timestamp_column,
        result=result,
        refs=refs,
    )
    db.commit()
    return service.serialise_set(t)


@router.get("/training-sets/{set_id}", summary="Get a training set")
def get_training_set(set_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    t = db.get(FeatureTrainingSet, set_id)
    if t is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "featstore_set_not_found", "training set not found")
    try:
        service.check_scope(db, user, t.workspace_id, t.project_id, write=False)
    except ApiError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "featstore_set_not_found", "training set not found"
            ) from exc
        raise
    out = service.serialise_set(t)
    ds = db.get(DataSource, t.output_data_source_id) if t.output_data_source_id else None
    out["data_source_name"] = ds.name if ds is not None else None
    return out


# -------------------------------------------------------- deployment lookups


def _serialise_lookup(db: Session, lk: DeploymentFeatureLookup) -> dict[str, Any]:
    view = db.get(FeatureView, lk.feature_view_id)
    return {
        "id": lk.id,
        "feature_view_id": lk.feature_view_id,
        "feature_view": view.name if view else None,
        "version": view.version if view else None,
        "entity_keys": list(view.entity_keys) if view else [],
        "features": list(lk.features or []),
        "key_map": dict(lk.key_map or {}),
        "freshness": service.freshness(db, view) if view else None,
    }


@router.get("/deployments/{deployment_id}/feature-lookups", summary="List a deployment's feature lookups")
def get_feature_lookups(deployment_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Features the deployment reads from the online store, so callers send only the entity key."""
    d = service.deployment_for_lookups(db, user, deployment_id, write=False)
    rows = db.scalars(
        select(DeploymentFeatureLookup).where(DeploymentFeatureLookup.deployment_id == d.id)
    ).all()
    return {"items": [_serialise_lookup(db, lk) for lk in rows]}


@router.put("/deployments/{deployment_id}/feature-lookups", summary="Set a deployment's feature lookups")
def put_feature_lookups(
    deployment_id: str, body: LookupsBody, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """Replace the lookups (an empty list removes them).

    At prediction time (REST, batch file, scheduled), each row's entity key is
    read from the request field (``key_map``, default: the key's own name) and
    the listed features are filled from the online store when the caller did
    not send them.
    """
    d = service.deployment_for_lookups(db, user, deployment_id, write=True)
    prepared: list[DeploymentFeatureLookup] = []
    seen: set[str] = set()
    for spec in body.lookups:
        view = service.require_view(db, user, spec.feature_view_id)
        if view.workspace_id != d.workspace_id:
            raise service.view_not_found()
        if view.id in seen:
            continue
        seen.add(view.id)
        names = [f["name"] for f in view.features]
        unknown = [f for f in spec.features or [] if f not in names]
        if unknown:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "featstore_feature_unknown",
                f"the feature view {view.name} has no feature named {unknown[0]}",
                view=view.name,
                feature=unknown[0],
            )
        key_map = {
            str(k): str(v).strip()
            for k, v in (spec.key_map or {}).items()
            if k in view.entity_keys and str(v).strip()
        }
        prepared.append(
            DeploymentFeatureLookup(
                deployment_id=d.id,
                feature_view_id=view.id,
                workspace_id=d.workspace_id,
                features=list(spec.features or names),
                key_map=key_map,
                created_by=user.id,
            )
        )
    db.execute(delete(DeploymentFeatureLookup).where(DeploymentFeatureLookup.deployment_id == d.id))
    for lk in prepared:
        db.add(lk)
        record_edge(
            db,
            d.workspace_id,
            ("feature_view", lk.feature_view_id),
            ("deployment", d.id),
            "served_to",
            {"features": lk.features},
        )
    db.commit()
    rows = db.scalars(
        select(DeploymentFeatureLookup).where(DeploymentFeatureLookup.deployment_id == d.id)
    ).all()
    return {"items": [_serialise_lookup(db, lk) for lk in rows]}
