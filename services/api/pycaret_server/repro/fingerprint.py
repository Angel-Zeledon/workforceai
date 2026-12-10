"""Facts about the process that trains: pure functions, no database.

Everything here is best-effort and cheap; a fact that cannot be read is ``None``, never an
exception, so training is never blocked by provenance.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

#: Libraries whose version changes a model's numbers: shown apart from the full freeze.
KEY_LIBRARIES = (
    "pycaret",
    "scikit-learn",
    "numpy",
    "pandas",
    "scipy",
    "xgboost",
    "lightgbm",
    "catboost",
    "torch",
    "tensorflow",
    "keras",
    "optuna",
    "statsmodels",
    "sktime",
    "joblib",
)

_HASH_CHUNK = 1024 * 1024
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_DIGEST_RE = re.compile(r"^(sha256:)?[0-9a-f]{64}$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}$")


def is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA_RE.match(value))


def hash_file(path: str | os.PathLike[str]) -> str | None:
    """sha256 of a file's bytes, streamed; ``None`` when it cannot be read."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while chunk := fh.read(_HASH_CHUNK):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def hash_json(value: Any) -> str:
    """sha256 of a canonical JSON rendering (sorted keys, no whitespace)."""
    blob = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf8")).hexdigest()


def hash_rows(rows: list[dict[str, Any]] | None) -> str | None:
    """sha256 of inline rows (a run sent with ``data_inline``)."""
    if not rows:
        return None
    return hash_json(rows)


# ------------------------------------------------------------------ environment


def pip_freeze() -> list[str]:
    """``name==version`` of every installed distribution of this process, sorted."""
    seen: dict[str, str] = {}
    for dist in metadata.distributions():
        name = (dist.metadata["Name"] or "").strip()
        if not name:
            continue
        seen.setdefault(name.lower().replace("_", "-"), f"{name}=={dist.version}")
    return sorted(seen.values(), key=str.lower)


def engine_versions(packages: list[str]) -> dict[str, str]:
    """Versions of :data:`KEY_LIBRARIES` found in a freeze."""
    wanted = {n: None for n in KEY_LIBRARIES}
    for line in packages:
        name, _, version = line.partition("==")
        key = name.lower().replace("_", "-")
        if key in wanted:
            wanted[key] = version
    return {k: v for k, v in wanted.items() if v}


def env_hash(packages: list[str], python_version: str) -> str:
    """Identity of an environment: the sorted package list and the Python version."""
    return hash_json({"python": python_version, "packages": sorted(p.lower() for p in packages)})


def container_digest() -> str | None:
    """Digest of the image this process runs in, when the deployment tells us.

    Order: ``MLFLOW_ES_IMAGE_DIGEST`` (set by the image build), then ``IMAGE_DIGEST``. A value
    that is not ``sha256:<64 hex>`` is ignored: a tag is not a digest.
    """
    for var in ("MLFLOW_ES_IMAGE_DIGEST", "IMAGE_DIGEST"):
        raw = (os.environ.get(var) or "").strip().lower()
        if raw and _DIGEST_RE.match(raw):
            return raw if raw.startswith("sha256:") else f"sha256:{raw}"
    return None


def capture_environment() -> dict[str, Any]:
    """The environment of this process: Python, OS, full pip freeze, key versions, image digest."""
    packages = pip_freeze()
    py = platform.python_version()
    return {
        "env_hash": env_hash(packages, py),
        "python_version": py,
        "platform_name": f"{platform.system()} {platform.release()} {platform.machine()}"[:160],
        "packages": packages,
        "engine_versions": engine_versions(packages),
        "image_digest": container_digest(),
    }


# ------------------------------------------------------------------ hardware


def _gpu_names() -> list[str]:
    """GPUs visible to this process (``nvidia-smi`` when present); empty on CPU hosts."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in out.splitlines() if line.strip()][:16]


def total_memory_gb() -> float | None:
    try:
        import psutil  # type: ignore[import-not-found]

        return round(psutil.virtual_memory().total / 1024**3, 2)
    except Exception:  # noqa: BLE001
        pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        return round(pages * size / 1024**3, 2)
    except (AttributeError, ValueError, OSError):
        return None


def capture_hardware() -> dict[str, Any]:
    gpus = _gpu_names()
    return {
        "cpu_count": os.cpu_count(),
        "memory_gb": total_memory_gb(),
        "gpu_count": len(gpus),
        "gpus": gpus,
        "machine": platform.machine(),
    }


def peak_rss_gb() -> float | None:
    """Peak resident memory of this process in GB (best effort; ``None`` when unknown)."""
    try:
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KiB, macOS bytes.
        scale = 1 if sys.platform == "darwin" else 1024
        return round(peak * scale / 1024**3, 4)
    except Exception:  # noqa: BLE001
        pass
    try:
        import psutil  # type: ignore[import-not-found]

        return round(psutil.Process().memory_info().rss / 1024**3, 4)
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ code (git)


def _git(args: list[str], cwd: str | None) -> str | None:
    exe = shutil.which("git")
    if not exe:
        return None
    try:
        res = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, *args], cwd=cwd, capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def capture_git(cwd: str | None = None) -> dict[str, Any]:
    """Commit and dirty flag of the code that is running.

    ``MLFLOW_ES_GIT_COMMIT`` / ``MLFLOW_ES_GIT_DIRTY`` win (images are built without ``.git``);
    otherwise ``git`` is asked in ``cwd``. All ``None`` when neither answers.
    """
    env_commit = (os.environ.get("MLFLOW_ES_GIT_COMMIT") or "").strip().lower()
    if env_commit and _COMMIT_RE.match(env_commit):
        dirty_raw = (os.environ.get("MLFLOW_ES_GIT_DIRTY") or "").strip().lower()
        dirty = True if dirty_raw in ("1", "true", "yes") else False if dirty_raw else None
        return {"git_commit": env_commit, "git_dirty": dirty, "git_repo": None}
    cwd = cwd or str(Path.cwd())
    commit = _git(["rev-parse", "HEAD"], cwd)
    if not commit:
        return {"git_commit": None, "git_dirty": None, "git_repo": None}
    status = _git(["status", "--porcelain"], cwd)
    remote = _git(["config", "--get", "remote.origin.url"], cwd)
    return {
        "git_commit": commit.lower(),
        "git_dirty": bool(status) if status is not None else None,
        "git_repo": _scrub_remote(remote),
    }


def _scrub_remote(url: str | None) -> str | None:
    """Drop credentials a remote URL may carry (``https://user:token@host/x``)."""
    if not url:
        return None
    return re.sub(r"//[^/@]+@", "//", url)[:300]


def valid_commit(value: Any) -> str | None:
    if isinstance(value, str) and _COMMIT_RE.match(value.strip().lower()):
        return value.strip().lower()
    return None


# ------------------------------------------------------------------ seeds

#: Keys that carry a random seed, in setup params and plan params.
SEED_KEYS = ("session_id", "random_state", "seed", "random_seed")


def extract_seeds(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Every seed a run was given, by where it was set (``setup_params.session_id`` ...)."""
    out: dict[str, Any] = {}
    snap = snapshot or {}
    for section in ("setup_params", "plan_params"):
        block = snap.get(section) or {}
        if not isinstance(block, dict):
            continue
        for key in SEED_KEYS:
            val = block.get(key)
            if isinstance(val, (int, str)) and not isinstance(val, bool):
                out[f"{section}.{key}"] = val
    return out
