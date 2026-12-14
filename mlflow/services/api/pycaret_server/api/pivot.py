"""Pivot tables and no-code exploration of a dataset.

  GET    /workspaces/{ws}/datasets/{id}/pivot/schema   fields, measures, buckets, approved metrics, caps
  POST   /workspaces/{ws}/datasets/{id}/pivot          run a spec (pivot, segment compare, cohort, funnel)
  GET    /workspaces/{ws}/pivots                       saved pivots (``data_source_id`` filter)
  POST   /workspaces/{ws}/pivots                       save a spec (writers)
  GET    /workspaces/{ws}/pivots/{pivot_id}            one saved pivot
  PATCH  /workspaces/{ws}/pivots/{pivot_id}            rename / change the spec (its owner or a workspace admin)
  DELETE /workspaces/{ws}/pivots/{pivot_id}            delete (its owner or a workspace admin)
  POST   /workspaces/{ws}/pivots/{pivot_id}/run        run a saved pivot on its data now

``{id}`` is a data source id. Reading is computing, not spending: any workspace member may
run a spec. The data comes through the same loader, row cap, memory cap, deadline and
concurrency slot as Ask your data; the spec is checked against the real columns first.
"""

from __future__ import annotations

import dataclasses
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.ask_data import _data_source, _prepare, _rate_limit, _schema, _slot, _viewer
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.ask_data.dsl import Column
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, get_db
from pycaret_server.errors import ApiError
from pycaret_server.metrics import service as metric_service
from pycaret_server.pivot import engine, service
from pycaret_server.pivot import spec as specmod
from pycaret_server.pivot.models import SavedPivot

router = APIRouter(tags=["pivot"])


class PivotRunBody(BaseModel):
    spec: dict[str, Any] = Field(
        description=(
            'A pivot spec: {"kind": "pivot|segment_compare|cohort|funnel", ...}. A pivot has '
            '"rows" and "columns" (dimensions: {"column", "bucket"?, "part"?, "bins"?, "top_n"?}), '
            '"measures" ({"fn": "sum|mean|median|min|max|count|nunique|ratio|metric", ...}), "filters", '
            '"sort", "totals" and "percent_of".'
        )
    )


class SavedPivotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    data_source_id: str
    spec: dict[str, Any]


class SavedPivotPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    spec: dict[str, Any] | None = None


# ------------------------------------------------------------------ helpers


def _dataset(
    db: Session, user: Any, workspace_id: str, data_source_id: str, *, check_access: bool = True
) -> DataSource:
    _require_access(user, db, workspace_id)
    ds = _data_source(db, user, data_source_id)
    if ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if check_access:
        # A restricted dataset is a 404 for people it is hidden from. Running a pivot someone shared
        # with you is the exception (check_access=False): sharing a pivot shares its result.
        from pycaret_server.perms import service as perms

        perms.require_level(db, user, "data_source", ds, perms.VIEWER)
    return ds


def _spec_api_error(exc: specmod.SpecError) -> ApiError:
    path = str(exc.params.get("path", ""))[:80]
    if exc.kind == "unknown_metric":
        metric = str(exc.params.get("metric", ""))[:48]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_unknown_metric",
            f"{metric!r} is not an approved metric of this data source",
            metric=metric,
        )
    if exc.kind == "unknown_column":
        column = str(exc.params.get("column", ""))[:60]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_unknown_column",
            f"the column {column!r} is not in the data",
            column=column,
        )
    if exc.kind == "type_mismatch":
        expected = str(exc.params.get("expected", ""))[:20]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_type_mismatch",
            f"the field at {path} does not fit the column type ({expected})",
            path=path,
            expected=expected,
        )
    if exc.kind == "too_large":
        maximum = exc.params.get("max", 0)
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_spec_too_large",
            f"{path} is over the limit of {maximum}",
            path=path,
            max=maximum,
        )
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "pivot_spec_malformed",
        f"the pivot is not valid at {path}",
        path=path,
    )


def _run_error(exc: engine.PivotError) -> ApiError:
    if exc.kind == "time":
        seconds = exc.params.get("seconds", 0)
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_time_exceeded",
            f"the pivot took longer than {seconds} seconds",
            seconds=seconds,
        )
    if exc.kind == "too_many_cells":
        cells, limit = exc.params.get("cells", 0), exc.params.get("limit", 0)
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_too_many_cells",
            f"the pivot would have {cells} cells and this account allows {limit}: add a filter or a top N",
            cells=cells,
            limit=limit,
        )
    if exc.kind == "dimension_too_wide":
        column = str(exc.params.get("column", ""))[:60]
        maximum = exc.params.get("max", 0)
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "pivot_dimension_too_wide",
            f"{column!r} has more than {maximum} distinct values: use a top N, a bucket or bins",
            column=column,
            max=maximum,
        )
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "pivot_failed",
        "this pivot cannot be computed on this data; change a field or a filter",
    )


def _columns(facts: dict[str, Any]) -> list[Column]:
    return [Column(c["name"], c["kind"]) for c in facts["columns"]]


def _validate(db: Session, ds: DataSource, user: Any, raw: dict) -> tuple[dict, dict]:
    """Normalise ``raw`` against the cached column facts; returns ``(spec, metric catalogue)``."""
    catalog = metric_service.load_catalog(db, ds.workspace_id, ds.id)
    facts = _schema(ds, user, db)
    try:
        spec = specmod.validate_spec(raw, _columns(facts), {k: v.name for k, v in catalog.items()})
    except specmod.SpecError as exc:
        raise _spec_api_error(exc) from exc
    return spec, catalog


def _run(db: Session, ds: DataSource, user: Any, raw: dict) -> dict[str, Any]:
    catalog = metric_service.load_catalog(db, ds.workspace_id, ds.id)
    limits = service.run_limits(db, ds.workspace_id)
    from pycaret_server import bi_security

    with _slot():
        # Row security (bi-rls): the pivot only sees the rows this caller may see.
        prepared = _prepare(ds, user, db, bi_security.viewer_for(db, user, ds.workspace_id))
        rows_cap = service.row_cap(db, ds.workspace_id)
        if rows_cap and len(prepared.df) > rows_cap:
            # Evaluation volume cap: read the first rows only, and say so in the result.
            prepared = dataclasses.replace(prepared, df=prepared.df.iloc[:rows_cap], truncated=True)
        try:
            spec = specmod.validate_spec(
                raw, prepared.columns, {k: v.name for k, v in catalog.items()}
            )
        except specmod.SpecError as exc:
            raise _spec_api_error(exc) from exc
        try:
            result = engine.execute(prepared, spec, limits, catalog)
        except engine.PivotError as exc:
            raise _run_error(exc) from exc
        except MemoryError as exc:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "ask_data_too_large",
                f"the data is too large to query (limit {get_settings().ask_max_memory_mb} MB in memory)",
                max_mb=get_settings().ask_max_memory_mb,
            ) from exc
    return {"spec": spec, "result": result}


def _saved(db: Session, workspace_id: str, pivot_id: str) -> SavedPivot:
    p = db.get(SavedPivot, pivot_id)
    if p is None or p.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pivot_not_found", "pivot not found")
    return p


def _may_edit(user: Any, db: Session, p: SavedPivot) -> None:
    m = require_workspace_writer(user, db, p.workspace_id)
    if user.is_superuser or p.owner_id == user.id or (m is not None and m.role in ADMIN_ROLES):
        return
    from pycaret_server.perms import service as perms

    if perms.can_edit(db, user, "pivot", p):  # an editor / owner grant on this pivot
        return
    raise ApiError(
        status.HTTP_403_FORBIDDEN,
        "pivot_owner_only",
        "only the owner of this pivot or a workspace admin can change it",
    )


def _name_taken() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "pivot_name_taken",
        "a pivot with this name already exists on this data source",
    )


# ------------------------------------------------------------------- routes


@router.get("/workspaces/{workspace_id}/datasets/{data_source_id}/pivot/schema")
def pivot_schema(
    workspace_id: str,
    data_source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """What a pivot may use on this dataset: fields, measure functions, buckets, approved metrics, caps."""
    ds = _dataset(db, user, workspace_id, data_source_id)
    _rate_limit(request, user)
    facts = _schema(ds, user, db)
    catalog = metric_service.load_catalog(db, ds.workspace_id, ds.id)
    return {
        "rows": facts["rows"],
        "truncated": facts["truncated"],
        "columns": [
            {k: v for k, v in f.items() if k in ("name", "kind", "distinct", "min", "max", "samples")}
            for f in facts["columns"]
        ],
        "kinds": list(specmod.KINDS),
        "functions": list(specmod.FUNCTIONS),
        "buckets": list(specmod.BUCKETS),
        "date_parts": list(specmod.dsl.DATE_PARTS),
        "operators": {k: list(v) for k, v in specmod.dsl.OPS_BY_KIND.items()},
        "percent_of": list(specmod.PERCENT_OF),
        "chart_types": list(specmod.CHART_TYPES),
        "cohort_periods": list(specmod.COHORT_PERIODS),
        "metrics": [
            {
                "slug": m.slug,
                "name": m.name,
                "unit": m.spec.get("unit"),
                "currency": m.spec.get("currency"),
                "version": m.version,
            }
            for m in catalog.values()
        ],
        "limits": {
            "max_cells": service.cell_cap(db, ds.workspace_id),
            "max_row_dims": specmod.MAX_ROW_DIMS,
            "max_column_dims": specmod.MAX_COLUMN_DIMS,
            "max_measures": specmod.MAX_MEASURES,
            "max_filters": specmod.MAX_FILTERS,
            "max_top_n": specmod.MAX_TOP_N,
            "max_steps": specmod.MAX_STEPS,
            "max_periods": specmod.MAX_PERIODS,
            "max_rows_read": min(facts["max_rows_read"], service.row_cap(db, ds.workspace_id) or facts["max_rows_read"]),
            "max_saved": service.saved_cap(db, ds.workspace_id),
            "saved": service.saved_count(db, ds.workspace_id),
        },
    }


@router.post("/workspaces/{workspace_id}/datasets/{data_source_id}/pivot")
def run_pivot(
    workspace_id: str,
    data_source_id: str,
    body: PivotRunBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Run a spec on the dataset and return the typed grid, a chart-ready series form and run facts."""
    ds = _dataset(db, user, workspace_id, data_source_id)
    _rate_limit(request, user)
    return _run(db, ds, user, body.spec)


@router.get("/workspaces/{workspace_id}/pivots")
def list_pivots(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    data_source_id: Annotated[str | None, Query()] = None,
) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    q = select(SavedPivot).where(SavedPivot.workspace_id == workspace_id)
    from pycaret_server.perms import service as perms

    hidden = perms.hidden_ids(db, user, workspace_id, "pivot")
    if hidden:
        q = q.where(SavedPivot.id.notin_(sorted(hidden)))
    if data_source_id:
        q = q.where(SavedPivot.data_source_id == data_source_id)
    rows = db.scalars(q.order_by(SavedPivot.updated_at.desc()).limit(500)).all()
    return [service.serialise(db, p) for p in rows]


@router.post("/workspaces/{workspace_id}/pivots", status_code=status.HTTP_201_CREATED)
def create_pivot(
    workspace_id: str,
    body: SavedPivotCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    ds = _dataset(db, user, workspace_id, body.data_source_id)
    try:
        name = specmod.validate_name(body.name)
    except specmod.SpecError as exc:
        raise _spec_api_error(exc) from exc
    spec, _catalog = _validate(db, ds, user, body.spec)
    cap = service.saved_cap(db, workspace_id)
    used = service.saved_count(db, workspace_id)
    if cap is not None and used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "pivot_limit_reached",
            f"this workspace already has {used} of the {cap} saved pivots the evaluation allows: delete one you no longer use",
            used=used,
            limit=cap,
        )
    p = SavedPivot(workspace_id=workspace_id, data_source_id=ds.id, name=name, owner_id=user.id, spec=spec)
    db.add(p)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise _name_taken() from exc
    record_event(
        db,
        "pivot.create",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="pivot",
        target_id=p.id,
        payload={"kind": spec["kind"], "data_source_id": ds.id},
    )
    db.commit()
    return service.serialise(db, p)


@router.get("/workspaces/{workspace_id}/pivots/{pivot_id}")
def get_pivot(
    workspace_id: str,
    pivot_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return service.serialise(db, _saved(db, workspace_id, pivot_id))


@router.patch("/workspaces/{workspace_id}/pivots/{pivot_id}")
def patch_pivot(
    workspace_id: str,
    pivot_id: str,
    body: SavedPivotPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    p = _saved(db, workspace_id, pivot_id)
    _may_edit(user, db, p)
    if body.name is not None:
        try:
            p.name = specmod.validate_name(body.name)
        except specmod.SpecError as exc:
            raise _spec_api_error(exc) from exc
    if body.spec is not None:
        ds = _dataset(db, user, workspace_id, p.data_source_id)
        p.spec, _catalog = _validate(db, ds, user, body.spec)
    record_event(
        db,
        "pivot.edit",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="pivot",
        target_id=p.id,
        payload={"kind": (p.spec or {}).get("kind")},
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _name_taken() from exc
    return service.serialise(db, p)


@router.delete("/workspaces/{workspace_id}/pivots/{pivot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pivot(
    workspace_id: str,
    pivot_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    p = _saved(db, workspace_id, pivot_id)
    _may_edit(user, db, p)
    record_event(
        db,
        "pivot.delete",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="pivot",
        target_id=p.id,
    )
    db.delete(p)
    db.commit()


@router.post("/workspaces/{workspace_id}/pivots/{pivot_id}/run")
def run_saved_pivot(
    workspace_id: str,
    pivot_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    p = _saved(db, workspace_id, pivot_id)
    ds = _dataset(db, user, workspace_id, p.data_source_id, check_access=False)
    _rate_limit(request, user)
    return {"pivot": service.serialise(db, p), **_run(db, ds, user, p.spec)}
