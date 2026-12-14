"""Prompt branches of the registered-model routes (see ``genai_compat.prompts``).

Every hook returns the protocol answer when the call concerns a prompt and ``None`` when the
registered-model route should go on with an ordinary model. The caller has already checked that
the key may write (writes) or read (reads).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.genai import prompts as svc
from pycaret_server.genai.models import GenaiPrompt, GenaiPromptAlias, GenaiPromptVersion
from pycaret_server.genai_compat import prompts as pc


def _pairs(items: Any) -> dict[str, Any]:
    if isinstance(items, dict):
        return dict(items)
    return {
        i.get("key"): i.get("value") for i in items or [] if isinstance(i, dict) and i.get("key")
    }


def _ver(db: Session, p: GenaiPrompt, v: Any) -> GenaiPromptVersion:
    return svc.version(db, p, pc.number(v))


def model_exists_as_prompt(db: Session, ws: str, name: Any) -> bool:
    return pc.find(db, ws, name) is not None


def create_model(db: Session, user: Any, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    tags = _pairs(body.get("tags"))
    if not pc.has_prompt_tag(tags):
        return None
    pc.require_writer(user, db, ws)
    p = pc.create_model(db, ws, user.id, body, tags)
    return {"registered_model": pc.model_json(db, p)}


def get_model(db: Session, ws: str, name: Any) -> dict[str, Any] | None:
    p = pc.find(db, ws, name)
    return None if p is None else {"registered_model": pc.model_json(db, p)}


def update_model(db: Session, user: Any, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    if "description" in body:
        p.description = (str(body["description"] or "").strip()[:500]) or None
        db.commit()
        db.refresh(p)
    return {"registered_model": pc.model_json(db, p)}


def delete_model(db: Session, user: Any, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    pc.delete_prompt(db, p)
    return {}


def rename_model(db: Session, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    if pc.find(db, ws, body.get("name")) is None:
        return None
    raise ApiError(400, "genai_compat_invalid", "a prompt cannot be renamed; register a new prompt")


def set_tag(
    db: Session, user: Any, ws: str, body: dict[str, Any], *, delete: bool
) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    if delete:
        pc.delete_tag(db, "prompt", p.id, body.get("key"))
    else:
        pc.set_tag(db, ws, "prompt", p.id, body.get("key"), body.get("value"))
    db.commit()
    return {}


def is_prompt_search(filter_text: str | None) -> bool:
    return bool(filter_text) and pc.IS_PROMPT in filter_text and "!=" not in filter_text.split(pc.IS_PROMPT, 1)[1][:12]


def is_prompt_version_search(db: Session, ws: str, filter_text: str | None) -> bool:
    f = pc.name_filter(filter_text)
    return f is not None and f[0] == "=" and pc.find(db, ws, f[1]) is not None


def search_models(
    db: Session, ws: str, filter_text: str | None, max_results: int, offset: int
) -> dict[str, Any] | None:
    """Only a search for prompts is answered here (the filter names the prompt tag)."""
    if (
        not filter_text
        or pc.IS_PROMPT not in filter_text
        or "!=" in filter_text.split(pc.IS_PROMPT, 1)[1][:12]
    ):
        return None
    f = pc.name_filter(filter_text)
    rows = [
        p
        for p in db.scalars(
            select(GenaiPrompt).where(GenaiPrompt.workspace_id == ws).order_by(GenaiPrompt.name)
        )
        if pc.name_matches(f, p.name)
    ]
    page = rows[offset : offset + max_results]
    out: dict[str, Any] = {"registered_models": [pc.model_json(db, p) for p in page]}
    return {"_page": out, "_more": offset + max_results < len(rows)}


def alias(
    db: Session, user: Any, ws: str, body: dict[str, Any], *, delete: bool
) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    if delete:
        row = db.scalar(
            select(GenaiPromptAlias).where(
                GenaiPromptAlias.prompt_id == p.id,
                GenaiPromptAlias.alias == str(body.get("alias") or ""),
            )
        )
        if row is None:
            raise ApiError(
                404,
                "genai_alias_not_found",
                f"alias {body.get('alias')} does not exist on this prompt",
            )
        db.delete(row)
        db.commit()
        return {}
    a = str(body.get("alias") or "")
    if svc.check_alias(a) != a:
        raise ApiError(
            400, "genai_alias_invalid", "an alias is lowercase letters, digits, - or _ (40 max)"
        )
    svc.set_alias(db, p, a, pc.number(body.get("version")), user.id)
    db.commit()
    return {}


def get_alias(db: Session, ws: str, name: Any, alias_: Any) -> dict[str, Any] | None:
    p = pc.find(db, ws, name)
    if p is None:
        return None
    a = str(alias_ or "")
    row = db.scalar(
        select(GenaiPromptAlias).where(
            GenaiPromptAlias.prompt_id == p.id, GenaiPromptAlias.alias == a
        )
    )
    if row is None:
        raise ApiError(404, "genai_alias_not_found", f"alias {a} does not exist on this prompt")
    v = db.get(GenaiPromptVersion, row.version_id)
    assert v is not None
    return {"model_version": pc.version_json(db, p, v)}


def create_version(db: Session, user: Any, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    v = pc.create_version(db, p, user.id, body, _pairs(body.get("tags")))
    return {"model_version": pc.version_json(db, p, v)}


def get_version(db: Session, ws: str, name: Any, version: Any) -> dict[str, Any] | None:
    p = pc.find(db, ws, name)
    return None if p is None else {"model_version": pc.version_json(db, p, _ver(db, p, version))}


def update_version(db: Session, user: Any, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    v = _ver(db, p, body.get("version"))
    if "description" in body:
        v.commit_message = (str(body["description"] or "")[:500]) or None
        db.commit()
    return {"model_version": pc.version_json(db, p, v)}


def delete_version(db: Session, user: Any, ws: str, body: dict[str, Any]) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    pc.delete_version(db, p, _ver(db, p, body.get("version")))
    return {}


def version_tag(
    db: Session, user: Any, ws: str, body: dict[str, Any], *, delete: bool
) -> dict[str, Any] | None:
    p = pc.find(db, ws, body.get("name"))
    if p is None:
        return None
    pc.require_writer(user, db, ws)
    v = _ver(db, p, body.get("version"))
    if delete:
        pc.delete_tag(db, "prompt_version", v.id, body.get("key"))
    else:
        pc.set_tag(db, ws, "prompt_version", v.id, body.get("key"), body.get("value"))
    db.commit()
    return {}


def search_versions(
    db: Session, ws: str, filter_text: str | None, max_results: int, offset: int
) -> dict[str, Any] | None:
    """Versions of prompts, when the filter is ``name = '<a prompt>'``."""
    f = pc.name_filter(filter_text)
    if f is None or f[0] != "=":
        return None
    p = pc.find(db, ws, f[1])
    if p is None:
        return None
    vs = list(
        db.scalars(
            select(GenaiPromptVersion)
            .where(GenaiPromptVersion.prompt_id == p.id)
            .order_by(GenaiPromptVersion.version.desc())
        )
    )
    al = svc.aliases_by_version(db, p.id)
    page = vs[offset : offset + max_results]
    return {
        "_page": {"model_versions": [pc.version_json(db, p, v, al) for v in page]},
        "_more": offset + max_results < len(vs),
    }


def latest_versions(db: Session, ws: str, name: Any) -> dict[str, Any] | None:
    p = pc.find(db, ws, name)
    if p is None:
        return None
    return {
        "model_versions": [pc.version_json(db, p, svc.version(db, p, p.latest_version))]
        if p.latest_version
        else []
    }
