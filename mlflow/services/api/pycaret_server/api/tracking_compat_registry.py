"""Compatibility layer, registry part: registered models and model versions.

Mounted at ``/api/2.0/mlflow`` beside ``tracking_compat``. A client that speaks
the MLflow REST protocol can register, find, tag, alias and stage models:

  registered-models/   create  get  rename  update(PATCH)  delete(DELETE)  search
                       get-latest-versions(GET|POST)  set-tag  delete-tag(DELETE)
                       alias(POST set | DELETE | GET)
  model-versions/      create  get  update(PATCH)  delete(DELETE)  search
                       transition-stage  set-tag  delete-tag(DELETE)  get-download-uri

Registered models live in the workspace of the key. Reads accept a ``read`` or
``track`` key; every change needs ``write`` (a logging-only key cannot touch the
registry). Production follows the registry's own rule: a workspace admin only.

Differences from the reference behaviour, on purpose:

* A new version starts in ``Staging``; ``None`` is accepted as a target stage
  (it means ``Staging``) but never shown.
* A version made here is never deployable: its files are not loaded by the server.
* ``Production`` always archives the previous production version (one at a time).
* ``INVALID_STATE`` answers use HTTP 400, so clients do not retry them.
* ``get-download-uri`` is empty for versions trained here (AutoML): their files are
  not served through this protocol.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.tracking import _writes
from pycaret_server.api.tracking_compat import Body_, Db, _error, _need, _pairs, _ProtocolRoute
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.db import (
    Deployment,
    RegisteredModel,
    RegisteredModelAlias,
    RegisteredModelVersion,
)
from pycaret_server.errors import ApiError
from pycaret_server.genai_compat import registry_hooks as ph
from pycaret_server.model_names import clean_model_name
from pycaret_server.tracking import registry_compat as rc
from pycaret_server.tracking import search as srch
from pycaret_server.tracking import service as svc

_EXISTS = frozenset({"registered_model_name_already_exists_in_workspac"})
_STAGES = {"none": "staging", "staging": "staging", "production": "production", "archived": "archived"}
_SHOWN = {"staging": "Staging", "production": "Production", "archived": "Archived"}
_MAX_RESULTS = 1000


class _RegistryRoute(_ProtocolRoute):
    """The protocol route, with a refused state change answered as ``INVALID_STATE``."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        # The plain handler (not the parent's): this class maps the 409 errors itself.
        original = APIRoute.get_route_handler(self)

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except ApiError as exc:
                if exc.status_code == 409 and exc.code not in _EXISTS:
                    message = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
                    return JSONResponse(
                        {"error_code": "INVALID_STATE", "message": str(message)}, status_code=400
                    )
                return _error(exc.status_code, exc.detail, exc.headers)
            except RequestValidationError:
                return _error(400, "the request is not valid for this endpoint")

        return handler


router = APIRouter(prefix="/api/2.0/mlflow", tags=["tracking-compat"], route_class=_RegistryRoute)
Text = Annotated[str | None, Query(max_length=1000)]


# ---------------------------------------------------------------- helpers


def _ms(dt: Any) -> int:
    dt = svc.utc(dt)
    return int(dt.timestamp() * 1000) if dt is not None else 0


def _tag_list(tags: dict[str, Any] | None) -> list[dict[str, str]]:
    return [{"key": k, "value": v} for k, v in (tags or {}).items()]


def _args(request: Request, payload: dict[str, Any] | None) -> dict[str, Any]:
    """Query string and JSON body together (the body wins): some verbs may use either."""
    return {**dict(request.query_params), **(payload or {})}


def _version_number(value: Any) -> int:
    if isinstance(value, bool) or not (
        isinstance(value, int) or (isinstance(value, str) and value.isascii() and value.isdigit())
    ):
        raise ApiError(400, "tracking_key_invalid", "version is required", kind="version", max=250)
    n = int(value)
    if n < 1 or n > 2**31 - 1:
        raise ApiError(404, "version_not_found", "version not found")
    return n


def _description(value: Any) -> str | None:
    if value is None:
        return None
    return svc.clean_value("description", value, "tag") or None


def _find_model(db: Session, ws: str, name: Any) -> RegisteredModel:
    if not isinstance(name, str) or not name.strip():
        raise ApiError(400, "tracking_key_invalid", "name is required", kind="name", max=128)
    rm = db.scalar(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == ws, RegisteredModel.name == name.strip()
        )
    )
    if rm is None:
        raise ApiError(404, "registered_model_not_found", "registered model not found")
    return rm


def _find_version(db: Session, rm: RegisteredModel, number: Any) -> RegisteredModelVersion:
    v = db.scalar(
        select(RegisteredModelVersion).where(
            RegisteredModelVersion.registered_model_id == rm.id,
            RegisteredModelVersion.version == _version_number(number),
        )
    )
    if v is None:
        raise ApiError(404, "version_not_found", "version not found")
    return v


def _versions_of(db: Session, model_ids: list[str]) -> dict[str, list[RegisteredModelVersion]]:
    out: dict[str, list[RegisteredModelVersion]] = {i: [] for i in model_ids}
    if model_ids:
        rows = db.scalars(
            select(RegisteredModelVersion)
            .where(RegisteredModelVersion.registered_model_id.in_(model_ids))
            .order_by(RegisteredModelVersion.version)
        )
        for v in rows:
            out[v.registered_model_id].append(v)
    return out


def _aliases_of(db: Session, model_ids: list[str]) -> dict[str, list[RegisteredModelAlias]]:
    out: dict[str, list[RegisteredModelAlias]] = {i: [] for i in model_ids}
    if model_ids:
        rows = db.scalars(
            select(RegisteredModelAlias)
            .where(RegisteredModelAlias.registered_model_id.in_(model_ids))
            .order_by(RegisteredModelAlias.alias)
        )
        for a in rows:
            out[a.registered_model_id].append(a)
    return out


def _version_json(
    name: str, v: RegisteredModelVersion, aliases: list[RegisteredModelAlias] | None = None
) -> dict[str, Any]:
    return {
        "name": name,
        "version": str(v.version),
        "creation_timestamp": _ms(v.created_at),
        "last_updated_timestamp": _ms(v.updated_at),
        "user_id": v.promoted_by or "",
        "current_stage": _SHOWN.get(v.status, "Archived"),
        "description": v.notes or "",
        "source": v.source or "",
        "run_id": v.run_id or "",
        "status": "READY",
        "status_message": "",
        "tags": _tag_list(v.kv_tags),
        "run_link": "",
        "aliases": [a.alias for a in aliases or [] if a.version_id == v.id],
    }


def _model_json(
    rm: RegisteredModel,
    versions: list[RegisteredModelVersion],
    aliases: list[RegisteredModelAlias],
) -> dict[str, Any]:
    number = {v.id: v.version for v in versions}
    latest = []
    for stage in ("staging", "production", "archived"):
        of_stage = [v for v in versions if v.status == stage]
        if of_stage:
            latest.append(_version_json(rm.name, max(of_stage, key=lambda v: v.version), aliases))
    return {
        "name": rm.name,
        "creation_timestamp": _ms(rm.created_at),
        "last_updated_timestamp": _ms(rm.updated_at),
        "user_id": rm.created_by or "",
        "description": rm.description or "",
        "latest_versions": latest,
        "tags": _tag_list(rm.kv_tags),
        "aliases": [{"alias": a.alias, "version": str(number[a.version_id])} for a in aliases if a.version_id in number],
    }


def _model_view(db: Session, rm: RegisteredModel) -> dict[str, Any]:
    return _model_json(rm, _versions_of(db, [rm.id])[rm.id], _aliases_of(db, [rm.id])[rm.id])


def _version_view(db: Session, rm: RegisteredModel, v: RegisteredModelVersion) -> dict[str, Any]:
    return _version_json(rm.name, v, _aliases_of(db, [rm.id])[rm.id])


def _writer(db: Session, user: Any) -> str:
    ws = svc.workspace_for_user(db, user)
    require_workspace_writer(user, db, ws)
    return ws


# ----------------------------------------------------- search and paging


_FILTER_OPS = frozenset({"=", "!=", "like", "ilike", "in", "not in", "is null", "is not null"})


def _parse_filter(text: str | None, fields: frozenset[str]) -> list[srch.Clause]:
    """``name = 'x' AND tags.team LIKE 'a%'``: text fields (and tags) joined by AND."""
    if text is None or not text.strip():
        return []
    if len(text) > srch.MAX_FILTER_LENGTH:
        raise srch._err(srch.MAX_FILTER_LENGTH, "the filter is too long")
    p = srch._Parser(srch._tokenize(text))
    out: list[srch.Clause] = []
    while True:
        tok = p.next()
        if tok.kind != "word":
            raise srch._err(tok.pos, "expected a field name such as name")
        word: str = tok.value
        prefix, dot, rest = word.partition(".")
        if dot and prefix.lower() in ("tags", "tag") and rest:
            kind, key = "tag", rest
        elif word.lower() in fields:
            kind, key = "attribute", word.lower()
        else:
            allowed = ", ".join(sorted(fields) + ["tags.<name>"])
            raise srch._err(tok.pos, f"unknown field '{word}'; use {allowed}")
        op, op_pos, raw = p.operator()
        if op not in _FILTER_OPS:
            raise srch._err(op_pos, "text supports = != LIKE ILIKE IN NOT IN and IS [NOT] NULL only")
        value: Any = None
        if isinstance(raw, list):
            value = tuple(p._text(t) for t in raw)
        elif raw is not None:
            value = p._text(raw)
        out.append(srch.Clause(kind, key, op, value, tok.pos))
        if len(out) > srch.MAX_CLAUSES:
            raise srch._err(tok.pos, f"a filter can have at most {srch.MAX_CLAUSES} conditions")
        nxt = p.peek()
        if nxt.kind == "end":
            return out
        if not p.is_kw(nxt, "and"):
            raise srch._err(nxt.pos, "expected AND between conditions")
        p.next()
        if p.peek().kind == "end":
            raise srch._err(p.peek().pos, "a condition is missing after AND")


def _parse_order(items: list[str] | None, fields: frozenset[str], default: str) -> list[tuple[str, bool]]:
    out: list[tuple[str, bool]] = []
    for item in (items or [default])[: srch.MAX_ORDER_BY + 1]:
        m = re.fullmatch(r"\s*([A-Za-z_]+)(?:\s+(asc|desc))?\s*", item or "", re.IGNORECASE)
        if m is None or m.group(1).lower() not in fields:
            allowed = ", ".join(sorted(fields))
            raise srch._err(0, f"cannot sort by '{item}'; use one of {allowed}, each with ASC or DESC")
        out.append((m.group(1).lower(), (m.group(2) or "asc").lower() == "desc"))
    if len(out) > srch.MAX_ORDER_BY:
        raise srch._err(0, f"at most {srch.MAX_ORDER_BY} sort keys are allowed")
    return out


def _page(
    rows: list[Any],
    keys: dict[str, Callable[[Any], Any]],
    order: list[tuple[str, bool]],
    *,
    scope: list[str],
    filter_text: str | None,
    order_by: list[str] | None,
    max_results: int,
    page_token: str | None,
) -> tuple[list[Any], str | None]:
    if max_results < 1 or max_results > _MAX_RESULTS:
        raise ApiError(400, "tracking_key_invalid", "max_results must be 1 to 1000", kind="max_results", max=1000)
    fp = srch._fingerprint(scope, filter_text, order_by, "active")
    offset = srch._decode_token(page_token, fp) if page_token else 0
    for field, desc in reversed(order):
        rows = sorted(rows, key=keys[field], reverse=desc)
    shown = rows[offset : offset + max_results]
    more = offset + max_results < len(rows)
    return shown, srch._encode_token(offset + max_results, fp) if more else None


# ------------------------------------------------------ registered models


@router.post("/registered-models/create", summary="Create a registered model")
def models_create(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.create_model(db, user, ws, body)) is not None:
        return hit
    if ph.model_exists_as_prompt(db, ws, body["name"]):
        raise ApiError(409, "registered_model_name_already_exists_in_workspac", "registered model already exists in workspace")
    name = clean_model_name(body["name"])
    tags = rc.clean_tags(_pairs(body.get("tags")))
    rm = RegisteredModel(
        workspace_id=ws,
        project_id=None,
        name=name,
        description=_description(body.get("description")),
        tags=["from-code"],
        kv_tags=rc.merge_tags(None, tags),
        owner_user_id=user.id,
        created_by=user.id,
    )
    taken = ApiError(
        409,
        "registered_model_name_already_exists_in_workspac",
        f"registered model {name!r} already exists in workspace",
        name=name,
    )
    if db.scalar(select(RegisteredModel.id).where(RegisteredModel.workspace_id == ws, RegisteredModel.name == name)):
        raise taken
    db.add(rm)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise taken from None
    db.refresh(rm)
    return {"registered_model": _model_view(db, rm)}


@router.get("/registered-models/get", summary="One registered model")
def models_get(user: BearerKeyUser, db: Db, name: Text = None) -> dict[str, Any]:
    ws = svc.workspace_for_user(db, user)
    if (hit := ph.get_model(db, ws, name)) is not None:
        return hit
    rm = _find_model(db, ws, name)
    return {"registered_model": _model_view(db, rm)}


@router.post("/registered-models/rename", summary="Rename a registered model")
def models_rename(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name", "new_name")
    _writes(request, user)
    ws = _writer(db, user)
    ph.rename_model(db, ws, body)
    rm = _find_model(db, ws, body["name"])
    new = clean_model_name(body["new_name"])
    if new != rm.name:
        if db.scalar(select(RegisteredModel.id).where(RegisteredModel.workspace_id == ws, RegisteredModel.name == new)):
            raise ApiError(
                409,
                "registered_model_name_already_exists_in_workspac",
                f"registered model {new!r} already exists in workspace",
                name=new,
            )
        rm.name = new
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise ApiError(
                409,
                "registered_model_name_already_exists_in_workspac",
                f"registered model {new!r} already exists in workspace",
                name=new,
            ) from None
        db.refresh(rm)
    return {"registered_model": _model_view(db, rm)}


@router.patch("/registered-models/update", summary="Change the description of a registered model")
def models_update(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.update_model(db, user, ws, body)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    if "description" in body:
        rm.description = _description(body["description"])
        rc.touch(rm)
        db.commit()
        db.refresh(rm)
    return {"registered_model": _model_view(db, rm)}


@router.delete("/registered-models/delete", summary="Delete a registered model")
def models_delete(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(_args(request, payload), "name")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.delete_model(db, user, ws, body)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    from pycaret_server.api.registry import delete_model

    delete_model(rm.id, user, db)  # same rules as the app: no production version, no deployments
    return {}


@router.get("/registered-models/search", summary="Search registered models")
def models_search(
    user: BearerKeyUser,
    db: Db,
    filter_: Annotated[str | None, Query(alias="filter", max_length=4000)] = None,
    max_results: Annotated[int, Query()] = 100,
    order_by: Annotated[list[str] | None, Query()] = None,
    page_token: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    ws = svc.workspace_for_user(db, user)
    if max_results < 1 or max_results > _MAX_RESULTS:
        raise ApiError(400, "tracking_key_invalid", "max_results must be 1 to 1000", kind="max_results", max=1000)
    pfp = srch._fingerprint(["prompts", ws], filter_, order_by, "active")
    poff = srch._decode_token(page_token, pfp) if page_token and ph.is_prompt_search(filter_) else 0
    if (hit := ph.search_models(db, ws, filter_, max_results, poff)) is not None:
        out_p = dict(hit["_page"])
        if hit["_more"]:
            out_p["next_page_token"] = srch._encode_token(poff + max_results, pfp)
        return out_p
    clauses = _parse_filter(filter_, frozenset({"name"}))
    order = _parse_order(order_by, frozenset({"name", "creation_timestamp", "last_updated_timestamp"}), "name ASC")
    models = list(db.scalars(select(RegisteredModel).where(RegisteredModel.workspace_id == ws).order_by(RegisteredModel.name)))
    models = [
        m
        for m in models
        if srch.match_clauses(
            clauses, metrics={}, params={}, tags=dict(m.kv_tags or {}), attributes={"name": m.name}
        )
    ]
    keys: dict[str, Callable[[Any], Any]] = {
        "name": lambda m: m.name,
        "creation_timestamp": lambda m: _ms(m.created_at),
        "last_updated_timestamp": lambda m: _ms(m.updated_at),
    }
    shown, token = _page(
        models,
        keys,
        order,
        scope=["registered-models", ws],
        filter_text=filter_,
        order_by=order_by,
        max_results=max_results,
        page_token=page_token,
    )
    ids = [m.id for m in shown]
    versions, aliases = _versions_of(db, ids), _aliases_of(db, ids)
    out: dict[str, Any] = {"registered_models": [_model_json(m, versions[m.id], aliases[m.id]) for m in shown]}
    if token:
        out["next_page_token"] = token
    return out


def _latest(db: Session, rm: RegisteredModel, stages: Any) -> dict[str, Any]:
    wanted: set[str] | None = None
    if stages:
        if not isinstance(stages, list):
            stages = [stages]
        wanted = set()
        for s in stages:
            stage = _STAGES.get(str(s).strip().lower())
            if stage is None:
                raise ApiError(400, "invalid_status", "invalid status")
            wanted.add(stage)
    versions = _versions_of(db, [rm.id])[rm.id]
    aliases = _aliases_of(db, [rm.id])[rm.id]
    out = []
    for stage in ("staging", "production", "archived"):
        if wanted is not None and stage not in wanted:
            continue
        of_stage = [v for v in versions if v.status == stage]
        if of_stage:
            out.append(_version_json(rm.name, max(of_stage, key=lambda v: v.version), aliases))
    return {"model_versions": out}


@router.get("/registered-models/get-latest-versions", summary="Latest version of each stage")
def models_latest_get(
    user: BearerKeyUser, db: Db, name: Text = None, stages: Annotated[list[str] | None, Query()] = None
) -> dict[str, Any]:
    ws = svc.workspace_for_user(db, user)
    if (hit := ph.latest_versions(db, ws, name)) is not None:
        return hit
    return _latest(db, _find_model(db, ws, name), stages)


@router.post("/registered-models/get-latest-versions", summary="Latest version of each stage")
def models_latest_post(user: BearerKeyUser, db: Db, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name")
    ws = svc.workspace_for_user(db, user)
    if (hit := ph.latest_versions(db, ws, body["name"])) is not None:
        return hit
    return _latest(db, _find_model(db, ws, body["name"]), body.get("stages"))


@router.post("/registered-models/set-tag", summary="Set a tag of a registered model")
def models_set_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name", "key")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.set_tag(db, user, ws, body, delete=False)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    rm.kv_tags = rc.merge_tags(rm.kv_tags, rc.clean_tags([(body["key"], body.get("value"))]))
    rc.touch(rm)
    db.commit()
    return {}


@router.delete("/registered-models/delete-tag", summary="Remove a tag of a registered model")
def models_delete_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(_args(request, payload), "name", "key")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.set_tag(db, user, ws, body, delete=True)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    rm.kv_tags = {k: v for k, v in (rm.kv_tags or {}).items() if k != body["key"]}
    rc.touch(rm)
    db.commit()
    return {}


# ---------------------------------------------------------------- aliases


@router.post("/registered-models/alias", summary="Point an alias at a version")
def alias_set(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name", "alias", "version")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.alias(db, user, ws, body, delete=False)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    alias = rc.check_alias(body["alias"])
    v = _find_version(db, rm, body["version"])
    row = db.get(RegisteredModelAlias, (rm.id, alias))
    if row is not None:
        row.version_id = v.id
    else:
        n = len(_aliases_of(db, [rm.id])[rm.id])
        if n >= rc.MAX_ALIASES:
            raise ApiError(
                422,
                "tracking_workspace_limit",
                f"this model already has {n} aliases",
                what="aliases",
                max=rc.MAX_ALIASES,
            )
        db.add(RegisteredModelAlias(registered_model_id=rm.id, alias=alias, version_id=v.id))
    rc.touch(rm)
    db.commit()
    return {}


@router.delete("/registered-models/alias", summary="Remove an alias")
def alias_delete(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(_args(request, payload), "name", "alias")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.alias(db, user, ws, body, delete=True)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    row = db.get(RegisteredModelAlias, (rm.id, str(body["alias"]).strip()))
    if row is None:
        raise ApiError(
            404, "registry_alias_not_found", f"alias {body['alias']} does not exist on this model", alias=str(body["alias"])[:256]
        )
    db.delete(row)
    rc.touch(rm)
    db.commit()
    return {}


@router.get("/registered-models/alias", summary="The version an alias points at")
def alias_get(user: BearerKeyUser, db: Db, name: Text = None, alias: Text = None) -> dict[str, Any]:
    ws = svc.workspace_for_user(db, user)
    if (hit := ph.get_alias(db, ws, name, alias)) is not None:
        return hit
    rm = _find_model(db, ws, name)
    row = db.get(RegisteredModelAlias, (rm.id, (alias or "").strip()))
    if row is None:
        raise ApiError(
            404, "registry_alias_not_found", f"alias {alias} does not exist on this model", alias=(alias or "")[:256]
        )
    v = db.get(RegisteredModelVersion, row.version_id)
    assert v is not None
    return {"model_version": _version_view(db, rm, v)}


# --------------------------------------------------------- model versions


@router.post("/model-versions/create", summary="Register a model version")
def versions_create(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name")
    if not body.get("source") and not body.get("model_id"):
        raise ApiError(400, "tracking_key_invalid", "source is required", kind="source", max=1024)
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.create_version(db, user, ws, body)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    v = rc.create_version(
        db,
        user,
        rm,
        source=body.get("source"),
        run_id=body.get("run_id") or None,
        model_id=body.get("model_id") or None,
        description=_description(body.get("description")),
        tags=rc.merge_tags(None, rc.clean_tags(_pairs(body.get("tags")))),
    )
    return {"model_version": _version_view(db, rm, v)}


@router.get("/model-versions/get", summary="One model version")
def versions_get(user: BearerKeyUser, db: Db, name: Text = None, version: Text = None) -> dict[str, Any]:
    ws = svc.workspace_for_user(db, user)
    if (hit := ph.get_version(db, ws, name, version)) is not None:
        return hit
    rm = _find_model(db, ws, name)
    return {"model_version": _version_view(db, rm, _find_version(db, rm, version))}


@router.patch("/model-versions/update", summary="Change the description of a model version")
def versions_update(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name", "version")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.update_version(db, user, ws, body)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    v = _find_version(db, rm, body["version"])
    if "description" in body:
        v.notes = _description(body["description"])
        rc.touch(v)
        db.commit()
        db.refresh(v)
    return {"model_version": _version_view(db, rm, v)}


@router.delete("/model-versions/delete", summary="Delete a model version")
def versions_delete(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(_args(request, payload), "name", "version")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.delete_version(db, user, ws, body)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    v = _find_version(db, rm, body["version"])
    if v.status == "production":
        raise ApiError(
            409,
            "registry_version_in_production",
            f"version {v.version} is in production; move it to another stage first",
            version=v.version,
        )
    if db.scalar(select(Deployment.id).where(Deployment.registered_model_version_id == v.id).limit(1)):
        raise ApiError(
            409,
            "registered_model_version_has_active_deployments",
            "registered model version has active deployments — delete those first, then withdraw the promotion",
        )
    if rm.current_version_id == v.id:
        rm.current_version_id = None
    db.execute(delete(RegisteredModelAlias).where(RegisteredModelAlias.version_id == v.id))
    db.delete(v)
    rc.touch(rm)
    db.commit()
    return {}


@router.get("/model-versions/search", summary="Search model versions")
def versions_search(
    user: BearerKeyUser,
    db: Db,
    filter_: Annotated[str | None, Query(alias="filter", max_length=4000)] = None,
    max_results: Annotated[int, Query()] = 200,
    order_by: Annotated[list[str] | None, Query()] = None,
    page_token: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    ws = svc.workspace_for_user(db, user)
    if max_results < 1 or max_results > _MAX_RESULTS:
        raise ApiError(400, "tracking_key_invalid", "max_results must be 1 to 1000", kind="max_results", max=1000)
    pfp = srch._fingerprint(["prompt-versions", ws], filter_, order_by, "active")
    poff = srch._decode_token(page_token, pfp) if page_token and ph.is_prompt_version_search(db, ws, filter_) else 0
    if (hit := ph.search_versions(db, ws, filter_, max_results, poff)) is not None:
        out_p = dict(hit["_page"])
        if hit["_more"]:
            out_p["next_page_token"] = srch._encode_token(poff + max_results, pfp)
        return out_p
    clauses = _parse_filter(filter_, frozenset({"name", "run_id", "source_path"}))
    order = _parse_order(
        order_by,
        frozenset({"version_number", "name", "creation_timestamp", "last_updated_timestamp"}),
        "version_number DESC",
    )
    models = {m.id: m for m in db.scalars(select(RegisteredModel).where(RegisteredModel.workspace_id == ws))}
    by_model = _versions_of(db, list(models))
    rows: list[tuple[RegisteredModel, RegisteredModelVersion]] = []
    for mid, versions in by_model.items():
        rm = models[mid]
        for v in versions:
            attrs = {"name": rm.name, "run_id": v.run_id, "source_path": v.source}
            if srch.match_clauses(clauses, metrics={}, params={}, tags=dict(v.kv_tags or {}), attributes=attrs):
                rows.append((rm, v))
    rows.sort(key=lambda r: (r[0].name, r[1].version))
    keys: dict[str, Callable[[Any], Any]] = {
        "version_number": lambda r: r[1].version,
        "name": lambda r: r[0].name,
        "creation_timestamp": lambda r: _ms(r[1].created_at),
        "last_updated_timestamp": lambda r: _ms(r[1].updated_at),
    }
    shown, token = _page(
        rows,
        keys,
        order,
        scope=["model-versions", ws],
        filter_text=filter_,
        order_by=order_by,
        max_results=max_results,
        page_token=page_token,
    )
    aliases = _aliases_of(db, list({rm.id for rm, _ in shown}))
    out: dict[str, Any] = {"model_versions": [_version_json(rm.name, v, aliases[rm.id]) for rm, v in shown]}
    if token:
        out["next_page_token"] = token
    return out


@router.post("/model-versions/transition-stage", summary="Move a model version to a stage")
def versions_transition(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name", "version")
    _writes(request, user)
    rm = _find_model(db, _writer(db, user), body["name"])
    v = _find_version(db, rm, body["version"])
    stage = _STAGES.get(str(body.get("stage") or "none").strip().lower())
    if stage is None:
        raise ApiError(400, "invalid_status", "invalid status")
    from pycaret_server.api.registry import set_version_status

    if stage == "staging" and body.get("archive_existing_versions") is True:
        others = [
            o
            for o in _versions_of(db, [rm.id])[rm.id]
            if o.id != v.id and o.status == "staging"
        ]
        for o in others:
            if rm.current_version_id == o.id:
                raise ApiError(
                    409,
                    "current_version_cannot_leave",
                    f"version {o.version} is the current version; make another version current first",
                    version=o.version,
                )
        for o in others:
            set_version_status(rm.id, o.id, {"status": "archived"}, user, db)
    # Production archives the previous production version and needs a workspace admin
    # (that rule lives in set_version_status, shared with the app's own promote route).
    if v.status != stage or stage == "production":
        set_version_status(rm.id, v.id, {"status": stage}, user, db)
        db.refresh(v)
    return {"model_version": _version_view(db, rm, v)}


@router.post("/model-versions/set-tag", summary="Set a tag of a model version")
def versions_set_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(payload, "name", "version", "key")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.version_tag(db, user, ws, body, delete=False)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    v = _find_version(db, rm, body["version"])
    v.kv_tags = rc.merge_tags(v.kv_tags, rc.clean_tags([(body["key"], body.get("value"))]))
    rc.touch(v)
    db.commit()
    return {}


@router.delete("/model-versions/delete-tag", summary="Remove a tag of a model version")
def versions_delete_tag(user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None) -> dict[str, Any]:
    body = _need(_args(request, payload), "name", "version", "key")
    _writes(request, user)
    ws = _writer(db, user)
    if (hit := ph.version_tag(db, user, ws, body, delete=True)) is not None:
        return hit
    rm = _find_model(db, ws, body["name"])
    v = _find_version(db, rm, body["version"])
    v.kv_tags = {k: val for k, val in (v.kv_tags or {}).items() if k != body["key"]}
    rc.touch(v)
    db.commit()
    return {}


@router.get("/model-versions/get-download-uri", summary="Where the files of a version are")
def versions_download_uri(user: BearerKeyUser, db: Db, name: Text = None, version: Text = None) -> dict[str, Any]:
    rm = _find_model(db, svc.workspace_for_user(db, user), name)
    return {"artifact_uri": rc.download_uri(db, _find_version(db, rm, version))}
