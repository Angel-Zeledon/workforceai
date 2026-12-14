"""How a notebook server container is described and launched.

``build_container_args`` is the one place that decides what a user's notebook container may do. The
compute agent and the dev ``docker`` runtime both use it, so the hardening cannot diverge:

- non-root user, ``--cap-drop ALL``, ``no-new-privileges``, a pids / memory / cpu limit;
- the only mount is the user's own named volume (``/home/jovyan``): no host paths, no docker socket;
- the Jupyter port is published on ``127.0.0.1`` of the host only (never ``0.0.0.0``);
- secrets (kernel API key, Jupyter token) travel as environment *names* (``-e NAME``), the values
  live in the launcher's environment, so they never show in ``ps`` or in a log of the argv.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

INTERNAL_PORT = 8888
#: sshd inside the container (non-root, so above 1024); published only when SSH was asked for.
SSH_PORT = 2222
HOME = "/home/jovyan"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,255}")
_ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
#: Environment names a user's request may add (everything else is set by the platform).
USER_ENV_PREFIX = "USER_"
#: Reserved names the platform sets itself; a request can never override them.
RESERVED_ENV = frozenset(
    {
        "MLFLOW_ES_URL",
        "MLFLOW_ES_API_KEY",
        "MLFLOW_ES_WORKSPACE_ID",
        "JUPYTER_TOKEN",
        "JUPYTER_BASE_URL",
        "NB_FLAVOR",
        "PYCARET_NOTEBOOK_SERVER_ID",
        "MLFLOW_SSH_AUTHORIZED_KEYS_B64",
    }
)


class RuntimeError_(RuntimeError):
    """The runtime could not start, stop or inspect a server."""


def container_name(server_id: str) -> str:
    return f"mlfes-nb-{re.sub('[^a-z0-9]', '', server_id.lower())[:24]}"


def home_volume_name(workspace_id: str, user_id: str) -> str:
    """Per (workspace, user) volume: one person's files are never mounted into another's server."""
    w = re.sub("[^a-z0-9]", "", workspace_id.lower())[:12]
    u = re.sub("[^a-z0-9]", "", user_id.lower())[:12]
    return f"mlfes-home-{w}-{u}"


def base_url_for(server_id: str) -> str:
    """Path prefix Jupyter serves under; identical to the proxy path so no rewriting is needed."""
    return f"/api/v1/notebook-servers/{server_id}/proxy/"


def clean_user_env(env: Mapping[str, Any] | None, *, limit: int = 20) -> dict[str, str]:
    """Extra environment a user asked for: ``USER_*`` names only, short values, bounded count."""
    out: dict[str, str] = {}
    for k, v in (env or {}).items():
        if len(out) >= limit:
            break
        if not isinstance(k, str) or not _ENV_NAME.fullmatch(k) or not k.startswith(USER_ENV_PREFIX):
            continue
        if k in RESERVED_ENV or not isinstance(v, (str, int, float)):
            continue
        sv = str(v)
        if len(sv) > 512 or "\x00" in sv or "\n" in sv:
            continue
        out[k] = sv
    return out


@dataclass(frozen=True)
class ServerSpec:
    """Everything a runtime needs to start one server (secrets are in ``env``)."""

    server_id: str
    image: str
    flavor: str
    cpu: float
    memory_mb: int
    gpu: int
    home_volume: str
    env: Mapping[str, str]
    network: str | None = None
    publish_host: str = "127.0.0.1"
    ssh: bool = False

    def public(self) -> dict[str, Any]:
        """The spec without ``env`` values (safe to log)."""
        return {
            "server_id": self.server_id,
            "image": self.image,
            "flavor": self.flavor,
            "cpu": self.cpu,
            "memory_mb": self.memory_mb,
            "gpu": self.gpu,
            "home_volume": self.home_volume,
            "env_names": sorted(self.env),
        }


def build_container_args(spec: ServerSpec) -> list[str]:
    """``docker run`` argv (without the leading ``docker``) for ``spec``. Raises on unsafe input."""
    if not _IMAGE.fullmatch(spec.image) or spec.image.startswith("-"):
        raise RuntimeError_("the notebook image name is not valid")
    if not _NAME.fullmatch(spec.home_volume):
        raise RuntimeError_("the home volume name is not valid")
    if spec.cpu <= 0 or spec.memory_mb < 256 or spec.gpu < 0:
        raise RuntimeError_("the size is not valid")
    for name in spec.env:
        if not _ENV_NAME.fullmatch(name):
            raise RuntimeError_(f"environment name {name!r} is not valid")
    args = [
        "run",
        "--detach",
        "--name",
        container_name(spec.server_id),
        "--label",
        "mlfes.notebook=1",
        "--label",
        f"mlfes.server={spec.server_id}",
        "--user",
        "1000:100",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "1024",
        "--memory",
        f"{int(spec.memory_mb)}m",
        "--memory-swap",
        f"{int(spec.memory_mb)}m",
        "--cpus",
        f"{spec.cpu:g}",
        "--mount",
        f"type=volume,source={spec.home_volume},target={HOME}",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=1g",
        "--publish",
        f"{spec.publish_host}::{INTERNAL_PORT}",
        "--restart",
        "no",
    ]
    if spec.ssh:
        # Loopback only: the agent bridges it to the tunnel; nothing listens on a public address.
        args += ["--publish", f"127.0.0.1::{SSH_PORT}"]
    if spec.gpu:
        args += ["--gpus", str(int(spec.gpu))]
    if spec.network:
        if not _NAME.fullmatch(spec.network):
            raise RuntimeError_("the network name is not valid")
        args += ["--network", spec.network]
    for name in sorted(spec.env):
        args += ["--env", name]
    args.append(spec.image)
    return args


def kubernetes_manifests(spec: ServerSpec, *, namespace: str = "mlfes-notebooks") -> list[dict[str, Any]]:
    """Pod, PVC and NetworkPolicy for ``spec`` (the chart's controller applies them)."""
    name = container_name(spec.server_id)
    labels = {"app": "mlfes-notebook", "mlfes/server": spec.server_id[:63]}
    limits: dict[str, str] = {"cpu": f"{spec.cpu:g}", "memory": f"{int(spec.memory_mb)}Mi"}
    if spec.gpu:
        limits["nvidia.com/gpu"] = str(int(spec.gpu))
    pvc = {
        "apiVersion": "v1",
        "kind": "PersistentVolumeClaim",
        "metadata": {"name": spec.home_volume, "namespace": namespace, "labels": {"app": "mlfes-notebook"}},
        "spec": {"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "20Gi"}}},
    }
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "automountServiceAccountToken": False,
            "restartPolicy": "Never",
            "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "fsGroup": 100},
            "containers": [
                {
                    "name": "notebook",
                    "image": spec.image,
                    "ports": [{"containerPort": INTERNAL_PORT}] + ([{"containerPort": SSH_PORT}] if spec.ssh else []),
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                        "capabilities": {"drop": ["ALL"]},
                    },
                    "resources": {"limits": limits, "requests": {"cpu": f"{max(spec.cpu / 4, 0.1):g}"}},
                    "env": [
                        {"name": k, "valueFrom": {"secretKeyRef": {"name": f"{name}-env", "key": k}}}
                        for k in sorted(spec.env)
                    ],
                    "volumeMounts": [{"name": "home", "mountPath": HOME}],
                }
            ],
            "volumes": [{"name": "home", "persistentVolumeClaim": {"claimName": spec.home_volume}}],
        },
    }
    policy = {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {
            "podSelector": {"matchLabels": labels},
            "policyTypes": ["Ingress"],
            "ingress": [{"from": [{"podSelector": {"matchLabels": {"app": "mlfes-api"}}}]}],
        },
    }
    return [pvc, pod, policy]


Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _default_runner(
    argv: list[str], env: Mapping[str, str], input_text: str | None = None, timeout: float = 120
) -> "subprocess.CompletedProcess[str]":
    import os

    full = {k: v for k in ("PATH", "SYSTEMROOT", "HOME", "DOCKER_HOST") if (v := os.environ.get(k))}
    full.update(env)
    return subprocess.run(  # noqa: S603 - argv is built by build_container_args
        argv, capture_output=True, text=True, timeout=timeout, env=full, check=False, input=input_text
    )


class DockerLauncher:
    """Runs the ``docker`` CLI for one host (the dev API host, or a compute agent)."""

    def __init__(self, runner: Runner | None = None, docker: str = "docker") -> None:
        self._run = runner or _default_runner
        self._docker = docker

    def start(self, spec: ServerSpec) -> dict[str, Any]:
        """Start the container; returns ``{handle, upstream}`` (``upstream`` = ``127.0.0.1:port``)."""
        argv = [self._docker, *build_container_args(spec)]
        res = self._run(argv, spec.env)
        if res.returncode != 0:
            raise RuntimeError_(f"docker run failed: {(res.stderr or res.stdout).strip()[:300]}")
        handle = (res.stdout or "").strip().splitlines()[-1] if (res.stdout or "").strip() else ""
        if not handle:
            raise RuntimeError_("docker did not return a container id")
        port = self._host_port(handle)
        out = {"handle": handle[:64], "upstream": f"{spec.publish_host}:{port}"}
        if spec.ssh:
            out["ssh_upstream"] = f"127.0.0.1:{self._host_port(handle, SSH_PORT)}"
        return out

    def _host_port(self, handle: str, internal: int = INTERNAL_PORT) -> int:
        res = self._run([self._docker, "port", handle, f"{internal}/tcp"], {})
        text = (res.stdout or "").strip().splitlines()
        if res.returncode != 0 or not text:
            raise RuntimeError_("could not read the published port")
        try:
            return int(text[0].rsplit(":", 1)[1])
        except (IndexError, ValueError) as exc:
            raise RuntimeError_("could not read the published port") from exc

    def stop(self, handle: str) -> None:
        if not _NAME.fullmatch(handle):
            raise RuntimeError_("the container handle is not valid")
        self._run([self._docker, "stop", "--time", "20", handle], {})
        self._run([self._docker, "rm", "--force", handle], {})

    def is_alive(self, handle: str) -> bool:
        if not _NAME.fullmatch(handle):
            return False
        res = self._run([self._docker, "inspect", "--format", "{{.State.Running}}", handle], {})
        return res.returncode == 0 and (res.stdout or "").strip() == "true"

    def write_file(self, handle: str, path: str, text: str) -> None:
        """Write ``text`` to ``path`` inside the container (used to hand a renewed API key to the kernel)."""
        if not _NAME.fullmatch(handle) or not re.fullmatch(r"/home/jovyan/[A-Za-z0-9_./-]{1,200}", path) or ".." in path:
            raise RuntimeError_("the target path is not valid")
        res = self._run(
            [self._docker, "exec", "--interactive", handle, "sh", "-c", f"umask 077 && mkdir -p \"$(dirname '{path}')\" && cat > '{path}'"],
            {},
            input_text=text,
        )
        if res.returncode != 0:
            raise RuntimeError_("could not update the credentials in the notebook server")


def build_job_args(
    *, image: str, workdir: str, cpu: float, memory_mb: int, env_names: list[str], kernel: str,
    timeout_seconds: int, name: str, network: str | None = None,
) -> list[str]:
    """``docker run`` argv for a notebook job: hardened like a server, one bind mount (``workdir`` -> ``/work``).

    The notebook is ``/work/in.ipynb``; the executed one is written to ``/work/out.ipynb`` by papermill.
    """
    if not _IMAGE.fullmatch(image) or image.startswith("-") or not _NAME.fullmatch(name):
        raise RuntimeError_("the notebook image or job name is not valid")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", kernel):
        raise RuntimeError_("the kernel name is not valid")
    for n in env_names:
        if not _ENV_NAME.fullmatch(n):
            raise RuntimeError_(f"environment name {n!r} is not valid")
    args = [
        "run", "--rm", "--name", name, "--label", "mlfes.notebook-job=1",
        "--user", "1000:100", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "1024", "--memory", f"{int(memory_mb)}m", "--memory-swap", f"{int(memory_mb)}m",
        "--cpus", f"{cpu:g}", "--mount", f"type=bind,source={workdir},target=/work",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=1g", "--workdir", "/work",
    ]
    if network:
        if not _NAME.fullmatch(network):
            raise RuntimeError_("the network name is not valid")
        args += ["--network", network]
    for n in sorted(env_names):
        args += ["--env", n]
    args += [
        image, "papermill", "/work/in.ipynb", "/work/out.ipynb", "--kernel", kernel,
        "--no-progress-bar", "--execution-timeout", str(int(timeout_seconds)),
    ]
    return args
