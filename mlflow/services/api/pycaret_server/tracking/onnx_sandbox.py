"""Run a user-registered ONNX model in a separate, resource-capped process.

The API process never creates an ``onnxruntime`` session for a model a user
sent. :class:`OnnxWorker` starts ``onnx_worker.py`` as a child with an address
space limit (``RLIMIT_AS``), a CPU limit and no core dumps (POSIX), talks JSON
lines over its pipes, enforces a wall-clock timeout per call and kills the
child on any overrun, EOF or error (the next call starts a fresh one).
"""

from __future__ import annotations

import atexit
import contextlib
import json
import logging
import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.tracking.onnx_check import OnnxRejected

_log = logging.getLogger(__name__)
_WORKER = Path(__file__).with_name("onnx_worker.py")
#: Command of the child; tests replace it.
WORKER_COMMAND: list[str] = [sys.executable, "-I", str(_WORKER)]
_live: set[OnnxWorker] = set()


class OnnxSandboxError(RuntimeError):
    """The sandbox process failed, timed out or ran over its limits."""


def _limits() -> None:  # runs in the child, before exec
    try:
        import resource
    except ImportError:  # pragma: no cover - not POSIX
        return
    mem = get_settings().tracking_onnx_worker_memory_mb * 1024 * 1024
    for res, val in (
        (resource.RLIMIT_AS, mem),
        (resource.RLIMIT_CPU, 900),
        (resource.RLIMIT_CORE, 0),
        # Not 0: onnxruntime >= 1.2x writes a few bytes at start-up and is killed (SIGXFSZ) at 0.
        (resource.RLIMIT_FSIZE, 16 * 1024 * 1024),
    ):
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(res, (val, val))


class OnnxWorker:
    """One sandbox process for one model; thread-safe, restarts itself after a failure."""

    def __init__(self, onnx_bytes: bytes) -> None:
        self._bytes = onnx_bytes
        self._proc: subprocess.Popen[bytes] | None = None
        self._lines: queue.Queue[bytes | None] = queue.Queue()
        self._lock = threading.Lock()
        self.info: dict[str, Any] | None = None
        _live.add(self)

    # ------------------------------------------------------------- process
    def _spawn(self) -> dict[str, Any]:
        fd, path = tempfile.mkstemp(prefix="onnx-", suffix=".bin")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(self._bytes)
            env = {
                "PATH": os.environ.get("PATH", ""),
                "OMP_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
            }
            kwargs: dict[str, Any] = {}
            if os.name == "posix":
                kwargs["preexec_fn"] = _limits
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                [*WORKER_COMMAND, path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                close_fds=True,
                **kwargs,
            )
            self._proc = proc
            self._lines = q = queue.Queue()

            def pump() -> None:
                assert proc.stdout is not None
                for line in proc.stdout:
                    q.put(line)
                q.put(None)

            threading.Thread(target=pump, daemon=True).start()
            reply = self._recv(get_settings().tracking_onnx_load_timeout_seconds)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(path)
        if not reply.get("ok"):
            raise OnnxRejected("the ONNX model could not be loaded within the limits")
        return reply

    def _recv(self, timeout: float) -> dict[str, Any]:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty as exc:
            raise OnnxSandboxError("the model took too long") from exc
        if line is None:
            raise OnnxSandboxError("the model process stopped (limits exceeded)")
        return json.loads(line)

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            with contextlib.suppress(Exception):
                proc.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
            for pipe in (proc.stdin, proc.stdout):
                with contextlib.suppress(Exception):
                    if pipe:
                        pipe.close()
        _live.discard(self)

    def __del__(self) -> None:  # pragma: no cover - best effort
        with contextlib.suppress(Exception):
            self.close()

    # ---------------------------------------------------------------- API
    def load(self) -> dict[str, Any]:
        """Start the child (if needed) and return the model's inputs / outputs."""
        with self._lock:
            try:
                if self._proc is None or self._proc.poll() is not None:
                    self.info = self._spawn()
            except BaseException:
                self.close()
                raise
            assert self.info is not None
            return self.info

    def predict(self, feed: dict[str, Any]) -> list[dict[str, Any]]:
        """Run the model on ``feed`` (name -> {shape, data}); the child is killed on any failure."""
        with self._lock:
            try:
                if self._proc is None or self._proc.poll() is not None:
                    self.info = self._spawn()
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write((json.dumps({"feed": feed}) + "\n").encode())
                self._proc.stdin.flush()
                reply = self._recv(get_settings().tracking_onnx_predict_timeout_seconds)
            except BaseException:
                self.close()
                raise
            if not reply.get("ok"):
                raise OnnxSandboxError(str(reply.get("error", "prediction failed")))
            return reply["outputs"]


@atexit.register
def _close_all() -> None:  # pragma: no cover
    for w in list(_live):
        w.close()


def probe(onnx_bytes: bytes) -> dict[str, Any]:
    """Load ``onnx_bytes`` once in a throwaway sandbox and return its inputs / outputs."""
    w = OnnxWorker(onnx_bytes)
    try:
        return w.load()
    except OnnxSandboxError as exc:
        raise OnnxRejected("the ONNX model could not be loaded within the limits") from exc
    finally:
        w.close()
