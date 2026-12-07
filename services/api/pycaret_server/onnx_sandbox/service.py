"""The ONNX sandbox HTTP service (internal network only).

Holds one secret, the shared bearer token. It never touches the database, the API's
files or the internet. Every request that parses or runs a model does so in a child
process (``child.py``) with resource limits, started in its own session and killed on
timeout; this process only hashes bytes, moves files inside its own model volume and
relays one small JSON answer. It does not even import ``onnx``.

Routes (all but ``/healthz`` need ``Authorization: Bearer <token>``):

* ``POST /verify``  raw ONNX bytes -> verdict + signature (nothing is stored)
* ``POST /load``    raw ONNX bytes -> same, and a verified model is stored by content hash
* ``POST /predict`` ``{"hash", "rows" | "inputs"}`` -> outputs
* ``GET /models/{hash}`` / ``DELETE /models/{hash}``

Residual risks (see the operator notes): the child runs as the same uid as this service
(a container without CAP_SETUID cannot do better), so a native-code escape in the child
could read or delete the model volume and reach the other member of the internal network
(the API). The token is not reachable through ``/proc`` (``harden_process``) and the child
gets a copy of its model in its own scratch directory, never a path into the volume.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

_CHILD = Path(__file__).with_name("child.py")
_HASH = re.compile(r"[0-9a-f]{64}")
_ENV = "PYCARET_ONNX_SANDBOX_"
_log = logging.getLogger("onnx_sandbox")


def valid_hash(value: object) -> bool:
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


class ChildTimeout(Exception):
    """The child ran over its wall-clock budget and was killed."""


class ChildCrashed(Exception):
    """The child died (a limit, a signal), spoke too much, or answered nonsense."""


@dataclass
class SandboxConfig:
    token: str
    model_dir: Path = Path("/models")
    max_upload_bytes: int = 50 * 1024 * 1024
    max_predict_body_bytes: int = 16 * 1024 * 1024
    #: Children running at once. Container memory must cover ``concurrency * memory_mb``
    #: plus the tmpfs and the service itself (see the compose file).
    concurrency: int = 1
    #: Requests allowed to wait (holding a body) on top of the running ones; more get 503 at once.
    queue_depth: int = 2
    queue_wait_seconds: float = 5.0
    verify_timeout_seconds: float = 30.0
    predict_timeout_seconds: float = 20.0
    memory_mb: int = 1536
    max_models: int = 200
    #: Every file in the model volume counts (models, signatures, leftovers).
    max_store_bytes: int = 2 * 1024 * 1024 * 1024
    max_signature_bytes: int = 256 * 1024
    #: A child that writes more than this is killed.
    max_child_output_bytes: int = 20 * 1024 * 1024
    #: Per-request limits passed to the child (see ``child.DEFAULT_LIMITS``).
    child_limits: dict[str, Any] = field(default_factory=dict)
    #: Command that starts the child; tests replace it.
    child_command: list[str] = field(default_factory=lambda: [sys.executable, "-I", str(_CHILD)])

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> SandboxConfig:
        env = os.environ if environ is None else environ

        def get(name: str, default: Any, cast: Any) -> Any:
            raw = env.get(_ENV + name)
            return cast(raw) if raw not in (None, "") else default

        cfg = cls(
            token=env.get(_ENV + "TOKEN", ""),
            model_dir=Path(get("MODEL_DIR", "/models", str)),
            max_upload_bytes=get("MAX_UPLOAD_MB", 50, int) * 1024 * 1024,
            concurrency=get("CONCURRENCY", 1, int),
            verify_timeout_seconds=get("VERIFY_TIMEOUT_SECONDS", 30.0, float),
            predict_timeout_seconds=get("PREDICT_TIMEOUT_SECONDS", 20.0, float),
            memory_mb=get("MEMORY_MB", 1536, int),
            max_models=get("MAX_MODELS", 200, int),
            max_store_bytes=get("MAX_STORE_MB", 2048, int) * 1024 * 1024,
        )
        for key in ("max_nodes", "max_tensor_elements", "max_total_elements", "max_rows"):
            raw = env.get(_ENV + key.upper())
            if raw:
                cfg.child_limits[key] = int(raw)
        return cfg

    def limits(self, timeout: float) -> dict[str, Any]:
        return {
            "memory_bytes": self.memory_mb * 1024 * 1024,
            "cpu_seconds": max(1, int(timeout)),
            **self.child_limits,
        }


def harden_process() -> bool:
    """Make this process non-dumpable so a same-uid child cannot read its environment or memory
    through ``/proc/<pid>/environ`` / ``mem`` (where the token lives). Linux only."""
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        return libc.prctl(4, 0, 0, 0, 0) == 0  # PR_SET_DUMPABLE
    except Exception:  # noqa: BLE001 - not Linux, or no libc
        return False


# --------------------------------------------------------------- child process
def _kill(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(Exception):
        if os.name == "posix":
            import signal

            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - tests on a dev machine
            proc.kill()
    with contextlib.suppress(Exception):
        proc.wait(timeout=5)
    for pipe in (proc.stdin, proc.stdout):
        with contextlib.suppress(Exception):
            if pipe:
                pipe.close()


def run_child(
    cfg: SandboxConfig,
    mode: str,
    source: bytes,
    request: dict[str, Any] | None,
    timeout: float,
) -> dict[str, Any]:
    """Run one request in a fresh, limited child and return its JSON answer.

    ``source`` is copied into the child's own scratch directory: it never sees the volume.
    """
    env = {
        "PATH": os.environ.get("PATH", ""),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "no_proxy": "*",
    }
    if os.name == "nt":  # pragma: no cover
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    work = tempfile.mkdtemp(prefix="onnx-req-")
    try:
        os.chmod(work, 0o700)
        model_path = Path(work) / "model.onnx"
        model_path.write_bytes(source)
        payload = json.dumps({"limits": cfg.limits(timeout), "request": request or {}}).encode()
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, scrubbed env, no shell
            [*cfg.child_command, mode, str(model_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=work,
            env=env,
            close_fds=True,
            start_new_session=(os.name == "posix"),
        )
        out = bytearray()
        too_much = threading.Event()

        def feed() -> None:
            try:
                assert proc.stdin is not None
                proc.stdin.write(payload)
            except (OSError, ValueError):
                pass
            finally:
                with contextlib.suppress(Exception):
                    assert proc.stdin is not None
                    proc.stdin.close()

        def drain() -> None:
            try:
                assert proc.stdout is not None
                while True:
                    chunk = proc.stdout.read1(65536)  # type: ignore[attr-defined]
                    if not chunk:
                        return
                    out.extend(chunk)
                    if len(out) > cfg.max_child_output_bytes:
                        too_much.set()
                        _kill(proc)
                        return
            except (OSError, ValueError):
                return

        t_in = threading.Thread(target=feed, daemon=True)
        t_out = threading.Thread(target=drain, daemon=True)
        t_in.start()
        t_out.start()
        t_out.join(timeout)
        if t_out.is_alive():
            _kill(proc)
            t_out.join(2)
            raise ChildTimeout
        t_in.join(2)
        if proc.poll() is None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _kill(proc)
        for pipe in (proc.stdin, proc.stdout):
            with contextlib.suppress(Exception):
                if pipe:
                    pipe.close()
        if too_much.is_set():
            raise ChildCrashed
        try:
            line = bytes(out).decode("utf-8", "replace").strip().splitlines()[-1]
            result = json.loads(line)
        except (IndexError, ValueError) as exc:
            raise ChildCrashed from exc
        if not isinstance(result, dict):
            raise ChildCrashed
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ model store
class Store:
    """Verified models by content hash, in this service's own volume. Nothing else persists."""

    def __init__(self, root: Path, max_models: int, max_bytes: int) -> None:
        self.root = root
        self.max_models = max_models
        self.max_bytes = max_bytes
        self.lock = threading.Lock()
        root.mkdir(parents=True, exist_ok=True)

    def path(self, digest: str) -> Path:
        return self.root / f"{digest}.onnx"

    def has(self, digest: str) -> bool:
        return self.path(digest).is_file()

    def signature(self, digest: str) -> dict[str, Any] | None:
        try:
            return json.loads((self.root / f"{digest}.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def used_bytes(self) -> int:
        total = 0
        for f in self.root.iterdir():
            with contextlib.suppress(OSError):
                if f.is_file():
                    total += f.stat().st_size
        return total

    def put(self, digest: str, data: bytes, info: dict[str, Any]) -> bool:
        """Store a verified model; False when the volume is full."""
        blob = json.dumps(info).encode()
        with self.lock:
            if self.has(digest):
                return True
            if (
                len(list(self.root.glob("*.onnx"))) >= self.max_models
                or self.used_bytes() + len(data) + len(blob) > self.max_bytes
            ):
                return False
            tmp = self.root / f".{digest}.tmp"
            try:
                tmp.write_bytes(data)
                (self.root / f"{digest}.json").write_bytes(blob)
                os.replace(tmp, self.path(digest))
            finally:
                with contextlib.suppress(OSError):
                    tmp.unlink()
            return True

    def delete(self, digest: str) -> bool:
        with self.lock:
            existed = self.has(digest)
            for suffix in (".onnx", ".json"):
                with contextlib.suppress(OSError):
                    (self.root / f"{digest}{suffix}").unlink()
            return existed


# -------------------------------------------------------------------------- app
def _err(status: int, code: str, reason: str = "", **extra: Any) -> JSONResponse:
    headers = {"Retry-After": "2"} if code == "busy" else None
    return JSONResponse(
        {"ok": False, "code": code, "reason": reason, **extra}, status_code=status, headers=headers
    )


class _Reply(Exception):
    def __init__(self, response: JSONResponse) -> None:
        self.response = response


def create_app(cfg: SandboxConfig) -> FastAPI:
    if len(cfg.token) < 16:
        raise ValueError("PYCARET_ONNX_SANDBOX_TOKEN must be set (at least 16 characters)")
    store = Store(cfg.model_dir, cfg.max_models, cfg.max_store_bytes)
    slots = threading.BoundedSemaphore(max(1, cfg.concurrency))
    # Bodies are only read by requests holding a ticket: bounds buffered bytes and blocked threads.
    tickets = threading.BoundedSemaphore(max(1, cfg.concurrency) + max(0, cfg.queue_depth))
    token = cfg.token.encode()
    app = FastAPI(title="mymlflow ONNX sandbox", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(_Reply)
    async def _reply(_request: Request, exc: _Reply) -> JSONResponse:
        return exc.response

    def auth(request: Request) -> None:
        got = request.headers.get("authorization", "")
        scheme, _, value = got.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(value.strip().encode(), token):
            raise _Reply(_err(401, "unauthorized", "missing or wrong token"))

    def take_ticket() -> None:
        if not tickets.acquire(blocking=False):
            raise _Reply(_err(503, "busy", "the sandbox is busy, try again shortly"))

    async def body_of(request: Request, cap: int) -> bytes:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > cap:
            raise _Reply(_err(413, "too_large", "the request body is too large"))
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > cap:
                raise _Reply(_err(413, "too_large", "the request body is too large"))
            chunks.append(chunk)
        return b"".join(chunks)

    def limited(fn: Any) -> Any:
        """Run ``fn`` holding one of the few global slots; busy -> 503."""
        if not slots.acquire(timeout=cfg.queue_wait_seconds):
            raise _Reply(_err(503, "busy", "the sandbox is busy, try again shortly"))
        try:
            return fn()
        finally:
            slots.release()

    def verify_bytes(data: bytes) -> dict[str, Any]:
        digest = hashlib.sha256(data).hexdigest()
        try:
            res = run_child(cfg, "verify", data, None, cfg.verify_timeout_seconds)
        except (ChildTimeout, ChildCrashed):
            res = {"ok": False, "code": "limits_exceeded", "detail": ""}
        if res.get("code") == "sandbox_misconfigured":
            _log.error("child could not apply its resource limits")
            raise _Reply(_err(503, "sandbox_misconfigured", "the sandbox is misconfigured"))
        if res.get("ok") and not (
            isinstance(res.get("signature"), dict)
            and len(json.dumps(res["signature"])) <= cfg.max_signature_bytes
        ):
            res = {"ok": False, "code": "io_too_big", "detail": ""}
        if res.get("ok"):
            return {
                "ok": True,
                "hash": digest,
                "size": len(data),
                "signature": res["signature"],
                "stats": res.get("stats", {}),
            }
        _log.warning("refused sha256=%s size=%d code=%s", digest[:16], len(data), res.get("code"))
        return {
            "ok": False,
            "hash": digest,
            "size": len(data),
            "code": str(res.get("code", "rejected")),
            "reason": str(res.get("detail", ""))[:200],
        }

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"ok": True}

    @app.post("/verify", dependencies=[Depends(auth)])
    async def verify(request: Request) -> JSONResponse:
        take_ticket()
        try:
            data = await body_of(request, cfg.max_upload_bytes)
            if not data:
                return _err(400, "empty", "no file was sent")
            return JSONResponse(
                await run_in_threadpool(lambda: limited(lambda: verify_bytes(data)))
            )
        finally:
            tickets.release()

    @app.post("/load", dependencies=[Depends(auth)])
    async def load(request: Request) -> JSONResponse:
        take_ticket()
        try:
            data = await body_of(request, cfg.max_upload_bytes)
            if not data:
                return _err(400, "empty", "no file was sent")

            def work() -> JSONResponse:
                verdict = limited(lambda: verify_bytes(data))
                if not verdict["ok"]:
                    return JSONResponse({**verdict, "stored": False})
                info = {"signature": verdict["signature"], "size": verdict["size"]}
                if not store.put(verdict["hash"], data, info):
                    return _err(507, "store_full", "the model store is full")
                return JSONResponse({**verdict, "stored": True})

            return await run_in_threadpool(work)
        finally:
            tickets.release()

    @app.get("/models/{digest}", dependencies=[Depends(auth)])
    def model_info(digest: str) -> JSONResponse:
        if not valid_hash(digest) or not store.has(digest):
            return _err(404, "model_not_found", "no such model")
        return JSONResponse({"ok": True, "hash": digest, **(store.signature(digest) or {})})

    @app.delete("/models/{digest}", dependencies=[Depends(auth)])
    def model_delete(digest: str) -> JSONResponse:
        if not valid_hash(digest):
            return _err(404, "model_not_found", "no such model")
        return JSONResponse({"ok": True, "deleted": store.delete(digest)})

    @app.post("/predict", dependencies=[Depends(auth)])
    async def predict(request: Request) -> JSONResponse:
        take_ticket()
        try:
            raw = await body_of(request, cfg.max_predict_body_bytes)
            try:
                req = json.loads(raw)
                digest = req["hash"]
                if not isinstance(req, dict) or not isinstance(digest, str):
                    raise ValueError
            except (ValueError, KeyError, TypeError, RecursionError):
                return _err(400, "bad_request", "send JSON with a hash and rows or inputs")
            if not valid_hash(digest) or not store.has(digest):
                return _err(404, "model_not_found", "no such model")
            body = {k: req[k] for k in ("rows", "inputs") if k in req}

            def work() -> JSONResponse:
                t0 = time.monotonic()
                try:
                    data = store.path(digest).read_bytes()
                except OSError:
                    return _err(404, "model_not_found", "no such model")
                if hashlib.sha256(data).hexdigest() != digest:
                    _log.error("stored file does not match its hash: %s", digest[:16])
                    return _err(500, "store_corrupt", "the stored model is damaged")
                try:
                    res = limited(
                        lambda: run_child(cfg, "predict", data, body, cfg.predict_timeout_seconds)
                    )
                except ChildTimeout:
                    _log.warning("predict timeout sha256=%s", digest[:16])
                    return _err(504, "timeout", "the model took too long")
                except ChildCrashed:
                    _log.warning("predict child died sha256=%s", digest[:16])
                    return _err(422, "limits_exceeded", "the model went over its limits")
                if res.get("ok"):
                    return JSONResponse(
                        {
                            "ok": True,
                            "outputs": res["outputs"],
                            "elapsed_ms": int((time.monotonic() - t0) * 1000),
                        }
                    )
                code = str(res.get("code", "model_failed"))
                if code == "sandbox_misconfigured":
                    _log.error("child could not apply its resource limits")
                    return _err(503, code, "the sandbox is misconfigured")
                return _err(422, code, str(res.get("detail", ""))[:200])

            return await run_in_threadpool(work)
        finally:
            tickets.release()

    return app
