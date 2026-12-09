"""Metric definitions: the agreed way to compute "net sales", "orders", "average order value".

Routes (all under ``/api/v1``):

- ``GET  /workspaces/{id}/metric-definitions``            list (``data_source_id``, ``status`` filters).
- ``POST /workspaces/{id}/metric-definitions``            create a draft (writers).
- ``GET  /metric-definitions/{id}``                       one definition with all its versions.
- ``PATCH /metric-definitions/{id}``                      edit; an approved metric gets a new draft version.
- ``POST /metric-definitions/{id}/approve``               approve the draft (workspace owner or admin only).
- ``DELETE /metric-definitions/{id}``                     archive (a never-approved draft: any writer).
- ``POST /data-sources/{id}/metric-definitions/suggest``  draft the usual store metrics from the columns.

Ask your data and the key drivers read the APPROVED version only. The LLM can read the
definitions as context but no route it can reach creates, edits or approves one.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.ask_data import _data_source, _schema
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_owner_or_admin
from pycaret_server.ask_data.dsl import Column
from pycaret_server.auth import CurrentUser
from pycaret_server.db import MetricDefinition, WorkspaceMember, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.metrics import service, spec as specmod
from pycaret_server.metrics.spec import MetricError

router = APIRouter(tags=["metrics"])


class MetricCreate(BaseModel):
    data_source_id: str
    spec: dict[str, Any] = Field(
        description=(
            'The definition: {"name": "Net sales", "synonyms": {"en": ["sales"], "es": ["ventas"]}, '
            '"aggregation": "sum|count|count_distinct|avg|ratio", "expression": "total - coalesce(tax, 0)", '
            '"column": "<count_distinct column>", "numerator": "<slug>", "denominator": "<slug>", '
            '"filters": [{"column": "counts_as_sale", "op": "eq", "value": true}], '
            '"time_column": "date", "unit": "money|count|percent|other", "currency": "EUR", '
            '"description": "..."}. The expression only allows column names, numbers, + - * /, '
            "parentheses and abs, coalesce, max, min. No SQL."
        )
    )
    owner_id: str | None = Field(default=None, description="A workspace member (default: you).")
    note: str | None = Field(default=None, max_length=300)


class MetricPatch(BaseModel):
    spec: dict[str, Any] | None = Field(
        default=None, description="Only the fields to change; the rest is kept. Null clears a field."
    )
    owner_id: str | None = None
    note: str | None = Field(default=None, max_length=300)


def _fail(exc: MetricError) -> ApiError:
    p = exc.params
    if exc.kind == "column_unknown":
        column = str(p.get("column", ""))[:60]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "metrics_column_unknown",
            f"the column {column!r} is not in the data",
            column=column,
        )
    if exc.kind == "column_not_numeric":
        column = str(p.get("column", ""))[:60]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "metrics_column_not_numeric",
            f"the column {column!r} is not a number",
            column=column,
        )
    if exc.kind == "formula":
        reason = str(p.get("reason", "syntax"))[:30]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "metrics_formula_invalid",
            f"the formula is not valid ({reason})",
            reason=reason,
        )
    if exc.kind == "component":
        field = str(p.get("field", "numerator"))[:20]
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "metrics_component_invalid",
            f"{field} must be another metric of this data source that is not a ratio",
            field=field,
        )
    if exc.kind == "component_not_approved":
        slug = str(p.get("slug", ""))[:48]
        return ApiError(
            status.HTTP_409_CONFLICT,
            "metrics_component_not_approved",
            f"approve {slug!r} first: this metric is built on it",
            slug=slug,
        )
    if exc.kind == "word_taken":
        word = str(p.get("word", ""))[:40]
        metric = str(p.get("metric", ""))[:80]
        return ApiError(
            status.HTTP_409_CONFLICT,
            "metrics_word_taken",
            f"{word!r} already means {metric!r}",
            word=word,
            metric=metric,
        )
    if exc.kind == "nothing_to_approve":
        return ApiError(
            status.HTTP_409_CONFLICT, "metrics_nothing_to_approve", "there is no draft waiting for approval"
        )
    if exc.kind == "in_use":
        metric = str(p.get("metric", ""))[:80]
        return ApiError(
            status.HTTP_409_CONFLICT,
            "metrics_in_use",
            f"{metric!r} is built on this metric",
            metric=metric,
        )
    if exc.kind == "limit":
        return ApiError(
            status.HTTP_409_CONFLICT,
            "metrics_limit",
            "too many metric definitions in this workspace",
            max=p.get("max", 0),
        )
    field = str(p.get("field", "spec"))[:60]
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "metrics_spec_invalid",
        f"the definition is not valid at {field}",
        field=field,
    )


def _get(db: Session, metric_id: str) -> MetricDefinition:
    d = service.get_active(db, metric_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "metrics_not_found", "metric definition not found")
    return d


def _columns(ds: Any, user: Any, db: Session) -> list[Column]:
    facts = _schema(ds, user, db)
    return [Column(f["name"], f["kind"]) for f in facts["columns"]]


def _owner(db: Session, workspace_id: str, owner_id: str | None) -> str | None:
    if not owner_id:
        return None
    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == owner_id
        )
    )
    if member is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "metrics_owner_not_member",
            "the owner must be a member of this workspace",
        )
    return owner_id


@router.get("/workspaces/{workspace_id}/metric-definitions", summary="List metric definitions")
def list_metrics(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    data_source_id: Annotated[str | None, Query(description="Only this data source.")] = None,
    status_filter: Annotated[
        str | None, Query(alias="status", pattern="^(draft|approved)$", description="draft or approved")
    ] = None,
) -> dict[str, Any]:
    """Every metric of the workspace with its current content (the approved version when there is one)."""
    m = _require_access(user, db, workspace_id)
    lang = request_language(request) or "en"
    items = [
        service.serialise(db, d, lang=lang)
        for d in service.active_definitions(db, workspace_id, data_source_id)
    ]
    if status_filter:
        items = [i for i in items if i["status"] == status_filter]
    role = getattr(m, "role", "owner")
    return {
        "items": items,
        "can_write": user.is_superuser or role not in ("viewer", "service_account"),
        "can_approve": user.is_superuser or role in ("owner", "admin"),
    }


@router.post(
    "/workspaces/{workspace_id}/metric-definitions",
    status_code=status.HTTP_201_CREATED,
    summary="Create a metric definition (as a draft)",
)
def create_metric(
    workspace_id: str,
    body: MetricCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """A new definition starts as a draft; an admin approves it before answers use it."""
    require_workspace_writer(user, db, workspace_id)
    ds = _data_source(db, user, body.data_source_id)
    if ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    owner = _owner(db, workspace_id, body.owner_id)
    try:
        spec = specmod.normalise_spec(
            body.spec,
            _columns(ds, user, db),
            components=service.sibling_specs(db, workspace_id, ds.id),
        )
        d = service.create(
            db,
            workspace_id=workspace_id,
            data_source_id=ds.id,
            spec=spec,
            user=user,
            owner_id=owner,
            note=body.note,
            request=request,
        )
    except MetricError as exc:
        raise _fail(exc) from exc
    db.commit()
    return service.serialise(db, d, detail=True, lang=request_language(request) or "en")


@router.get("/metric-definitions/{metric_id}", summary="One metric definition with its versions")
def get_metric(
    metric_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    d = _get(db, metric_id)
    _require_access(user, db, d.workspace_id)
    return service.serialise(db, d, detail=True, lang=request_language(request) or "en")


@router.patch("/metric-definitions/{metric_id}", summary="Edit a metric definition")
def edit_metric(
    metric_id: str,
    body: MetricPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Editing a draft changes it. Editing an approved metric starts version N+1 as a draft;
    the approved version stays in force until the new one is approved."""
    d = _get(db, metric_id)
    require_workspace_writer(user, db, d.workspace_id)
    ds = _data_source(db, user, d.data_source_id)
    owner = _owner(db, d.workspace_id, body.owner_id)
    vs = service.versions_of(db, d.id)
    merged = specmod.merge(vs[-1].spec, body.spec or {})
    try:
        spec = specmod.normalise_spec(
            merged,
            _columns(ds, user, db),
            components=service.sibling_specs(db, d.workspace_id, ds.id, exclude_id=d.id),
            own_slug=d.slug,
        )
        service.edit(db, d, spec=spec, user=user, note=body.note, owner_id=owner, request=request)
    except MetricError as exc:
        raise _fail(exc) from exc
    db.commit()
    return service.serialise(db, d, detail=True, lang=request_language(request) or "en")


@router.post("/metric-definitions/{metric_id}/approve", summary="Approve the draft of a metric")
def approve_metric(
    metric_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Workspace owners and admins only. From now on answers use this version."""
    d = _get(db, metric_id)
    _require_owner_or_admin(user, db, d.workspace_id)
    try:
        service.approve(db, d, user=user, request=request)
    except MetricError as exc:
        raise _fail(exc) from exc
    db.commit()
    return service.serialise(db, d, detail=True, lang=request_language(request) or "en")


@router.delete(
    "/metric-definitions/{metric_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive a metric definition",
)
def archive_metric(
    metric_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    """A metric that was never approved can be removed by any writer; an approved one by an owner or admin."""
    d = _get(db, metric_id)
    ever_approved = any(v.status in ("approved", "superseded") for v in service.versions_of(db, d.id))
    if ever_approved:
        _require_owner_or_admin(user, db, d.workspace_id)
    else:
        require_workspace_writer(user, db, d.workspace_id)
    try:
        service.archive(db, d, user=user, request=request)
    except MetricError as exc:
        raise _fail(exc) from exc
    db.commit()


@router.post(
    "/data-sources/{data_source_id}/metric-definitions/suggest",
    summary="Draft the usual store metrics from the columns",
)
def suggest_metrics(
    data_source_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Creates drafts (net sales, orders, customers, average order value) for an orders-like table.

    Idempotent: a metric that already exists (same name) is skipped. Nothing is approved.
    """
    ds = _data_source(db, user, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    facts = _schema(ds, user, db)["columns"]
    columns = [Column(f["name"], f["kind"]) for f in facts]
    existing = {d.name.lower() for d in service.active_definitions(db, ds.workspace_id, ds.id)}
    created: list[dict[str, Any]] = []
    skipped: list[str] = []
    for raw in service.suggest_specs(facts):
        if raw["name"].lower() in existing:
            skipped.append(raw["name"])
            continue
        try:
            spec = specmod.normalise_spec(
                raw,
                columns,
                components=service.sibling_specs(db, ds.workspace_id, ds.id),
            )
            d = service.create(
                db,
                workspace_id=ds.workspace_id,
                data_source_id=ds.id,
                spec=spec,
                user=user,
                owner_id=None,
                seeded=True,
                request=request,
                audit_action="metrics.suggest",
            )
        except MetricError:
            skipped.append(raw["name"])
            continue
        db.flush()
        created.append(service.serialise(db, d, lang=request_language(request) or "en"))
    db.commit()
    return {"created": created, "skipped": skipped}
