"""Parent side of the embed child: spawn, frame, validate, bound.

Everything the child says is untrusted. ``validate_reply`` checks the exact key
set, types, sizes, finiteness and unit norm before a single number leaves this
module, and the error code is picked from a fixed set (the child never chooses a
status or a message). See ``embed_child.py`` for the process side.
"""

from __future__ import annotations

import base64
import binascii
import collections
import json
import logging
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from pycaret_server.config import get_settings
from pycaret_server.texts.errors import TextError

_log = logging.getLogger(__name__)

CHILD_SCRIPT = Path(__file__).with_name("embed_child.py")
#: Largest reply frame the parent reads (a batch of 256 x 1024 floats is ~1.4 MB as base64).
MAX_REPLY_BYTES = 8 * 1024 * 1024
#: Codes the child may report; anything else becomes ``text_embed_failed``.
CHILD_CODES = frozenset({"text_embed_failed", "text_embed_too_heavy", "text_model_unavailable"})
_B64 = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")


@dataclass(frozen=True)
class ModelInfo:
    model_id: str
    sha256: str
    dim: int
    name: str
    licence: str
    prefix: str


# --------------------------------------------------------------------- model files


def model_dir() -> Path:
    return Path(get_settings().texts_model_dir)


def read_manifest() -> dict[str, Any] | None:
    s = get_settings()
    if s.texts_backend == "fake":
        return {
            "id": "fake-hash",
            "name": "Test double",
            "licence": "none",
            "dim": 32,
            "sha256": "0" * 64,
            "prefix": "",
        }
    try:
        data = json.loads((model_dir() / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = (
        isinstance(data, dict)
        and isinstance(data.get("sha256"), str)
        and len(data["sha256"]) == 64
        and isinstance(data.get("tokenizer_sha256"), str)
        and type(data.get("dim")) is int
        and 1 <= data["dim"] <= 4096
    )
    return data if ok else None


def model_available() -> bool:
    s = get_settings()
    if not s.texts_enabled:
        return False
    if s.texts_backend == "fake":
        return True
    d = model_dir()
    files = [d / "model.onnx", d / "tokenizer.json"]
    return all(f.is_file() and os.access(f, os.R_OK) for f in files) and read_manifest() is not None


def model_info() -> ModelInfo:
    m = read_manifest()
    if m is None or not model_available():
        raise unavailable("the model files are missing or unreadable")
    return ModelInfo(
        model_id=f"{m.get('id', 'text-model')}-{str(m['sha256'])[:8]}",
        sha256=str(m["sha256"]),
        dim=int(m["dim"]),
        name=str(m.get("name", "text model")),
        licence=str(m.get("licence", "unknown")),
        prefix=str(m.get("prefix", "")),
    )


def unavailable(why: str = "") -> TextError:
    _log.warning("text model unavailable: %s", why)
    return TextError(
        "text_model_unavailable",
        "the text model is not installed on this server",
        status=503,
    )


def _failed() -> TextError:
    return TextError("text_embed_failed", "the texts could not be prepared", status=500)


# --------------------------------------------------------------------- validation


def validate_reply(msg: Any, rid: int, n: int, dim: int) -> tuple[np.ndarray, int]:
    """The vectors and the truncated count of an ``ok`` reply, or a coded error."""
    if type(msg) is not dict or msg.get("id") != rid or type(msg.get("id")) is not int:
        raise _failed()
    if msg.get("ok") is False:
        if set(msg) != {"id", "ok", "code"}:
            raise _failed()
        if msg["code"] == "text_embed_too_heavy":
            raise TextError(
                "text_embed_too_heavy",
                "the texts need more memory than allowed to prepare",
                status=413,
            )
        raise _failed()
    if set(msg) != {"id", "ok", "n", "dim", "truncated", "vectors"} or msg["ok"] is not True:
        raise _failed()
    if msg["n"] != n or type(msg["n"]) is not int or msg["dim"] != dim or type(msg["dim"]) is not int:
        raise _failed()
    cut, blob = msg["truncated"], msg["vectors"]
    if type(cut) is not int or not 0 <= cut <= n or type(blob) is not str:
        raise _failed()
    if len(blob) != 4 * ((n * dim * 4 + 2) // 3) or not set(blob.encode("ascii", "replace")) <= _B64:
        raise _failed()
    try:
        raw = base64.b64decode(blob, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise _failed() from exc
    if len(raw) != n * dim * 4:
        raise _failed()
    arr = np.frombuffer(raw, dtype="<f4").reshape(n, dim).astype(np.float32)
    if not np.isfinite(arr).all():
        raise _failed()
    norms = np.linalg.norm(arr, axis=1)
    if n and (np.abs(norms - 1.0) > 1e-3).any():
        raise _failed()
    return arr, cut


# --------------------------------------------------------------------- the child


def _read_exact(fh: Any, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = fh.read(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return buf


class EmbedChild:
    """One child process and its frames. Not thread-safe: callers serialise."""

    def __init__(
        self,
        *,
        cpu_seconds: int,
        request_seconds: float | None = None,
        load_seconds: float = 90.0,
    ) -> None:
        s = get_settings()
        self.info = model_info()
        self._request_seconds = float(request_seconds or s.texts_request_seconds)
        self._next_id = 0
        self._tail: collections.deque[str] = collections.deque(maxlen=20)
        self._cwd = tempfile.mkdtemp(prefix="pycaret-textchild-")
        d = model_dir()
        args = [
            sys.executable,
            "-I",
            str(CHILD_SCRIPT),
            "--backend",
            s.texts_backend,
            "--threads",
            str(s.texts_threads),
            "--max-tokens",
            str(s.texts_max_tokens),
            "--mem",
            str(s.texts_child_memory_mb * 1024 * 1024),
            "--cpu-seconds",
            str(int(cpu_seconds)),
        ]
        if s.texts_backend == "onnx":
            args += [
                "--model",
                str(d / "model.onnx"),
                "--tokenizer",
                str(d / "tokenizer.json"),
                "--manifest",
                str(d / "manifest.json"),
                "--prefix",
                self.info.prefix,
            ]
        # No server secret reaches the child: only what Python and the OS loader need.
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH") if k in os.environ}
        env.update({"LANG": "C.UTF-8", "OMP_NUM_THREADS": str(s.texts_threads)})
        self._proc = subprocess.Popen(  # noqa: S603 - fixed argv, our own script
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self._cwd,
            env=env,
            close_fds=True,
        )
        threading.Thread(target=self._drain, daemon=True, name="pyc-textchild-err").start()
        try:
            ready = self._exchange(None, load_seconds)
        except TextError:
            self.close()
            raise
        if (
            type(ready) is not dict
            or ready.get("ready") is not True
            or set(ready) != {"ready", "model_sha256", "dim"}
            or ready["dim"] != self.info.dim
            or type(ready["dim"]) is not int
            or ready["model_sha256"] != self.info.sha256
        ):
            self.close()
            raise unavailable("the model did not start or does not match its manifest")

    def _drain(self) -> None:
        try:
            for line in self._proc.stderr:  # type: ignore[union-attr]
                self._tail.append(line.decode("utf-8", "replace").rstrip()[:300])
        except Exception:  # noqa: BLE001
            pass

    def _exchange(self, request: dict[str, Any] | None, seconds: float) -> Any:
        """Send ``request`` (if any), read one frame; a watchdog kills the child at the deadline."""
        timer = threading.Timer(seconds, self._proc.kill)
        timer.daemon = True
        timer.start()
        try:
            if request is not None:
                data = json.dumps(request, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                self._proc.stdin.write(struct.pack(">I", len(data)) + data)  # type: ignore[union-attr]
                self._proc.stdin.flush()  # type: ignore[union-attr]
            (size,) = struct.unpack(">I", _read_exact(self._proc.stdout, 4))
            if size > MAX_REPLY_BYTES:
                self._proc.kill()
                raise _failed()
            return json.loads(_read_exact(self._proc.stdout, size))
        except (EOFError, OSError, ValueError, struct.error, RecursionError) as exc:
            late = self._proc.poll() is not None
            if late:
                _log.warning("text child ended: %s", " | ".join(self._tail))
            if timer.finished.is_set():
                raise TextError(
                    "text_embed_timeout",
                    "preparing the texts took longer than allowed",
                    status=408,
                ) from exc
            raise _failed() from exc
        finally:
            timer.cancel()

    def embed(self, texts: list[str]) -> tuple[np.ndarray, int]:
        self._next_id += 1
        rid = self._next_id
        msg = self._exchange({"id": rid, "op": "embed", "texts": texts}, self._request_seconds)
        return validate_reply(msg, rid, len(texts), self.info.dim)

    def selfcheck(self) -> dict[str, Any]:
        self._next_id += 1
        msg = self._exchange({"id": self._next_id, "op": "selfcheck"}, 30.0)
        if type(msg) is not dict or msg.get("ok") is not True or type(msg.get("selfcheck")) is not dict:
            raise _failed()
        return msg["selfcheck"]

    @property
    def alive(self) -> bool:
        return self._proc.poll() is None

    def close(self) -> None:
        try:
            if self._proc.poll() is None:
                try:
                    self._proc.stdin.close()  # type: ignore[union-attr]
                except OSError:
                    pass
                try:
                    self._proc.wait(2)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(5)
            for fh in (self._proc.stdout, self._proc.stderr):
                try:
                    fh.close()  # type: ignore[union-attr]
                except OSError:
                    pass
        finally:
            shutil.rmtree(self._cwd, ignore_errors=True)


def embed_all(
    texts: list[str],
    child: EmbedChild,
    *,
    batch_size: int,
    deadline: float | None = None,
    progress: Any = None,
) -> tuple[np.ndarray, int]:
    """Embed ``texts`` in batches (sorted by length, so padding stays small), in input order."""
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    out = np.zeros((len(texts), child.info.dim), dtype=np.float32)
    cut_total = 0
    for start in range(0, len(order), batch_size):
        if deadline is not None and time.monotonic() > deadline:
            raise TextError(
                "text_embed_time_budget",
                "preparing the texts used up the time of this plan; use fewer rows",
                status=408,
                done=start,
                total=len(texts),
            )
        idx = order[start : start + batch_size]
        vecs, cut = child.embed([texts[i] for i in idx])
        out[idx] = vecs
        cut_total += cut
        if progress is not None:
            progress(min(start + batch_size, len(texts)), len(texts))
    return out, cut_total


# --------------------------------------------------------------------- predict service


class _PredictService:
    """One long-lived child for predict; one request at a time; idle exit; bounded line."""

    def __init__(self) -> None:
        self._lock = threading.Lock()  # serialises the child
        self._guard = threading.Lock()
        self._child: EmbedChild | None = None
        self._timer: threading.Timer | None = None
        self._slots: threading.BoundedSemaphore | None = None
        self._held: dict[str, int] = {}

    def _slots_sem(self) -> threading.BoundedSemaphore:
        with self._guard:
            if self._slots is None:
                self._slots = threading.BoundedSemaphore(1 + get_settings().texts_predict_queue)
            return self._slots

    @contextmanager
    def admission(self, workspace_id: str | None = None) -> Iterator[None]:
        """One of the shared slots; one workspace may hold at most ``texts_predict_workspace_slots``."""
        sem = self._slots_sem()
        cap = get_settings().texts_predict_workspace_slots
        if workspace_id is not None:
            with self._guard:
                if self._held.get(workspace_id, 0) >= cap:
                    raise TextError(
                        "text_predict_workspace_busy",
                        "this workspace already has its share of the text classifier busy; try again in a moment",
                        status=429,
                        retry_after=2,
                    )
                self._held[workspace_id] = self._held.get(workspace_id, 0) + 1
        if not sem.acquire(blocking=False):
            self._release_ws(workspace_id)
            raise TextError(
                "text_predict_busy",
                "the server is busy classifying other texts; try again in a moment",
                status=429,
                retry_after=2,
            )
        try:
            yield
        finally:
            sem.release()
            self._release_ws(workspace_id)

    def _release_ws(self, workspace_id: str | None) -> None:
        if workspace_id is None:
            return
        with self._guard:
            n = self._held.get(workspace_id, 0) - 1
            if n > 0:
                self._held[workspace_id] = n
            else:
                self._held.pop(workspace_id, None)

    def _reap(self) -> None:
        with self._lock:
            if self._child is not None:
                self._child.close()
                self._child = None

    def embed(self, texts: list[str]) -> tuple[np.ndarray, int]:
        s = get_settings()
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            try:
                if self._child is None or not self._child.alive:
                    if self._child is not None:
                        self._child.close()
                    # CPU seconds per child life: generous, the idle exit restarts it
                    self._child = EmbedChild(
                        cpu_seconds=s.texts_child_idle_seconds * 20 + 600,
                        request_seconds=s.texts_predict_seconds,
                    )
                try:
                    return self._child.embed(texts)
                except TextError:
                    self._child.close()  # a failed or killed child is never reused
                    self._child = None
                    raise
            finally:
                if self._child is not None:
                    self._timer = threading.Timer(s.texts_child_idle_seconds, self._reap)
                    self._timer.daemon = True
                    self._timer.start()

    def reset(self) -> None:
        """For tests and shutdown."""
        if self._timer is not None:
            self._timer.cancel()
        self._reap()
        with self._guard:
            self._slots = None
            self._held = {}


predict_service = _PredictService()


def feature_columns_for(dim: int) -> list[str]:
    return [f"emb_{i}" for i in range(dim)]


def clean_text(value: Any, max_chars: int) -> tuple[str, bool]:
    """One text as the model gets it: no control characters, collapsed spaces, cut at ``max_chars``."""
    import unicodedata

    out = []
    for ch in str(value):
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cs", "Co", "Cn", "Zl", "Zp"):
            continue
        if cat == "Cc":
            out.append(" " if ch in "\t\n\r\x0b\x0c" else "")
            continue
        out.append(" " if cat == "Zs" else ch)
    text = " ".join("".join(out).split())
    return text[:max_chars], len(text) > max_chars

