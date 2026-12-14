"""Feature platform routes (tag ``feature-store``): streaming ingestion, request-time transforms,
online store backends, warehouse join plans.

- ``GET  /feature-store/backends``                         online stores available on this server
- ``GET  /feature-views/{id}/online-benchmark``            read latency of the view's store
- ``GET|POST /feature-views/{id}/streams``                 push ingestion of feature rows (Redis Streams, Kafka, platform)
- ``PATCH|DELETE /feature-streams/{id}``                   start / stop / change / remove one
- ``GET /feature-streams/{id}``                            state, counters, newest rejections
- ``GET|POST /workspaces/{ws}/feature-transforms``         on-demand transform sets
- ``GET|PATCH|DELETE /feature-transforms/{id}``
- ``POST /workspaces/{ws}/feature-transforms/preview``     run formulas over sample rows (nothing saved)
- ``GET|PUT /deployments/{id}/feature-transforms``         transform sets a deployment applies at prediction time
- ``POST /workspaces/{ws}/training-sets/sql``              the warehouse statement of a training set

Access follows the feature store (``featstore.service``): project roles inside a project, workspace
roles otherwise; demo accounts cannot write.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.api import serving as serving_api
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.crypto import encrypt
from pycaret_server.db import Deployment, DeploymentFeatureLookup, FeatureView, get_db
from pycaret_server.errors import ApiError
from pycaret_server.featstore import online, service, stores, transforms
from pycaret_server.featstore.models import (
    DeploymentFeatureTransform,
    FeatureStreamIngest,
    FeatureTransform,
)
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.serving_ops.streams import consumer as stream_consumer
from pycaret_server.serving_ops.streams.sources import SourceUnavailable, kafka_available

router = APIRouter(tags=["feature-store"])
DbSession = Annotated[Session, Depends(get_db)]


# ------------------------------------------------------------------ schemas


class FieldSpec(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="A request field or a looked-up feature.")
    dtype: str = Field(default="float", description="int, float, string, bool or timestamp.")


class FormulaSpec(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="The new feature's name.")
    expr: str = Field(min_length=1, max_length=transforms.MAX_EXPR_CHARS, description="A formula, e.g. `amount / (1 + items)`.")
    dtype: str = "float"
    description: str | None = Field(default=None, max_length=300)


class TransformBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    project_id: str | None = None
    inputs: list[FieldSpec] = Field(default_factory=list, max_length=transforms.MAX_INPUTS)
    outputs: list[FormulaSpec] = Field(min_length=1, max_length=transforms.MAX_OUTPUTS)


class TransformPatch(BaseModel):
    description: str | None = Field(default=None, max_length=4000)
    inputs: list[FieldSpec] | None = Field(default=None, max_length=transforms.MAX_INPUTS)
    outputs: list[FormulaSpec] | None = Field(default=None, min_length=1, max_length=transforms.MAX_OUTPUTS)


class PreviewBody(BaseModel):
    inputs: list[FieldSpec] = Field(default_factory=list, max_length=transforms.MAX_INPUTS)
    outputs: list[FormulaSpec] = Field(min_length=1, max_length=transforms.MAX_OUTPUTS)
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=50, description="Sample request rows.")


class TransformRef(BaseModel):
    transform_id: str


class DeploymentTransformsBody(BaseModel):
    transforms: list[TransformRef] = Field(default_factory=list, max_length=10)


class SqlBody(BaseModel):
    label_data_source_id: str
    key_map: dict[str, str] | None = None
    timestamp_column: str | None = None
    features: list[dict[str, Any]] = Field(min_length=1, description="`[{feature_view_id, features?}]`.")


# ------------------------------------------------------------------ backends


@router.get("/feature-store/backends", summary="Online store backends of this server")
def backends(user: CurrentUser) -> dict[str, Any]:
    """`db` is always there; `redis` needs a Redis address (`PYCARET_FEATURE_REDIS_URL` or the platform Redis)
    and the `redis` package. Also the in-process cache settings."""
    s = get_settings()
    return {
        "db": {"available": True},
        "redis": stores.redis_status(),
        "cache": {"seconds": s.feature_cache_seconds, "max_entries": s.feature_cache_max_entries, **stores.CACHE.stats()},
        "kafka_available": kafka_available(),
        "platform_streams_available": s.runs_backend == "redis",
    }


@router.get("/feature-views/{view_id}/online-benchmark", summary="Read latency of a feature view's online store")
def online_benchmark(
    view_id: str,
    request: Request,
    user: CurrentUser,
    db: DbSession,
    samples: Annotated[int, Query(ge=10, le=1000)] = 200,
) -> dict[str, Any]:
    """Reads stored entities one at a time (cache bypassed) and returns p50 / p95 / p99 in milliseconds."""
    view = service.require_view(db, user, view_id)
    s = get_settings()
    enforce_limit(
        request, "featstore-build", user.id, s.rate_limit_featstore_build, s.rate_limit_featstore_build_window_seconds
    )
    return {"feature_view_id": view.id, **online.benchmark(db, view, samples)}


# ------------------------------------------------------------------- streams


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


def serialise_stream(c: FeatureStreamIngest) -> dict[str, Any]:
    cfg = dict(c.config or {})
    return {
        "id": c.id,
        "feature_view_id": c.feature_view_id,
        "name": c.name,
        "kind": c.kind,
        "input": cfg.get("input"),
        "group": cfg.get("group"),
        "start": cfg.get("start") or "latest",
        "max_batch": cfg.get("max_batch"),
        "max_per_second": cfg.get("max_per_second"),
        "hosts": cfg.get("hosts"),
        "has_secret": bool(c.secret),
        "suite_id": c.suite_id,
        "enabled": c.enabled,
        "state": c.state,
        "processed_messages": c.processed_messages,
        "processed_rows": c.processed_rows,
        "rejected_rows": c.rejected_rows,
        "error_count": c.error_count,
        "last_error": c.last_error,
        "last_message_at": _iso(c.last_message_at),
        "recent_rejects": list(c.recent_rejects or []),
        "created_at": _iso(c.created_at),
    }


def _stream(db: Session, user: Any, stream_id: str, *, write: bool) -> tuple[FeatureStreamIngest, FeatureView]:
    c = db.get(FeatureStreamIngest, stream_id)
    view = db.get(FeatureView, c.feature_view_id) if c is not None else None
    if c is None or view is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "featstore_stream_not_found", "feature stream not found")
    try:
        service.check_scope(db, user, c.workspace_id, view.project_id, write=write)
    except ApiError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "featstore_stream_not_found", "feature stream not found"
            ) from exc
        raise
    return c, view


def _check_suite(db: Session, workspace_id: str, suite_id: str | None) -> str | None:
    if not suite_id:
        return None
    from pycaret_server.dataval.models import DataSuite

    suite = db.get(DataSuite, suite_id)
    if suite is None or suite.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "validation_suite_not_found", "validation suite not found")
    return suite_id


@router.get("/feature-views/{view_id}/streams", summary="List the feature streams of a view")
def list_streams(view_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Consumers that push feature rows from Redis Streams, Kafka or the platform's Redis into the view's online store."""
    view = service.require_view(db, user, view_id)
    rows = db.scalars(
        select(FeatureStreamIngest)
        .where(FeatureStreamIngest.feature_view_id == view.id)
        .order_by(FeatureStreamIngest.created_at)
    ).all()
    from pycaret_server.billing.account_limits import feature_stream_count
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, view.workspace_id)
    return {
        "items": [serialise_stream(c) for c in rows],
        "limits": {
            "max_feature_stream_ingests": None if limits is None else limits.max_feature_stream_ingests,
            "streams": feature_stream_count(db, view.workspace_id),
        },
        "platform_available": get_settings().runs_backend == "redis",
        "kafka_available": kafka_available(),
    }


@router.post(
    "/feature-views/{view_id}/streams",
    status_code=status.HTTP_201_CREATED,
    summary="Add a feature stream",
)
def create_stream(view_id: str, payload: dict[str, Any], user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Body: `{name, kind (platform|redis_streams|kafka), input, group?, start?, max_batch?, max_per_second?,
    url? (Redis), hosts? (Kafka), username?, password?, security_protocol?, suite_id?}`.

    Each message carries rows with the entity key(s), the event time and any of the view's features
    (`{"rows": [...]}` or one object). Created stopped; start it with PATCH `{enabled: true}`.
    `suite_id` judges every row with that validation suite's row-level rules and quarantines the ones that fail.
    """
    from pycaret_server.billing.account_limits import check_feature_stream_create

    view = service.require_view(db, user, view_id, write=True)
    if view.status != "active" or not view.online_enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_online_disabled",
            "online serving is off for this feature view (or it is archived)",
        )
    check_feature_stream_create(db, view.workspace_id)
    payload = payload or {}
    settings = get_settings()
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "stream_consumer_name_invalid",
            "give the consumer a name of 1 to 80 characters",
        )
    kind = payload.get("kind")
    if kind not in stream_consumer.KINDS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "stream_kind_invalid", "kind must be platform, redis_streams or kafka"
        )
    if kind == "platform" and settings.runs_backend != "redis":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "stream_backend_unavailable",
            "this server has no Redis for platform streams; use an external broker",
        )
    if kind == "kafka" and not kafka_available():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "stream_kafka_unavailable",
            "Kafka is not installed on this server (server extra 'kafka')",
        )
    start = payload.get("start") or "latest"
    if start not in stream_consumer.STARTS:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "stream_start_invalid", "start must be latest or earliest")
    config: dict[str, Any] = {
        "input": serving_api._stream_name(payload, "input", required=True),  # noqa: SLF001
        "group": serving_api._stream_name(payload, "group", required=False),  # noqa: SLF001
        "start": start,
        "max_batch": serving_api._num(payload, "max_batch", 1, settings.stream_max_batch, integer=True)  # noqa: SLF001
        if payload.get("max_batch") is not None
        else min(100, settings.stream_max_batch),
        "max_per_second": serving_api._num(  # noqa: SLF001
            payload, "max_per_second", 1, settings.stream_max_per_second, integer=True
        )
        if payload.get("max_per_second") is not None
        else min(100, settings.stream_max_per_second),
    }
    secret: str | None = None
    try:
        from pycaret_server.serving_ops.streams.hosts import check_broker_url

        if kind == "redis_streams":
            url = payload.get("url")
            if not isinstance(url, str):
                raise SourceUnavailable("stream_url_invalid", "missing url")
            check_broker_url("redis_streams", url, resolve=False)
            secret = url
        elif kind == "kafka":
            hosts = payload.get("hosts")
            if not isinstance(hosts, str) or len(hosts) > 2000:
                raise SourceUnavailable("stream_url_invalid", "missing hosts")
            check_broker_url("kafka", hosts, resolve=False)
            config["hosts"] = hosts
            proto = payload.get("security_protocol")
            if proto is not None and proto not in stream_consumer.SECURITY_PROTOCOLS:
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "stream_security_protocol_invalid",
                    "security_protocol must be PLAINTEXT, SSL, SASL_PLAINTEXT or SASL_SSL",
                )
            config["security_protocol"] = proto
            username = payload.get("username")
            if isinstance(username, str) and username:
                config["username"] = username[:200]
            password = payload.get("password")
            if isinstance(password, str) and password:
                secret = password
    except SourceUnavailable as exc:
        raise serving_api._source_error(exc) from exc  # noqa: SLF001
    c = FeatureStreamIngest(
        workspace_id=view.workspace_id,
        feature_view_id=view.id,
        name=name.strip(),
        kind=kind,
        config=config,
        secret=encrypt(secret) if secret else None,
        suite_id=_check_suite(db, view.workspace_id, payload.get("suite_id")),
        enabled=False,
        state="stopped",
        created_by=user.id,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return serialise_stream(c)


@router.get("/feature-streams/{stream_id}", summary="Get a feature stream")
def get_stream(stream_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    c, _view = _stream(db, user, stream_id, write=False)
    return serialise_stream(c)


@router.patch("/feature-streams/{stream_id}", summary="Change a feature stream")
def patch_stream(stream_id: str, payload: dict[str, Any], user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """`name`, `max_batch`, `max_per_second`, `suite_id` (`null` removes it), `enabled` (start / stop)."""
    c, view = _stream(db, user, stream_id, write=True)
    payload = payload or {}
    settings = get_settings()
    cfg = dict(c.config or {})
    if "name" in payload:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "stream_consumer_name_invalid",
                "give the consumer a name of 1 to 80 characters",
            )
        c.name = name.strip()
    if "max_batch" in payload:
        cfg["max_batch"] = serving_api._num(payload, "max_batch", 1, settings.stream_max_batch, integer=True)  # noqa: SLF001
    if "max_per_second" in payload:
        cfg["max_per_second"] = serving_api._num(  # noqa: SLF001
            payload, "max_per_second", 1, settings.stream_max_per_second, integer=True
        )
    if "suite_id" in payload:
        c.suite_id = _check_suite(db, c.workspace_id, payload.get("suite_id"))
    c.config = cfg
    if "enabled" in payload:
        c.enabled = bool(payload.get("enabled"))
        if c.enabled:
            if view.status != "active" or not view.online_enabled:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "featstore_online_disabled",
                    "online serving is off for this feature view (or it is archived)",
                )
            c.last_error = None
            if c.state == "error":
                c.state = "stopped"
        else:
            c.state = "stopped"
    db.commit()
    db.refresh(c)
    return serialise_stream(c)


@router.delete("/feature-streams/{stream_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a feature stream")
def delete_stream(stream_id: str, user: CurrentUser, db: DbSession) -> None:
    """A running stream stops within a few seconds."""
    c, _view = _stream(db, user, stream_id, write=True)
    db.delete(c)
    db.commit()


# ---------------------------------------------------------------- transforms


def _transform_not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "featstore_transform_not_found", "transform set not found")


def serialise_transform(t: FeatureTransform) -> dict[str, Any]:
    return {
        "id": t.id,
        "workspace_id": t.workspace_id,
        "project_id": t.project_id,
        "name": t.name,
        "description": t.description,
        "inputs": list(t.inputs or []),
        "outputs": list(t.outputs or []),
        "owner_id": t.owner_id,
        "created_at": _iso(t.created_at),
        "updated_at": _iso(t.updated_at),
    }


def _require_transform(db: Session, user: Any, transform_id: str, *, write: bool = False) -> FeatureTransform:
    t = db.get(FeatureTransform, transform_id)
    if t is None:
        raise _transform_not_found()
    try:
        service.check_scope(db, user, t.workspace_id, t.project_id, write=write)
    except ApiError as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise _transform_not_found() from exc
        raise
    return t


@router.get("/workspaces/{workspace_id}/feature-transforms", summary="List on-demand transform sets")
def list_transforms(workspace_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Named sets of formulas computed at request time (e.g. a ratio of two request fields)."""
    from pycaret_server.api.project_access import visible_project_ids
    from pycaret_server.billing import plans

    service.require_workspace(db, user, workspace_id, write=False)
    q = select(FeatureTransform).where(FeatureTransform.workspace_id == workspace_id)
    visible = visible_project_ids(db, user, workspace_id)
    if visible is not None:
        q = q.where((FeatureTransform.project_id.is_(None)) | (FeatureTransform.project_id.in_(visible)))
    rows = db.scalars(q.order_by(FeatureTransform.name)).all()
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return {
        "items": [serialise_transform(t) for t in rows],
        "limits": {"max_feature_transforms": None if limits is None else limits.max_feature_transforms},
        "max_rows_per_request": get_settings().feature_transform_max_rows,
    }


@router.post(
    "/workspaces/{workspace_id}/feature-transforms",
    status_code=status.HTTP_201_CREATED,
    summary="Create an on-demand transform set",
)
def create_transform(workspace_id: str, body: TransformBody, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Each formula is parsed when saved (own parser; nothing is executed as code) and may read the
    declared inputs and the outputs before it."""
    from pycaret_server.billing.account_limits import check_feature_transform_create

    service.require_workspace(db, user, workspace_id, write=True)
    if body.project_id:
        service.check_scope(db, user, workspace_id, body.project_id, write=True)
    name = transforms.check_name(body.name)
    taken = db.scalar(
        select(func.count())
        .select_from(FeatureTransform)
        .where(FeatureTransform.workspace_id == workspace_id, FeatureTransform.name == name)
    )
    if taken:
        raise ApiError(
            status.HTTP_409_CONFLICT, "featstore_transform_name_taken", "a transform set with this name already exists"
        )
    check_feature_transform_create(db, workspace_id)
    ins, outs = transforms.validate([i.model_dump() for i in body.inputs], [o.model_dump() for o in body.outputs])
    t = FeatureTransform(
        workspace_id=workspace_id,
        project_id=body.project_id or None,
        name=name,
        description=(body.description or "").strip() or None,
        inputs=ins,
        outputs=outs,
        owner_id=user.id,
        created_by=user.id,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return serialise_transform(t)


@router.post("/workspaces/{workspace_id}/feature-transforms/preview", summary="Preview transform formulas")
def preview_transform(
    workspace_id: str, body: PreviewBody, request: Request, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """Runs the formulas over sample rows and returns each row's outputs. Nothing is saved."""
    service.require_workspace(db, user, workspace_id, write=False)
    s = get_settings()
    enforce_limit(
        request, "featstore-build", user.id, s.rate_limit_featstore_build, s.rate_limit_featstore_build_window_seconds
    )
    ins, outs = transforms.validate([i.model_dump() for i in body.inputs], [o.model_dump() for o in body.outputs])
    values, errors = transforms.run(body.rows, ins, outs)
    return {"rows": values, "errors": errors}


@router.get("/feature-transforms/{transform_id}", summary="Get a transform set")
def get_transform(transform_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    t = _require_transform(db, user, transform_id)
    out = serialise_transform(t)
    out["deployments"] = [
        {"id": d.id, "name": d.name}
        for d in db.scalars(
            select(Deployment)
            .join(DeploymentFeatureTransform, DeploymentFeatureTransform.deployment_id == Deployment.id)
            .where(DeploymentFeatureTransform.transform_id == t.id)
        ).all()
    ]
    return out


@router.patch("/feature-transforms/{transform_id}", summary="Update a transform set")
def update_transform(transform_id: str, body: TransformPatch, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Changes apply to every deployment that uses the set from the next prediction."""
    t = _require_transform(db, user, transform_id, write=True)
    fields = body.model_fields_set
    if "description" in fields:
        t.description = (body.description or "").strip() or None
    if "inputs" in fields or "outputs" in fields:
        ins = [i.model_dump() for i in body.inputs] if body.inputs is not None else list(t.inputs or [])
        outs = [o.model_dump() for o in body.outputs] if body.outputs is not None else list(t.outputs or [])
        t.inputs, t.outputs = transforms.validate(ins, outs)
    db.commit()
    db.refresh(t)
    return serialise_transform(t)


@router.delete(
    "/feature-transforms/{transform_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a transform set"
)
def delete_transform(transform_id: str, user: CurrentUser, db: DbSession) -> None:
    """Refused while a deployment applies it."""
    t = _require_transform(db, user, transform_id, write=True)
    in_use = db.scalar(
        select(func.count())
        .select_from(DeploymentFeatureTransform)
        .where(DeploymentFeatureTransform.transform_id == t.id)
    )
    if in_use:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_transform_in_use",
            "a deployment applies this transform set; remove it from the deployment first",
        )
    db.delete(t)
    db.commit()


@router.get("/deployments/{deployment_id}/feature-transforms", summary="List a deployment's transform sets")
def get_deployment_transforms(deployment_id: str, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Transform sets applied after the feature lookups at prediction time, in order."""
    d = service.deployment_for_lookups(db, user, deployment_id, write=False)
    return {"items": [serialise_transform(t) for t in online.transforms_of(db, d)]}


@router.put("/deployments/{deployment_id}/feature-transforms", summary="Set a deployment's transform sets")
def put_deployment_transforms(
    deployment_id: str, body: DeploymentTransformsBody, user: CurrentUser, db: DbSession
) -> dict[str, Any]:
    """Replace the list (empty removes them). A value the caller sends for an output name wins."""
    d = service.deployment_for_lookups(db, user, deployment_id, write=True)
    chosen: list[FeatureTransform] = []
    seen: set[str] = set()
    for ref in body.transforms:
        t = _require_transform(db, user, ref.transform_id)
        if t.workspace_id != d.workspace_id:
            raise _transform_not_found()
        if t.id not in seen:
            seen.add(t.id)
            chosen.append(t)
    db.execute(delete(DeploymentFeatureTransform).where(DeploymentFeatureTransform.deployment_id == d.id))
    for i, t in enumerate(chosen):
        db.add(
            DeploymentFeatureTransform(
                deployment_id=d.id, transform_id=t.id, workspace_id=d.workspace_id, position=i, created_by=user.id
            )
        )
    db.commit()
    return {"items": [serialise_transform(t) for t in online.transforms_of(db, d)]}


# ------------------------------------------------------------------ warehouse


@router.post("/workspaces/{workspace_id}/training-sets/sql", summary="Warehouse SQL of a training set")
def training_set_sql(workspace_id: str, body: SqlBody, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    """The SQL statement the point-in-time join would run in the warehouse (nothing is executed),
    or why it cannot run there (`reason`)."""
    service.require_workspace(db, user, workspace_id, write=False)
    return service.plan_sql(
        db,
        user,
        workspace_id,
        label_data_source_id=body.label_data_source_id,
        key_map=body.key_map,
        timestamp_column=body.timestamp_column,
        features=body.features,
    )
