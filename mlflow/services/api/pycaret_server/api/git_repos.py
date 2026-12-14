"""Phase 5: GitRepository routes.

Endpoints:

- ``GET    /workspaces/{ws}/git-repositories``
- ``POST   /workspaces/{ws}/git-repositories``
- ``DELETE /workspaces/{ws}/git-repositories/{id}``
- ``POST   /git-repositories/{id}/publish``   ← does the actual push

The publish endpoint runs synchronously for v1 (small workspaces).
The Job-table integration (Phase 1) makes it trivial to flip this to
async when needed: produce a Job(kind="git_publish"), worker handler
calls the same service function.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.api.connections import check_secret_binding
from pycaret_server.api.project_access import require_project_role, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import GitRepository, Project, get_db
from pycaret_server.errors import ApiError
from pycaret_server.git.service import classify_push_error, redact_credentials

router = APIRouter(tags=["git"])


def _serialise(r: GitRepository) -> dict:
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "project_id": r.project_id,
        "provider": r.provider,
        "url": r.url,
        "default_branch": r.default_branch,
        "path_prefix": r.path_prefix,
        "secret_id": r.secret_id,
        "enabled": r.enabled,
        "auto_publish": bool(r.auto_publish),
        "last_push_at": r.last_push_at.isoformat() if r.last_push_at else None,
        "last_push_status": r.last_push_status,
        "last_push_sha": r.last_push_sha,
        "last_push_error": redact_credentials(r.last_push_error),
        "last_push_error_code": classify_push_error(r.last_push_error),
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "created_by": r.created_by,
    }


@router.get("/workspaces/{workspace_id}/git-repositories")
def list_repos(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(GitRepository)
        .where(GitRepository.workspace_id == workspace_id)
        .order_by(GitRepository.created_at.desc())
    ).all()
    return [_serialise(r) for r in rows]


def _check_git_target(url: str, branch: str, path_prefix: str | None) -> None:
    """400 for a URL, branch or path prefix the server will not use."""
    from pycaret_server.git.service import GitTargetError, check_target

    try:
        check_target(url, branch, path_prefix)
    except GitTargetError as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "git_target_not_allowed",
            f"this repository cannot be used: {exc}",
            exc=str(exc),
        ) from exc


def _check_bindable_project(db: Session, user: Any, workspace_id: str, project_id: str) -> None:
    """400 unless the project is in this workspace and visible to the caller."""
    p = db.get(Project, project_id)
    ok = p is not None and p.workspace_id == workspace_id
    if ok:
        try:
            require_project_role(db, user, p, "viewer")
        except HTTPException:
            ok = False
    if not ok:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "project_id_doesn_t_belong_to_this",
            "project_id doesn't belong to this workspace",
        )


@router.post(
    "/workspaces/{workspace_id}/git-repositories",
    status_code=status.HTTP_201_CREATED,
)
def create_repo(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{provider, url, project_id?, default_branch?, path_prefix?, secret_id?}``.

    ``secret_id`` (the push PAT) must be a secret of this workspace that the
    caller may bind (audit DC-2), since it is sent to the chosen repo URL.
    """
    membership = require_workspace_writer(user, db, workspace_id)
    provider = body_fields.text(payload, "provider")
    url = body_fields.text(payload, "url", max_length=512)
    if not provider or not url:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "provider_url_are_required", "provider + url are required"
        )
    if provider not in ("github", "gitlab", "gitea", "bitbucket"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "provider_must_be_github_gitlab_gitea_bitbucket",
            "provider must be github | gitlab | gitea | bitbucket",
        )
    _check_git_target(
        str(url), str(payload.get("default_branch") or "main"), payload.get("path_prefix")
    )
    project_id = body_fields.text(payload, "project_id") or None
    if project_id:
        _check_bindable_project(db, user, workspace_id, project_id)
    secret_id = check_secret_binding(db, user, workspace_id, payload.get("secret_id"), membership)
    r = GitRepository(
        workspace_id=workspace_id,
        project_id=project_id,
        provider=str(provider),
        url=str(url),
        default_branch=body_fields.text(payload, "default_branch", max_length=128) or "main",
        path_prefix=body_fields.text(payload, "path_prefix", max_length=256),
        secret_id=secret_id,
        enabled=bool(payload.get("enabled", True)),
        auto_publish=bool(payload.get("auto_publish", False)),
        created_by=user.id,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return _serialise(r)


@router.patch(
    "/workspaces/{workspace_id}/git-repositories/{repo_id}",
)
def patch_repo(
    workspace_id: str,
    repo_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: any subset of ``{enabled, auto_publish, default_branch,
    path_prefix, project_id, secret_id}``. Returns the updated repo."""
    membership = require_workspace_writer(user, db, workspace_id)
    r = db.get(GitRepository, repo_id)
    if r is None or r.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "repo_not_found", "repo not found")
    if "secret_id" in payload:
        r.secret_id = check_secret_binding(db, user, workspace_id, payload["secret_id"], membership)
    if "enabled" in payload:
        r.enabled = bool(payload["enabled"])
    if "auto_publish" in payload:
        r.auto_publish = bool(payload["auto_publish"])
    if "project_id" in payload:
        pid = body_fields.text(payload, "project_id")
        if pid:
            _check_bindable_project(db, user, workspace_id, pid)
        r.project_id = pid or None
    if "default_branch" in payload:
        r.default_branch = body_fields.text(payload, "default_branch", max_length=128) or "main"
    if "path_prefix" in payload:
        r.path_prefix = body_fields.text(payload, "path_prefix", max_length=256)
    if "default_branch" in payload or "path_prefix" in payload:
        _check_git_target(r.url, r.default_branch or "", r.path_prefix)
    db.commit()
    db.refresh(r)
    return _serialise(r)


@router.delete(
    "/workspaces/{workspace_id}/git-repositories/{repo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_repo(
    workspace_id: str,
    repo_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    require_workspace_writer(user, db, workspace_id)
    r = db.get(GitRepository, repo_id)
    if r is None or r.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "repo_not_found", "repo not found")
    db.delete(r)
    db.commit()
    return None


@router.post("/git-repositories/{repo_id}/publish")
def publish_repo(
    repo_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    payload: dict[str, Any] | None = None,
) -> dict:
    """Publish the linked Project's experiments/trials/runs to the repo.

    Body: ``{commit_message?, project_id?}``. ``project_id`` overrides
    ``repo.project_id`` (useful when a repo serves multiple projects).
    Runs synchronously; future cuts flip this to a Job.
    """
    r = db.get(GitRepository, repo_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "repo_not_found", "repo not found")
    # Pushes with the workspace's token: read-only roles may not.
    require_workspace_writer(user, db, r.workspace_id)
    if not r.enabled:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "repo_is_disabled_enable_it_first",
            "repo is disabled — enable it first",
        )
    project_id = body_fields.text(payload or {}, "project_id") or r.project_id
    if not project_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "repo_isn_t_bound_to_a_project",
            "repo isn't bound to a project; pass project_id in the body",
        )
    # Publishing pushes the project's experiments/runs out of the platform.
    p = db.get(Project, project_id)
    if p is None or p.workspace_id != r.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    require_project_role(db, user, p, "editor")
    from pycaret_server.git.service import publish_project

    result = publish_project(
        db,
        r,
        project_id,
        commit_message=body_fields.text(payload or {}, "commit_message"),
    )
    return result
