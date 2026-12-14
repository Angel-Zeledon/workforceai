"""The API gateway's choice of where a prediction is computed.

``resolve(db, d)`` is called once per request (it reads the deployment's serving
settings) and returns a :class:`ServingTarget` that is safe to use from other threads
(shadow workers, load tests). In-process targets call the registry; dedicated ones call
the runtime over HTTP with the shared token. Everything else of a prediction (auth,
caps, logs, metrics, challengers, decision rule) stays in the gateway, so the REST
contract does not change with the backend.

Failure policy of a dedicated target:

- runtime unreachable (connection refused, DNS, 502/503, bad token): answer in-process
  when ``fallback_in_process`` is on (counted in ``fallbacks``), else 503
  ``serving_runtime_unavailable``;
- read timeout: 504 ``serving_runtime_timeout`` (no fallback: a slow model scored twice
  would only double the load);
- the runtime's own coded refusals (schema 422, quarantine 409) keep their codes.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.artifact_integrity.integrity import ArtifactIntegrityError, to_api_error

from pycaret_server.config import get_settings
from pycaret_server.db import Deployment
from pycaret_server.errors import ApiError
from pycaret_server.serving import get_registry, ignored_columns_of
from pycaret_server.serving_ops.launcher import runtime_token, runtime_url
from pycaret_server.serving_ops.models import DeploymentServing, ServingRuntime

_log = logging.getLogger("pycaret.serving_ops.gateway")

_client: httpx.Client | None = None
_client_lock = threading.Lock()

#: Gateway-wide counters (shown by the runtime health answer, read by tests).
stats: dict[str, int] = {"remote": 0, "fallbacks": 0, "remote_errors": 0}
_stats_lock = threading.Lock()


def _count(key: str) -> None:
    with _stats_lock:
        stats[key] = stats.get(key, 0) + 1


def http_client() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None:
            s = get_settings()
            _client = httpx.Client(
                timeout=httpx.Timeout(
                    s.serving_runtime_timeout_seconds,
                    connect=s.serving_runtime_connect_timeout_seconds,
                ),
                limits=httpx.Limits(max_connections=64, max_keepalive_connections=32),
                follow_redirects=False,
            )
        return _client


def reset_client() -> None:
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
        _client = None
    with _stats_lock:
        for k in stats:
            stats[k] = 0


def _wake(runtime_id: str | None) -> None:
    """Tell the fleet autoscaler a request found no pod (scale-to-zero runtimes). Never raises."""
    try:
        from pycaret_server.ops_fleet.autoscale import request_wake

        request_wake(runtime_id)
    except Exception:  # noqa: BLE001
        _log.debug("wake hook failed", exc_info=True)


class RuntimeUnavailable(Exception):
    """The runtime could not be reached (or refused the token)."""


@dataclass
class ServingTarget:
    """Where one deployment's predictions are computed right now."""

    mode: str  # in_process | dedicated
    url: str | None = None
    token: str | None = None
    fallback: bool = True
    batching: dict[str, Any] | None = None
    runtime_id: str | None = None
    runtime_name: str | None = None
    #: set when a dedicated target answered in-process because the runtime was down
    fell_back: bool = False
    _columns: dict[tuple[str, str], list[str] | None] = field(default_factory=dict)

    @property
    def dedicated(self) -> bool:
        return self.mode == "dedicated" and bool(self.url)

    # ------------------------------------------------------------- predict

    def predict(self, key: str, path: str, rows: list[dict]) -> tuple[list[dict], float, list[str]]:
        """``(predictions, latency_ms, ignored_columns)`` for ``rows`` on model ``key``."""
        if self.dedicated:
            try:
                return self._remote(key, path, rows)
            except RuntimeUnavailable as exc:
                _wake(self.runtime_id)
                if not self.fallback:
                    raise ApiError(
                        status.HTTP_503_SERVICE_UNAVAILABLE,
                        "serving_runtime_unavailable",
                        "the serving runtime of this deployment cannot be reached; try again shortly",
                        headers={"Retry-After": "5"},
                    ) from exc
                _log.warning("runtime %s unreachable, answering in-process: %s", self.runtime_name, exc)
                _count("fallbacks")
                self.fell_back = True
        reg = get_registry()
        try:
            preds, latency = reg.predict(key, path, rows)
        except ArtifactIntegrityError as exc:
            raise to_api_error(exc) from exc
        try:
            ignored = ignored_columns_of(reg.input_columns(key, path), rows)
        except Exception:  # noqa: BLE001 - information only
            ignored = []
        return preds, latency, ignored

    def input_columns(self, key: str, path: str) -> list[str] | None:
        """Columns the model expects (dedicated: asked once per model and cached)."""
        if not self.dedicated:
            return get_registry().input_columns(key, path)
        ck = (key, path)
        if ck in self._columns:
            return self._columns[ck]
        cols = _columns_cache_get(self.url or "", key, path)
        if cols is _MISSING:
            try:
                r = http_client().post(
                    f"{self.url}/v1/models/{_quote(key)}/load",
                    json={"path": path, "batching": self.batching or {}},
                    headers=self._headers(),
                )
            except httpx.HTTPError as exc:
                if not self.fallback:
                    raise ApiError(
                        status.HTTP_503_SERVICE_UNAVAILABLE,
                        "serving_runtime_unavailable",
                        "the serving runtime of this deployment cannot be reached; try again shortly",
                        headers={"Retry-After": "5"},
                    ) from exc
                return get_registry().input_columns(key, path)
            if r.status_code != 200:
                if self.fallback:
                    return get_registry().input_columns(key, path)
                raise ApiError(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "serving_runtime_unavailable",
                    "the serving runtime of this deployment cannot be reached; try again shortly",
                    headers={"Retry-After": "5"},
                )
            cols = (r.json() or {}).get("input_columns")
            _columns_cache_put(self.url or "", key, path, cols)
        self._columns[ck] = cols  # type: ignore[assignment]
        return cols  # type: ignore[return-value]

    # ------------------------------------------------------------- remote

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def _remote(self, key: str, path: str, rows: list[dict]) -> tuple[list[dict], float, list[str]]:
        body: dict[str, Any] = {"model": key, "path": path, "rows": rows}
        if self.batching is not None:
            body["batching"] = self.batching
        try:
            r = http_client().post(f"{self.url}/v1/predict", json=body, headers=self._headers())
        except httpx.ReadTimeout as exc:
            _count("remote_errors")
            raise ApiError(
                status.HTTP_504_GATEWAY_TIMEOUT,
                "serving_runtime_timeout",
                "the serving runtime did not answer in time",
            ) from exc
        except httpx.HTTPError as exc:
            _count("remote_errors")
            raise RuntimeUnavailable(f"{type(exc).__name__}: {exc}") from exc
        _count("remote")
        if r.status_code == 200:
            data = r.json()
            preds = data.get("predictions")
            if not isinstance(preds, list):
                raise RuntimeError("the serving runtime sent an answer without predictions")
            cols = data.get("input_columns")
            if isinstance(cols, list):
                _columns_cache_put(self.url or "", key, path, cols)
            ignored = data.get("ignored_columns")
            latency = float(data.get("latency_ms") or 0.0)
            # The registry's rolling window feeds the deployment's p50 / p95 either way.
            get_registry().note_latency(key, latency)
            return (
                preds,
                latency,
                [str(c) for c in ignored] if isinstance(ignored, list) else [],
            )
        if r.status_code in (401, 403, 502, 503):
            _count("remote_errors")
            raise RuntimeUnavailable(f"runtime answered {r.status_code}")
        try:
            err = (r.json() or {}).get("error") or {}
        except ValueError:
            err = {}
        code = str(err.get("code") or "prediction_failed")
        message = str(err.get("message") or f"runtime answered {r.status_code}")
        params = err.get("params") if isinstance(err.get("params"), dict) else {}
        if r.status_code == 422 and code.startswith("predict_"):
            from pycaret.core import errors as engine_errors

            # The runtime's coded schema error, re-raised as the engine's own type so the
            # gateway answers exactly as for an in-process model (422 + code + params).
            schema_error = engine_errors.PredictSchemaError
            raise schema_error(message, code=code, **params)
        if r.status_code == 409:
            raise ApiError(status.HTTP_409_CONFLICT, code, message)
        raise RuntimeError(message)


_MISSING = object()
_columns_cache: dict[tuple[str, str, str], Any] = {}
_columns_lock = threading.Lock()


def _columns_cache_get(url: str, key: str, path: str) -> Any:
    with _columns_lock:
        return _columns_cache.get((url, key, path), _MISSING)


def _columns_cache_put(url: str, key: str, path: str, cols: Any) -> None:
    with _columns_lock:
        if len(_columns_cache) > 2000:
            _columns_cache.clear()
        _columns_cache[(url, key, path)] = cols


def _quote(key: str) -> str:
    from urllib.parse import quote

    return quote(key, safe="")


IN_PROCESS = ServingTarget(mode="in_process")


def serving_config(db: Session, deployment_id: str) -> DeploymentServing | None:
    return db.scalar(
        select(DeploymentServing).where(DeploymentServing.deployment_id == deployment_id)
    )


def resolve(db: Session, d: Deployment) -> ServingTarget:
    """The target that answers ``d`` now (never raises for an in-process deployment)."""
    cfg = serving_config(db, d.id)
    if cfg is None or cfg.mode != "dedicated" or not cfg.runtime_id:
        return ServingTarget(mode="in_process")
    rt = db.get(ServingRuntime, cfg.runtime_id)
    batching = {
        "enabled": bool(cfg.batching_enabled),
        "max_rows": int(cfg.batch_max_rows),
        "window_ms": int(cfg.batch_window_ms),
    }
    token = runtime_token()
    url = (
        runtime_url(rt.id, rt.name, start=True, max_models=rt.max_models)
        if rt is not None
        else None
    )
    if rt is None or not url or not token:
        if cfg.fallback_in_process:
            return ServingTarget(mode="in_process", fell_back=True)
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "serving_runtime_not_configured",
            "this deployment is set to a dedicated serving runtime that is not configured on this server",
        )
    return ServingTarget(
        mode="dedicated",
        url=url,
        token=token,
        fallback=bool(cfg.fallback_in_process),
        batching=batching,
        runtime_id=rt.id,
        runtime_name=rt.name,
    )


def safe_resolve(db: Session, d: Deployment) -> ServingTarget:
    """``resolve`` for best-effort paths (shadow copies): in-process on any failure."""
    try:
        return resolve(db, d)
    except Exception:  # noqa: BLE001
        return ServingTarget(mode="in_process")


def _probe_vllm(rt: ServingRuntime) -> dict[str, Any]:
    """A vLLM runtime answers ``/health`` with 200 once the weights are loaded (no token, no models list)."""
    url = runtime_url(rt.id, rt.name)
    if not url:
        return {"status": "unknown", "ready": False, "models_loaded": None, "detail": "the runtime URL is not configured"}
    base = url.rsplit(":", 1)[0] + ":8000" if url.count(":") >= 2 else url
    try:
        r = http_client().get(f"{base}/health", timeout=3.0)
    except httpx.HTTPError as exc:
        return {"status": "unreachable", "ready": False, "models_loaded": None, "detail": type(exc).__name__}
    ready = r.status_code == 200
    return {"status": "ready" if ready else "starting", "ready": ready, "models_loaded": 1 if ready else 0, "detail": None}


def probe(rt: ServingRuntime) -> dict[str, Any]:
    """Live readiness of a runtime: ``{status, ready, models_loaded, detail}``."""
    from pycaret_server.serving_ops.launcher import get_launcher, launcher_kind

    if getattr(rt, "engine", "standard") == "vllm":
        return _probe_vllm(rt)
    if launcher_kind() == "process" and get_launcher().status(rt.id) != "running":
        return {"status": "stopped", "ready": False, "models_loaded": None, "detail": None}
    url = runtime_url(rt.id, rt.name)
    if not url or not runtime_token():
        return {
            "status": "unknown",
            "ready": False,
            "models_loaded": None,
            "detail": "dedicated serving is not configured on this server",
        }
    try:
        r = http_client().get(f"{url}/readyz", timeout=3.0)
    except httpx.HTTPError as exc:
        return {
            "status": "unreachable",
            "ready": False,
            "models_loaded": None,
            "detail": type(exc).__name__,
        }
    try:
        data = r.json()
    except ValueError:
        data = {}
    ready = r.status_code == 200 and bool(data.get("ready"))
    errors = data.get("errors") if isinstance(data.get("errors"), dict) else {}
    detail = None
    if errors:
        first = next(iter(errors.items()))
        detail = f"{first[0]}: {first[1]}"[:300]
    return {
        "status": "ready" if ready else "starting",
        "ready": ready,
        "models_loaded": data.get("models_loaded"),
        "detail": detail,
    }
