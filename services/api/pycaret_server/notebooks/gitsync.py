"""Notebook <-> Git repository sync, on top of ``git.service`` (hardened ``git``, egress policy, PAT secret)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.db import GitRepository, Notebook
from pycaret_server.git import service as git
from pycaret_server.notebooks import content as nbc


class NotebookGitError(RuntimeError):
    """A sync step failed (message is safe to show: credentials are redacted)."""


def repo_path(nb: Notebook, repo: GitRepository) -> str:
    """Where the notebook lives in the repo: ``<prefix>/<notebook path>`` (always inside the clone)."""
    raw = (nb.path or f"notebooks/{nb.name}").replace("\\", "/").strip("/")
    if not raw.endswith(".ipynb"):
        raw += ".ipynb"
    parts = PurePosixPath(raw).parts
    if not parts or ".." in parts or any(p.lower() == ".git" for p in parts) or ":" in raw:
        raise NotebookGitError("the notebook path is not valid for a repository")
    prefix = (repo.path_prefix or "").strip("/")
    return f"{prefix}/{raw}" if prefix else raw


def _clone(db: Session, repo: GitRepository, tmp: str) -> tuple[Path, str]:
    try:
        git.check_target(repo.url, repo.default_branch, repo.path_prefix)
        pin = git._pinned(repo.url)
    except git.GitTargetError as exc:
        raise NotebookGitError(str(exc)) from exc
    pat = git._resolve_pat(db, repo)
    if pat is None:
        raise NotebookGitError("no PAT secret configured for this repo")
    clone = Path(tmp) / "repo"
    url = git._auth_url(repo, pat)
    rc, _so, se = git._git(
        ["clone", "--depth", "1", "--single-branch", "--no-tags", "--branch", repo.default_branch,
         "--", url, str(clone)],
        cwd=tmp, pin=pin,
    )
    if rc != 0:
        # An empty repository has no branch yet: start one locally (push creates it).
        clone.mkdir(parents=True, exist_ok=True)
        git._git(["init", "-b", repo.default_branch], cwd=str(clone))
        git._git(["remote", "add", "origin", url], cwd=str(clone))
        if "empty" not in se.lower() and "not found in upstream" not in se.lower() and "remote branch" not in se.lower():
            raise NotebookGitError(git.redact_credentials(se.strip())[:300] or "clone failed")
    return clone, pin


def push_notebook(
    db: Session, repo: GitRepository, nb: Notebook, content: dict[str, Any], *,
    message: str | None = None, strip_outputs: bool = True,
) -> dict[str, Any]:
    """Commit the notebook to the repo's default branch. Outputs are dropped by default."""
    body = nbc.strip_outputs(content) if strip_outputs else content
    rel = repo_path(nb, repo)
    with tempfile.TemporaryDirectory(prefix="pyc-nbgit-") as tmp:
        clone, pin = _clone(db, repo, tmp)
        target = (clone / rel).resolve()
        if not target.is_relative_to(clone.resolve()):
            raise NotebookGitError("the notebook path is not valid for a repository")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        cwd = str(clone)
        git._git(["add", "--", rel], cwd=cwd)
        git._git(["config", "user.email", "bot@pycaret.local"], cwd=cwd)
        git._git(["config", "user.name", "pycaret-bot"], cwd=cwd)
        rc, so, se = git._git(["commit", "-m", (message or f"notebook: update {rel}")[:200]], cwd=cwd)
        if rc != 0 and "nothing to commit" not in (so + se).lower():
            raise NotebookGitError(git.redact_credentials(se.strip())[:300] or "commit failed")
        rc, so, se = git._git(["push", "origin", f"HEAD:refs/heads/{repo.default_branch}"], cwd=cwd, pin=pin)
        if rc != 0:
            raise NotebookGitError(git.redact_credentials(se.strip())[:300] or "push failed")
        rc, sha, _ = git._git(["rev-parse", "HEAD"], cwd=cwd)
        return {"path": rel, "sha": sha.strip() if rc == 0 else None, "outputs_stripped": strip_outputs}


def pull_notebook(db: Session, repo: GitRepository, nb: Notebook, *, max_bytes: int) -> tuple[dict[str, Any], str]:
    """The notebook as stored in the repo's default branch, and its repo path."""
    rel = repo_path(nb, repo)
    with tempfile.TemporaryDirectory(prefix="pyc-nbgit-") as tmp:
        clone, _pin = _clone(db, repo, tmp)
        target = (clone / rel).resolve()
        if not target.is_relative_to(clone.resolve()) or not target.is_file():
            raise NotebookGitError(f"{rel} is not in the repository")
        if target.stat().st_size > max_bytes:
            raise NotebookGitError("the notebook in the repository is too large")
        try:
            content = nbc.validate(json.loads(target.read_text(encoding="utf-8")))
        except (ValueError, nbc.NotebookContentError) as exc:
            raise NotebookGitError("the file in the repository is not a valid notebook") from exc
        return content, rel
