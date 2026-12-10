"""Container images for training environments (agent side, opt-in).

With ``MLFLOW_AGENT_BUILD_IMAGES=1`` (and ``MLFLOW_AGENT_DOCKER=1``) a pip or conda environment
is built once into a local Docker image tagged ``mymlflow-env:<spec_hash[:20]>`` and the job runs
inside it. For every image the job runs in (built, pulled or already local) the agent works out
the digest, which the server records per run.

Every docker call is an argv list (no shell). The build context is a temporary folder holding
only the generated Dockerfile and the spec file: no secrets, no build args, no user code.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

#: Same shape the server accepts for an image reference (no scheme, no spaces).
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/:@+]{0,254}$")
DIGEST_RE = re.compile(r"^(?:sha256:)?([0-9a-f]{64})$")
TAG_PREFIX = "mymlflow-env"
DEFAULT_PYTHON = "3.12"
DEFAULT_CONDA_BASE = "condaforge/miniforge3:24.9.2-0"

#: ``runner(argv, log, timeout) -> (returncode, output)``; stderr is merged, each line goes to ``log``.
Runner = Callable[[Sequence[str], "Callable[[str], None] | None", "float | None"], "tuple[int, str]"]


def enabled() -> bool:
    return os.environ.get("MLFLOW_AGENT_BUILD_IMAGES", "").strip() == "1"


def docker_allowed() -> bool:
    return os.environ.get("MLFLOW_AGENT_DOCKER", "").strip() == "1"


def build_timeout() -> float:
    try:
        return max(60.0, float(os.environ.get("MLFLOW_AGENT_BUILD_TIMEOUT", "1800")))
    except ValueError:
        return 1800.0


def env_tag(spec_hash: str) -> str:
    h = re.sub(r"[^0-9a-f]", "", str(spec_hash or "").lower())[:20]
    if len(h) < 8:
        raise RuntimeError("the environment has no valid spec hash")
    return f"{TAG_PREFIX}:{h}"


def base_image(env: dict[str, Any]) -> str:
    kind = env.get("kind")
    gpu_base = os.environ.get("MLFLOW_AGENT_GPU_BASE_IMAGE", "").strip()
    if env.get("gpu") and gpu_base:
        base = gpu_base
    elif kind == "conda":
        base = os.environ.get("MLFLOW_AGENT_CONDA_BASE_IMAGE", "").strip() or DEFAULT_CONDA_BASE
    else:
        base = os.environ.get("MLFLOW_AGENT_BASE_IMAGE", "").strip()
        if not base:
            py = str(env.get("python_version") or DEFAULT_PYTHON)
            if not re.fullmatch(r"3\.\d{1,2}(\.\d{1,2})?", py):
                py = DEFAULT_PYTHON
            base = f"python:{py}-slim"
    if not IMAGE_RE.fullmatch(base) or base.startswith("-"):
        raise RuntimeError("the base image name is not valid")
    return base


def dockerfile_for(env: dict[str, Any], base: str) -> tuple[str, str]:
    """``(dockerfile_text, spec_file_name)`` for a pip or conda environment."""
    kind = env.get("kind")
    if kind == "pip":
        return (
            f"FROM {base}\n"
            "ENV PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1\n"
            "COPY requirements.txt /tmp/requirements.txt\n"
            "RUN python -m pip install --upgrade pip \\\n"
            " && python -m pip install -r /tmp/requirements.txt\n",
            "requirements.txt",
        )
    if kind == "conda":
        return (
            f"FROM {base}\n"
            "COPY environment.yml /tmp/environment.yml\n"
            "RUN conda env update -n base -f /tmp/environment.yml \\\n"
            " && conda clean -afy\n",
            "environment.yml",
        )
    raise RuntimeError(f"an image cannot be built for environment kind {kind!r}")


def run_docker(
    argv: Sequence[str], log: Callable[[str], None] | None = None, timeout: float | None = None
) -> tuple[int, str]:
    """Default runner: argv list, merged output streamed to ``log``, killed after ``timeout`` seconds."""
    p = subprocess.Popen(
        list(argv), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
    )
    assert p.stdout is not None
    deadline = None if timeout is None else time.monotonic() + timeout
    lines: list[str] = []
    for line in p.stdout:
        line = line.rstrip()
        lines.append(line)
        if log is not None:
            log(line[:4000])
        if deadline is not None and time.monotonic() > deadline:
            p.kill()
            p.wait()
            raise RuntimeError("the image build ran past MLFLOW_AGENT_BUILD_TIMEOUT")
    return p.wait(), "\n".join(lines)


def parse_inspect(text: str) -> dict[str, Any] | None:
    """Digest of ``docker image inspect`` JSON: first ``RepoDigests`` sha256 entry, else the image id."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    info = data[0]
    digest = None
    for rd in info.get("RepoDigests") or []:
        if isinstance(rd, str) and "@" in rd:
            m = DIGEST_RE.match(rd.rsplit("@", 1)[1])
            if m:
                digest = f"sha256:{m.group(1)}"
                break
    if digest is None:
        m = DIGEST_RE.match(str(info.get("Id") or ""))
        if m:
            digest = f"sha256:{m.group(1)}"
    if digest is None:
        return None
    size = info.get("Size")
    ok = isinstance(size, int) and not isinstance(size, bool) and size >= 0
    return {"digest": digest, "size_bytes": int(size) if ok else None}


def inspect_image(ref: str, runner: Runner = run_docker) -> dict[str, Any] | None:
    """``{digest, size_bytes}`` of a local image, or ``None`` when docker does not know it."""
    if not IMAGE_RE.fullmatch(ref) or ref.startswith("-"):
        raise RuntimeError("the image name is not valid")
    code, out = runner(["docker", "image", "inspect", ref], None, 60.0)
    if code != 0:
        return None
    return parse_inspect(out)


def resolve_image(ref: str, log: Callable[[str], None], runner: Runner = run_docker) -> dict[str, Any]:
    """An ``image`` environment: pull when it is not local, then inspect."""
    found = inspect_image(ref, runner)
    source = "local"
    if found is None:
        log(f"[agent] pulling image {ref}")
        code, _ = runner(["docker", "pull", ref], log, build_timeout())
        if code != 0:
            raise RuntimeError(f"docker pull {ref} failed")
        found = inspect_image(ref, runner)
        source = "pulled"
    if found is None:
        raise RuntimeError(f"could not read the digest of image {ref}")
    return {
        "ref": ref,
        "digest": found["digest"],
        "source": source,
        "base_image": None,
        "build_seconds": None,
        "size_bytes": found["size_bytes"],
    }


def build_environment_image(
    env: dict[str, Any], log: Callable[[str], None], runner: Runner = run_docker
) -> dict[str, Any]:
    """Build (or find in the local cache) the image of a pip / conda environment."""
    if not docker_allowed():
        raise RuntimeError(
            "building environment images needs MLFLOW_AGENT_DOCKER=1 and access to a Docker daemon"
        )
    tag = env_tag(str(env.get("spec_hash") or ""))
    base = base_image(env)
    cached = inspect_image(tag, runner)
    if cached is not None:
        log(f"[agent] environment image {tag} from cache")
        return {
            "ref": tag,
            "digest": cached["digest"],
            "source": "local",
            "base_image": base,
            "build_seconds": None,
            "size_bytes": cached["size_bytes"],
        }
    text, spec_name = dockerfile_for(env, base)
    ctx = Path(tempfile.mkdtemp(prefix="mlflow-envimg-"))
    try:
        (ctx / "Dockerfile").write_text(text, encoding="utf-8")
        (ctx / spec_name).write_text(str(env.get("spec") or ""), encoding="utf-8")
        log(f"[agent] building environment image {tag} from {base}")
        t0 = time.monotonic()
        code, _ = runner(["docker", "build", "--pull=false", "-t", tag, str(ctx)], log, build_timeout())
        if code != 0:
            raise RuntimeError(f"environment image build failed (docker build exited with {code})")
        secs = round(time.monotonic() - t0, 1)
    finally:
        shutil.rmtree(ctx, ignore_errors=True)
    built = inspect_image(tag, runner)
    if built is None:
        raise RuntimeError("the built environment image could not be inspected")
    return {
        "ref": tag,
        "digest": built["digest"],
        "source": "built",
        "base_image": base,
        "build_seconds": secs,
        "size_bytes": built["size_bytes"],
    }
