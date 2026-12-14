"""High-level Git publish service.

Takes a GitRepository row + a project's data and writes the on-disk
layout described in :mod:`exporter`, then commits and pushes via the
``git`` binary over HTTPS (with the PAT injected into the URL).

We shell out instead of using GitPython / pygit2 because:

1. The set of operations is tiny (clone shallow, write files, commit,
   push) and ``git`` is universally available where this code runs.
2. GitPython carries enough quirks (handling of subprocesses on
   Windows, auth) that the wins don't outweigh the install cost.

For production deploys with restrictive networks, the PAT URL form
(``https://x-access-token:<pat>@host/owner/repo.git``) plays nicely
with most corporate proxies and tunnels.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.crypto import decrypt
from pycaret_server.db import Experiment, GitRepository, Run, Secret, Trial
from pycaret_server.git.exporter import (
    serialise_experiment,
    serialise_run,
    serialise_trial,
)

_log = logging.getLogger(__name__)


def _safe_dir_name(name: str) -> str:
    """Slugify a name for use as a directory component."""
    out = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    return out or "unnamed"


#: Seconds one git command may take.
GIT_TIMEOUT_SECONDS = 120
#: What a branch name may look like: never an option, a refspec or a path up.
_BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}")


class GitTargetError(ValueError):
    """A repository URL, branch or path prefix the server refuses to use."""


def check_target(url: str, branch: str | None, path_prefix: str | None) -> None:
    """Refuse a git target that could reach outside a public https repository.

    - the URL is ``https`` without credentials, to an address the egress
      policy allows (so no ``file:``, ``ext::``, ``ssh`` or ``-option``);
    - the branch cannot be read as an option or a refspec;
    - the path prefix stays inside the clone.
    """
    from pycaret_server.security.egress import EgressBlockedError, check_url

    raw = str(url or "").strip()
    parts = urlsplit(raw)
    if parts.scheme.lower() != "https" or parts.username or parts.password or raw != str(url):
        raise GitTargetError("the repository URL must be an https:// URL without credentials")
    try:
        check_url(raw, schemes=("https",), resolve_host=False)
    except EgressBlockedError as exc:
        raise GitTargetError(str(exc)) from exc
    name = str(branch or "")
    if not _BRANCH.fullmatch(name) or ".." in name or "//" in name or name.endswith((".", "/")):
        raise GitTargetError("the branch name is not valid")
    prefix = PurePosixPath(str(path_prefix or "").replace("\\", "/").strip("/"))
    if ".." in prefix.parts or ".git" in {p.lower() for p in prefix.parts} or ":" in str(prefix):
        raise GitTargetError("the path prefix must stay inside the repository")


def _auth_url(repo: GitRepository, pat: str | None) -> str:
    """Inject a PAT into the clone URL for HTTPS push."""
    if not pat:
        return repo.url
    if repo.url.startswith("https://"):
        return repo.url.replace("https://", f"https://x-access-token:{pat}@", 1)
    return repo.url


# Passed to git; nothing else of this process's environment is (it holds the
# server's own secrets).
_GIT_ENV = ("PATH", "SYSTEMROOT", "SSL_CERT_FILE", "SSL_CERT_DIR", "LANG", "TEMP", "TMP")


def _git(args: list[str], cwd: str, *, pin: str | None = None) -> tuple[int, str, str]:
    """Run a git command; return (rc, stdout, stderr).

    Only https transports are allowed, redirects are not followed, symlinks
    in a cloned repository are checked out as plain files (so writing the
    layout cannot leave the clone) and no hook or user configuration runs.
    ``pin`` is ``host:port:ip``: git then dials the address the egress policy
    checked.
    """
    config = [
        "protocol.allow=never",
        "protocol.https.allow=always",
        "http.followRedirects=false",
        "core.symlinks=false",
        "core.hooksPath=/dev/null",
        "credential.helper=",
    ]
    if pin:
        config.append(f"http.curloptResolve={pin}")
    flags = [x for c in config for x in ("-c", c)]
    env = {k: v for k in _GIT_ENV if (v := os.environ.get(k))}
    env |= {
        "GIT_TERMINAL_PROMPT": "0",  # never prompt
        "GIT_ALLOW_PROTOCOL": "https",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "HOME": cwd,
    }
    try:
        res = subprocess.run(
            ["git", *flags, *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            env=env,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"git {args[0]} took longer than {GIT_TIMEOUT_SECONDS} s"
    except FileNotFoundError:
        return 127, "", "git is not installed on this server"
    return res.returncode, res.stdout, res.stderr


def _pinned(url: str) -> str:
    """``host:port:ip`` of a checked https URL (raises when it is refused)."""
    from pycaret_server.security.egress import EgressBlockedError, check_host

    parts = urlsplit(url)
    host, port = str(parts.hostname), parts.port or 443
    try:
        ips = check_host(host, port)
    except EgressBlockedError as exc:
        raise GitTargetError(str(exc)) from exc
    except OSError as exc:
        raise GitTargetError(f"could not reach {host}") from exc
    return f"{host}:{port}:{','.join(f'[{ip}]' if ':' in ip else ip for ip in ips)}"


def publish_project(
    db: Session,
    repo: GitRepository,
    project_id: str,
    *,
    commit_message: str | None = None,
) -> dict[str, Any]:
    """Materialise + push the project's experiments/trials/runs.

    Returns ``{ok: bool, sha?: str, error?: str}``. Stamps the repo row
    with the result (``last_push_status``, ``last_push_sha``, …) on the
    way out.
    """
    try:
        # Rows saved before the checks existed are refused here too.
        check_target(repo.url, repo.default_branch, repo.path_prefix)
        pin = _pinned(repo.url)
    except GitTargetError as exc:
        return _record_result(db, repo, ok=False, error=f"push failed: {exc}")
    pat = _resolve_pat(db, repo)
    if pat is None and repo.url.startswith("https://"):
        return _record_result(db, repo, ok=False, error="no PAT secret configured for this repo")

    experiments = db.scalars(select(Experiment).where(Experiment.project_id == project_id)).all()

    with tempfile.TemporaryDirectory(prefix="pyc-git-") as tmp:
        clone_dir = Path(tmp) / "repo"
        url = _auth_url(repo, pat)
        rc, _so, se = _git(
            [
                "clone",
                "--depth",
                "1",
                "--single-branch",
                "--no-tags",
                "--branch",
                repo.default_branch,
                "--",
                url,
                str(clone_dir),
            ],
            cwd=tmp,
            pin=pin,
        )
        if rc != 0:
            # Fresh repos may not have the default branch yet — init locally.
            clone_dir.mkdir(parents=True, exist_ok=True)
            _git(["init", "-b", repo.default_branch], cwd=str(clone_dir))
            _git(["remote", "add", "origin", url], cwd=str(clone_dir))
            _log.info("git clone failed (%s); initialised empty repo", se.strip())

        prefix = (repo.path_prefix or "").strip("/")
        base = clone_dir / prefix if prefix else clone_dir
        if not base.resolve().is_relative_to(clone_dir.resolve()):
            return _record_result(db, repo, ok=False, error="push failed: invalid path prefix")
        _write_layout(base, db, experiments)

        # Stage + commit + push. ``git commit`` returns non-zero on
        # "nothing to commit" which we treat as success.
        _git(["add", "-A"], cwd=str(clone_dir))
        msg = (
            commit_message
            or f"pycaret: publish project {project_id} @ {datetime.now(UTC).isoformat()}"
        )
        # Set a stable identity so commits land cleanly even when
        # ``user.email`` isn't configured globally on the runner.
        _git(["config", "user.email", "bot@pycaret.local"], cwd=str(clone_dir))
        _git(["config", "user.name", "pycaret-bot"], cwd=str(clone_dir))
        rc, so, se = _git(["commit", "-m", msg], cwd=str(clone_dir))
        if rc != 0 and "nothing to commit" not in (so + se).lower():
            return _record_result(db, repo, ok=False, error=f"commit failed: {se}")

        rc, so, se = _git(
            ["push", "origin", f"HEAD:refs/heads/{repo.default_branch}"],
            cwd=str(clone_dir),
            pin=pin,
        )
        if rc != 0:
            return _record_result(db, repo, ok=False, error=f"push failed: {se}")

        rc, sha, _se = _git(["rev-parse", "HEAD"], cwd=str(clone_dir))
        return _record_result(db, repo, ok=True, sha=sha.strip() if rc == 0 else None)


def _resolve_pat(db: Session, repo: GitRepository) -> str | None:
    if not repo.secret_id:
        return None
    s = db.get(Secret, repo.secret_id)
    # A PAT of another workspace is never decrypted for this repo (DC-2).
    if s is None or s.workspace_id != repo.workspace_id:
        return None
    try:
        return decrypt(s.value_encrypted)
    except Exception:  # noqa: BLE001
        _log.exception("could not decrypt PAT for repo %s", repo.id)
        return None


def _write_layout(base: Path, db: Session, experiments: list[Experiment]) -> None:
    """Write the Phase 0-v2 directory tree under ``base``.

    Layout::

        experiments/<exp_name>/
            experiment.yaml
            runs/<run_id>/
                run.yaml
                leaderboard.json
                trials/<trial_name>/
                    trial.yaml
                    metrics.json
                    params.json
                    artifact.pointer.yaml
    """
    base.mkdir(parents=True, exist_ok=True)
    (base / "experiments").mkdir(parents=True, exist_ok=True)
    for exp in experiments:
        exp_dir = base / "experiments" / _safe_dir_name(exp.name)
        exp_dir.mkdir(parents=True, exist_ok=True)
        (exp_dir / "experiment.yaml").write_text(
            yaml.safe_dump(serialise_experiment(exp), sort_keys=False)
        )
        runs_dir = exp_dir / "runs"
        runs_dir.mkdir(exist_ok=True)
        runs = db.scalars(select(Run).where(Run.experiment_id == exp.id)).all()
        for run in runs:
            r_dir = runs_dir / run.id
            r_dir.mkdir(parents=True, exist_ok=True)
            (r_dir / "run.yaml").write_text(yaml.safe_dump(serialise_run(run), sort_keys=False))
            (r_dir / "leaderboard.json").write_text(
                json.dumps(run.leaderboard or [], indent=2, default=str)
            )
            trials_dir = r_dir / "trials"
            trials_dir.mkdir(exist_ok=True)
            trials = db.scalars(select(Trial).where(Trial.run_id == run.id)).all()
            for trial in trials:
                t_dir = trials_dir / _safe_dir_name(trial.name or trial.model_id or trial.id)
                t_dir.mkdir(parents=True, exist_ok=True)
                payload = serialise_trial(trial)
                (t_dir / "trial.yaml").write_text(
                    yaml.safe_dump(payload["metadata"], sort_keys=False)
                )
                (t_dir / "metrics.json").write_text(
                    json.dumps(payload["metrics"], indent=2, default=str)
                )
                (t_dir / "params.json").write_text(
                    json.dumps(payload["params"], indent=2, default=str)
                )
                (t_dir / "artifact.pointer.yaml").write_text(
                    yaml.safe_dump(payload["artifact"], sort_keys=False)
                )


_URL_CREDENTIALS = re.compile(r"(https?://)[^/\s@]+@")


def redact_credentials(text: str | None) -> str | None:
    """Strip ``user:token@`` from URLs: git echoes the PAT-bearing clone URL in errors."""
    return _URL_CREDENTIALS.sub(r"\g<1>***@", text) if text else text


def classify_push_error(error: str | None) -> str | None:
    """Stable code for a stored publish failure (``None`` when there is none).

    ``git_no_token``, ``git_commit_failed`` or ``git_push_failed``; anything
    else (an older row) is ``git_publish_failed``. The text stays English.
    """
    if not error:
        return None
    if error.startswith("no PAT secret"):
        return "git_no_token"
    if error.startswith("commit failed"):
        return "git_commit_failed"
    if error.startswith("push failed"):
        return "git_push_failed"
    return "git_publish_failed"


def _record_result(
    db: Session,
    repo: GitRepository,
    *,
    ok: bool,
    sha: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    error = redact_credentials(error)
    repo.last_push_at = datetime.now(UTC)
    repo.last_push_status = "ok" if ok else "error"
    repo.last_push_sha = sha
    repo.last_push_error = error
    db.commit()
    return {"ok": ok, "sha": sha, "error": error, "error_code": classify_push_error(error)}
