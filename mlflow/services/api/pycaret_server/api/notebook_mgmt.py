"""Notebook management: versions, git sync, jobs (parameterised runs), pipeline step, script export.

  GET  /notebooks/{id}/versions                      saved versions (newest first)
  GET  /notebooks/{id}/versions/{n}                  one version's content
  POST /notebooks/{id}/versions/{n}/restore          save version n again as the newest
  GET  /notebooks/{id}/versions/{a}/diff/{b}         cell-level changes between two versions
  POST /notebooks/{id}/git/push | /git/pull          sync with the project's git repository
  GET  /notebooks/{id}/parameters                    the ``parameters`` cell as a schema
  POST /notebooks/{id}/runs                          run it on a compute agent with parameters
  GET  /notebooks/{id}/runs                          runs of the notebook
  GET  /notebook-runs/{id}  /output  POST /cancel    one run, its executed notebook, cancel
  GET  /notebooks/{id}/pipeline-step                 the notebook as a pipeline step description
  GET  /notebooks/{id}/export.py                     the code cells as a script
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.notebooks import _notebook_access
from pycaret_server.api.project_access import require_project_role
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import GitRepository, Notebook, NotebookRun, get_db
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import content as nbc
from pycaret_server.notebooks import gitsync, jobs, pipeline_step, servers, versions
from pycaret_server.storage import get_object_store

router = APIRouter(tags=["notebook-management"])
DbDep = Annotated[Session, Depends(get_db)]


class RunSubmit(BaseModel):
    parameters: dict[str, Any] | None = None
    version: int | None = Field(default=None, ge=1)
    agent_id: str | None = Field(default=None, max_length=36)


class GitPush(BaseModel):
    message: str | None = Field(default=None, max_length=200)
    strip_outputs: bool = True


def _current(db: Session, nb: Notebook) -> dict[str, Any]:
    ver = versions.latest_or_import(db, nb)
    if ver is None:
        raise ApiError(status.HTTP_409_CONFLICT, "notebook_not_saved", "save the notebook once first")
    return versions.load(ver)


# ------------------------------------------------------------------ versions


@router.get("/notebooks/{notebook_id}/versions", summary="List notebook versions")
def list_versions(notebook_id: str, user: CurrentUser, db: DbDep) -> list[dict]:
    _notebook_access(notebook_id, user, db, "viewer")
    from pycaret_server.db import NotebookVersion

    rows = db.scalars(
        select(NotebookVersion).where(NotebookVersion.notebook_id == notebook_id)
        .order_by(NotebookVersion.version.desc()).limit(500)
    ).all()
    return [versions.view(v) for v in rows]


@router.get("/notebooks/{notebook_id}/versions/{version}", summary="Get one notebook version")
def get_version(notebook_id: str, version: int, user: CurrentUser, db: DbDep) -> dict:
    _notebook_access(notebook_id, user, db, "viewer")
    v = versions.get(db, notebook_id, version)
    return {**versions.view(v), "content": versions.load(v)}


@router.post("/notebooks/{notebook_id}/versions/{version}/restore", summary="Restore a notebook version")
def restore_version(notebook_id: str, version: int, request: Request, user: CurrentUser, db: DbDep) -> dict:
    nb = _notebook_access(notebook_id, user, db, "editor")
    v = versions.get(db, notebook_id, version)
    new = versions.record(
        db, nb, versions.load(v), user_id=user.id, source="restore", message=f"restored version {version}"
    )
    audit.record_event(
        db, "notebook.version.restore", request=request, user_id=user.id, workspace_id=nb.workspace_id,
        target_type="notebook", target_id=nb.id, payload={"from": version},
    )
    db.commit()
    return {"restored_from": version, "version": new.version if new is not None else versions.latest(db, nb.id).version}


@router.get("/notebooks/{notebook_id}/versions/{a}/diff/{b}", summary="Diff two notebook versions")
def diff_versions(notebook_id: str, a: int, b: int, user: CurrentUser, db: DbDep) -> dict:
    _notebook_access(notebook_id, user, db, "viewer")
    va, vb = versions.get(db, notebook_id, a), versions.get(db, notebook_id, b)
    return {"from": a, "to": b, "changes": nbc.diff(versions.load(va), versions.load(vb))}


# ------------------------------------------------------------------ git


def _repo(db: Session, nb: Notebook) -> GitRepository:
    repo = db.scalar(
        select(GitRepository).where(
            GitRepository.project_id == nb.project_id, GitRepository.enabled.is_(True)
        )
    )
    if repo is None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "notebook_git_not_configured",
            "this project has no git repository; connect one under Git repositories",
        )
    return repo


@router.post("/notebooks/{notebook_id}/git/push", summary="Push a notebook to git")
def git_push(notebook_id: str, payload: GitPush, request: Request, user: CurrentUser, db: DbDep) -> dict:
    nb = _notebook_access(notebook_id, user, db, "editor")
    repo = _repo(db, nb)
    content = _current(db, nb)
    try:
        res = gitsync.push_notebook(
            db, repo, nb, content, message=payload.message, strip_outputs=payload.strip_outputs
        )
    except gitsync.NotebookGitError as exc:
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY, "notebook_git_failed", f"git sync failed: {exc}", reason=str(exc)[:300]
        ) from exc
    audit.record_event(
        db, "notebook.git.push", request=request, user_id=user.id, workspace_id=nb.workspace_id,
        target_type="notebook", target_id=nb.id, payload={"path": res["path"], "sha": res["sha"]},
    )
    db.commit()
    return res


@router.post("/notebooks/{notebook_id}/git/pull", summary="Pull a notebook from git")
def git_pull(notebook_id: str, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """Import the repository's copy as a new version (nothing is overwritten)."""
    nb = _notebook_access(notebook_id, user, db, "editor")
    repo = _repo(db, nb)
    try:
        content, rel = gitsync.pull_notebook(db, repo, nb, max_bytes=get_settings().notebook_max_bytes)
    except gitsync.NotebookGitError as exc:
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY, "notebook_git_failed", f"git sync failed: {exc}", reason=str(exc)[:300]
        ) from exc
    ver = versions.record(db, nb, content, user_id=user.id, source="git", message=f"pulled {rel}")
    audit.record_event(
        db, "notebook.git.pull", request=request, user_id=user.id, workspace_id=nb.workspace_id,
        target_type="notebook", target_id=nb.id, payload={"path": rel},
    )
    db.commit()
    return {"path": rel, "changed": ver is not None, "version": (ver or versions.latest(db, nb.id)).version}


# ------------------------------------------------------------------ parameters, runs


@router.get("/notebooks/{notebook_id}/parameters", summary="Notebook parameters")
def get_parameters(notebook_id: str, user: CurrentUser, db: DbDep) -> dict:
    nb = _notebook_access(notebook_id, user, db, "viewer")
    return {"notebook_id": nb.id, "parameters": nbc.parameter_schema(_current(db, nb))}


@router.post("/notebooks/{notebook_id}/runs", status_code=status.HTTP_201_CREATED, summary="Run a notebook")
def submit(notebook_id: str, payload: RunSubmit, request: Request, user: CurrentUser, db: DbDep) -> dict:
    """Queue a parameterised run on a compute agent of the workspace; the executed notebook is stored."""
    nb = _notebook_access(notebook_id, user, db, "editor")
    run = jobs.submit_run(
        db, nb=nb, user_id=user.id, parameters=payload.parameters, version=payload.version,
        agent_id=payload.agent_id, request=request,
    )
    return jobs.view(run)


@router.get("/notebooks/{notebook_id}/runs", summary="List notebook runs")
def list_runs(notebook_id: str, user: CurrentUser, db: DbDep) -> list[dict]:
    _notebook_access(notebook_id, user, db, "viewer")
    rows = db.scalars(
        select(NotebookRun).where(NotebookRun.notebook_id == notebook_id)
        .order_by(NotebookRun.created_at.desc()).limit(100)
    ).all()
    return [jobs.view(r) for r in rows]


def _run(db: Session, user: Any, run_id: str, role: str) -> NotebookRun:
    run = db.get(NotebookRun, run_id)
    nb = db.get(Notebook, run.notebook_id) if run is not None else None
    if run is None or nb is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_run_not_found", "notebook run not found")
    require_project_role(db, user, nb.project_id, role, not_found="notebook run not found")  # type: ignore[arg-type]
    return run


@router.get("/notebook-runs/{run_id}", summary="Get a notebook run")
def get_run(run_id: str, user: CurrentUser, db: DbDep) -> dict:
    return jobs.view(_run(db, user, run_id, "viewer"))


@router.get("/notebook-runs/{run_id}/output", summary="Download the executed notebook")
def run_output(run_id: str, user: CurrentUser, db: DbDep) -> Response:
    run = _run(db, user, run_id, "viewer")
    if not run.output_uri:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_run_no_output", "this run has no output")
    blob = get_object_store().get_bytes(run.output_uri)
    return Response(
        blob, media_type="application/x-ipynb+json",
        headers={"Content-Disposition": f'attachment; filename="run-{run.id}.ipynb"',
                 "X-Content-Type-Options": "nosniff"},
    )


@router.post("/notebook-runs/{run_id}/cancel", summary="Cancel a notebook run")
def cancel_run(run_id: str, user: CurrentUser, db: DbDep) -> dict:
    return jobs.view(jobs.cancel_run(db, _run(db, user, run_id, "editor")))


# ------------------------------------------------------------------ step, script


@router.get("/notebooks/{notebook_id}/pipeline-step", summary="Notebook as a pipeline step")
def pipeline_step_of(notebook_id: str, user: CurrentUser, db: DbDep) -> dict:
    nb = _notebook_access(notebook_id, user, db, "viewer")
    ver = versions.latest_or_import(db, nb)
    if ver is None:
        raise ApiError(status.HTTP_409_CONFLICT, "notebook_not_saved", "save the notebook once first")
    return pipeline_step.build_step(
        notebook_id=nb.id, name=nb.name, version=ver.version, content=versions.load(ver), kernel=nb.kernel
    )


@router.get("/notebooks/{notebook_id}/export.py", summary="Export a notebook as a script")
def export_script(notebook_id: str, user: CurrentUser, db: DbDep) -> Response:
    nb = _notebook_access(notebook_id, user, db, "viewer")
    text = nbc.to_script(_current(db, nb))
    return Response(
        text, media_type="text/x-python",
        headers={"Content-Disposition": 'attachment; filename="notebook.py"', "X-Content-Type-Options": "nosniff"},
    )
