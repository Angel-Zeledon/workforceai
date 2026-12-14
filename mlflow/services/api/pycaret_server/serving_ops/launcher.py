"""Where a dedicated runtime runs, and how the gateway finds it.

- ``external`` (default): compose / Helm / any orchestrator runs the runtimes; their URL
  comes from ``PYCARET_SERVING_RUNTIME_URL_TEMPLATE`` (``{name}``, ``{id}``). URLs never
  come from users, so a workspace cannot point the gateway at an internal host.
- ``process``: the API starts one local child process per runtime on 127.0.0.1 and a
  free port (single-host installs, development, tests). The child reads its models from
  the database (``--runtime-id``).
"""

from __future__ import annotations

import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

from pycaret_server.config import get_settings

_log = logging.getLogger("pycaret.serving_ops.launcher")


def launcher_kind() -> str:
    kind = (get_settings().serving_runtime_launcher or "external").strip().lower()
    return kind if kind in ("external", "process") else "external"


_generated_token: str | None = None
_token_lock = threading.Lock()


def runtime_token() -> str | None:
    """The shared gateway <-> runtime token (generated per API process for ``process``)."""
    global _generated_token
    s = get_settings()
    if s.serving_runtime_token is not None and s.serving_runtime_token.get_secret_value():
        return s.serving_runtime_token.get_secret_value()
    if launcher_kind() != "process":
        return None
    with _token_lock:
        if _generated_token is None:
            _generated_token = secrets.token_urlsafe(32)
        return _generated_token


@dataclass
class _Child:
    proc: subprocess.Popen
    port: int

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def alive(self) -> bool:
        return self.proc.poll() is None


def _free_port(start: int) -> int:
    for port in range(start, min(start + 200, 65000)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class ProcessLauncher:
    """Local child processes, one per runtime id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._children: dict[str, _Child] = {}

    def url(self, runtime_id: str) -> str | None:
        with self._lock:
            c = self._children.get(runtime_id)
            return c.url if c is not None and c.alive() else None

    def status(self, runtime_id: str) -> str:
        with self._lock:
            c = self._children.get(runtime_id)
        if c is None:
            return "stopped"
        return "running" if c.alive() else "exited"

    def ensure(self, runtime_id: str, *, name: str, max_models: int) -> str:
        """Start the runtime's process unless it already runs; its URL."""
        token = runtime_token()
        with self._lock:
            c = self._children.get(runtime_id)
            if c is not None and c.alive():
                return c.url
            port = _free_port(get_settings().serving_runtime_port_base)
            env = dict(os.environ)
            env["PYCARET_SERVING_RUNTIME_TOKEN"] = token or ""
            cmd = [
                sys.executable,
                "-m",
                "pycaret_server.serving_runtime",
                "--runtime-id",
                runtime_id,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--name",
                name,
                "--max-models",
                str(max_models),
            ]
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self._children[runtime_id] = _Child(proc, port)
            _log.info("started serving runtime %s on port %d (pid %d)", name, port, proc.pid)
            return f"http://127.0.0.1:{port}"

    def stop(self, runtime_id: str) -> bool:
        with self._lock:
            c = self._children.pop(runtime_id, None)
        if c is None:
            return False
        if c.alive():
            c.proc.terminate()
            try:
                c.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                c.proc.kill()
        return True

    def stop_all(self) -> None:
        with self._lock:
            ids = list(self._children)
        for rid in ids:
            self.stop(rid)


_launcher: ProcessLauncher | None = None
_launcher_lock = threading.Lock()


def get_launcher() -> ProcessLauncher:
    global _launcher
    with _launcher_lock:
        if _launcher is None:
            _launcher = ProcessLauncher()
        return _launcher


def reset_launcher() -> None:
    """Stop every child (shutdown, tests)."""
    global _launcher, _generated_token
    with _launcher_lock:
        if _launcher is not None:
            _launcher.stop_all()
        _launcher = None
    with _token_lock:
        _generated_token = None


def runtime_url(runtime_id: str, name: str, *, start: bool = False, max_models: int = 20) -> str | None:
    """Where the gateway reaches a runtime (``None`` = not running / not configured)."""
    from pycaret_server.compute.workloads import runtime_pool_url

    pool_url = runtime_pool_url(runtime_id)
    if pool_url:
        return pool_url  # the runtime runs on a compute pool (compute/workloads.py)
    if launcher_kind() == "process":
        launcher = get_launcher()
        url = launcher.url(runtime_id)
        if url is None and start:
            url = launcher.ensure(runtime_id, name=name, max_models=max_models)
        return url
    template = get_settings().serving_runtime_url_template or ""
    if not template:
        return None
    try:
        return template.format(name=name, id=runtime_id).rstrip("/")
    except (KeyError, IndexError, ValueError):
        _log.warning("PYCARET_SERVING_RUNTIME_URL_TEMPLATE is not a valid template")
        return None


def start_active_runtimes(db: Any) -> list[str]:
    """Start, at server start, the runtimes that serve an ``active`` deployment (``process`` only).

    Runtimes otherwise start on demand (first request, ``gateway.resolve``); starting the ones
    in use now avoids a cold first request after a restart. Never raises: one runtime that
    fails to start is logged and the others still start.
    """
    if launcher_kind() != "process":
        return []
    from sqlalchemy import select

    from pycaret_server.db import Deployment
    from pycaret_server.serving_ops.models import DeploymentServing, ServingRuntime

    rows = db.scalars(
        select(ServingRuntime)
        .join(DeploymentServing, DeploymentServing.runtime_id == ServingRuntime.id)
        .join(Deployment, Deployment.id == DeploymentServing.deployment_id)
        .where(DeploymentServing.mode == "dedicated", Deployment.status == "active")
        .distinct()
    ).all()
    started: list[str] = []
    for rt in rows:
        try:
            get_launcher().ensure(rt.id, name=rt.name, max_models=rt.max_models)
            started.append(rt.id)
        except Exception:  # noqa: BLE001 - one runtime never blocks the others or the boot
            _log.warning("serving runtime %s did not start at boot", rt.name, exc_info=True)
    return started
