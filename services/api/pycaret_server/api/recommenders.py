"""Product recommenders: "what should I suggest to this customer?".

  GET    /workspaces/{ws}/recommenders        list (viewer+)
  POST   /workspaces/{ws}/recommenders        build one from an orders / interactions table (editor+)
  GET    /recommenders/{id}                   details and offline evaluation (viewer+)
  DELETE /recommenders/{id}                   remove (editor+)
  POST   /recommenders/{id}/recommend         suggestions for one customer (cold start: best sellers)
  POST   /recommenders/{id}/similar           "customers who bought this also bought"
  PATCH  /recommenders/{id}                   buy-again setting, automatic refresh (editor+)
  POST   /recommenders/{id}/refresh           rebuild now from the same table (editor+)
  GET    /recommenders/{id}/catalog           summary of the product list (viewer+)
  PUT    /recommenders/{id}/catalog           replace the product list: stock, discontinued, category, margin (editor+)
  DELETE /recommenders/{id}/catalog           remove the product list (editor+)

Business rules at serving time: products that are out of stock or discontinued in the
catalogue are never suggested; "buy again" suggestions follow the recommender's setting
(detected from the data, changeable); catalogue products without purchase history can
take a few slots (category and margin ranked); and a recommender with ``auto_refresh``
is rebuilt when its data source refreshes (``refresh_recommenders_for_source``).

Training runs inside the request (bounded: rows, customers, products and a
wall-clock budget, with sampling that is reported back). The factors are kept
as one compressed blob on the row; a small in-process cache serves
``recommend`` without touching the database blob on every call.
"""

from __future__ import annotations

import base64
import io
import logging
import math
import threading
import time
from datetime import UTC, datetime
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import own_data_source_id, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, Recommender, RecommenderCatalogItem, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.recsys import engine

router = APIRouter(tags=["recommenders"])

MAX_BLOB_BYTES = 16 * 1024 * 1024
READ_ROWS = 1_500_000  # rows read from the table before aggregating into pairs
CACHE_SIZE = 8
MAX_CATALOG = 50_000  # products in one catalogue
CATALOG_SHOW = 200  # products listed back by GET .../catalog

_log = logging.getLogger(__name__)
_catalogs: OrderedDict[tuple[str, str], engine.Catalog] = OrderedDict()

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
    allow_repeat: bool | None = Field(
        None,
        description="Suggest products the customer already bought (buy again). Empty: decided from "
        "the data (on when customers often buy the same product again, as with consumables).",
    )
    auto_refresh: bool = Field(
        False, description="Rebuild this recommender whenever its data source refreshes."
    )


class RecommenderUpdate(BaseModel):
    allow_repeat: bool | None = Field(
        None,
        description="true / false: your choice for buy-again suggestions. null: back to the "
        "setting detected from the data. Leave the field out to keep it as is.",
    )
    auto_refresh: bool | None = Field(
        None, description="Rebuild this recommender whenever its data source refreshes."
    )


class CatalogItem(BaseModel):
    item: str = Field(min_length=1, max_length=200, description="Product id, as in the orders table.")
    available: bool = Field(True, description="false: out of stock, never suggested.")
    discontinued: bool = Field(False, description="true: no longer sold, never suggested.")
    category: str | None = Field(None, max_length=120, description="Optional category.")
    margin: float | None = Field(None, description="Optional margin; ranks new products.")


class CatalogPut(BaseModel):
    items: list[CatalogItem] = Field(
        max_length=2 * MAX_CATALOG, description=f"The full product list (up to {MAX_CATALOG}); replaces the previous one."
    )


class RecommendRequest(BaseModel):
    user: str = Field(min_length=1, max_length=200, description="The customer id, as in the table.")
    k: int = Field(10, ge=1, le=50, description="How many products to return.")
    exclude_seen: bool | None = Field(
        None,
        description="Leave out products the customer already bought. Empty: follow the "
        "recommender's buy-again setting (default: leave them out).",
    )
    include_new: bool = Field(
        True, description="Let catalogue products without purchase history take a few slots."
    )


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
        "allow_repeat": r.allow_repeat,
        "repeat": _repeat_info(r),
        "auto_refresh": bool(r.auto_refresh),
        "refresh": r.refresh_info,
        "catalog": r.catalog_summary,
        "endpoint": f"/api/v1/recommenders/{r.id}/recommend",
    }


def _repeat_info(r: Recommender) -> dict[str, Any]:
    """What the data shows about buying again, and what the recommender does about it."""
    seen = (r.metrics or {}).get("repeat") or {}
    detected = bool(seen.get("detected", False))
    return {
        "detected": detected,
        "pair_rate": seen.get("pair_rate"),
        "effective": detected if r.allow_repeat is None else bool(r.allow_repeat),
        "evaluated": False,  # the offline test hides whole customer-product pairs: new products only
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


def _catalog(db: Session, r: Recommender) -> engine.Catalog | None:
    """The recommender's catalogue (cached by its last change), or None when it has none."""
    if r.catalog_updated_at is None:
        return None
    key = (r.id, r.catalog_updated_at.isoformat())
    with _lock:
        hit = _catalogs.get(key)
        if hit is not None:
            _catalogs.move_to_end(key)
            return hit
    rows = db.execute(
        select(
            RecommenderCatalogItem.item_id,
            RecommenderCatalogItem.available,
            RecommenderCatalogItem.discontinued,
            RecommenderCatalogItem.category,
            RecommenderCatalogItem.margin,
        ).where(RecommenderCatalogItem.recommender_id == r.id)
    ).all()
    cat = engine.Catalog.from_rows(tuple(x) for x in rows)
    with _lock:
        for old in [k for k in _catalogs if k[0] == r.id]:
            _catalogs.pop(old, None)
        _catalogs[key] = cat
        while len(_catalogs) > CACHE_SIZE:
            _catalogs.popitem(last=False)
    return cat


def _catalog_summary(cat: engine.Catalog, model: engine.Model, stamp: datetime) -> dict[str, Any]:
    return {
        "count": len(cat.info),
        "hidden": len(cat.off),
        "new": len(cat.new_products(model)),
        "updated_at": stamp.isoformat(),
    }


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
        _catalogs.clear()


def _read_table(db: Session, ds: DataSource, columns: list[str]) -> Any:
    """The chosen columns of an uploaded table (CSV or Parquet), capped in rows."""
    import pandas as pd

    from pycaret_server.datasources.uploads import UPLOAD_KINDS, read_upload_bytes, upload_uri

    cfg = ds.config or {}
    if ds.kind not in UPLOAD_KINDS:
        # A database / link source: read its active snapshot (a CSV the refresh wrote).
        from pycaret_server.data_refresh import active_snapshot

        snap = active_snapshot(db, ds)
        cfg = {"path": snap.snapshot_uri} if snap is not None and snap.snapshot_uri else {}
        uri = upload_uri(cfg)
    else:
        uri = upload_uri(cfg)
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


def _train(
    db: Session,
    ds: DataSource,
    cols: list[str],
    *,
    user_column: str,
    item_column: str,
    value_column: str | None,
    time_column: str | None,
    method: str,
    k: int,
    is_demo: bool,
) -> tuple[engine.Model, dict[str, Any], bytes]:
    """Read the table, learn, test and serialise. Coded ``ApiError`` on every refusal."""
    s = get_settings()
    started = time.monotonic()
    frame = _read_table(db, ds, cols)
    caps = engine.Caps(
        interactions=s.recsys_max_interactions_demo if is_demo else s.recsys_max_interactions,
        users=s.recsys_max_users,
        items=s.recsys_max_items,
        seconds=s.recsys_train_seconds,
    )
    try:
        prepared = engine.prepare(frame, user_column, item_column, value_column, time_column, caps)
        # The budget covers reading and preparing the table too.
        left = caps.seconds - (time.monotonic() - started)
        if left <= 0:
            raise engine.TimeBudgetExceeded
        model, metrics = engine.build(prepared, method, k, seconds=left)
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
    return model, metrics, blob


def _build_and_store(
    db: Session, user: Any, workspace_id: str, body: RecommenderCreate, ds: DataSource, cols: list[str], is_demo: bool
) -> dict[str, Any]:
    """Read, train and save. Runs in the threadpool (the route is a plain ``def``), never on the event loop."""
    name = body.name.strip()
    model, metrics, blob = _train(
        db,
        ds,
        cols,
        user_column=body.user_column,
        item_column=body.item_column,
        value_column=body.value_column,
        time_column=body.time_column,
        method=body.method,
        k=body.k,
        is_demo=is_demo,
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
        allow_repeat=body.allow_repeat,
        auto_refresh=body.auto_refresh,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(status.HTTP_409_CONFLICT, "recsys_name_taken", "a recommender with this name already exists") from None
    db.refresh(row)
    return _serialise(row)


def rebuild_recommender(db: Session, r: Recommender, *, trigger: str = "manual", is_demo: bool = False) -> None:
    """Retrain ``r`` in place from its data source's current data.

    The id, endpoint, settings and catalogue stay; the factors, the test and the sizes are
    replaced and a refreshed catalogue summary is kept (new products may now have history).
    Raises a coded ``ApiError`` and leaves the previous model untouched on any failure.
    """
    ds = db.get(DataSource, r.data_source_id) if r.data_source_id else None
    if ds is None or ds.workspace_id != r.workspace_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_source_unreadable",
            "this data source cannot be read; upload the table as a file",
        )
    cols = [r.user_column, r.item_column]
    for extra in (r.value_column, r.time_column):
        if extra and extra not in cols:
            cols.append(extra)
    model, metrics, blob = _train(
        db,
        ds,
        cols,
        user_column=r.user_column,
        item_column=r.item_column,
        value_column=r.value_column,
        time_column=r.time_column,
        method=r.method,
        k=r.k,
        is_demo=is_demo,
    )
    r.method = metrics["method"]
    r.n_users = len(model.users)
    r.n_items = len(model.items)
    r.n_interactions = int(model.seen.nnz)
    r.metrics = metrics
    r.model_b64 = base64.b64encode(blob).decode("ascii")
    now = datetime.now(UTC)
    r.refresh_info = {"status": "ok", "at": now.isoformat(), "trigger": trigger}
    if r.catalog_updated_at is not None:
        cat = _catalog(db, r)
        if cat is not None:
            r.catalog_summary = _catalog_summary(cat, model, r.catalog_updated_at)
    db.commit()
    clear_cache()


def refresh_recommenders_for_source(db: Session, ds: DataSource) -> list[dict[str, Any]]:
    """Rebuild every ``auto_refresh`` recommender fed by ``ds``. Never raises; one entry each.

    Called after a data source refresh brought new data. A failure (too little data, time
    budget, a build already running) is recorded on the recommender and the previous model
    keeps serving.
    """
    rows = db.scalars(
        select(Recommender).where(
            Recommender.data_source_id == ds.id, Recommender.auto_refresh.is_(True)
        )
    ).all()
    out: list[dict[str, Any]] = []
    for r in rows:
        entry: dict[str, Any] = {"recommender_id": r.id}
        try:
            _begin_build(r.workspace_id)
        except ApiError as exc:
            entry.update(status="failed", code=exc.code)
            _record_refresh_failure(db, r, exc.code)
            out.append(entry)
            continue
        try:
            rebuild_recommender(db, r, trigger="data_refresh")
            entry["status"] = "ok"
        except ApiError as exc:
            db.rollback()
            entry.update(status="failed", code=exc.code)
            _record_refresh_failure(db, r, exc.code)
        except Exception as exc:  # noqa: BLE001 - a refresh must never break on a recommender
            db.rollback()
            _log.warning("recommender %s refresh failed: %s", r.id, type(exc).__name__)
            entry.update(status="failed", code="unknown")
            _record_refresh_failure(db, r, "unknown")
        finally:
            _end_build(r.workspace_id)
        out.append(entry)
    return out


def _record_refresh_failure(db: Session, r: Recommender, code: str) -> None:
    try:
        r.refresh_info = {
            "status": "failed",
            "code": code,
            "at": datetime.now(UTC).isoformat(),
            "trigger": "data_refresh",
        }
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()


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
    db.execute(delete(RecommenderCatalogItem).where(RecommenderCatalogItem.recommender_id == r.id))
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
    With a catalogue, products out of stock or discontinued are never returned and
    catalogue products without purchase history can take a few slots (each item
    carries its `source`: `model`, `popular` or `new`). `exclude_seen` empty follows
    the recommender's buy-again setting.
    """
    r = _get(db, recommender_id, user)
    _serve_limit(request, user)
    model = _model(db, r)
    exclude_seen = body.exclude_seen if body.exclude_seen is not None else not _repeat_info(r)["effective"]
    known, recs = model.suggest(body.user, body.k, exclude_seen, _catalog(db, r), body.include_new)
    return {
        "user": body.user,
        "known": known,
        "source": "model" if known else "popular",
        "exclude_seen": exclude_seen,
        "items": [{"item": i, "score": round(s, 5), "source": src} for i, s, src in recs],
    }


@router.post("/recommenders/{recommender_id}/similar", summary="Customers who bought this also bought")
def similar(
    recommender_id: str,
    body: SimilarRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Products most like the given one, by what the same customers buy (catalogue rules apply)."""
    r = _get(db, recommender_id, user)
    _serve_limit(request, user)
    model = _model(db, r)
    cat = _catalog(db, r)
    sims = model.similar(body.item, body.k, cat.blocked_indices(model) if cat is not None else None)
    if sims is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "recsys_item_unknown", "this product is not in the recommender", item=body.item[:60]
        )
    return {"item": body.item, "items": [{"item": i, "score": round(s, 5)} for i, s in sims]}


@router.patch("/recommenders/{recommender_id}", summary="Change a recommender's settings")
def update_recommender(
    recommender_id: str,
    body: RecommenderUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Buy-again setting and automatic refresh. Nothing is retrained."""
    r = _get(db, recommender_id, user)
    require_workspace_writer(user, db, r.workspace_id)
    if "allow_repeat" in body.model_fields_set:
        r.allow_repeat = body.allow_repeat
    if body.auto_refresh is not None:
        r.auto_refresh = body.auto_refresh
    db.commit()
    db.refresh(r)
    return _serialise(r)


@router.post("/recommenders/{recommender_id}/refresh", summary="Rebuild from the table's current data")
def refresh_recommender(
    recommender_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Learn again from the data source as it is now, keeping the id, endpoint, settings and catalogue."""
    s = get_settings()
    r = _get(db, recommender_id, user)
    require_workspace_writer(user, db, r.workspace_id)
    is_demo = demo.is_demo(user)
    enforce_limit(
        request,
        "recsys-train",
        str(user.id),
        s.rate_limit_recsys_train_demo if is_demo else s.rate_limit_recsys_train,
        s.rate_limit_recsys_train_window_seconds,
    )
    _begin_build(r.workspace_id)
    try:
        rebuild_recommender(db, r, trigger="manual", is_demo=is_demo)
    finally:
        _end_build(r.workspace_id)
    db.refresh(r)
    return _serialise(r)


@router.get("/recommenders/{recommender_id}/catalog", summary="The product list of a recommender")
def get_catalog(
    recommender_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Summary plus the first products (hidden ones first)."""
    r = _get(db, recommender_id, user)
    rows = db.scalars(
        select(RecommenderCatalogItem)
        .where(RecommenderCatalogItem.recommender_id == r.id)
        .order_by(
            RecommenderCatalogItem.available.asc(),
            RecommenderCatalogItem.discontinued.desc(),
            RecommenderCatalogItem.item_id,
        )
        .limit(CATALOG_SHOW)
    ).all()
    return {
        "summary": r.catalog_summary,
        "items": [
            {
                "item": c.item_id,
                "available": c.available,
                "discontinued": c.discontinued,
                "category": c.category,
                "margin": c.margin,
            }
            for c in rows
        ],
    }


@router.put("/recommenders/{recommender_id}/catalog", summary="Set the product list of a recommender")
def put_catalog(
    recommender_id: str,
    body: CatalogPut,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Replace the optional product list: stock, discontinued, category, margin.

    Products out of stock or discontinued are never suggested. Products listed here
    that were never bought can appear as new products. Takes effect at once.
    """
    s = get_settings()
    r = _get(db, recommender_id, user)
    require_workspace_writer(user, db, r.workspace_id)
    is_demo = demo.is_demo(user)
    enforce_limit(
        request,
        "recsys-train",
        str(user.id),
        s.rate_limit_recsys_train_demo if is_demo else s.rate_limit_recsys_train,
        s.rate_limit_recsys_train_window_seconds,
    )
    if len(body.items) > MAX_CATALOG:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "recsys_catalog_too_big",
            f"the catalogue has more than {MAX_CATALOG} products",
            limit=MAX_CATALOG,
        )
    clean: dict[str, RecommenderCatalogItem] = {}
    for n, c in enumerate(body.items, start=1):
        key = c.item.strip()[: engine.MAX_ID_CHARS]
        bad_margin = c.margin is not None and not math.isfinite(c.margin)
        if not key or bad_margin:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "recsys_catalog_invalid",
                f"catalogue entry {n} is not usable",
                row=n,
            )
        category = (c.category or "").strip() or None
        clean[key] = RecommenderCatalogItem(
            recommender_id=r.id,
            item_id=key,
            available=c.available,
            discontinued=c.discontinued,
            category=category,
            margin=c.margin,
        )
    db.execute(delete(RecommenderCatalogItem).where(RecommenderCatalogItem.recommender_id == r.id))
    db.add_all(clean.values())
    now = datetime.now(UTC)
    r.catalog_updated_at = now
    r.catalog_summary = None
    db.flush()
    clear_cache_catalog(r.id)
    cat = _catalog(db, r)
    assert cat is not None
    r.catalog_summary = _catalog_summary(cat, _model(db, r), now)
    db.commit()
    db.refresh(r)
    return {"summary": r.catalog_summary}


def clear_cache_catalog(recommender_id: str) -> None:
    with _lock:
        for old in [k for k in _catalogs if k[0] == recommender_id]:
            _catalogs.pop(old, None)


@router.delete(
    "/recommenders/{recommender_id}/catalog",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the product list of a recommender",
)
def delete_catalog(
    recommender_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    r = _get(db, recommender_id, user)
    require_workspace_writer(user, db, r.workspace_id)
    db.execute(delete(RecommenderCatalogItem).where(RecommenderCatalogItem.recommender_id == r.id))
    r.catalog_updated_at = None
    r.catalog_summary = None
    db.commit()
    clear_cache_catalog(r.id)
