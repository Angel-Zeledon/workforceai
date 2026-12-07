"""Product recommenders: "what should I suggest to this customer?".

  GET    /workspaces/{ws}/recommenders        list (viewer+)
  POST   /workspaces/{ws}/recommenders        build one from an orders / interactions table (editor+)
  GET    /recommenders/{id}                   details and offline evaluation (viewer+)
  DELETE /recommenders/{id}                   remove (editor+)
  POST   /recommenders/{id}/recommend         suggestions for one customer (cold start: best sellers)
  POST   /recommenders/{id}/similar           "customers who bought this also bought"

Training runs inside the request (bounded: rows, customers, products and a
wall-clock budget, with sampling that is reported back). The factors are kept
as one compressed blob on the row; a small in-process cache serves
``recommend`` without touching the database blob on every call.
"""

from __future__ import annotations

import base64
import io
import threading
import time
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import own_data_source_id, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, Recommender, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.recsys import engine

router = APIRouter(tags=["recommenders"])

MAX_BLOB_BYTES = 16 * 1024 * 1024
READ_ROWS = 1_500_000  # rows read from the table before aggregating into pairs
CACHE_SIZE = 8

_cache: OrderedDict[tuple[str, str], engine.Model] = OrderedDict()
_lock = threading.Lock()
_building: set[str] = set()  # workspaces with a build running in this process
MAX_BUILDS = 2  # builds running at once in this process, whatever the workspace


class RecommenderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="A name for this recommender.")
    data_source_id: str = Field(description="An uploaded table of orders or interactions.")
    user_column: str = Field(min_length=1, max_length=200, description="Column that identifies the customer.")
    item_column: str = Field(min_length=1, max_length=200, description="Column that identifies the product.")
    value_column: str | None = Field(
        None,
        max_length=200,
        description="Optional quantity, amount or rating. Empty: every row counts once.",
    )
    time_column: str | None = Field(
        None,
        max_length=200,
        description="Optional date. When given, the latest purchases of each customer are held out to test.",
    )
    method: str = Field("auto", pattern="^(auto|als|svd)$", description="auto tries both and keeps the better.")
    k: int = Field(10, ge=1, le=50, description="How many suggestions the test measures (precision@k).")


class RecommendRequest(BaseModel):
    user: str = Field(min_length=1, max_length=200, description="The customer id, as in the table.")
    k: int = Field(10, ge=1, le=50, description="How many products to return.")
    exclude_seen: bool = Field(True, description="Leave out products the customer already bought.")


class SimilarRequest(BaseModel):
    item: str = Field(min_length=1, max_length=200, description="The product id, as in the table.")
    k: int = Field(10, ge=1, le=50)


def _serialise(r: Recommender) -> dict[str, Any]:
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "data_source_id": r.data_source_id,
        "name": r.name,
        "user_column": r.user_column,
        "item_column": r.item_column,
        "value_column": r.value_column,
        "time_column": r.time_column,
        "method": r.method,
        "k": r.k,
        "n_users": r.n_users,
        "n_items": r.n_items,
        "n_interactions": r.n_interactions,
        "metrics": r.metrics,
        "created_at": r.created_at,
        "created_by": r.created_by,
        "endpoint": f"/api/v1/recommenders/{r.id}/recommend",
    }


def _get(db: Session, recommender_id: str, user: Any) -> Recommender:
    r = db.get(Recommender, recommender_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "recsys_not_found", "recommender not found")
    try:
        _require_access(user, db, r.workspace_id)
    except ApiError:
        # Same answer as a missing one: do not reveal other workspaces' ids.
        raise ApiError(status.HTTP_404_NOT_FOUND, "recsys_not_found", "recommender not found") from None
    return r


def _model(db: Session, r: Recommender) -> engine.Model:
    key = (r.id, r.updated_at.isoformat())
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
            return hit
    encoded = db.scalar(select(Recommender.model_b64).where(Recommender.id == r.id))
    if not encoded:
        raise ApiError(status.HTTP_404_NOT_FOUND, "recsys_not_found", "recommender not found")
    model = engine.Model.from_bytes(base64.b64decode(encoded))
    with _lock:
        for old in [k for k in _cache if k[0] == r.id]:
            _cache.pop(old, None)
        _cache[key] = model
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return model


def _begin_build(workspace_id: str) -> None:
    """One build per workspace and ``MAX_BUILDS`` per process at a time (CPU heavy); else 429."""
    with _lock:
        if workspace_id in _building or len(_building) >= MAX_BUILDS:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "recsys_build_busy",
                "another recommender is being built right now; try again in a moment",
                headers={"Retry-After": "30"},
            )
        _building.add(workspace_id)


def _end_build(workspace_id: str) -> None:
    with _lock:
        _building.discard(workspace_id)


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _read_table(db: Session, ds: DataSource, columns: list[str]) -> Any:
    """The chosen columns of an uploaded table (CSV or Parquet), capped in rows."""
    import pandas as pd

    from pycaret_server.datasources.uploads import UPLOAD_KINDS, read_upload_bytes, upload_uri

    cfg = ds.config or {}
    uri = upload_uri(cfg) if ds.kind in UPLOAD_KINDS else None
    if not uri:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_source_unreadable",
            "this data source cannot be read; upload the table as a file",
        )
    try:
        blob = read_upload_bytes(cfg, workspace_id=ds.workspace_id, db=db)
        if uri.endswith(".parquet"):
            frame = pd.read_parquet(io.BytesIO(blob))
            have = set(frame.columns)
            missing = [c for c in columns if c not in have]
            if missing:
                raise KeyError(missing[0])
            return frame[columns].head(READ_ROWS)
        head = list(pd.read_csv(io.BytesIO(blob), nrows=0).columns)
        missing = [c for c in columns if c not in head]
        if missing:
            raise KeyError(missing[0])
        return pd.read_csv(io.BytesIO(blob), usecols=columns, nrows=READ_ROWS, low_memory=False)
    except KeyError as exc:
        column = str(exc.args[0])
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_columns_invalid",
            f"the table has no column {column!r}",
            column=column,
        ) from None
    except ApiError:
        raise
    except Exception:  # noqa: BLE001 - corrupt file, driver errors: never leak details
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_source_unreadable",
            "this data source cannot be read; upload the table as a file",
        ) from None


@router.get("/workspaces/{workspace_id}/recommenders", summary="List recommenders")
def list_recommenders(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """Recommenders of a workspace, newest first (any member)."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(Recommender)
        .where(Recommender.workspace_id == workspace_id)
        .order_by(Recommender.created_at.desc())
    ).all()
    return [_serialise(r) for r in rows]


@router.post(
    "/workspaces/{workspace_id}/recommenders",
    status_code=status.HTTP_201_CREATED,
    summary="Build a recommender from an orders table",
)
def create_recommender(
    workspace_id: str,
    body: RecommenderCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Learn from who bought what, test it on held-out purchases, and keep it ready to serve.

    The answer carries the offline test: precision@k and recall@k of the model
    next to simply recommending the best sellers, and the catalogue coverage.
    Tables larger than the limits are sampled and the answer says how.
    """
    s = get_settings()
    is_demo = demo.is_demo(user)
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(
        request,
        "recsys-train",
        str(user.id),
        s.rate_limit_recsys_train_demo if is_demo else s.rate_limit_recsys_train,
        s.rate_limit_recsys_train_window_seconds,
    )
    limit = s.recsys_per_workspace_demo if is_demo else s.recsys_per_workspace
    count = db.scalar(select(func.count()).select_from(Recommender).where(Recommender.workspace_id == workspace_id))
    if (count or 0) >= limit:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "recsys_limit",
            f"this workspace already has {limit} recommenders; delete one first",
            limit=limit,
        )
    name = body.name.strip()
    if not name:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "recsys_columns_invalid", "the name is empty", column="name"
        )
    if db.scalar(select(Recommender.id).where(Recommender.workspace_id == workspace_id, Recommender.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "recsys_name_taken", "a recommender with this name already exists")
    own_data_source_id(db, workspace_id, body.data_source_id)
    ds = db.get(DataSource, body.data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if body.user_column == body.item_column:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_same_column",
            "the customer and the product must be different columns",
        )
    cols = [body.user_column, body.item_column]
    for extra in (body.value_column, body.time_column):
        if extra and extra not in cols:
            cols.append(extra)
    _begin_build(workspace_id)
    try:
        return _build_and_store(db, user, workspace_id, body, ds, cols, is_demo)
    finally:
        _end_build(workspace_id)


def _build_and_store(
    db: Session, user: Any, workspace_id: str, body: RecommenderCreate, ds: DataSource, cols: list[str], is_demo: bool
) -> dict[str, Any]:
    """Read, train and save. Runs in the threadpool (the route is a plain ``def``), never on the event loop."""
    s = get_settings()
    started = time.monotonic()
    name = body.name.strip()
    frame = _read_table(db, ds, cols)
    caps = engine.Caps(
        interactions=s.recsys_max_interactions_demo if is_demo else s.recsys_max_interactions,
        users=s.recsys_max_users,
        items=s.recsys_max_items,
        seconds=s.recsys_train_seconds,
    )
    try:
        prepared = engine.prepare(
            frame, body.user_column, body.item_column, body.value_column, body.time_column, caps
        )
        # The budget covers reading and preparing the table too.
        left = caps.seconds - (time.monotonic() - started)
        if left <= 0:
            raise engine.TimeBudgetExceeded
        model, metrics = engine.build(prepared, body.method, body.k, seconds=left)
    except engine.DataError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_too_few_interactions",
            "not enough purchases to learn from",
            rows=exc.params.get("rows", 0),
            users=exc.params.get("users", 0),
            items=exc.params.get("items", 0),
            minimum=engine.MIN_INTERACTIONS,
        ) from None
    except engine.TimeBudgetExceeded:
        seconds = int(caps.seconds)
        raise ApiError(
            status.HTTP_408_REQUEST_TIMEOUT,
            "recsys_time_budget",
            f"building took longer than {seconds} seconds; use a smaller table",
            seconds=seconds,
        ) from None
    blob = model.to_bytes()
    if len(blob) > MAX_BLOB_BYTES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_too_big",
            "the trained recommender is too large; use fewer customers or products",
        )
    row = Recommender(
        workspace_id=workspace_id,
        data_source_id=ds.id,
        name=name,
        user_column=body.user_column,
        item_column=body.item_column,
        value_column=body.value_column,
        time_column=body.time_column,
        method=metrics["method"],
        k=body.k,
        n_users=len(model.users),
        n_items=len(model.items),
        n_interactions=int(model.seen.nnz),
        metrics=metrics,
        model_b64=base64.b64encode(blob).decode("ascii"),
        created_by=user.id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(status.HTTP_409_CONFLICT, "recsys_name_taken", "a recommender with this name already exists") from None
    db.refresh(row)
    return _serialise(row)


@router.get("/recommenders/{recommender_id}", summary="Recommender details")
def get_recommender(
    recommender_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """The columns used, sizes and the offline evaluation."""
    return _serialise(_get(db, recommender_id, user))


@router.delete("/recommenders/{recommender_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a recommender")
def delete_recommender(
    recommender_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    r = _get(db, recommender_id, user)
    require_workspace_writer(user, db, r.workspace_id)
    db.delete(r)
    db.commit()
    clear_cache()


def _serve_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "recsys",
        str(user.id),
        s.rate_limit_recsys_demo if demo.is_demo(user) else s.rate_limit_recsys,
        s.rate_limit_recsys_window_seconds,
    )


@router.post("/recommenders/{recommender_id}/recommend", summary="Suggestions for one customer")
def recommend(
    recommender_id: str,
    body: RecommendRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The `k` products to suggest to a customer.

    A customer the recommender has never seen (a new customer) gets the best
    sellers instead, flagged with `"known": false` and `"source": "popular"`.
    """
    r = _get(db, recommender_id, user)
    _serve_limit(request, user)
    model = _model(db, r)
    known, recs = model.recommend(body.user, body.k, body.exclude_seen)
    return {
        "user": body.user,
        "known": known,
        "source": "model" if known else "popular",
        "items": [{"item": i, "score": round(s, 5)} for i, s in recs],
    }


@router.post("/recommenders/{recommender_id}/similar", summary="Customers who bought this also bought")
def similar(
    recommender_id: str,
    body: SimilarRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Products most like the given one, by what the same customers buy."""
    r = _get(db, recommender_id, user)
    _serve_limit(request, user)
    sims = _model(db, r).similar(body.item, body.k)
    if sims is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "recsys_item_unknown", "this product is not in the recommender", item=body.item[:60]
        )
    return {"item": body.item, "items": [{"item": i, "score": round(s, 5)} for i, s in sims]}
