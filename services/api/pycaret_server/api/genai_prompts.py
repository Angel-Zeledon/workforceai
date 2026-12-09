"""Prompt registry: prompts, immutable versions, aliases, diff, render, lineage.

  GET    /workspaces/{ws}/genai/prompts                 POST same path (writer)
  GET    /workspaces/{ws}/genai/prompts/by-name/{name}  load a version for code (?alias= | ?version=)
  GET    /genai/prompts/{id}                            PATCH, DELETE same path (writer)
  POST   /genai/prompts/{id}/versions                   new version (writer)
  GET    /genai/prompts/{id}/versions/{version}
  PUT    /genai/prompts/{id}/aliases/{alias}            point an alias at a version (writer)
  DELETE /genai/prompts/{id}/aliases/{alias}
  GET    /genai/prompts/{id}/diff?from=&to=
  POST   /genai/prompts/{id}/render                     fill the variables (changes nothing)
  GET    /genai/prompts/{id}/lineage                    evaluation runs, apps and endpoints using it

Viewers read; workspace writers change; demo accounts cannot change anything.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.db import User, get_db
from pycaret_server.errors import ApiError
from pycaret_server.genai import prompts as svc
from pycaret_server.genai import service
from pycaret_server.genai.models import (
    GenaiPrompt,
    GenaiPromptAlias,
    GenaiPromptLink,
    GenaiPromptVersion,
)

router = APIRouter(tags=["genai"])


# ------------------------------------------------------------------ schemas


class Message(BaseModel):
    role: str = Field(max_length=16, description="system, user, assistant or tool.")
    content: str = Field(max_length=100_000)


class ContentIn(BaseModel):
    kind: str | None = Field(
        default=None,
        description="'text' (one template) or 'chat' (messages). Inferred when omitted.",
    )
    template: str | None = Field(
        default=None, max_length=100_000, description="Text with {{ variables }}."
    )
    messages: list[Message] | None = Field(default=None, max_length=svc.MAX_MESSAGES)
    model_settings: dict[str, Any] | None = Field(
        default=None,
        description="Suggested call settings kept with the version (endpoint, temperature, max_tokens...).",
    )
    commit_message: str | None = Field(default=None, max_length=500)

    def content(self) -> dict[str, Any]:
        return svc.normalize_content(
            self.kind,
            self.template,
            [m.model_dump() for m in self.messages] if self.messages is not None else None,
            self.model_settings,
        )


class PromptCreate(ContentIn):
    name: str = Field(min_length=1, max_length=80, description="Lowercase letters, digits, . _ -")
    description: str | None = Field(default=None, max_length=500)
    tags: dict[str, str] | None = None


class PromptPatch(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    tags: dict[str, str] | None = None


class AliasWrite(BaseModel):
    version: int = Field(ge=1)


class RenderIn(BaseModel):
    version: int | None = Field(default=None, ge=1)
    alias: str | None = Field(default=None, max_length=40)
    variables: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------ helpers


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {
        u.id: u.display_name or u.email for u in db.scalars(select(User).where(User.id.in_(ids)))
    }


def _prompt_read(db: Session, p: GenaiPrompt) -> dict[str, Any]:
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "description": p.description,
        "tags": p.tags or {},
        "latest_version": p.latest_version,
        "aliases": svc.alias_map(db, p.id),
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def _version_read(
    p: GenaiPrompt, v: GenaiPromptVersion, aliases: list[str], names: dict[str, str]
) -> dict[str, Any]:
    return {
        "id": v.id,
        "prompt_id": p.id,
        "prompt_name": p.name,
        "version": v.version,
        "uri": f"{p.name}@{v.version}",
        "kind": v.kind,
        "template": v.template,
        "messages": v.messages,
        "variables": v.variables or [],
        "model_settings": v.model_settings,
        "commit_message": v.commit_message,
        "aliases": aliases,
        "is_latest": v.version == p.latest_version,
        "created_at": v.created_at,
        "created_by": v.created_by,
        "created_by_name": names.get(v.created_by or ""),
    }


def _detail(db: Session, p: GenaiPrompt) -> dict[str, Any]:
    versions = list(
        db.scalars(
            select(GenaiPromptVersion)
            .where(GenaiPromptVersion.prompt_id == p.id)
            .order_by(GenaiPromptVersion.version.desc())
        )
    )
    by_version = svc.aliases_by_version(db, p.id)
    names = _names(db, {v.created_by for v in versions})
    out = _prompt_read(db, p)
    out["versions"] = [
        {
            "version": v.version,
            "kind": v.kind,
            "commit_message": v.commit_message,
            "variables": v.variables or [],
            "aliases": by_version.get(str(v.version), []),
            "created_at": v.created_at,
            "created_by_name": names.get(v.created_by or ""),
        }
        for v in versions
    ]
    latest = versions[0] if versions else None
    out["latest"] = (
        _version_read(p, latest, by_version.get(str(latest.version), []), names) if latest else None
    )
    return out


def _load(db: Session, user: Any, prompt_id: str, *, write: bool = False) -> GenaiPrompt:
    service.require_enabled()
    p = svc.get_prompt(db, prompt_id)
    (service.writer if write else service.reader)(user, db, p.workspace_id)
    return p


# ------------------------------------------------------------------- routes


@router.get("/workspaces/{workspace_id}/genai/prompts", summary="List prompts")
def list_prompts(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=80)] = None,
) -> list[dict[str, Any]]:
    """Prompts of the workspace with their latest version number and aliases, newest change first."""
    service.reader(user, db, workspace_id)
    stmt = select(GenaiPrompt).where(GenaiPrompt.workspace_id == workspace_id)
    if q:
        stmt = stmt.where(GenaiPrompt.name.contains(q.strip().lower()))
    return [
        _prompt_read(db, p)
        for p in db.scalars(stmt.order_by(GenaiPrompt.updated_at.desc()).limit(500))
    ]


@router.post(
    "/workspaces/{workspace_id}/genai/prompts",
    status_code=status.HTTP_201_CREATED,
    summary="Create a prompt (its version 1)",
)
def create_prompt(
    workspace_id: str,
    payload: PromptCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Register a prompt: a text template or chat messages with ``{{ variables }}``, plus
    optional model settings. It becomes version 1; later changes are new versions."""
    service.writer(user, db, workspace_id)
    p, _ = svc.create_prompt(
        db,
        workspace_id,
        user.id,
        name=payload.name,
        description=payload.description,
        tags=payload.tags,
        content=payload.content(),
        commit_message=payload.commit_message,
    )
    db.commit()
    return _detail(db, p)


@router.get(
    "/workspaces/{workspace_id}/genai/prompts/by-name/{name}",
    summary="Load a prompt version by name and alias",
)
def load_prompt(
    workspace_id: str,
    name: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    alias: Annotated[str | None, Query(max_length=40)] = None,
    version: Annotated[int | None, Query(ge=1)] = None,
    app: Annotated[
        str | None,
        Query(max_length=120, description="Name of the calling app, recorded in the lineage."),
    ] = None,
) -> dict[str, Any]:
    """What code loads at run time: the version an alias points at (``production``...), a
    version number, or the latest. ``app`` records which application uses it."""
    service.reader(user, db, workspace_id)
    p = svc.by_name(db, workspace_id, name)
    v = svc.resolve(db, p, alias=alias, number=version)
    if app and app.strip():
        svc.add_link(
            db, workspace_id=workspace_id, prompt_id=p.id, version_id=v.id,
            kind="app", ref=app.strip(), label=app.strip(),
        )  # fmt: skip
        db.commit()
    aliases = svc.aliases_by_version(db, p.id).get(str(v.version), [])
    return _version_read(p, v, aliases, _names(db, {v.created_by}))


@router.get("/genai/prompts/{prompt_id}", summary="One prompt with its versions")
def get_prompt(
    prompt_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    return _detail(db, _load(db, user, prompt_id))


@router.patch("/genai/prompts/{prompt_id}", summary="Change a prompt's description or tags")
def patch_prompt(
    prompt_id: str,
    payload: PromptPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    p = _load(db, user, prompt_id, write=True)
    fields = payload.model_fields_set
    if "description" in fields:
        p.description = (payload.description or "").strip() or None
    if "tags" in fields:
        p.tags = svc.check_tags(payload.tags)
    db.commit()
    return _detail(db, p)


@router.delete(
    "/genai/prompts/{prompt_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a prompt and all its versions",
)
def delete_prompt(
    prompt_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    """Spans that used one of its versions keep their data; their link to the prompt is cleared."""
    p = _load(db, user, prompt_id, write=True)
    from sqlalchemy import update

    from pycaret_server.genai.models import GenaiSpan

    vids = list(
        db.scalars(select(GenaiPromptVersion.id).where(GenaiPromptVersion.prompt_id == p.id))
    )
    if vids:
        db.execute(
            update(GenaiSpan)
            .where(GenaiSpan.prompt_version_id.in_(vids))
            .values(prompt_version_id=None)
        )
    db.execute(delete(GenaiPromptLink).where(GenaiPromptLink.prompt_id == p.id))
    db.execute(delete(GenaiPromptAlias).where(GenaiPromptAlias.prompt_id == p.id))
    db.execute(delete(GenaiPromptVersion).where(GenaiPromptVersion.prompt_id == p.id))
    db.delete(p)
    db.commit()


@router.post(
    "/genai/prompts/{prompt_id}/versions",
    status_code=status.HTTP_201_CREATED,
    summary="Save a new version of a prompt",
)
def create_version(
    prompt_id: str,
    payload: ContentIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Versions never change once saved. Saving the same content as the latest version is refused."""
    p = _load(db, user, prompt_id, write=True)
    v = svc.create_version(db, p, user.id, payload.content(), payload.commit_message)
    db.commit()
    return _version_read(p, v, [], _names(db, {v.created_by}))


@router.get("/genai/prompts/{prompt_id}/versions/{version}", summary="One version of a prompt")
def get_version(
    prompt_id: str, version: int, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    p = _load(db, user, prompt_id)
    v = svc.version(db, p, version)
    aliases = svc.aliases_by_version(db, p.id).get(str(v.version), [])
    return _version_read(p, v, aliases, _names(db, {v.created_by}))


@router.put("/genai/prompts/{prompt_id}/aliases/{alias}", summary="Point an alias at a version")
def put_alias(
    prompt_id: str,
    alias: str,
    payload: AliasWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Create or move an alias (``production``, ``staging``...). Code that loads the prompt by
    alias gets the new version on its next load; nothing else changes."""
    p = _load(db, user, prompt_id, write=True)
    svc.set_alias(db, p, alias, payload.version, user.id)
    db.commit()
    return {"aliases": svc.alias_map(db, p.id)}


@router.delete(
    "/genai/prompts/{prompt_id}/aliases/{alias}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove an alias",
)
def delete_alias(
    prompt_id: str, alias: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    p = _load(db, user, prompt_id, write=True)
    row = db.scalar(
        select(GenaiPromptAlias).where(
            GenaiPromptAlias.prompt_id == p.id, GenaiPromptAlias.alias == alias.lower()
        )
    )
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "genai_alias_not_found",
            "this prompt has no such alias",
            alias=alias[:40],
        )
    db.delete(row)
    db.commit()


@router.get("/genai/prompts/{prompt_id}/diff", summary="Compare two versions of a prompt")
def diff_versions(
    prompt_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    from_version: Annotated[int, Query(alias="from", ge=1)],
    to_version: Annotated[int, Query(alias="to", ge=1)],
) -> dict[str, Any]:
    """Line by line (added / removed / unchanged), plus variables and model settings that changed."""
    p = _load(db, user, prompt_id)
    return svc.diff(svc.version(db, p, from_version), svc.version(db, p, to_version))


@router.post("/genai/prompts/{prompt_id}/render", summary="Fill a prompt's variables")
def render_prompt(
    prompt_id: str,
    payload: RenderIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """The text (or messages) with ``{{ variables }}`` replaced; nothing is stored or sent to
    a model. Variables without a value stay as they are and are listed in ``missing``."""
    p = _load(db, user, prompt_id)
    v = svc.resolve(db, p, alias=payload.alias, number=payload.version)
    return {"version": v.version, **svc.render(v, payload.variables)}


@router.get("/genai/prompts/{prompt_id}/lineage", summary="Where a prompt is used")
def lineage(
    prompt_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Evaluation runs whose candidates used a version, apps whose traces (or loads) used one,
    and LLM endpoints seen in those traces; most recent first."""
    p = _load(db, user, prompt_id)
    rows = db.execute(
        select(GenaiPromptLink, GenaiPromptVersion.version)
        .join(GenaiPromptVersion, GenaiPromptVersion.id == GenaiPromptLink.version_id)
        .where(GenaiPromptLink.prompt_id == p.id)
        .order_by(GenaiPromptLink.last_seen_at.desc())
        .limit(500)
    ).all()
    return {
        "items": [
            {
                "kind": link.kind,
                "ref": link.ref,
                "label": link.label,
                "version": number,
                "first_seen_at": link.created_at,
                "last_seen_at": link.last_seen_at,
            }
            for link, number in rows
        ]
    }
