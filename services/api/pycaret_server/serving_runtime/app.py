"""The standalone serving runtime: an HTTP process that only serves predictions.

Routes (port 8040 by default):

- ``GET  /healthz``                       liveness (no token)
- ``GET  /readyz``                        200 once every expected model is loaded, else 503 (no token)
- ``GET  /metrics``                       Prometheus text (token unless ``metrics_open``)
- ``GET  /v1/models``                     loaded models and their input columns
- ``POST /v1/predict``                    gateway call ``{"model", "path"?, "rows", "batching"?}``
- ``POST /v1/models/{key}/predict``       direct call ``{"rows"}`` (logged to the monitoring store)
- ``POST /v1/models/{key}/load``          ``{"path", "batching"?}`` load or swap a model
- ``DELETE /v1/models/{key}``             unload

Every answer to a prediction is ``{"predictions", "latency_ms", "ignored_columns",
"input_columns", "model"}``; failures are ``{"error": {"code", "message", "params"}}``
with the same codes as the API (``predict_missing_columns`` ...).
"""

from __future__ import annotations

import hmac
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from pycaret_server.serving_runtime.logsink import LogRecord, LogSink
from pycaret_server.serving_runtime.metrics import Metrics, runtime_metrics
from pycaret_server.serving_runtime.models import Batching, ModelStore, ModelUnknown

_log = logging.getLogger("pycaret.serving_runtime")

#: Rows one request may carry (the gateway's own caps are smaller).
MAX_ROWS = 100_000


@dataclass
class RuntimeState:
    """Everything one runtime process holds."""

    token: str | None
    metrics_open: bool = False
    max_models: int = 20
    log_sink: LogSink | None = None
    metrics: Metrics = field(default_factory=runtime_metrics)
    store: ModelStore = field(init=False)
    name: str = "runtime"
    _inflight: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        m = self.metrics
        self.store = ModelStore(
            self.max_models,
            on_change=lambda n: m.set("mymlflow_serving_models_loaded", n),
            on_batch=lambda key, n: m.observe("mymlflow_serving_batch_rows", n, {"model": key}),
            on_load=lambda key, ok: m.inc(
                "mymlflow_serving_model_loads_total",
                {"model": key, "status": "ok" if ok else "error"},
            ),
        )
        if self.log_sink is not None:
            self.log_sink._on_drop = lambda: m.inc("mymlflow_serving_log_dropped_total")

    def inflight(self, delta: int) -> None:
        with self._lock:
            self._inflight += delta
            self.metrics.set("mymlflow_serving_inflight_requests", self._inflight)


def _error(status: int, code: str, message: str, **params: Any) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "params": params}}, status_code=status
    )


def _authorised(state: RuntimeState, request: Request) -> bool:
    if not state.token:
        return False
    raw = request.headers.get("authorization", "")
    sent = raw[7:] if raw.lower().startswith("bearer ") else ""
    return bool(sent) and hmac.compare_digest(sent.encode(), state.token.encode())


def _rows_of(body: Any) -> list[dict] | None:
    if not isinstance(body, dict):
        return None
    rows = body.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) > MAX_ROWS:
        return None
    if not all(isinstance(r, dict) for r in rows):
        return None
    return rows


def _score(
    state: RuntimeState,
    key: str,
    rows: list[dict],
    *,
    path: str | None,
    batching: Batching | None,
    log: bool,
    source: str | None = None,
) -> JSONResponse:
    from pycaret_server.serving import ignored_columns_of

    m = state.metrics
    labels = {"model": key}
    state.inflight(+1)
    t0 = time.perf_counter()
    entry = None
    try:
        try:
            entry = state.store.get(key, path, batching=batching)
        except ModelUnknown:
            m.inc("mymlflow_serving_errors_total", {"model": key, "code": "model_unknown"})
            m.inc("mymlflow_serving_requests_total", {"model": key, "status": "error"})
            return _error(404, "model_unknown", f"this runtime holds no model {key!r}", model=key)
        except Exception as exc:  # noqa: BLE001 - a model that cannot be read
            m.inc("mymlflow_serving_errors_total", {"model": key, "code": "model_load_failed"})
            m.inc("mymlflow_serving_requests_total", {"model": key, "status": "error"})
            _log.warning("loading %s failed", key, exc_info=True)
            code = getattr(exc, "code", None)
            if isinstance(code, str) and code and getattr(exc, "status_code", 0) == 409:
                return _error(409, code, str(getattr(exc, "detail", exc)))
            return _error(500, "model_load_failed", f"{type(exc).__name__}: {exc}"[:500])
        try:
            preds = state.store.predict(entry, rows)
        except Exception as exc:  # noqa: BLE001 - coded answer below
            elapsed = (time.perf_counter() - t0) * 1000
            code = getattr(exc, "code", None)
            params = getattr(exc, "params", None)
            schema = isinstance(code, str) and code.startswith("predict_")
            code = code if schema else "prediction_failed"
            m.inc("mymlflow_serving_errors_total", {"model": key, "code": code})
            m.inc("mymlflow_serving_requests_total", {"model": key, "status": "error"})
            m.observe("mymlflow_serving_request_duration_seconds", elapsed / 1000, labels)
            if log and entry.deployment_id and state.log_sink is not None:
                state.log_sink.submit(
                    LogRecord(
                        deployment_id=entry.deployment_id,
                        workspace_id=entry.workspace_id or "",
                        request_id=str(uuid.uuid4()),
                        n_rows=len(rows),
                        latency_ms=None,
                        status="error",
                        error=f"{type(exc).__name__}: {exc}",
                        rows=rows,
                        predictions=None,
                        source=source,
                    )
                )
            if schema:
                safe = {k: v for k, v in (params or {}).items() if isinstance(v, str | int | float | list)}
                return _error(422, code, str(exc), **safe)
            return _error(500, code, f"{type(exc).__name__}: {exc}"[:500])
        elapsed = (time.perf_counter() - t0) * 1000
        m.inc("mymlflow_serving_requests_total", {"model": key, "status": "ok"})
        m.inc("mymlflow_serving_rows_total", labels, len(rows))
        m.observe("mymlflow_serving_request_duration_seconds", elapsed / 1000, labels)
        request_id = str(uuid.uuid4())
        if log and entry.deployment_id and state.log_sink is not None:
            state.log_sink.submit(
                LogRecord(
                    deployment_id=entry.deployment_id,
                    workspace_id=entry.workspace_id or "",
                    request_id=request_id,
                    n_rows=len(rows),
                    latency_ms=elapsed,
                    status="ok",
                    error=None,
                    rows=rows,
                    predictions=preds,
                    source=source,
                )
            )
        return JSONResponse(
            {
                "model": key,
                "request_id": request_id,
                "predictions": preds,
                "latency_ms": elapsed,
                "ignored_columns": ignored_columns_of(entry.columns, rows),
                "input_columns": entry.columns,
            }
        )
    finally:
        state.inflight(-1)


def create_runtime_app(state: RuntimeState) -> FastAPI:
    app = FastAPI(title="mymlflow serving runtime", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.runtime = state

    def denied() -> JSONResponse:
        return _error(401, "serving_runtime_unauthorized", "missing or wrong runtime token")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "name": state.name}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        ready = state.store.ready()
        body = {
            "ready": ready,
            "name": state.name,
            "models_loaded": len(state.store),
            "models_expected": len(state.store.expected),
            "errors": dict(state.store.load_errors),
        }
        return JSONResponse(body, status_code=200 if ready else 503)

    @app.get("/metrics")
    def metrics(request: Request) -> PlainTextResponse:
        if not state.metrics_open and not _authorised(state, request):
            return PlainTextResponse("unauthorized\n", status_code=401)
        return PlainTextResponse(
            state.metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
        )

    @app.get("/v1/models")
    def models(request: Request) -> JSONResponse:
        if not _authorised(state, request):
            return denied()
        return JSONResponse({"models": state.store.snapshot(), "max_models": state.store.max_models})

    @app.post("/v1/predict")
    async def predict(request: Request) -> JSONResponse:
        if not _authorised(state, request):
            return denied()
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
        rows = _rows_of(body)
        key = body.get("model") if isinstance(body, dict) else None
        if rows is None or not isinstance(key, str) or not key:
            return _error(400, "runtime_bad_request", "send {model, rows: [objects]}")
        path = body.get("path")
        batching = Batching.from_dict(body.get("batching")) if "batching" in body else None
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(
            _score,
            state,
            key,
            rows,
            path=path if isinstance(path, str) and path else None,
            batching=batching,
            log=False,
        )

    @app.post("/v1/models/{key}/predict")
    async def predict_direct(key: str, request: Request) -> JSONResponse:
        if not _authorised(state, request):
            return denied()
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
        rows = _rows_of(body)
        if rows is None:
            return _error(400, "runtime_bad_request", "send {rows: [objects]}")
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(
            _score, state, key, rows, path=None, batching=None, log=True, source="runtime"
        )

    @app.post("/v1/models/{key}/load")
    async def load(key: str, request: Request) -> JSONResponse:
        if not _authorised(state, request):
            return denied()
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
        path = body.get("path") if isinstance(body, dict) else None
        if not isinstance(path, str) or not path:
            return _error(400, "runtime_bad_request", "send {path}")
        from starlette.concurrency import run_in_threadpool

        def _do() -> JSONResponse:
            try:
                e = state.store.get(
                    key,
                    path,
                    batching=Batching.from_dict(body.get("batching")),
                    deployment_id=body.get("deployment_id"),
                    workspace_id=body.get("workspace_id"),
                    flavor=body.get("flavor"),
                )
            except Exception as exc:  # noqa: BLE001
                return _error(500, "model_load_failed", f"{type(exc).__name__}: {exc}"[:500])
            return JSONResponse({"model": key, "loaded": True, "input_columns": e.columns})

        return await run_in_threadpool(_do)

    @app.delete("/v1/models/{key}")
    def unload(key: str, request: Request) -> JSONResponse:
        if not _authorised(state, request):
            return denied()
        return JSONResponse({"model": key, "unloaded": state.store.unload(key)})

    return app
