"""Trusted-data catalog: who owns a dataset, what its columns mean, whether to trust it.

* ``GET  /workspaces/{id}/catalog``                 datasets with facets (owner, tag, certification, sensitivity, freshness, term).
* ``GET  /workspaces/{id}/catalog/search?q=``       the same over names, descriptions, tags, columns and glossary terms.
* ``GET  /data-sources/{id}/catalog``               one dataset: notes, columns, trust score, freshness, usage, lineage.
* ``PUT  /data-sources/{id}/catalog``               description, owner, steward, tags.
* ``PUT  /data-sources/{id}/catalog/columns/{col}`` a column's description, tags, sensitivity class.
* ``POST /data-sources/{id}/catalog/columns/bulk``  accept suggestions, several columns at once.
* ``POST /data-sources/{id}/catalog/sensitivity/suggestions``  rule (and advisory LLM) suggestions; nothing is applied.
* ``POST /data-sources/{id}/catalog/certify|uncertify|deprecate``
* ``GET|POST /workspaces/{id}/glossary``, ``GET|PUT|DELETE /glossary/{term}``, ``POST|DELETE /glossary/{term}/links``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import ratelimit
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.catalog import columns as col_index
from pycaret_server.catalog import detail, glossary, limits, sensitivity, service
from pycaret_server.catalog import search as catalog_search
from pycaret_server.catalog.models import CatalogColumn, GlossaryTerm
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["catalog"])
SensLit = Literal["public", "internal", "confidential", "pii", "phi", "financial", "credential"]
Db = Annotated[Session, Depends(get_db)]


def _source(db: Session, user: Any, source_id: str, *, write: bool = False) -> DataSource:
    ds = db.get(DataSource, source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if write:
        require_workspace_writer(user, db, ds.workspace_id)
    else:
        _require_access(user, db, ds.workspace_id)
    return ds


def _term(db: Session, user: Any, term_id: str, *, write: bool = False) -> GlossaryTerm:
    term = db.get(GlossaryTerm, term_id)
    if term is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "catalog_term_not_found", "glossary term not found")
    if write:
        require_workspace_writer(user, db, term.workspace_id)
    else:
        _require_access(user, db, term.workspace_id)
    return term


def _column(db: Session, ds: DataSource, name: str) -> CatalogColumn:
    col = db.scalar(select(CatalogColumn).where(CatalogColumn.data_source_id == ds.id, CatalogColumn.name == name))
    if col is None:
        col_index.ensure_synced(db, ds.workspace_id)
        col = db.scalar(select(CatalogColumn).where(CatalogColumn.data_source_id == ds.id, CatalogColumn.name == name))
    if col is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "catalog_column_not_found", "that column does not exist in this dataset", column=name[:64]
        )
    return col


# ------------------------------------------------------------------ listing and search


@router.get("/workspaces/{workspace_id}/catalog", summary="Datasets of the catalog, with facets")
def list_catalog(
    workspace_id: str,
    user: CurrentUser,
    db: Db,
    q: Annotated[str | None, Query(max_length=200, description="Words of the name or description.")] = None,
    tag: Annotated[str | None, Query(max_length=40)] = None,
    owner: Annotated[str | None, Query(max_length=36, description="User id of the owner.")] = None,
    steward: Annotated[str | None, Query(max_length=36)] = None,
    certification: Annotated[Literal["none", "certified", "deprecated"] | None, Query()] = None,
    sensitivity_class: Annotated[SensLit | None, Query(alias="sensitivity")] = None,
    term: Annotated[str | None, Query(max_length=36, description="Glossary term id.")] = None,
    freshness: Annotated[Literal["fresh", "stale", "no_sla", "unknown"] | None, Query()] = None,
    sort: Annotated[Literal["name", "quality", "views", "updated"], Query()] = "name",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """Every dataset with its owner, tags, certification, sensitivity, freshness and trust score."""
    _require_access(user, db, workspace_id)
    return service.list_assets(
        db, workspace_id, user=user, q=q, tag=tag, owner=owner, steward=steward, certification=certification,
        sensitivity_class=sensitivity_class, term=term, freshness=freshness, sort=sort, limit=limit, offset=offset,
    )


@router.get("/workspaces/{workspace_id}/catalog/search", summary="Find datasets by name, column, tag or glossary term")
def search_catalog(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    q: Annotated[str, Query(max_length=200, description="Words, e.g. a column name such as `customer email`.")] = "",
    tag: Annotated[str | None, Query(max_length=40)] = None,
    owner: Annotated[str | None, Query(max_length=36)] = None,
    steward: Annotated[str | None, Query(max_length=36)] = None,
    certification: Annotated[Literal["none", "certified", "deprecated"] | None, Query()] = None,
    sensitivity_class: Annotated[SensLit | None, Query(alias="sensitivity")] = None,
    term: Annotated[str | None, Query(max_length=36)] = None,
    freshness: Annotated[Literal["fresh", "stale", "no_sla", "unknown"] | None, Query()] = None,
    sort: Annotated[Literal["relevance", "name", "quality", "views"], Query()] = "relevance",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """Datasets whose name, description, tags, columns or glossary terms match, each with what matched."""
    _require_access(user, db, workspace_id)
    s = get_settings()
    ratelimit.enforce_limit(request, "entity-search", user.id, s.rate_limit_search, s.rate_limit_search_window_seconds)
    return catalog_search.search(
        db, user, workspace_id, q, limit=limit, offset=offset, sort=sort, tag=tag, owner=owner, steward=steward,
        certification=certification, sensitivity_class=sensitivity_class, term=term, freshness=freshness,
    )


@router.get("/workspaces/{workspace_id}/catalog/tags", summary="Tags in use, with how many datasets carry each")
def catalog_tags(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return {"tags": [{"tag": t, "count": n} for t, n in service.tag_counts(db, workspace_id).items()]}


@router.get("/workspaces/{workspace_id}/catalog/limits", summary="What the evaluation allows in the catalog")
def catalog_limits(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return {**limits.usage(db, workspace_id), "classes": list(sensitivity.CLASSES)}


# ------------------------------------------------------------------ one dataset


@router.get("/data-sources/{source_id}/catalog", summary="The catalog page of one dataset")
def get_asset(
    source_id: str,
    user: CurrentUser,
    db: Db,
    lineage: Annotated[bool, Query(description="Include consumers and lineage (a graph walk).")] = True,
    track: Annotated[bool, Query(description="Count this as a view in the usage statistics.")] = False,
) -> dict[str, Any]:
    """Description, owner, steward, tags, certification, columns with notes and sensitivity, trust score, freshness, usage and lineage."""
    ds = _source(db, user, source_id)
    if track:
        service.record_view(db, ds, user.id)
    return detail.build(db, user, ds, with_lineage=lineage)


class AssetBody(BaseModel):
    description: str | None = Field(default=None, max_length=service.DESC_MAX, description="What the dataset holds, in a few lines.")
    owner_id: str | None = Field(default=None, description="User id of the owner (a workspace member); null clears it.")
    steward_id: str | None = Field(default=None, description="User id of the steward (a workspace member); null clears it.")
    tags: list[str] | None = Field(default=None, description="Short lowercase labels, at most 20.")


@router.put("/data-sources/{source_id}/catalog", summary="Describe a dataset: description, owner, steward, tags")
def put_asset(source_id: str, body: AssetBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    ds = _source(db, user, source_id, write=True)
    service.update_asset(db, ds, user, body.model_dump(exclude_unset=True), request)
    return detail.build(db, user, ds, with_lineage=False)


class ColumnBody(BaseModel):
    description: str | None = Field(default=None, max_length=service.COL_DESC_MAX)
    tags: list[str] | None = None
    sensitivity: str | None = Field(default=None, description="One of " + ", ".join(sensitivity.CLASSES) + "; null clears it.")


@router.put("/data-sources/{source_id}/catalog/columns/{column_name}", summary="Describe one column")
def put_column(source_id: str, column_name: str, body: ColumnBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    ds = _source(db, user, source_id, write=True)
    col = _column(db, ds, column_name)
    service.update_column(db, col, user, body.model_dump(exclude_unset=True), request)
    terms = glossary.terms_for(db, ds.workspace_id, "catalog_column", [col.id]).get(col.id, [])
    return detail.column_json(col, terms)


class BulkItem(ColumnBody):
    column: str = Field(max_length=256)
    sensitivity_source: Literal["manual", "rule", "llm"] | None = Field(
        default=None, description="Where the class came from (`rule` / `llm` when a suggestion was accepted)."
    )


class BulkBody(BaseModel):
    columns: list[BulkItem] = Field(min_length=1, max_length=500)


@router.post("/data-sources/{source_id}/catalog/columns/bulk", summary="Update several columns at once")
def bulk_columns(source_id: str, body: BulkBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    ds = _source(db, user, source_id, write=True)
    n = service.apply_columns(db, ds, user, [c.model_dump(exclude_unset=True) for c in body.columns], request)
    return {"updated": n}


class SuggestBody(BaseModel):
    use_llm: bool = Field(default=False, description="Also ask the workspace's LLM (column names and types only; advisory).")


@router.post(
    "/data-sources/{source_id}/catalog/sensitivity/suggestions",
    summary="Suggest sensitivity classes (rules, optionally an LLM); nothing is applied",
)
def suggest_sensitivity(source_id: str, body: SuggestBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Name and sample-value rules, in English and Spanish. With `use_llm` the model sees only column names and types.
    The caller accepts what they agree with through the bulk columns route."""
    ds = _source(db, user, source_id, write=True)
    if body.use_llm:
        from pycaret_server.api.llm import _require_llm_caller
        from pycaret_server.llm.language import request_language

        _require_llm_caller(request, user, db, ds.workspace_id)
        lang = request_language(request)
    else:
        lang = None
    return service.suggestions(db, ds, with_llm=body.use_llm, user=user, language=lang)


class NoteBody(BaseModel):
    note: str | None = Field(default=None, max_length=service.NOTE_MAX, description="Why, shown next to the badge.")


class DeprecateBody(NoteBody):
    replaced_by_id: str | None = Field(default=None, description="The dataset to use instead.")


@router.post("/data-sources/{source_id}/catalog/certify", summary="Certify a dataset as trusted")
def certify(source_id: str, body: NoteBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Needs a description and an owner or steward. Only an admin, the owner or the steward may certify."""
    ds = _source(db, user, source_id, write=True)
    service.certify(db, ds, user, body.note, request)
    return detail.build(db, user, ds, with_lineage=False)


@router.post("/data-sources/{source_id}/catalog/uncertify", summary="Remove the certification or deprecation")
def uncertify(source_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    ds = _source(db, user, source_id, write=True)
    service.uncertify(db, ds, user, request)
    return detail.build(db, user, ds, with_lineage=False)


@router.post("/data-sources/{source_id}/catalog/deprecate", summary="Mark a dataset as deprecated, with its replacement")
def deprecate(source_id: str, body: DeprecateBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    ds = _source(db, user, source_id, write=True)
    service.deprecate(db, ds, user, body.note, body.replaced_by_id, request)
    return detail.build(db, user, ds, with_lineage=False)


# ------------------------------------------------------------------ glossary


class TermBody(BaseModel):
    name: str | None = Field(default=None, max_length=glossary.NAME_MAX)
    definition: str | None = Field(default=None, max_length=glossary.DEF_MAX)
    synonyms: list[str] | None = Field(default=None, max_length=glossary.MAX_SYNONYMS)
    owner_id: str | None = None
    status: Literal["draft", "approved"] | None = None


@router.get("/workspaces/{workspace_id}/glossary", summary="Glossary terms of a workspace")
def list_terms(
    workspace_id: str,
    user: CurrentUser,
    db: Db,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status_: Annotated[Literal["draft", "approved"] | None, Query(alias="status")] = None,
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    stmt = select(GlossaryTerm).where(GlossaryTerm.workspace_id == workspace_id)
    if status_:
        stmt = stmt.where(GlossaryTerm.status == status_)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(GlossaryTerm.name.ilike(like) | GlossaryTerm.definition.ilike(like))
    rows = list(db.scalars(stmt.order_by(GlossaryTerm.name)))
    return {"items": [glossary.term_json(db, t, with_targets=False) for t in rows], "total": len(rows), **limits.usage(db, workspace_id)}


@router.post("/workspaces/{workspace_id}/glossary", status_code=status.HTTP_201_CREATED, summary="Add a glossary term")
def create_term(workspace_id: str, body: TermBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    term = glossary.create(db, workspace_id, user, body.model_dump(exclude_unset=True), request)
    return glossary.term_json(db, term)


@router.get("/glossary/{term_id}", summary="One glossary term and what it defines")
def get_term(term_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    return glossary.term_json(db, _term(db, user, term_id))


@router.put("/glossary/{term_id}", summary="Edit a glossary term")
def put_term(term_id: str, body: TermBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    term = _term(db, user, term_id, write=True)
    glossary.update(db, term, user, body.model_dump(exclude_unset=True), request)
    return glossary.term_json(db, term)


@router.delete("/glossary/{term_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a glossary term and its links")
def delete_term(term_id: str, request: Request, user: CurrentUser, db: Db) -> None:
    glossary.delete(db, _term(db, user, term_id, write=True), user, request)


class TermLinkBody(BaseModel):
    kind: Literal["column", "dataset", "metric"] = Field(description="What the term defines.")
    id: str = Field(min_length=1, max_length=36, description="Id of the column (catalog column id), dataset or metric.")


@router.post("/glossary/{term_id}/links", status_code=status.HTTP_201_CREATED, summary="Link a term to a column, dataset or metric")
def add_term_link(term_id: str, body: TermLinkBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    term = _term(db, user, term_id, write=True)
    glossary.link_term(db, term, user, body.kind, body.id, request)
    return glossary.term_json(db, term)


@router.delete("/glossary/{term_id}/links/{kind}/{target_id}", summary="Remove a term's link")
def remove_term_link(
    term_id: str, kind: Literal["column", "dataset", "metric"], target_id: str, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    term = _term(db, user, term_id, write=True)
    glossary.unlink_term(db, term, user, kind, target_id, request)
    return glossary.term_json(db, term)
