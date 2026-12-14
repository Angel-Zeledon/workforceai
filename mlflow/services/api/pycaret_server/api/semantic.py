"""Semantic models: tables, relationships, measures and time helpers over data sources.

Routes (all under ``/api/v1``; members read and query, writers edit):

- ``GET    /semantic-models/schema``                              vocabulary and caps (static).
- ``GET    /workspaces/{id}/semantic-models``                     list.
- ``POST   /workspaces/{id}/semantic-models``                     create (version 1).
- ``POST   /workspaces/{id}/semantic-models/validate``            check a spec, save nothing.
- ``GET    /workspaces/{id}/semantic-models/{model_id}``          one model with its spec and versions.
- ``PUT    /workspaces/{id}/semantic-models/{model_id}``          save a new version.
- ``DELETE /workspaces/{id}/semantic-models/{model_id}``          archive.
- ``POST   /workspaces/{id}/semantic-models/{model_id}/query``    run a query (measures by dimensions).
- ``POST   /workspaces/{id}/semantic-models/{model_id}/import-metrics``  add the approved governed metrics as measures.

A spec is a small declarative JSON object; no text in it is evaluated as code.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api import ask_data as ask_api
from pycaret_server.api.ask_data import _rate_limit
from pycaret_server.api.llm import _require_llm_caller
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import SemanticModel, get_db
from pycaret_server.ask_data import llm as ask_llm
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.llm.prompt_safety import clean_text
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.semantic import ask as ask_semantic
from pycaret_server.semantic import service, spec as specmod
from pycaret_server.semantic.spec import SemanticError

router = APIRouter(tags=["semantic-models"])

_SPEC_DOC = (
    'Entities over data sources, relationships, measures and hierarchies: {"entities": [{"key": "orders", '
    '"data_source_id": "...", "columns": [{"name": "total", "role": "measure"}]}], "relationships": '
    '[{"id": "o_c", "from_entity": "orders", "from_column": "customer_id", "to_entity": "customers", '
    '"to_column": "id", "cardinality": "many_to_one"}], "measures": [{"key": "revenue", "kind": "aggregate", '
    '"entity": "orders", "agg": "sum", "expression": "total"}, {"key": "growth", "kind": "formula", '
    '"formula": "yoy_growth(revenue)"}], "hierarchies": []}.'
)


class ModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=400)
    spec: dict[str, Any] = Field(description=_SPEC_DOC)
    note: str | None = Field(default=None, max_length=300)


class ModelUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=400)
    spec: dict[str, Any] | None = Field(default=None, description=_SPEC_DOC)
    note: str | None = Field(default=None, max_length=300)


class ValidateBody(BaseModel):
    spec: dict[str, Any]


class QueryBody(BaseModel):
    request: dict[str, Any] = Field(
        description=(
            'What to compute: {"measures": ["revenue"], "dimensions": [{"entity": "orders", "column": "date", '
            '"level": "month"}], "filters": [{"entity": "customers", "column": "country", "op": "eq", '
            '"value": "ES"}], "order": [{"by": "revenue", "direction": "desc"}], "limit": 200}.'
        )
    )
    version: int | None = Field(default=None, ge=1, description="A saved version (default: the current one).")


def _fail(exc: SemanticError) -> ApiError:
    p = exc.params

    def s(k: str, n: int = 60) -> str:
        return str(p.get(k, ""))[:n]

    k = exc.kind
    if k == "column_unknown":
        return ApiError(422, "semantic_column_unknown", f"the column {s('column')!r} of {s('entity', 40)!r} is not in the data", entity=s("entity", 40), column=s("column"))
    if k == "role_mismatch":
        return ApiError(422, "semantic_role_mismatch", f"the column {s('column')!r} cannot be a {s('role', 20)}", entity=s("entity", 40), column=s("column"), role=s("role", 20))
    if k == "data_source_unknown":
        return ApiError(422, "semantic_data_source_unknown", f"the entity {s('entity', 40)!r} has no usable data source", entity=s("entity", 40))
    if k == "relationship_invalid":
        return ApiError(422, "semantic_relationship_invalid", f"the relationship {s('id', 40)!r} is not valid", id=s("id", 40))
    if k == "ambiguous_path":
        return ApiError(422, "semantic_ambiguous_path", f"{s('source', 40)!r} and {s('target', 40)!r} are linked by more than one active path", source=s("source", 40), target=s("target", 40))
    if k == "cycle":
        return ApiError(422, "semantic_cycle", f"the relationships form a cycle ({s('chain', 200)})", chain=s("chain", 200))
    if k == "formula_invalid":
        return ApiError(422, "semantic_formula_invalid", f"the measure {s('measure', 40)!r} is not valid ({s('reason', 30)})", measure=s("measure", 40), reason=s("reason", 30))
    if k == "measure_cycle":
        return ApiError(422, "semantic_measure_cycle", f"measures refer to each other ({s('chain', 200)})", chain=s("chain", 200))
    if k == "metric_not_approved":
        return ApiError(409, "semantic_metric_not_approved", f"{s('slug', 48)!r} is not an approved metric of this data source", slug=s("slug", 48))
    if k == "metric_unavailable":
        return ApiError(409, "semantic_metric_unavailable", f"the governed metric {s('slug', 48)!r} is no longer approved", slug=s("slug", 48))
    if k == "fanout_refused":
        return ApiError(422, "semantic_fanout_refused", f"{s('target', 40)!r} cannot be used with measures of {s('entity', 40)!r}: it would repeat their numbers", entity=s("entity", 40), target=s("target", 40))
    if k == "dimension_unreachable":
        return ApiError(422, "semantic_dimension_unreachable", f"no relationship leads from {s('entity', 40)!r} to {s('target', 40)!r}", entity=s("entity", 40), target=s("target", 40))
    if k == "key_not_unique":
        return ApiError(422, "semantic_key_not_unique", f"{s('column')!r} of {s('entity', 40)!r} repeats in {p.get('duplicates', 0)} rows, so it cannot be the one side", entity=s("entity", 40), column=s("column"), duplicates=int(p.get("duplicates", 0) or 0))
    if k == "time_axis_required":
        return ApiError(422, "semantic_time_axis_required", "time helpers need exactly one date dimension with a period")
    if k == "grain_unsupported":
        return ApiError(422, "semantic_grain_unsupported", f"{s('function', 20)} does not work with {s('level', 20)} periods", function=s("function", 20), level=s("level", 20))
    if k == "data_changed":
        return ApiError(409, "semantic_data_changed", f"the data of {s('entity', 40)!r} no longer has the column {s('column')!r}", entity=s("entity", 40), column=s("column"))
    if k == "too_large":
        return ApiError(422, "semantic_too_large", f"the query is over the limit of {p.get('max', 0)}", max=int(p.get("max", 0) or 0))
    if k == "time":
        return ApiError(422, "semantic_time_exceeded", f"the query took longer than {p.get('seconds', 0)} seconds", seconds=int(p.get("seconds", 0) or 0))
    if k == "limit":
        return ApiError(409, "semantic_limit", f"this workspace already has {p.get('max', 0)} semantic models", max=int(p.get("max", 0) or 0))
    if k == "plan_limit":
        return ApiError(402, "semantic_plan_limit", f"this workspace can keep at most {p.get('max', 0)} semantic models", max=int(p.get("max", 0) or 0))
    if k == "not_found":
        return ApiError(404, "semantic_not_found", "semantic model not found")
    return ApiError(422, "semantic_spec_invalid", f"the model is not valid at {s('field', 80)}", field=s("field", 80))


def _get(db: Session, workspace_id: str, model_id: str) -> SemanticModel:
    m = service.get_active(db, workspace_id, model_id)
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "semantic_not_found", "semantic model not found")
    return m


def _can_write(user: Any, member: Any) -> bool:
    return bool(user.is_superuser or getattr(member, "role", "owner") not in ("viewer", "service_account", "annotator"))


@router.get("/semantic-models/schema", summary="Vocabulary and limits of semantic models")
def semantic_schema(user: CurrentUser) -> dict[str, Any]:
    """Roles, aggregations, cardinalities, time helpers and the caps; no data is read."""
    return specmod.static_schema()


@router.get("/workspaces/{workspace_id}/semantic-models", summary="List semantic models")
def list_models(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    member = _require_access(user, db, workspace_id)
    from pycaret_server.perms import service as perms

    return {
        "items": [
            service.serialise(db, m)
            for m in perms.filter_visible(db, user, workspace_id, "semantic_model", service.active_models(db, workspace_id))
        ],
        "can_write": _can_write(user, member),
        "max_models": service.cap(db, workspace_id, "max_semantic_models"),
    }


@router.post(
    "/workspaces/{workspace_id}/semantic-models/validate",
    summary="Check a semantic model spec without saving it",
)
def validate_model(
    workspace_id: str, body: ValidateBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    try:
        return {"spec": service.validate(db, user, workspace_id, body.spec)}
    except SemanticError as exc:
        raise _fail(exc) from exc


@router.post(
    "/workspaces/{workspace_id}/semantic-models",
    status_code=status.HTTP_201_CREATED,
    summary="Create a semantic model",
)
def create_model(
    workspace_id: str, body: ModelCreate, request: Request, user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    try:
        spec = service.validate(db, user, workspace_id, body.spec)
        m = service.create(
            db, workspace_id=workspace_id, name=clean_text(body.name, 80),
            description=clean_text(body.description, 400) if body.description else None,
            spec=spec, user=user, note=body.note, request=request,
        )
    except SemanticError as exc:
        raise _fail(exc) from exc
    db.commit()
    return service.serialise(db, m, detail=True)


@router.get("/workspaces/{workspace_id}/semantic-models/{model_id}", summary="One semantic model")
def get_model(
    workspace_id: str, model_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)],
    version: int | None = None,
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    out = service.serialise(db, m, detail=True)
    if version is not None:
        v = service.version(db, m, version)
        if v is None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "semantic_not_found", "semantic model not found")
        out["spec"] = v.spec
    return out


@router.put("/workspaces/{workspace_id}/semantic-models/{model_id}", summary="Save a new version of a semantic model")
def update_model(
    workspace_id: str, model_id: str, body: ModelUpdate, request: Request, user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    try:
        if body.spec is not None:
            spec = service.validate(db, user, workspace_id, body.spec)
        else:
            cur = service.version(db, m)
            spec = cur.spec if cur else {}
        service.save_version(
            db, m, spec=spec, user=user, name=clean_text(body.name, 80) if body.name else None,
            description=clean_text(body.description, 400) if body.description is not None else None,
            note=body.note, request=request,
        )
    except SemanticError as exc:
        raise _fail(exc) from exc
    db.commit()
    return service.serialise(db, m, detail=True)


@router.delete(
    "/workspaces/{workspace_id}/semantic-models/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive a semantic model",
)
def delete_model(
    workspace_id: str, model_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    require_workspace_writer(user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    service.archive(db, m, user=user, request=request)
    db.commit()


@router.post("/workspaces/{workspace_id}/semantic-models/{model_id}/query", summary="Run a query on a semantic model")
def query_model(
    workspace_id: str, model_id: str, body: QueryBody, request: Request, user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Measures by dimensions, with filters. Joins follow the model's relationships; numbers come from
    the data sources' current stored data and approved governed metrics."""
    _require_access(user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    _rate_limit(request, user)
    try:
        return service.run_query(db, user, m, body.request, body.version)
    except SemanticError as exc:
        raise _fail(exc) from exc


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=ask_llm.MAX_QUESTION_CHARS)


@router.get(
    "/workspaces/{workspace_id}/semantic-models/{model_id}/ask/schema",
    summary="What a question over this model may use",
)
def ask_schema(
    workspace_id: str, model_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """The entities, measures and hierarchies a question can name, and whether a model can take questions."""
    _require_access(user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    v = service.version(db, m)
    return {
        **ask_semantic.vocabulary(v.spec if v else {"entities": [], "measures": [], "hierarchies": []}),
        "llm_available": ask_api.llm_available(db, workspace_id) and not demo.is_demo(user),
        "max_question_chars": ask_llm.MAX_QUESTION_CHARS,
    }


@router.post(
    "/llm/workspaces/{workspace_id}/semantic-models/{model_id}/ask",
    summary="Ask a question over a semantic model",
)
def ask_model(
    workspace_id: str, model_id: str, body: AskBody, request: Request, user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The AI model turns the question into a request (measures by dimensions), our code runs it with the same
    joins, governed metrics and row security as the query route, and one sentence words the result.

    Advisory: the request is returned so you can open it in the guided builder or pin it to a dashboard."""
    question = " ".join(body.question.split())
    if not question:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ask_question_empty", "ask something")
    _require_llm_caller(request, user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    _rate_limit(request, user)
    if not ask_api.llm_available(db, workspace_id):
        raise ApiError(
            status.HTTP_409_CONFLICT, "ask_llm_unavailable",
            "no AI model is set up for this workspace; use the query builder",
        )
    settings = get_settings()

    def charge_call() -> None:
        enforce_limit(request, "llm", user.id, settings.rate_limit_llm_user, settings.rate_limit_llm_window_seconds)
        enforce_limit(request, "ask_ws_day", workspace_id, settings.ask_llm_daily_workspace, 86400)

    enforce_limit(request, "ask_ws_day", workspace_id, settings.ask_llm_daily_workspace, 86400)
    v = service.version(db, m)
    if v is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "semantic_not_found", "semantic model not found")
    language = request_language(request)
    try:
        answer = ask_semantic.ask_for_answer(
            db, workspace_id=workspace_id, user_id=user.id, question=question, spec=v.spec,
            run=lambda req: service.run_query(db, user, m, req), language=language, charge=charge_call,
        )
    except ask_llm.AskLLMError as exc:
        if exc.kind == "unanswerable":
            return {"question": question, "request": None, "result": None, "summary": ask_llm.clean_summary(str(exc)),
                    "error_code": "ask_unanswerable", "model": None}
        if exc.kind == "unavailable":
            raise ApiError(status.HTTP_409_CONFLICT, "ask_llm_unavailable", "no AI model is set up for this workspace; use the query builder") from exc
        if exc.kind == "unusable":
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ask_llm_unusable", "the AI model did not return a request we can run; rephrase or use the query builder") from exc
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "ask_llm_failed", "the AI model call failed") from exc
    summary = ask_semantic.summarise(
        db, workspace_id=workspace_id, user_id=user.id, question=question, result=answer.result,
        language=language, charge=charge_call,
    )
    return {
        "question": question, "request": answer.request, "result": answer.result, "summary": summary,
        "error_code": None, "model": answer.model,
    }


@router.post(
    "/workspaces/{workspace_id}/semantic-models/{model_id}/import-metrics",
    summary="Add the approved governed metrics as measures",
)
def import_metrics(
    workspace_id: str, model_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """One measure per approved metric of the entities' data sources; running it twice adds nothing."""
    require_workspace_writer(user, db, workspace_id)
    m = _get(db, workspace_id, model_id)
    try:
        _v, added = service.import_metrics(db, user, m, request)
    except SemanticError as exc:
        raise _fail(exc) from exc
    db.commit()
    return {"added": added, "model": service.serialise(db, m, detail=True)}
