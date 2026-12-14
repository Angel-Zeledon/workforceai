"""The prompt registry through the registered-model routes of the open MLflow protocol.

A client registers a prompt as a registered model carrying the tag ``mlflow.prompt.is_prompt`` and
each version as a model version whose text is the tag ``mlflow.prompt.text``. Here those calls are
mapped onto the GenAI prompt registry (prompts, immutable versions, aliases), so the same prompt
is usable from code, the UI and the gateway. Registered models that are not prompts are untouched.

Differences on purpose: prompt names are lowercase letters, digits, ``.`` ``_`` ``-`` (80 max); a
version with the same content as the latest one is not duplicated (the latest is returned);
versions have no stages.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.genai import prompts as svc
from pycaret_server.genai import service
from pycaret_server.genai.models import (
    GenaiPrompt,
    GenaiPromptAlias,
    GenaiPromptLink,
    GenaiPromptVersion,
    GenaiSpan,
)
from pycaret_server.genai_compat.models import GenaiCompatTag

IS_PROMPT = "mlflow.prompt.is_prompt"
TEXT = "mlflow.prompt.text"
CONFIG = "mlflow.prompt.model_config"
TYPE = "_mlflow_prompt_type"
DERIVED = frozenset({IS_PROMPT, TEXT, CONFIG, TYPE})


def _ms(dt: datetime | None) -> int:
    if dt is None:
        return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def has_prompt_tag(tags: Any) -> bool:
    """True when a tag list / map marks a prompt."""
    items = (
        tags.items()
        if isinstance(tags, dict)
        else [(t.get("key"), t.get("value")) for t in tags or [] if isinstance(t, dict)]
    )
    return any(k == IS_PROMPT and str(v).lower() == "true" for k, v in items)


def find(db: Session, ws: str, name: Any) -> GenaiPrompt | None:
    if not isinstance(name, str) or not name.strip():
        return None
    return db.scalar(
        select(GenaiPrompt).where(GenaiPrompt.workspace_id == ws, GenaiPrompt.name == name.strip())
    )


def need(db: Session, ws: str, name: Any) -> GenaiPrompt:
    p = find(db, ws, name)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_prompt_not_found", "prompt not found")
    return p


def number(value: Any) -> int:
    if isinstance(value, bool) or not (
        isinstance(value, int) or (isinstance(value, str) and value.isascii() and value.isdigit())
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "tracking_key_invalid",
            "version is required",
            kind="version",
            max=250,
        )
    n = int(value)
    if n < 1 or n > 2**31 - 1:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "genai_prompt_version_not_found", "version not found"
        )
    return n


# ------------------------------------------------------------------ tags


def _custom_tags(db: Session, scope: str, ref_id: str) -> dict[str, str]:
    return {
        t.key: t.value
        for t in db.scalars(
            select(GenaiCompatTag)
            .where(GenaiCompatTag.scope == scope, GenaiCompatTag.ref_id == ref_id)
            .order_by(GenaiCompatTag.key)
        )
    }


def set_tag(db: Session, ws: str, scope: str, ref_id: str, key: Any, value: Any) -> None:
    if not isinstance(key, str) or not key.strip() or len(key) > 250:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "tracking_key_invalid",
            "key is required",
            kind="key",
            max=250,
        )
    if key in DERIVED:
        return  # fixed by the content itself
    row = db.scalar(
        select(GenaiCompatTag).where(
            GenaiCompatTag.scope == scope,
            GenaiCompatTag.ref_id == ref_id,
            GenaiCompatTag.key == key,
        )
    )
    n = db.scalar(
        select(func.count())
        .select_from(GenaiCompatTag)
        .where(GenaiCompatTag.scope == scope, GenaiCompatTag.ref_id == ref_id)
    )
    if row is None and int(n or 0) >= 50:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "genai_compat_invalid", "at most 50 tags", max=50
        )
    now = datetime.now(UTC)
    if row is None:
        db.add(
            GenaiCompatTag(
                workspace_id=ws,
                scope=scope,
                ref_id=ref_id,
                key=key,
                value=str(value if value is not None else "")[:8000],
                updated_at=now,
            )
        )
    else:
        row.value = str(value if value is not None else "")[:8000]
        row.updated_at = now


def delete_tag(db: Session, scope: str, ref_id: str, key: Any) -> None:
    if key in DERIVED:
        return
    db.execute(
        delete(GenaiCompatTag).where(
            GenaiCompatTag.scope == scope,
            GenaiCompatTag.ref_id == ref_id,
            GenaiCompatTag.key == key,
        )
    )


# ------------------------------------------------------------------ views


def _tag_list(tags: dict[str, str]) -> list[dict[str, str]]:
    return [{"key": k, "value": v} for k, v in tags.items()]


def version_json(
    db: Session, p: GenaiPrompt, v: GenaiPromptVersion, aliases: dict[str, list[str]] | None = None
) -> dict[str, Any]:
    text = v.template if v.kind == "text" else json.dumps(v.messages or [])
    tags: dict[str, str] = {IS_PROMPT: "true", TEXT: text or "", TYPE: v.kind}
    if v.model_settings:
        tags[CONFIG] = json.dumps(v.model_settings)
    tags.update(_custom_tags(db, "prompt_version", v.id))
    al = aliases if aliases is not None else svc.aliases_by_version(db, p.id)
    return {
        "name": p.name,
        "version": str(v.version),
        "creation_timestamp": _ms(v.created_at),
        "last_updated_timestamp": _ms(v.created_at),
        "user_id": v.created_by or "",
        "current_stage": "None",
        "description": v.commit_message or "",
        "source": "",
        "run_id": "",
        "status": "READY",
        "status_message": "",
        "tags": _tag_list(tags),
        "run_link": "",
        "aliases": al.get(str(v.version), []),
    }


def model_json(db: Session, p: GenaiPrompt) -> dict[str, Any]:
    amap = svc.alias_map(db, p.id)
    tags: dict[str, str] = {IS_PROMPT: "true", **(p.tags or {}), **_custom_tags(db, "prompt", p.id)}
    return {
        "name": p.name,
        "creation_timestamp": _ms(p.created_at),
        "last_updated_timestamp": _ms(p.updated_at),
        "user_id": p.created_by or "",
        "description": p.description or "",
        "latest_versions": [],
        "tags": _tag_list(tags),
        "aliases": [{"alias": a, "version": str(n)} for a, n in amap.items()],
    }


# ------------------------------------------------------------------ writes


def create_model(
    db: Session, ws: str, user_id: str | None, body: dict[str, Any], tags: dict[str, Any]
) -> GenaiPrompt:
    name = svc.check_name(str(body.get("name") or ""))
    n = db.scalar(
        select(func.count()).select_from(GenaiPrompt).where(GenaiPrompt.workspace_id == ws)
    )
    cap = get_settings().genai_max_prompts
    if int(n or 0) >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_too_many_prompts",
            "this workspace has reached the maximum number of prompts",
            max=cap,
        )
    if find(db, ws, name) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "registered_model_name_already_exists_in_workspac",
            f"registered model {name!r} already exists in workspace",
            name=name,
        )
    p = GenaiPrompt(
        workspace_id=ws,
        name=name,
        description=(str(body.get("description") or "").strip()[:500] or None),
        tags=None,
        latest_version=0,
        created_by=user_id,
    )
    db.add(p)
    db.flush()
    for k, v in tags.items():
        set_tag(db, ws, "prompt", p.id, k, v)
    db.commit()
    db.refresh(p)
    return p


def create_version(
    db: Session, p: GenaiPrompt, user_id: str | None, body: dict[str, Any], tags: dict[str, Any]
) -> GenaiPromptVersion:
    text = tags.get(TEXT)
    if not isinstance(text, str) or not text:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "genai_prompt_invalid",
            f"the tag {TEXT} (the prompt text) is required",
            reason="template_empty",
        )
    kind = "text"
    messages = None
    if str(tags.get(TYPE) or "").lower() == "chat" or (
        text.lstrip().startswith("[") and tags.get(TYPE) is None
    ):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            kind, messages = "chat", parsed
    settings = None
    if tags.get(CONFIG):
        try:
            settings = json.loads(str(tags[CONFIG]))
        except ValueError:
            settings = None
        if not isinstance(settings, dict):
            settings = None
    content = svc.normalize_content(kind, text if kind == "text" else None, messages, settings)
    try:
        v = svc.create_version(db, p, user_id, content, str(body.get("description") or "") or None)
    except ApiError as exc:
        if getattr(exc, "code", "") != "genai_prompt_unchanged":
            raise
        db.rollback()
        v = svc.version(db, p, p.latest_version)
    for k, val in tags.items():
        set_tag(db, p.workspace_id, "prompt_version", v.id, k, val)
    db.commit()
    db.refresh(v)
    return v


def delete_prompt(db: Session, p: GenaiPrompt) -> None:
    vids = list(
        db.scalars(select(GenaiPromptVersion.id).where(GenaiPromptVersion.prompt_id == p.id))
    )
    if vids:
        db.execute(
            update(GenaiSpan)
            .where(GenaiSpan.prompt_version_id.in_(vids))
            .values(prompt_version_id=None)
        )
        db.execute(
            delete(GenaiCompatTag).where(
                GenaiCompatTag.scope == "prompt_version", GenaiCompatTag.ref_id.in_(vids)
            )
        )
    db.execute(
        delete(GenaiCompatTag).where(
            GenaiCompatTag.scope == "prompt", GenaiCompatTag.ref_id == p.id
        )
    )
    db.execute(delete(GenaiPromptLink).where(GenaiPromptLink.prompt_id == p.id))
    db.execute(delete(GenaiPromptAlias).where(GenaiPromptAlias.prompt_id == p.id))
    db.execute(delete(GenaiPromptVersion).where(GenaiPromptVersion.prompt_id == p.id))
    db.delete(p)
    db.commit()


def delete_version(db: Session, p: GenaiPrompt, v: GenaiPromptVersion) -> None:
    db.execute(
        update(GenaiSpan).where(GenaiSpan.prompt_version_id == v.id).values(prompt_version_id=None)
    )
    db.execute(
        delete(GenaiCompatTag).where(
            GenaiCompatTag.scope == "prompt_version", GenaiCompatTag.ref_id == v.id
        )
    )
    db.execute(delete(GenaiPromptLink).where(GenaiPromptLink.version_id == v.id))
    db.execute(delete(GenaiPromptAlias).where(GenaiPromptAlias.version_id == v.id))
    db.delete(v)
    db.flush()
    db.commit()


# ------------------------------------------------------------------ search


def name_filter(text: str | None) -> tuple[str, str] | None:
    """``(op, value)`` of a ``name`` condition in a protocol filter, if any."""
    if not text:
        return None
    m = re.search(r"\bname\s*(=|!=|ILIKE|LIKE)\s*'((?:[^']|'')*)'", text, re.I)
    return (m.group(1).lower(), m.group(2).replace("''", "'")) if m else None


def name_matches(f: tuple[str, str] | None, name: str) -> bool:
    if f is None:
        return True
    op, val = f
    if op == "=":
        return name == val
    if op == "!=":
        return name != val
    rx = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in val)
    return re.fullmatch(rx, name, re.S | re.I) is not None


def require_writer(user: Any, db: Session, ws: str) -> None:
    service.writer(user, db, ws)
