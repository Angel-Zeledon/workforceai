"""Registry state back to GitHub as a commit status.

A link ties a Git repository of the workspace (the existing git integration, with its token
secret) to one registered model, or to all of them. When the model changes, the status of the
commit the version was built from is set, so a pull request shows "model v3 is in production" or
"promotion waiting for approval" next to its checks.

The commit comes from the version's tags (``git_commit``, ``git.commit`` or
``mlflow.source.git.commit``), or from the run's reproducibility record when it has one.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import GitRepository, RegisteredModelVersion
from pycaret_server.govern2 import net
from pycaret_server.govern2.models import RegistryCiLink

_log = logging.getLogger(__name__)

#: Events a link may listen to (same names as the webhooks).
LINK_EVENTS = (
    "registry.version_created",
    "registry.stage_changed",
    "registry.alias_moved",
    "registry.approval_requested",
    "registry.approval_decided",
)
_SHA = re.compile(r"^[0-9a-f]{7,64}$")
_TAG_KEYS = ("git_commit", "git.commit", "mlflow.source.git.commit", "commit_sha")


def commit_of(db: Session, version: RegisteredModelVersion) -> str | None:
    """The commit a version was built from, or ``None``."""
    tags = version.kv_tags or {}
    for key in _TAG_KEYS:
        value = str(tags.get(key) or "").strip().lower()
        if _SHA.match(value):
            return value
    if version.run_id:
        try:  # the repro branch may not be installed
            from pycaret_server.repro import service as repro_service  # type: ignore[import-not-found]

            rec = repro_service.get_for_run(db, version.run_id)
            value = str(getattr(rec, "git_commit", None) or "").strip().lower()
            if _SHA.match(value):
                return value
        except Exception:  # noqa: BLE001
            return None
    return None


def parse_repo(url: str) -> tuple[str, str] | None:
    """``(owner, repo)`` of a GitHub clone URL."""
    parts = urlsplit((url or "").strip())
    segs = [s for s in parts.path.split("/") if s]
    if len(segs) < 2:
        return None
    repo = segs[1][:-4] if segs[1].endswith(".git") else segs[1]
    return segs[0], repo


def state_for(event: str, payload: dict[str, Any]) -> tuple[str, str]:
    """``(state, description)`` of a commit status for a registry event."""
    name = f"{payload.get('model_name')} v{payload.get('version')}"
    if event == "registry.version_created":
        return "pending", f"{name} registered (staging)"
    if event == "registry.stage_changed":
        to = payload.get("to_status")
        if to == "production":
            return "success", f"{name} is in production"
        if to == "archived":
            return "error", f"{name} was archived"
        return "pending", f"{name} moved to {to}"
    if event == "registry.alias_moved":
        return "success", f"{name} is now @{payload.get('alias')}"
    if event == "registry.approval_requested":
        return "pending", f"{name}: promotion waiting for approval"
    if event == "registry.approval_decided":
        decision = payload.get("decision")
        if decision == "rejected":
            return "failure", f"{name}: promotion rejected"
        return "success", f"{name}: promotion {decision}"
    return "pending", name


def _token(db: Session, repo: GitRepository) -> str | None:
    from pycaret_server.git.service import _resolve_pat

    return _resolve_pat(db, repo)


def post_status(
    repo: GitRepository,
    token: str | None,
    sha: str,
    state: str,
    description: str,
    context: str,
    target_url: str | None = None,
) -> tuple[bool, str | None]:
    """POST one commit status; ``(ok, error)``. The token never leaves this call."""
    from pycaret_server.config import get_settings

    owner_repo = parse_repo(repo.url)
    if owner_repo is None:
        return False, "repository url has no owner and name"
    if not token:
        return False, "the repository has no access token"
    owner, name = owner_repo
    base = get_settings().github_api_url.rstrip("/")
    body: dict[str, Any] = {"state": state, "description": description[:140], "context": context[:255]}
    if target_url:
        body["target_url"] = target_url
    try:
        with net.client() as client:
            resp = client.post(
                f"{base}/repos/{owner}/{name}/statuses/{sha}",
                json=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "mymlflow-registry",
                },
            )
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {str(exc)[:200]}"
    if resp.is_success:
        return True, None
    return False, f"HTTP {resp.status_code}"


def report(db: Session, event: str, payload: dict[str, Any]) -> int:
    """Set the commit status for every matching link; returns how many were sent."""
    if event not in LINK_EVENTS:
        return 0
    workspace_id = payload.get("workspace_id")
    version = db.get(RegisteredModelVersion, payload.get("version_id")) if payload.get("version_id") else None
    if not workspace_id or version is None:
        return 0
    links = db.scalars(
        select(RegistryCiLink).where(
            RegistryCiLink.workspace_id == workspace_id,
            RegistryCiLink.enabled.is_(True),
        )
    ).all()
    sent = 0
    sha = commit_of(db, version)
    for link in links:
        if link.registered_model_id and link.registered_model_id != payload.get("model_id"):
            continue
        if event not in (link.events or LINK_EVENTS):
            continue
        repo = db.get(GitRepository, link.git_repository_id)
        if repo is None or not repo.enabled or repo.provider != "github":
            continue
        link.last_at = datetime.now(UTC)
        if sha is None:
            link.last_state, link.last_sha, link.last_error = None, None, "no commit on this version"
            continue
        state, description = state_for(event, payload)
        ok, error = post_status(repo, _token(db, repo), sha, state, description, link.context)
        link.last_state = state if ok else "error"
        link.last_sha = sha
        link.last_error = error
        sent += 1 if ok else 0
    db.commit()
    return sent
