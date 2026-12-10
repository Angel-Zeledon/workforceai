"""Package a working folder or a git ref for ``mymlflow run`` (own ignore matcher, stdlib only).

Ignore rules come from ``.mymlflowignore`` (or ``.gitignore`` when there is none) in the
project root, from the project file's ``exclude`` list and from the built-in defaults. They
use gitignore-style lines: ``name``, ``dir/``, ``/anchored``, ``*.ext``, ``a/**/b``, ``!keep``;
the last matching line wins. Only the root file is read (not nested ones).
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_EXCLUDE = (
    ".git/", ".hg/", ".svn/", "__pycache__/", "*.pyc", ".venv/", "venv/", "node_modules/", ".mypy_cache/",
    ".pytest_cache/", ".ruff_cache/", ".ipynb_checkpoints/", ".DS_Store",
)
#: Files that usually hold credentials: left out unless the caller opts in (``--include-secrets-files``).
SECRET_EXCLUDE = (".env", ".env.*", "*.pem", "*.key", "id_rsa", "id_ed25519", "id_ecdsa", ".netrc", ".pypirc")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@^~\-]{0,200}$")


class PackError(ValueError):
    """Nothing could be packaged (too large, no git, bad ref, ...)."""


def _translate(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if pattern[i : i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i : i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pattern.find("]", i + 2)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = pattern[i + 1 : j]
                if body[:1] == "!":
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out) + r"\Z")


@dataclass(frozen=True)
class _Rule:
    regex: re.Pattern[str]
    negate: bool
    dir_only: bool
    anchored: bool


class IgnoreRules:
    def __init__(self, lines: Iterable[str]) -> None:
        self.rules: list[_Rule] = []
        for raw in lines:
            line = raw.rstrip("\n").rstrip()
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            negate = line.startswith("!")
            if negate:
                line = line[1:]
            dir_only = line.endswith("/")
            line = line.rstrip("/")
            anchored = line.startswith("/") or "/" in line
            line = line.lstrip("/")
            if line:
                self.rules.append(_Rule(_translate(line), negate, dir_only, anchored))

    def ignored(self, rel: str, is_dir: bool) -> bool:
        """``rel`` is a posix path relative to the root. A parent folder that is ignored hides its files."""
        parts = rel.split("/")
        for k in range(1, len(parts)):
            if self._match("/".join(parts[:k]), True):
                return True
        return self._match(rel, is_dir)

    def _match(self, rel: str, is_dir: bool) -> bool:
        verdict = False
        base = rel.rsplit("/", 1)[-1]
        for r in self.rules:
            if r.dir_only and not is_dir:
                continue
            hit = bool(r.regex.match(rel)) if r.anchored else bool(r.regex.match(base))
            if hit:
                verdict = not r.negate
        return verdict


def load_rules(root: Path, extra: Sequence[str] = (), *, include_secrets: bool = False) -> IgnoreRules:
    lines: list[str] = list(DEFAULT_EXCLUDE) + ([] if include_secrets else list(SECRET_EXCLUDE))
    for name in (".mymlflowignore", ".gitignore"):
        f = root / name
        if f.is_file():
            try:
                lines += f.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                pass
            break
    lines += list(extra)
    return IgnoreRules(lines)


@dataclass
class Packed:
    path: Path
    files: int
    size_bytes: int
    skipped: int
    #: Paths of secret-looking files that were left out (empty with ``include_secrets``).
    secrets_skipped: tuple[str, ...] = ()

    def cleanup(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def iter_files(root: Path, rules: IgnoreRules) -> Iterable[tuple[str, Path]]:
    """``(posix relative path, absolute path)`` of every regular file that is not ignored."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        d = Path(dirpath)
        rel_dir = d.relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = sorted(
            x for x in dirnames
            if not (d / x).is_symlink() and not rules.ignored(f"{rel_dir}/{x}".lstrip("/"), True)
        )
        for fn in sorted(filenames):
            p = d / fn
            rel = f"{rel_dir}/{fn}".lstrip("/")
            try:
                st = p.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or rules.ignored(rel, False):
                continue
            yield rel, p


def secret_files(root: Path) -> list[str]:
    """Secret-looking files the default rules would leave out (so the CLI can say so)."""
    base = load_rules(root, include_secrets=True)
    strict = IgnoreRules(SECRET_EXCLUDE)
    found: list[str] = []
    for rel, _p in iter_files(root, base):
        if strict.ignored(rel, False):
            found.append(rel)
    return found[:50]


def pack_folder(
    root: Path, *, exclude: Sequence[str] = (), max_files: int, max_bytes: int, include_secrets: bool = False
) -> Packed:
    """A deterministic zip of the folder's files (same content, same bytes)."""
    root = root.resolve()
    rules = load_rules(root, exclude, include_secrets=include_secrets)
    left_out = [] if include_secrets else secret_files(root)
    fd, name = tempfile.mkstemp(prefix="mymlflow-code-", suffix=".zip")
    os.close(fd)
    count = total = 0
    try:
        with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel, p in iter_files(root, rules):
                size = p.stat().st_size
                count += 1
                total += size
                if count > max_files:
                    raise PackError(f"more than {max_files} files to upload; add folders to .mymlflowignore or exclude")
                if total > max_bytes:
                    raise PackError(
                        f"more than {max_bytes // (1024 * 1024)} MB to upload; add large folders to "
                        ".mymlflowignore or exclude"
                    )
                info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IMODE(p.stat().st_mode) or 0o644) << 16
                with open(p, "rb") as fh:
                    zf.writestr(info, fh.read())
        if count == 0:
            raise PackError("the folder has no files to upload (everything is ignored?)")
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    return Packed(Path(name), count, total, 0, tuple(left_out))


# ---------------------------------------------------------------------- git


def _git(root: Path, *args: str, binary: bool = False, timeout: float = 120.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, timeout=timeout, check=False,
            text=not binary, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except FileNotFoundError as exc:
        raise PackError("git is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise PackError("git did not answer in time") from exc


def git_info(root: Path) -> dict[str, str | bool | None]:
    """``{commit, branch, dirty}`` of the folder's repository; all ``None`` outside one."""
    try:
        head = _git(root, "rev-parse", "HEAD", timeout=10)
    except PackError:
        return {"commit": None, "branch": None, "dirty": None}
    if head.returncode != 0:
        return {"commit": None, "branch": None, "dirty": None}
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD", timeout=10)
    status = _git(root, "status", "--porcelain", timeout=30)
    return {
        "commit": head.stdout.strip(),
        "branch": branch.stdout.strip() if branch.returncode == 0 else None,
        "dirty": bool(status.stdout.strip()) if status.returncode == 0 else None,
    }


def pack_git_ref(root: Path, ref: str, *, max_bytes: int) -> tuple[Packed, str]:
    """``git archive`` of ``ref`` as a tar.gz, and the commit it resolved to (uncommitted changes are NOT included)."""
    if not _REF.match(ref) or ".." in ref:
        raise PackError(f"{ref!r} is not a valid git reference")
    rev = _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}", timeout=20)
    if rev.returncode != 0:
        raise PackError(f"git reference {ref!r} not found in {root}")
    commit = rev.stdout.strip()
    fd, name = tempfile.mkstemp(prefix="mymlflow-git-", suffix=".tar.gz")
    os.close(fd)
    try:
        r = _git(root, "archive", "--format=tar.gz", commit, binary=True, timeout=600)
        if r.returncode != 0:
            raise PackError("git archive failed: " + (r.stderr or b"").decode("utf-8", "replace")[:200])
        if len(r.stdout) > max_bytes:
            raise PackError(f"the archive is larger than {max_bytes // (1024 * 1024)} MB")
        Path(name).write_bytes(r.stdout)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    return Packed(Path(name), 0, len(r.stdout), 0), commit
