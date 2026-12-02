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
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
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
_HASH = re.compile(r"^[0-9a-f]{64}$")
_ENV = "PYCARET_ONNX_SANDBOX_"


class ChildTimeout(Exception):
    """The child ran over its wall-clock budget and was killed."""


class ChildCrashed(Exception):
    """The child died (a limit, a signal) or answered nonsense."""


@dataclass
class SandboxConfig:
    token: str
    model_dir: Path = Path("/models")
    max_upload_bytes: int = 50 * 1024 * 1024
    max_predict_body_bytes: int = 16 * 1024 * 1024
    concurrency: int = 2
    queue_wait_seconds: float = 5.0
    verify_timeout_seconds: float = 30.0
    predict_timeout_seconds: float = 20.0
    memory_mb: int = 2048
    max_models: int = 200
    max_store_bytes: int = 2 * 1024 * 1024 * 1024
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

        token = env.get(_ENV + "TOKEN", "")
        cfg = cls(
            token=token,
            model_dir=Path(get("MODEL_DIR", "/models", str)),
            max_upload_bytes=get("MAX_UPLOAD_MB", 50, int) * 1024 * 1024,
            concurrency=get("CONCURRENCY", 2, int),
            verify_timeout_seconds=get("VERIFY_TIMEOUT_SECONDS", 30.0, float),
            predict_timeout_seconds=get("PREDICT_TIMEOUT_SECONDS", 20.0, float),
            memory_mb=get("MEMORY_MB", 2048, int),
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


def run_child(
    cfg: SandboxConfig,
    mode: str,
    model_path: Path,
    request: dict[str, Any] | None,
    timeout: float,
) -> dict[str, Any]:
    """Run one request in a fresh, limited child and return its JSON answer."""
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
        try:
            out, _ = proc.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill(proc)
            raise ChildTimeout from exc
        finally:
            if proc.poll() is None:  # pragma: no cover - defensive
                _kill(proc)
        if len(out) > 40 * 1024 * 1024:
            raise ChildCrashed
        try:
            line = out.decode("utf-8", "replace").strip().splitlines()[-1]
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

    def put(self, digest: str, data: bytes, info: dict[str, Any]) -> bool:
        """Store a verified model; False when the volume is full."""
        with self.lock:
            if self.has(digest):
                return True
            files = list(self.root.glob("*.onnx"))
            if len(files) >= self.max_models or sum(f.stat().st_size for f in files) + len(
                data
            ) > self.max_bytes:
                return False
            tmp = self.root / f".{digest}.tmp"
            tmp.write_bytes(data)
            (self.root / f"{digest}.json").write_text(json.dumps(info), "utf-8")
            os.replace(tmp, self.path(digest))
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
    app = FastAPI(
        title="mlflow ONNX sandbox",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.exception_handler(_Reply)
    async def _reply(_request: Request, exc: _Reply) -> JSONResponse:
        return exc.response

    def auth(request: Request) -> None:
        got = request.headers.get("authorization", "")
        scheme, _, value = got.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            value.strip().encode(), cfg.token.encode()
        ):
            raise _Reply(_err(401, "unauthorized", "missing or wrong token"))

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
        fd, name = tempfile.mkstemp(prefix="onnx-", suffix=".bin")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            try:
                res = run_child(cfg, "verify", Path(name), None, cfg.verify_timeout_seconds)
            except (ChildTimeout, ChildCrashed):
                res = {"ok": False, "code": "limits_exceeded", "detail": ""}
        finally:
            with contextlib.suppress(OSError):
                os.unlink(name)
        if res.get("ok"):
            return {"ok": True, "hash": digest, "size": len(data), **{
                k: res[k] for k in ("signature", "stats")
            }}
        return {
            "ok": False,
            "hash": digest,
            "size": len(data),
            "code": str(res.get("code", "rejected")),
            "reason": str(res.get("detail", ""))[:200],
        }

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"ok": True, "models": len(list(store.root.glob("*.onnx")))}

    @app.post("/verify", dependencies=[Depends(auth)])
    async def verify(request: Request) -> JSONResponse:
        data = await body_of(request, cfg.max_upload_bytes)
        if not data:
            return _err(400, "empty", "no file was sent")
        return JSONResponse(await run_in_threadpool(lambda: limited(lambda: verify_bytes(data))))

    @app.post("/load", dependencies=[Depends(auth)])
    async def load(request: Request) -> JSONResponse:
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

    @app.get("/models/{digest}", dependencies=[Depends(auth)])
    def model_info(digest: str) -> JSONResponse:
        if not _HASH.match(digest) or not store.has(digest):
            return _err(404, "model_not_found", "no such model")
        return JSONResponse({"ok": True, "hash": digest, **(store.signature(digest) or {})})

    @app.delete("/models/{digest}", dependencies=[Depends(auth)])
    def model_delete(digest: str) -> JSONResponse:
        if not _HASH.match(digest):
            return _err(404, "model_not_found", "no such model")
        return JSONResponse({"ok": True, "deleted": store.delete(digest)})

    @app.post("/predict", dependencies=[Depends(auth)])
    async def predict(request: Request) -> JSONResponse:
        raw = await body_of(request, cfg.max_predict_body_bytes)
        try:
            req = json.loads(raw)
            digest = req["hash"]
            if not isinstance(req, dict) or not isinstance(digest, str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return _err(400, "bad_request", "send JSON with a hash and rows or inputs")
        if not _HASH.match(digest) or not store.has(digest):
            return _err(404, "model_not_found", "no such model")
        body = {k: req[k] for k in ("rows", "inputs") if k in req}

        def work() -> JSONResponse:
            t0 = time.monotonic()
            try:
                res = limited(
                    lambda: run_child(
                        cfg, "predict", store.path(digest), body, cfg.predict_timeout_seconds
                    )
                )
            except ChildTimeout:
                return _err(504, "timeout", "the model took too long")
            except ChildCrashed:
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
            return _err(422, code, str(res.get("detail", ""))[:200])

        return await run_in_threadpool(work)

    return app
