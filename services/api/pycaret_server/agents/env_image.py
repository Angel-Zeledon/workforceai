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
PUSH_DIGEST_RE = re.compile(r"digest:\s*(sha256:[0-9a-f]{64})")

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


def run_docker_stdin(argv: Sequence[str], text: str, timeout: float | None = 120.0) -> tuple[int, str]:
    """Run ``argv`` feeding ``text`` on stdin (``docker login --password-stdin``); output is returned, never logged."""
    p = subprocess.run(  # noqa: S603 - argv list, no shell
        list(argv), input=text, capture_output=True, text=True, errors="replace", timeout=timeout, check=False
    )
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def push_enabled(registry: dict[str, Any] | None) -> bool:
    """Push and pull-by-digest are on whenever the claim carries a registry, unless the operator turns them off."""
    return bool(registry) and os.environ.get("MLFLOW_AGENT_PUSH_IMAGES", "").strip() != "0"


def scrubbing(log: Callable[[str], None], secrets: Sequence[str]) -> Callable[[str], None]:
    """``log`` with every secret replaced by ``***`` (registry passwords never reach a log line)."""
    words = [s for s in secrets if s and len(s) >= 3]
    if not words:
        return log

    def out(line: str) -> None:
        for w in words:
            line = line.replace(w, "***")
        log(line)

    return out


class registry_login:  # noqa: N801 - used as a context manager
    """``docker login`` into a private DOCKER_CONFIG folder (password on stdin), removed on exit."""

    def __init__(self, registry: dict[str, Any], login_runner: Callable[..., tuple[int, str]] = run_docker_stdin,
                 runner: Runner = run_docker) -> None:
        self.registry, self.login_runner, self.runner = registry, login_runner, runner
        self.dir = ""

    @property
    def host(self) -> str:
        return str(self.registry["url"]).split("/", 1)[0]

    def __enter__(self) -> registry_login:
        user = str(self.registry.get("username") or "")
        if not user or user.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._@+\-]{1,128}", user):
            raise RuntimeError("the registry user name is not valid")
        if not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d{2,5})?", self.host):
            raise RuntimeError("the registry address is not valid")
        self.dir = tempfile.mkdtemp(prefix="mlflow-docker-")
        os.chmod(self.dir, 0o700)
        code, _ = self.login_runner(
            ["docker", "--config", self.dir, "login", "--username", user, "--password-stdin", self.host],
            str(self.registry.get("password") or ""), 120.0,
        )
        if code != 0:
            self.__exit__(None, None, None)
            raise RuntimeError(f"docker login to {self.host} failed")
        return self

    def docker(self, *args: str) -> list[str]:
        return ["docker", "--config", self.dir, *args]

    def __exit__(self, *exc: object) -> None:
        if self.dir:
            try:
                self.runner(["docker", "--config", self.dir, "logout", self.host], None, 30.0)
            except Exception:  # noqa: BLE001
                pass
            shutil.rmtree(self.dir, ignore_errors=True)
            self.dir = ""


def registry_ref_for(registry: dict[str, Any], tag: str) -> str:
    return f"{str(registry['url']).rstrip('/')}/{tag}"


def push_image(
    tag: str, registry: dict[str, Any], log: Callable[[str], None], runner: Runner = run_docker,
    login_runner: Callable[..., tuple[int, str]] = run_docker_stdin,
) -> dict[str, str]:
    """Push local ``tag`` to the workspace registry; returns ``{registry_ref, registry_digest}``."""
    remote = registry_ref_for(registry, tag)
    if not IMAGE_RE.fullmatch(remote) or remote.startswith("-"):
        raise RuntimeError("the registry image name is not valid")
    with registry_login(registry, login_runner, runner) as lg:
        code, _ = runner(["docker", "tag", tag, remote], None, 60.0)
        if code != 0:
            raise RuntimeError("docker tag failed")
        log(f"[agent] pushing {remote}")
        code, out = runner(lg.docker("push", remote), log, build_timeout())
        if code != 0:
            raise RuntimeError(f"docker push {remote} failed")
    m = PUSH_DIGEST_RE.search(out)
    digest = m.group(1) if m else None
    if digest is None:
        found = inspect_image(remote, runner)
        digest = found["digest"] if found else None
    if digest is None:
        raise RuntimeError("the registry did not report a digest")
    return {"registry_ref": remote, "registry_digest": digest}


def pull_known(
    tag: str, registry: dict[str, Any], log: Callable[[str], None], runner: Runner = run_docker,
    login_runner: Callable[..., tuple[int, str]] = run_docker_stdin,
) -> dict[str, Any] | None:
    """Fetch the registry copy another agent pushed (by digest) and tag it locally; ``None`` falls back to a build."""
    known = registry.get("known") or {}
    ref, digest = str(known.get("ref") or ""), str(known.get("digest") or "")
    m = DIGEST_RE.match(digest)
    prefix = str(registry["url"]).rstrip("/") + "/"
    if not m or ":" not in ref or not ref.startswith(prefix) or not IMAGE_RE.fullmatch(ref) or ref.startswith("-"):
        return None
    want = f"sha256:{m.group(1)}"
    by_digest = f"{ref.rsplit(':', 1)[0]}@{want}"
    try:
        with registry_login(registry, login_runner, runner) as lg:
            log(f"[agent] pulling {by_digest}")
            code, _ = runner(lg.docker("pull", by_digest), log, build_timeout())
            if code != 0:
                return None
    except RuntimeError as exc:
        log(f"[agent] registry pull skipped: {exc}")
        return None
    code, out = runner(["docker", "image", "inspect", by_digest], None, 60.0)
    try:
        data = json.loads(out) if code == 0 else None
    except ValueError:
        data = None
    digests = [str(d).rsplit("@", 1)[-1] for d in ((data or [{}])[0].get("RepoDigests") or [])] if data else []
    if want not in digests:
        log("[agent] the pulled image does not match the expected digest; building it instead")
        return None
    code, _ = runner(["docker", "tag", by_digest, tag], None, 60.0)
    if code != 0:
        return None
    found = inspect_image(tag, runner)
    return {
        "ref": tag, "digest": want, "source": "pulled", "base_image": None, "build_seconds": None,
        "size_bytes": found["size_bytes"] if found else None, "registry_ref": ref, "registry_digest": want,
    }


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


def _publish(
    info: dict[str, Any], tag: str, registry: dict[str, Any] | None, log: Callable[[str], None],
    runner: Runner, login_runner: Callable[..., tuple[int, str]],
) -> dict[str, Any]:
    """Push ``tag`` when a registry is set. A failed push is a warning: the job still runs."""
    if not push_enabled(registry):
        return info
    assert registry is not None
    try:
        pushed = push_image(tag, registry, log, runner, login_runner)
    except Exception as exc:  # noqa: BLE001
        log(f"[agent] could not push the image to the registry: {exc}")
        return info
    after = inspect_image(tag, runner)
    out = {**info, **pushed}
    if after is not None:
        out["digest"] = after["digest"]
    return out


def build_environment_image(
    env: dict[str, Any], log: Callable[[str], None], runner: Runner = run_docker,
    registry: dict[str, Any] | None = None, login_runner: Callable[..., tuple[int, str]] = run_docker_stdin,
) -> dict[str, Any]:
    """Build (or find in the local cache) the image of a pip / conda environment.

    With a ``registry`` (from the job claim): a fresh image is pushed, and an image another agent
    already pushed is pulled by digest instead of being built again.
    """
    if not docker_allowed():
        raise RuntimeError(
            "building environment images needs MLFLOW_AGENT_DOCKER=1 and access to a Docker daemon"
        )
    tag = env_tag(str(env.get("spec_hash") or ""))
    base = base_image(env)
    cached = inspect_image(tag, runner)
    if cached is not None:
        log(f"[agent] environment image {tag} from cache")
        info = {
            "ref": tag,
            "digest": cached["digest"],
            "source": "local",
            "base_image": base,
            "build_seconds": None,
            "size_bytes": cached["size_bytes"],
        }
        known = (registry or {}).get("known") or {}
        if push_enabled(registry) and known.get("digest") == cached["digest"]:
            return {**info, "registry_ref": known.get("ref"), "registry_digest": known.get("digest")}
        return _publish(info, tag, registry, log, runner, login_runner)
    if push_enabled(registry) and registry is not None and registry.get("known"):
        pulled = pull_known(tag, registry, log, runner, login_runner)
        if pulled is not None:
            pulled["base_image"] = base
            return pulled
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
    info = {
        "ref": tag,
        "digest": built["digest"],
        "source": "built",
        "base_image": base,
        "build_seconds": secs,
        "size_bytes": built["size_bytes"],
    }
    return _publish(info, tag, registry, log, runner, login_runner)


# ----------------------------------------------------------------- retention

MAX_DELETES = 5
#: Answers that mean "this registry does not let us delete" (not an error of the job).
_NOT_ALLOWED = {401: "unauthorized", 403: "forbidden", 405: "delete_disabled", 501: "not_supported"}


def _repo_of(url: str, ref: str) -> str | None:
    """Repository path of ``ref`` under the registry ``url`` (``host[:port][/path]``): ``path/name``."""
    base = url.rstrip("/") + "/"
    if not ref.startswith(base):
        return None
    rest = ref[len(base) :]
    rest = rest.split("@", 1)[0]
    name = rest.rsplit(":", 1)[0] if ":" in rest.rsplit("/", 1)[-1] else rest
    path = url.split("/", 1)[1] if "/" in url else ""
    full = "/".join(p for p in (path, name) if p)
    return full if re.fullmatch(r"[a-z0-9]+(?:[._\-/][a-z0-9]+)*", full) else None


def _http_delete(url: str, user: str, password: str, timeout: float = 20.0) -> int:
    import base64
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, method="DELETE")  # noqa: S310 - https only, checked by the caller
    token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    req.add_header("Authorization", f"Basic {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return int(r.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


def apply_retention(
    registry: dict[str, Any] | None, log: Callable[[str], None],
    http_delete: Callable[[str, str, str], int] = _http_delete,
) -> dict[str, Any]:
    """Delete the digests the server listed in ``registry["delete"]`` (best effort).

    Uses the registry HTTP API (``DELETE /v2/<repo>/manifests/<digest>``) with the workspace
    credentials; a registry that refuses is reported once per digest and never fails the job. Returns
    ``{"registry_deleted": [digest], "registry_delete_failed": [{"digest", "reason"}]}`` (empty when
    nothing was asked or pushing is switched off).
    """
    out: dict[str, Any] = {"registry_deleted": [], "registry_delete_failed": []}
    if not push_enabled(registry) or registry is None:
        return out
    log = scrubbing(log, [str(registry.get("password") or "")])
    url = str(registry.get("url") or "").rstrip("/")
    host = url.split("/", 1)[0]
    for item in list(registry.get("delete") or [])[:MAX_DELETES]:
        if not isinstance(item, dict):
            continue
        digest = str(item.get("digest") or "").strip().lower()
        ref = str(item.get("ref") or "")
        repo = _repo_of(url, ref)
        if not DIGEST_RE.match(digest) or not digest.startswith("sha256:") or repo is None or not host:
            continue
        target = f"https://{host}/v2/{repo}/manifests/{digest}"
        try:
            code = http_delete(target, str(registry.get("username") or ""), str(registry.get("password") or ""))
        except Exception as exc:  # noqa: BLE001 - network trouble is not a job failure
            out["registry_delete_failed"].append({"digest": digest, "reason": "unreachable"})
            log(f"[agent] registry retention: could not reach the registry ({type(exc).__name__})")
            continue
        if code in (200, 202, 204, 404):
            out["registry_deleted"].append(digest)
            log(f"[agent] registry retention: removed {digest[:19]} from {repo}")
        else:
            reason = _NOT_ALLOWED.get(code, f"http_{code}")
            out["registry_delete_failed"].append({"digest": digest, "reason": reason})
            log(f"[agent] registry retention: the registry did not delete {digest[:19]} ({reason})")
    return out
