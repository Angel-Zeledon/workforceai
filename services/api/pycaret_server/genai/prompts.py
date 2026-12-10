"""Prompt registry rules: names, immutable versions, aliases, references, render, diff, lineage.

A prompt is either ``text`` (one template) or ``chat`` (role + content messages). Variables
are written ``{{ name }}``; they are found when a version is saved and filled by
:func:`render`. Versions are never changed: a change is a new version, and an alias
(``production``, ``staging``...) is the movable pointer code should load. ``latest`` is a
reserved alias that always means the newest version.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.genai.models import (
    GenaiPrompt,
    GenaiPromptAlias,
    GenaiPromptLink,
    GenaiPromptVersion,
)

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
ALIAS_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.]{0,63})\s*\}\}")
ROLES = ("system", "user", "assistant", "tool")
MAX_MESSAGES = 50
MAX_SETTINGS_BYTES = 4000
MAX_TAGS = 20
RESERVED_ALIASES = frozenset({"latest"})
LINK_KINDS = ("eval_run", "app", "endpoint")


def _invalid(reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "genai_prompt_invalid",
        f"the prompt is not valid: {reason}",
        reason=reason,
    )


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME_RE.match(name):
        raise _invalid("bad_name")
    return name


def check_alias(alias: str) -> str:
    alias = (alias or "").strip().lower()
    if not ALIAS_RE.match(alias) or alias in RESERVED_ALIASES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_alias_invalid",
            "an alias is 1-40 lowercase letters, digits, - or _, starts with a letter, and is not 'latest'",
        )
    return alias


def check_tags(tags: dict[str, Any] | None) -> dict[str, str] | None:
    if not tags:
        return None
    if len(tags) > MAX_TAGS:
        raise _invalid("too_many_tags")
    out: dict[str, str] = {}
    for k, v in tags.items():
        if not isinstance(k, str) or not 0 < len(k) <= 60:
            raise _invalid("bad_tag")
        out[k] = str(v)[:200]
    return out


def variables_of(
    kind: str, template: str | None, messages: list[dict[str, Any]] | None
) -> list[str]:
    texts = [template or ""] if kind == "text" else [m.get("content") or "" for m in messages or []]
    seen: list[str] = []
    for t in texts:
        for m in VAR_RE.finditer(t):
            if m.group(1) not in seen:
                seen.append(m.group(1))
    return seen


def normalize_content(
    kind: str | None,
    template: str | None,
    messages: list[dict[str, Any]] | None,
    model_settings: dict[str, Any] | None,
) -> dict[str, Any]:
    """Validated ``{kind, template, messages, model_settings, variables, content_hash}``."""
    cap = get_settings().genai_max_template_chars
    kind = kind or ("chat" if messages is not None and template is None else "text")
    if kind not in ("text", "chat"):
        raise _invalid("bad_kind")
    if kind == "text":
        if messages is not None:
            raise _invalid("messages_on_text")
        if not isinstance(template, str) or not template.strip():
            raise _invalid("template_empty")
        if len(template) > cap:
            raise _invalid("template_too_long")
        msgs = None
    else:
        if template is not None:
            raise _invalid("template_on_chat")
        if not isinstance(messages, list) or not messages or len(messages) > MAX_MESSAGES:
            raise _invalid("messages_empty")
        msgs = []
        total = 0
        for m in messages:
            if not isinstance(m, dict) or m.get("role") not in ROLES:
                raise _invalid("bad_role")
            content = m.get("content")
            if not isinstance(content, str):
                raise _invalid("bad_message")
            total += len(content)
            msgs.append({"role": m["role"], "content": content})
        if total > cap:
            raise _invalid("template_too_long")
        if not any(m["content"].strip() for m in msgs):
            raise _invalid("template_empty")
    settings = None
    if model_settings:
        if not isinstance(model_settings, dict):
            raise _invalid("bad_model_settings")
        try:
            raw = json.dumps(model_settings, sort_keys=True, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise _invalid("bad_model_settings") from exc
        if len(raw.encode()) > MAX_SETTINGS_BYTES:
            raise _invalid("model_settings_too_large")
        settings = json.loads(raw)
    digest = hashlib.sha256(
        json.dumps(
            {"k": kind, "t": template if kind == "text" else None, "m": msgs, "s": settings},
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    return {
        "kind": kind,
        "template": template if kind == "text" else None,
        "messages": msgs,
        "model_settings": settings,
        "variables": variables_of(kind, template, msgs),
        "content_hash": digest,
    }


# ------------------------------------------------------------------- lookups


def get_prompt(db: Session, prompt_id: str) -> GenaiPrompt:
    p = db.get(GenaiPrompt, prompt_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_prompt_not_found", "prompt not found")
    return p


def by_name(db: Session, workspace_id: str, name: str) -> GenaiPrompt:
    p = db.scalar(
        select(GenaiPrompt).where(
            GenaiPrompt.workspace_id == workspace_id, GenaiPrompt.name == name
        )
    )
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_prompt_not_found", "prompt not found")
    return p


def version(db: Session, prompt: GenaiPrompt, number: int) -> GenaiPromptVersion:
    v = db.scalar(
        select(GenaiPromptVersion).where(
            GenaiPromptVersion.prompt_id == prompt.id, GenaiPromptVersion.version == number
        )
    )
    if v is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "genai_prompt_version_not_found",
            "this prompt has no such version",
            version=number,
        )
    return v


def aliases_by_version(db: Session, prompt_id: str) -> dict[str, list[str]]:
    rows = db.execute(
        select(GenaiPromptAlias.alias, GenaiPromptVersion.version)
        .join(GenaiPromptVersion, GenaiPromptVersion.id == GenaiPromptAlias.version_id)
        .where(GenaiPromptAlias.prompt_id == prompt_id)
        .order_by(GenaiPromptAlias.alias)
    ).all()
    out: dict[str, list[str]] = {}
    for alias, number in rows:
        out.setdefault(str(number), []).append(alias)
    return out


def alias_map(db: Session, prompt_id: str) -> dict[str, int]:
    rows = db.execute(
        select(GenaiPromptAlias.alias, GenaiPromptVersion.version)
        .join(GenaiPromptVersion, GenaiPromptVersion.id == GenaiPromptAlias.version_id)
        .where(GenaiPromptAlias.prompt_id == prompt_id)
    ).all()
    return {a: int(v) for a, v in rows}


def resolve(
    db: Session, prompt: GenaiPrompt, *, alias: str | None = None, number: int | None = None
) -> GenaiPromptVersion:
    """The version an alias or a number names; neither = the latest."""
    if number is not None:
        return version(db, prompt, number)
    if alias and alias != "latest":
        v = db.scalar(
            select(GenaiPromptVersion)
            .join(GenaiPromptAlias, GenaiPromptAlias.version_id == GenaiPromptVersion.id)
            .where(GenaiPromptAlias.prompt_id == prompt.id, GenaiPromptAlias.alias == alias.lower())
        )
        if v is None:
            raise ApiError(
                status.HTTP_404_NOT_FOUND,
                "genai_alias_not_found",
                "this prompt has no such alias",
                alias=alias[:40],
            )
        return v
    return version(db, prompt, prompt.latest_version)


def parse_ref(ref: str) -> tuple[str, str | None, int | None]:
    """``name`` | ``name@3`` | ``name:production`` -> ``(name, alias, version)``."""
    ref = (ref or "").strip()
    if "@" in ref:
        name, _, num = ref.rpartition("@")
        if not num.isdigit():
            raise _invalid("bad_reference")
        return name, None, int(num)
    if ":" in ref:
        name, _, alias = ref.partition(":")
        return name, alias, None
    return ref, None, None


def resolve_ref(db: Session, workspace_id: str, ref: str) -> tuple[GenaiPrompt, GenaiPromptVersion]:
    name, alias, number = parse_ref(ref)
    p = by_name(db, workspace_id, name)
    return p, resolve(db, p, alias=alias, number=number)


# ------------------------------------------------------------------- writes


def create_prompt(
    db: Session,
    workspace_id: str,
    user_id: str | None,
    *,
    name: str,
    description: str | None,
    tags: dict[str, Any] | None,
    content: dict[str, Any],
    commit_message: str | None,
) -> tuple[GenaiPrompt, GenaiPromptVersion]:
    name = check_name(name)
    n = db.scalar(
        select(func.count())
        .select_from(GenaiPrompt)
        .where(GenaiPrompt.workspace_id == workspace_id)
    )
    cap = get_settings().genai_max_prompts
    if int(n or 0) >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_too_many_prompts",
            "this workspace has reached the maximum number of prompts",
            max=cap,
        )
    taken = db.scalar(
        select(GenaiPrompt.id).where(
            GenaiPrompt.workspace_id == workspace_id, GenaiPrompt.name == name
        )
    )
    if taken:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_prompt_name_taken",
            "a prompt with that name already exists",
        )
    p = GenaiPrompt(
        workspace_id=workspace_id,
        name=name,
        description=(description or "").strip() or None,
        tags=check_tags(tags),
        latest_version=0,
        created_by=user_id,
    )
    db.add(p)
    db.flush()
    v = _add_version(db, p, user_id, content, commit_message or "First version")
    return p, v


def _add_version(
    db: Session,
    prompt: GenaiPrompt,
    user_id: str | None,
    content: dict[str, Any],
    commit_message: str | None,
) -> GenaiPromptVersion:
    number = prompt.latest_version + 1
    v = GenaiPromptVersion(
        prompt_id=prompt.id,
        version=number,
        kind=content["kind"],
        template=content["template"],
        messages=content["messages"],
        variables=content["variables"],
        model_settings=content["model_settings"],
        commit_message=(commit_message or "").strip()[:500] or None,
        content_hash=content["content_hash"],
        created_by=user_id,
        created_at=datetime.now(UTC),
    )
    db.add(v)
    prompt.latest_version = number
    prompt.updated_at = datetime.now(UTC)
    db.flush()
    return v


def create_version(
    db: Session,
    prompt: GenaiPrompt,
    user_id: str | None,
    content: dict[str, Any],
    commit_message: str | None,
) -> GenaiPromptVersion:
    cap = get_settings().genai_max_versions
    if prompt.latest_version >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_too_many_versions",
            "this prompt has reached the maximum number of versions",
            max=cap,
        )
    latest = db.scalar(
        select(GenaiPromptVersion.content_hash).where(
            GenaiPromptVersion.prompt_id == prompt.id,
            GenaiPromptVersion.version == prompt.latest_version,
        )
    )
    if latest == content["content_hash"]:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_prompt_unchanged",
            "this is the same as the latest version, nothing to save",
        )
    return _add_version(db, prompt, user_id, content, commit_message)


def set_alias(
    db: Session, prompt: GenaiPrompt, alias: str, number: int, user_id: str | None
) -> GenaiPromptAlias:
    alias = check_alias(alias)
    v = version(db, prompt, number)
    row = db.scalar(
        select(GenaiPromptAlias).where(
            GenaiPromptAlias.prompt_id == prompt.id, GenaiPromptAlias.alias == alias
        )
    )
    if row is None:
        n = db.scalar(
            select(func.count())
            .select_from(GenaiPromptAlias)
            .where(GenaiPromptAlias.prompt_id == prompt.id)
        )
        if int(n or 0) >= 20:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "genai_too_many_aliases",
                "a prompt has at most 20 aliases",
                max=20,
            )
        row = GenaiPromptAlias(
            prompt_id=prompt.id, alias=alias, version_id=v.id, updated_by=user_id
        )
        db.add(row)
    else:
        row.version_id = v.id
        row.updated_by = user_id
        row.updated_at = datetime.now(UTC)
    prompt.updated_at = datetime.now(UTC)
    db.flush()
    return row


# ------------------------------------------------------------------ render


def _fill(text: str, values: dict[str, Any], missing: set[str]) -> str:
    def sub(m: re.Match[str]) -> str:
        key = m.group(1)
        if key in values and values[key] is not None:
            return str(values[key])
        missing.add(key)
        return m.group(0)

    return VAR_RE.sub(sub, text)


def render(v: GenaiPromptVersion, values: dict[str, Any]) -> dict[str, Any]:
    """Filled template or messages; unknown placeholders stay and are listed in ``missing``."""
    missing: set[str] = set()
    if v.kind == "chat":
        msgs = [
            {"role": m["role"], "content": _fill(m["content"], values, missing)}
            for m in v.messages or []
        ]
        return {"kind": "chat", "messages": msgs, "missing": sorted(missing)}
    return {
        "kind": "text",
        "text": _fill(v.template or "", values, missing),
        "missing": sorted(missing),
    }


def as_system_prompt(v: GenaiPromptVersion) -> str:
    """The text an evaluation candidate uses: the template, or the system message(s) of a chat prompt."""
    if v.kind == "text":
        return v.template or ""
    system = [m["content"] for m in v.messages or [] if m.get("role") == "system"]
    return "\n\n".join(system) if system else "\n\n".join(m["content"] for m in v.messages or [])


# -------------------------------------------------------------------- diff


def _lines(v: GenaiPromptVersion) -> list[str]:
    if v.kind == "text":
        return (v.template or "").splitlines()
    out: list[str] = []
    for m in v.messages or []:
        out.append(f"[{m['role']}]")
        out.extend((m.get("content") or "").splitlines())
    return out


def diff(a: GenaiPromptVersion, b: GenaiPromptVersion) -> dict[str, Any]:
    """Line diff of two versions plus what changed in variables and model settings."""
    lines: list[dict[str, str]] = []
    left, right = _lines(a), _lines(b)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(
        a=left, b=right, autojunk=False
    ).get_opcodes():
        if op == "equal":
            lines.extend({"op": "equal", "text": t} for t in left[i1:i2])
            continue
        lines.extend({"op": "remove", "text": t} for t in left[i1:i2])
        lines.extend({"op": "add", "text": t} for t in right[j1:j2])
    sa, sb = a.model_settings or {}, b.model_settings or {}
    changes = [
        {"key": k, "before": sa.get(k), "after": sb.get(k)}
        for k in sorted(set(sa) | set(sb))
        if sa.get(k) != sb.get(k)
    ]
    va, vb = list(a.variables or []), list(b.variables or [])
    return {
        "from": a.version,
        "to": b.version,
        "kind_changed": a.kind != b.kind,
        "lines": lines,
        "added": sum(1 for x in lines if x["op"] == "add"),
        "removed": sum(1 for x in lines if x["op"] == "remove"),
        "variables_added": [x for x in vb if x not in va],
        "variables_removed": [x for x in va if x not in vb],
        "model_settings_changes": changes,
        "commit_message": b.commit_message,
    }


# ----------------------------------------------------------------- lineage


def add_link(
    db: Session,
    *,
    workspace_id: str,
    prompt_id: str,
    version_id: str,
    kind: str,
    ref: str,
    label: str | None = None,
) -> None:
    """Upsert one lineage row (``last_seen_at`` moves forward); capped per version."""
    if kind not in LINK_KINDS or not ref:
        return
    now = datetime.now(UTC)
    ref = ref[:160]
    row = db.scalar(
        select(GenaiPromptLink).where(
            GenaiPromptLink.version_id == version_id,
            GenaiPromptLink.kind == kind,
            GenaiPromptLink.ref == ref,
        )
    )
    if row is not None:
        row.last_seen_at = now
        if label:
            row.label = label[:160]
        return
    n = db.scalar(
        select(func.count())
        .select_from(GenaiPromptLink)
        .where(GenaiPromptLink.version_id == version_id)
    )
    if int(n or 0) >= get_settings().genai_max_links_per_version:
        return
    db.add(
        GenaiPromptLink(
            workspace_id=workspace_id,
            prompt_id=prompt_id,
            version_id=version_id,
            kind=kind,
            ref=ref,
            label=(label or "")[:160] or None,
            created_at=now,
            last_seen_at=now,
        )
    )
