"""The API's side of the model sandbox: start, feed, time out and kill ``child.py``.

``inspect`` runs one throw-away child for one upload. :class:`Worker` keeps one child per
served model (its file loaded once) and answers predictions over JSON lines; any timeout,
crash or nonsense answer kills it and the next call starts a fresh one. The API process
itself never opens, parses or unpickles the uploaded bytes: it only writes them into the
child's scratch directory.

Every answer from the child is treated as untrusted (the child ran the user's code): its
size is capped and its shape checked before anything uses it.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import logging
import os
import queue
import shutil
import site
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from pycaret_server.config import get_settings

_log = logging.getLogger(__name__)
_CHILD = Path(__file__).with_name("child.py")
#: Command of the child; tests may replace it.
CHILD_COMMAND: list[str] = [sys.executable, "-I", str(_CHILD)]
#: Largest single answer line read from a child.
MAX_LINE = 8 * 1024 * 1024
_ONNX_MAX = 64 * 1024 * 1024
_hardened = False


class SandboxFailure(Exception):
    """The child refused the file, failed, timed out or broke a limit. ``code`` is stable."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail[:300]


def _harden_parent() -> None:
    """Make the API process non-dumpable once (Linux): a same-uid child cannot then read its
    environment or memory through ``/proc/<pid>``, where the server's secrets live."""
    global _hardened
    if _hardened:
        return
    _hardened = True
    from pycaret_server.onnx_sandbox.service import harden_process

    harden_process()


def _allow_read() -> list[str]:
    """Where the child may read: the Python installation, its packages, system libraries."""
    roots = {sys.prefix, sys.base_prefix, "/usr", "/lib", "/lib64", "/etc"}
    with contextlib.suppress(Exception):
        roots.update(site.getsitepackages())
    roots.update(p for p in sys.path if p and os.path.isabs(p) and os.path.isdir(p))
    # Never a root that contains the server's own files (other workspaces' models and data).
    private = [os.path.realpath(str(get_settings().artifact_dir))]
    out = []
    for r in sorted(roots):
        real = os.path.realpath(r)
        if any(p == real or p.startswith(real.rstrip("/") + "/") for p in private):
            continue
        out.append(real)
    return out


def _modules() -> list[str]:
    raw = get_settings().model_upload_extra_modules or ""
    return [m.strip() for m in raw.split(",") if m.strip().isidentifier()]


def _limits(timeout: float) -> dict[str, Any]:
    s = get_settings()
    return {
        "memory_bytes": s.model_upload_memory_mb * 1024 * 1024,
        "cpu_seconds": max(5, int(timeout)),
        "file_bytes": _ONNX_MAX + 1024 * 1024,
        "max_onnx_bytes": _ONNX_MAX,
        "max_rows": s.model_upload_max_predict_rows,
    }


def _env(work: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": work,
        "TMPDIR": work,
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "LANG": "C.UTF-8",
        "no_proxy": "*",
    }


def _spawn(work: str, model_name: str) -> subprocess.Popen[bytes]:
    _harden_parent()
    return subprocess.Popen(  # noqa: S603 - fixed argv, scrubbed env, no shell
        [*CHILD_COMMAND, str(Path(work) / model_name)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=work,
        env=_env(work),
        close_fds=True,
        start_new_session=(os.name == "posix"),
    )


def _kill(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        return
    with contextlib.suppress(Exception):
        if os.name == "posix":
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover
            proc.kill()
    with contextlib.suppress(Exception):
        proc.wait(timeout=5)
    for pipe in (proc.stdin, proc.stdout):
        with contextlib.suppress(Exception):
            if pipe:
                pipe.close()


def _reader(proc: subprocess.Popen[bytes]) -> queue.Queue[bytes | None]:
    q: queue.Queue[bytes | None] = queue.Queue()

    def pump() -> None:
        assert proc.stdout is not None
        try:
            while True:
                line = proc.stdout.readline(MAX_LINE + 1)
                if not line:
                    break
                q.put(line if len(line) <= MAX_LINE else b"")
        except (OSError, ValueError):
            pass
        q.put(None)

    threading.Thread(target=pump, daemon=True).start()
    return q


def _recv(q: queue.Queue[bytes | None], timeout: float) -> dict[str, Any]:
    try:
        line = q.get(timeout=timeout)
    except queue.Empty as exc:
        raise SandboxFailure("timeout") from exc
    if line is None:
        raise SandboxFailure("limits_exceeded")
    try:
        obj = json.loads(line)
    except ValueError as exc:
        raise SandboxFailure("bad_answer") from exc
    if not isinstance(obj, dict):
        raise SandboxFailure("bad_answer")
    return obj


def _envelope(mode: str, fmt: str, work: str, timeout: float, request: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            {
                "mode": mode,
                "format": fmt,
                "work": work,
                "allow_read": _allow_read(),
                "modules": _modules(),
                "limits": _limits(timeout),
                "request": request,
            }
        )
        + "\n"
    ).encode()


def inspect(data: bytes, fmt: str, stored_name: str, request: dict[str, Any]) -> tuple[dict[str, Any], bytes | None]:
    """Load ``data`` in a fresh child and report what it is; returns ``(report, onnx_bytes)``.

    Raises :class:`SandboxFailure` with the child's code (``missing_module``,
    ``global_not_allowed``, ``operation_blocked``, ``timeout`` ...).
    """
    timeout = get_settings().model_upload_inspect_timeout_seconds
    work = tempfile.mkdtemp(prefix="byo-")
    proc = None
    try:
        os.chmod(work, 0o700)
        (Path(work) / stored_name).write_bytes(data)
        proc = _spawn(work, stored_name)
        q = _reader(proc)
        assert proc.stdin is not None
        try:
            proc.stdin.write(_envelope("inspect", fmt, work, timeout, request))
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        reply = _recv(q, timeout + 10)
        if not reply.get("ok"):
            raise SandboxFailure(str(reply.get("code", "load_failed"))[:40], str(reply.get("detail", "")))
        onnx_bytes = None
        onnx = reply.get("onnx") if isinstance(reply.get("onnx"), dict) else {}
        if onnx.get("status") == "converted":
            path = Path(work) / "converted.onnx"
            with contextlib.suppress(OSError):
                if not path.is_symlink() and path.is_file() and path.stat().st_size <= _ONNX_MAX:
                    onnx_bytes = path.read_bytes()
        return reply, onnx_bytes
    finally:
        _kill(proc)
        shutil.rmtree(work, ignore_errors=True)


class Worker:
    """One serving child for one uploaded model; thread-safe, restarts itself after a failure."""

    def __init__(self, key: str, fmt: str, stored_name: str, fetch: Any) -> None:
        self.key = key
        self._fmt = fmt
        self._name = stored_name
        self._fetch = fetch  # () -> bytes, called when a child starts
        self._proc: subprocess.Popen[bytes] | None = None
        self._q: queue.Queue[bytes | None] | None = None
        self._work: str | None = None
        self._lock = threading.Lock()

    def _start(self) -> None:
        s = get_settings()
        work = tempfile.mkdtemp(prefix="byo-srv-")
        os.chmod(work, 0o700)
        (Path(work) / self._name).write_bytes(self._fetch())
        self._work = work
        proc = _spawn(work, self._name)
        self._proc, self._q = proc, _reader(proc)
        assert proc.stdin is not None
        proc.stdin.write(_envelope("serve", self._fmt, work, s.model_upload_predict_timeout_seconds, {}))
        proc.stdin.flush()
        reply = _recv(self._q, s.model_upload_inspect_timeout_seconds)
        if not reply.get("ok") or not reply.get("ready"):
            raise SandboxFailure(str(reply.get("code", "load_failed"))[:40], str(reply.get("detail", "")))
        # the model file is no longer needed on disk once loaded
        with contextlib.suppress(OSError):
            (Path(work) / self._name).unlink()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        _kill(proc)
        if self._work:
            shutil.rmtree(self._work, ignore_errors=True)
            self._work = None

    def predict(self, columns: list[str], rows: list[list[Any]], proba: bool) -> dict[str, Any]:
        with self._lock:
            try:
                if self._proc is None or self._proc.poll() is not None:
                    self.close()
                    self._start()
                assert self._proc is not None and self._proc.stdin is not None and self._q is not None
                self._proc.stdin.write((json.dumps({"columns": columns, "rows": rows, "proba": proba}, default=str) + "\n").encode())
                self._proc.stdin.flush()
                reply = _recv(self._q, get_settings().model_upload_predict_timeout_seconds + 5)
            except SandboxFailure:
                self.close()
                raise
            except (OSError, ValueError) as exc:
                self.close()
                raise SandboxFailure("limits_exceeded") from exc
            if not reply.get("ok"):
                code = str(reply.get("code", "model_failed"))[:40]
                if code in ("out_of_memory",):
                    self.close()
                raise SandboxFailure(code, str(reply.get("detail", "")))
            return reply


_pool_lock = threading.Lock()
_pool: OrderedDict[str, Worker] = OrderedDict()


def worker_for(key: str, fmt: str, stored_name: str, fetch: Any) -> Worker:
    """The serving child of one model (least recently used children are stopped past the cap)."""
    with _pool_lock:
        w = _pool.get(key)
        if w is None:
            w = Worker(key, fmt, stored_name, fetch)
            _pool[key] = w
        _pool.move_to_end(key)
        evicted = []
        while len(_pool) > get_settings().model_upload_max_workers:
            _k, old = _pool.popitem(last=False)
            evicted.append(old)
    for old in evicted:
        old.close()
    return w


def stop_all() -> None:
    with _pool_lock:
        workers = list(_pool.values())
        _pool.clear()
    for w in workers:
        w.close()


atexit.register(stop_all)
