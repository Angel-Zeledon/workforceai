"""The optional container registry of a workspace, where agents push the environment images they build.

One row per workspace (``training_registries``). The password is a workspace secret (encrypted);
the API never returns it. It reaches a compute agent only inside the claim of a training job
(like a git token) so the agent can push a freshly built image and other agents can pull the same
image by digest instead of rebuilding it.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.crypto import encrypt
from pycaret_server.db import (
    AuditLog,
    Secret,
    TrainingEnvironment,
    TrainingEnvironmentBuild,
    TrainingRegistry,
)
from pycaret_server.errors import ApiError

#: ``host[:port][/path]``: no scheme, no spaces, no query or fragment.
URL_RE = re.compile(
    r"^(?=.{3,255}$)(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)*"
    r"(?::\d{2,5})?(?:/[a-z0-9]+(?:[._\-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._\-][a-z0-9]+)*)*)?$"
)
SECRET_NAME = "training-registry"


def _invalid(field: str, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "training_registry_invalid",
        f"the registry is not valid: {reason}",
        field=field,
        reason=reason,
    )


def clean_url(raw: Any) -> str:
    url = str(raw or "").strip().rstrip("/")
    if "://" in url:
        raise _invalid("url", "no_scheme")
    if not URL_RE.match(url):
        raise _invalid("url", "format")
    return url


def host_of(url: str) -> str:
    return url.split("/", 1)[0]


def get(db: Session, workspace_id: str) -> TrainingRegistry | None:
    return db.scalar(select(TrainingRegistry).where(TrainingRegistry.workspace_id == workspace_id))


def serialise(reg: TrainingRegistry | None, db: Session | None = None) -> dict[str, Any] | None:
    """Never includes the password; ``has_password`` and the last four characters only."""
    if reg is None:
        return None
    last4 = None
    if db is not None and reg.secret_id:
        s = db.get(Secret, reg.secret_id)
        last4 = s.last4 if s is not None else None
    return {
        "workspace_id": reg.workspace_id,
        "url": reg.url,
        "username": reg.username,
        "has_password": bool(reg.secret_id),
        "password_hint": last4,
        "updated_at": reg.updated_at.isoformat() if reg.updated_at else None,
    }


def _audit(db: Session, ws_id: str, user_id: str | None, action: str, payload: dict | None = None) -> None:
    db.add(
        AuditLog(
            workspace_id=ws_id, user_id=user_id, action=action[:64], method="API",
            path=f"training/{action}"[:512], target_type="training_registry", target_id=ws_id,
            status_code=200, payload=payload or None,
        )
    )


def put(db: Session, workspace_id: str, user_id: str, body: dict[str, Any]) -> TrainingRegistry:
    """Create or replace the workspace registry. A missing ``password`` keeps the stored one."""
    url = clean_url(body.get("url"))
    username = str(body.get("username") or "").strip()
    if not 1 <= len(username) <= 128 or any(ord(c) < 32 for c in username):
        raise _invalid("username", "length")
    password = body.get("password")
    if password is not None and (not isinstance(password, str) or not 1 <= len(password) <= 4096 or "\n" in password):
        raise _invalid("password", "format")
    reg = get(db, workspace_id)
    if reg is None:
        if not password:
            raise _invalid("password", "required")
        reg = TrainingRegistry(workspace_id=workspace_id, url=url, username=username, updated_by=user_id)
        db.add(reg)
    reg.url, reg.username, reg.updated_by = url, username, user_id
    if password:
        sec = db.get(Secret, reg.secret_id) if reg.secret_id else None
        if sec is None or sec.workspace_id != workspace_id:
            sec = Secret(workspace_id=workspace_id, name=f"{SECRET_NAME} {uuid.uuid4().hex[:8]}", kind="registry", created_by=user_id,
                         value_encrypted="")
            db.add(sec)
        sec.value_encrypted = encrypt(password)
        sec.last4 = password[-4:] if len(password) > 4 else None
        db.flush()
        reg.secret_id = sec.id
    _audit(db, workspace_id, user_id, "training_registry.put", {"url": url, "password_changed": bool(password)})
    db.commit()
    db.refresh(reg)
    return reg


def delete(db: Session, workspace_id: str, user_id: str) -> bool:
    reg = get(db, workspace_id)
    if reg is None:
        return False
    if reg.secret_id:
        sec = db.get(Secret, reg.secret_id)
        if sec is not None and sec.workspace_id == workspace_id:
            db.delete(sec)
    db.delete(reg)
    _audit(db, workspace_id, user_id, "training_registry.delete")
    db.commit()
    return True


def known_image(db: Session, reg: TrainingRegistry, env: TrainingEnvironment) -> dict[str, str] | None:
    """The newest registry copy of this environment's spec: ``{ref, digest}`` or ``None``.

    Only copies that live under the registry configured now count.
    """
    row = db.scalar(
        select(TrainingEnvironmentBuild)
        .where(
            TrainingEnvironmentBuild.workspace_id == env.workspace_id,
            TrainingEnvironmentBuild.spec_hash == env.spec_hash,
            TrainingEnvironmentBuild.registry_digest.is_not(None),
            TrainingEnvironmentBuild.registry_ref.is_not(None),
            TrainingEnvironmentBuild.registry_deleted_at.is_(None),
        )
        .order_by(TrainingEnvironmentBuild.created_at.desc())
        .limit(1)
    )
    if row is None or not (row.registry_ref or "").startswith(reg.url + "/"):
        return None
    return {"ref": row.registry_ref, "digest": row.registry_digest}


def claim_payload(db: Session, env: TrainingEnvironment | None) -> dict[str, Any] | None:
    """What the agent needs for ``env``: ``{url, username, password, known}`` or ``None`` (no registry)."""
    from pycaret_server.api.connections import decrypt_workspace_secret

    if env is None or env.kind not in ("pip", "conda"):
        return None
    reg = get(db, env.workspace_id)
    if reg is None:
        return None
    password = decrypt_workspace_secret(db, reg.secret_id, env.workspace_id)
    if not password:
        return None
    from pycaret_server.dltrain import builds

    prefix = reg.url + "/"
    drop = [
        {"ref": d["registry_ref"], "digest": d["registry_digest"]}
        for d in builds.stale_registry_digests(db, env.id, limit=builds.MAX_DELETES_PER_CLAIM)
        if d["registry_ref"].startswith(prefix)
    ]
    return {"url": reg.url, "username": reg.username, "password": password, "known": known_image(db, reg, env),
            "delete": drop}
