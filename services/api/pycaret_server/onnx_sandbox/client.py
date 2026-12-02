"""What the API uses to reach the ONNX sandbox.

Every user-supplied ONNX file goes through here: ``verify`` (check only), ``load``
(check and keep by content hash), ``predict`` (run a kept model). Failures are coded
:class:`ApiError` s with English and Spanish strings (see the web error catalogue).

Timeouts are explicit. ``verify`` / ``load`` retry once on a connection failure (they
are idempotent); ``predict`` never retries (the caller decides, a model may be slow
or hostile). With ``onnx_sandbox_url`` empty the feature is off and every call
raises ``onnx_sandbox_off``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

import httpx

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

__all__ = [
    "Loaded",
    "OnnxSandboxClient",
    "PredictOutput",
    "Verdict",
    "get_client",
    "sandbox_enabled",
]


@dataclass(frozen=True)
class Verdict:
    ok: bool
    hash: str
    size: int = 0
    code: str = ""
    reason: str = ""
    signature: dict[str, Any] | None = None
    stats: dict[str, Any] | None = None
    #: only set by ``load``
    stored: bool = False

    @property
    def op(self) -> str:
        """The refused operator's name (``op_not_allowed`` only)."""
        return self.reason if self.code == "op_not_allowed" else ""

    def raise_if_rejected(self) -> Verdict:
        if not self.ok:
            raise _REJECTIONS.get(self.code, _REJECTIONS["_other"])(self)
        return self


Loaded = Verdict


@dataclass(frozen=True)
class PredictOutput:
    outputs: list[dict[str, Any]] = field(default_factory=list)
    elapsed_ms: int = 0

    def get(self, name: str | None = None) -> dict[str, Any]:
        for out in self.outputs:
            if name is None or out["name"] == name:
                return out
        raise KeyError(name)


# One literal ``ApiError`` per refusal so the error catalogue test sees every code.
_REJECTIONS: dict[str, Any] = {
    "not_onnx": lambda v: ApiError(422, "onnx_not_a_model", "The file is not a valid ONNX model."),
    "empty_graph": lambda v: ApiError(422, "onnx_empty_graph", "The ONNX model has no nodes."),
    "external_data": lambda v: ApiError(
        422,
        "onnx_external_data",
        "The model reads data from other files. Save it with all weights inside the file.",
    ),
    "functions": lambda v: ApiError(
        422, "onnx_functions", "Models with local functions are not accepted."
    ),
    "custom_domain": lambda v: ApiError(
        422, "onnx_custom_domain", "Operators from custom domains are not accepted."
    ),
    "too_many_nodes": lambda v: ApiError(
        422, "onnx_too_many_nodes", "The model has too many nodes."
    ),
    "op_not_allowed": lambda v: ApiError(
        422, "onnx_op_not_allowed", f"The operator {v.op} is not supported.", op=v.op
    ),
    "subgraph": lambda v: ApiError(
        422, "onnx_subgraph", "Models with nested graphs (loops, branches) are not accepted."
    ),
    "tensor_too_large": lambda v: ApiError(
        422, "onnx_tensor_too_large", "The model stores too many values."
    ),
    "dim_too_large": lambda v: ApiError(
        422, "onnx_dim_too_large", "A declared input or output dimension is too large."
    ),
    "dynamic_shape": lambda v: ApiError(
        422,
        "onnx_dynamic_shape",
        "Every input dimension except the number of rows must have a fixed size.",
    ),
    "input_type": lambda v: ApiError(
        422, "onnx_input_type", "Only plain tensor inputs are supported."
    ),
    "load_failed": lambda v: ApiError(
        422, "onnx_load_failed", "The model could not be loaded. Check that it is a valid model."
    ),
    "limits_exceeded": lambda v: ApiError(
        422, "onnx_limits_exceeded", "The model needs more time or memory than allowed."
    ),
    "out_of_memory": lambda v: ApiError(
        422, "onnx_limits_exceeded", "The model needs more time or memory than allowed."
    ),
    "_other": lambda v: ApiError(422, "onnx_load_failed", "The model could not be accepted."),
}


def _unavailable() -> ApiError:
    return ApiError(
        503,
        "onnx_sandbox_unavailable",
        "The model checker is not reachable right now. Try again in a few minutes.",
    )


def _off() -> ApiError:
    return ApiError(
        503, "onnx_sandbox_off", "Bringing your own ONNX models is not enabled on this server."
    )


def _predict_error(status: int, code: str, reason: str) -> ApiError:
    if code == "model_not_found":
        return ApiError(404, "onnx_model_not_loaded", "That model is not loaded. Upload it again.")
    if code in ("bad_input", "too_many_rows", "bad_request"):
        return ApiError(
            422, "onnx_bad_input", f"The input does not fit the model: {reason}", reason=reason
        )
    if code in ("limits_exceeded", "out_of_memory", "output_too_large"):
        return ApiError(
            422, "onnx_limits_exceeded", "The model needs more time or memory than allowed."
        )
    if code == "timeout" or status == 504:
        return ApiError(504, "onnx_sandbox_timeout", "The model took too long to answer.")
    if code == "busy":
        return ApiError(503, "onnx_sandbox_busy", "The model checker is busy. Try again shortly.")
    if code == "unauthorized" or status in (401, 403):
        return ApiError(
            502,
            "onnx_sandbox_misconfigured",
            "The model checker refused this server's credentials. Tell the operator.",
        )
    if code == "too_large" or status == 413:
        return ApiError(413, "onnx_file_too_large", "That file is too large.")
    if code == "store_full":
        return ApiError(
            507, "onnx_store_full", "The model store is full. Delete a model and try again."
        )
    if status == 422:
        return ApiError(422, "onnx_model_failed", "The model failed while running.")
    return _unavailable()


class OnnxSandboxClient:
    """Thin client; pass ``http`` (any ``httpx.Client``, e.g. a Starlette ``TestClient``) in tests."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        verify_timeout: float = 60.0,
        predict_timeout: float = 30.0,
        http: httpx.Client | None = None,
    ) -> None:
        self.verify_timeout = verify_timeout
        self.predict_timeout = predict_timeout
        self._headers = {"Authorization": f"Bearer {token}"}
        self._http = http or httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(verify_timeout, connect=3.0),
            limits=httpx.Limits(max_connections=8),
        )

    # ----------------------------------------------------------------- plumbing
    def _send(
        self, method: str, path: str, *, timeout: float, retries: int = 0, **kwargs: Any
    ) -> httpx.Response:
        attempt = 0
        while True:
            try:
                return self._http.request(
                    method,
                    path,
                    headers=self._headers,
                    timeout=httpx.Timeout(timeout, connect=3.0),
                    **kwargs,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                attempt += 1
                if attempt > retries:
                    raise _unavailable() from exc
            except httpx.TimeoutException as exc:
                raise ApiError(
                    504, "onnx_sandbox_timeout", "The model took too long to answer."
                ) from exc
            except httpx.HTTPError as exc:
                raise _unavailable() from exc

    @staticmethod
    def _json(resp: httpx.Response) -> dict[str, Any]:
        try:
            body = resp.json()
        except ValueError as exc:
            raise _unavailable() from exc
        if not isinstance(body, dict):
            raise _unavailable()
        return body

    def _verdict(self, resp: httpx.Response) -> Verdict:
        body = self._json(resp)
        if resp.status_code == 200 and "ok" in body and "hash" in body:
            return Verdict(
                ok=bool(body["ok"]),
                hash=str(body["hash"]),
                size=int(body.get("size", 0)),
                code=str(body.get("code", "")),
                reason=str(body.get("reason", "")),
                signature=body.get("signature"),
                stats=body.get("stats"),
                stored=bool(body.get("stored", False)),
            )
        raise _predict_error(resp.status_code, str(body.get("code", "")), str(body.get("reason", "")))

    # --------------------------------------------------------------------- calls
    def verify(self, data: bytes) -> Verdict:
        """Static + load checks; nothing is kept. A refusal is a ``Verdict`` with ``ok=False``."""
        resp = self._send(
            "POST", "/verify", content=data, timeout=self.verify_timeout, retries=1
        )
        return self._verdict(resp)

    def load(self, data: bytes) -> Loaded:
        """Verify and keep by content hash. Raises the coded error when the file is refused."""
        resp = self._send("POST", "/load", content=data, timeout=self.verify_timeout, retries=1)
        return self._verdict(resp).raise_if_rejected()

    def predict(
        self,
        model_hash: str,
        *,
        rows: list[Any] | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> PredictOutput:
        """Run a kept model. ``rows`` for a single-input model, else ``inputs`` by name. No retries."""
        body: dict[str, Any] = {"hash": model_hash}
        if inputs is not None:
            body["inputs"] = inputs
        if rows is not None:
            body["rows"] = rows
        resp = self._send("POST", "/predict", json=body, timeout=self.predict_timeout + 5)
        data = self._json(resp)
        if resp.status_code == 200 and data.get("ok"):
            return PredictOutput(list(data.get("outputs", [])), int(data.get("elapsed_ms", 0)))
        raise _predict_error(resp.status_code, str(data.get("code", "")), str(data.get("reason", "")))

    def signature(self, model_hash: str) -> dict[str, Any]:
        resp = self._send("GET", f"/models/{model_hash}", timeout=10.0, retries=1)
        data = self._json(resp)
        if resp.status_code == 200 and data.get("ok"):
            return dict(data.get("signature") or {})
        raise _predict_error(resp.status_code, str(data.get("code", "")), str(data.get("reason", "")))

    def delete(self, model_hash: str) -> bool:
        resp = self._send("DELETE", f"/models/{model_hash}", timeout=10.0, retries=1)
        data = self._json(resp)
        if resp.status_code == 200 and data.get("ok"):
            return bool(data.get("deleted"))
        raise _predict_error(resp.status_code, str(data.get("code", "")), str(data.get("reason", "")))

    def healthy(self) -> bool:
        try:
            return self._http.get("/healthz", timeout=3.0).status_code == 200
        except httpx.HTTPError:
            return False


# ------------------------------------------------------------------- settings
_lock = threading.Lock()
_cached: tuple[tuple[str, str], OnnxSandboxClient] | None = None


def sandbox_enabled() -> bool:
    return bool(get_settings().onnx_sandbox_url.strip())


def get_client() -> OnnxSandboxClient:
    """The shared client for the configured sandbox; raises ``onnx_sandbox_off`` when unset."""
    global _cached
    s = get_settings()
    url = s.onnx_sandbox_url.strip()
    if not url:
        raise _off()
    token = s.onnx_sandbox_token.get_secret_value() if s.onnx_sandbox_token else ""
    if not token:
        raise ApiError(
            502,
            "onnx_sandbox_misconfigured",
            "The model checker refused this server's credentials. Tell the operator.",
        )
    with _lock:
        if _cached is None or _cached[0] != (url, token):
            _cached = (
                (url, token),
                OnnxSandboxClient(
                    url,
                    token,
                    verify_timeout=s.onnx_sandbox_verify_timeout_seconds,
                    predict_timeout=s.onnx_sandbox_predict_timeout_seconds,
                ),
            )
        return _cached[1]
