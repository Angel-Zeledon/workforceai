"""mymlflow SDK for JupyterLite (Pyodide): no dependencies, browser fetch only.

    import mlflow_es_lite as mlf
    c = await mlf.connect(api_key="pck_...", base_url="https://app.example.com", workspace_id="...")
    df = await c.datasets.to_dataframe(dataset_id)
    run = await c.tracking.start_run(project_id, "demo")
    await c.tracking.log_metric(run["id"], "auc", 0.93)

Limits: a browser notebook can only reach origins its Content-Security-Policy allows. The platform
sets ``NOTEBOOK_API_ORIGIN`` for that; without it requests fail with :class:`BlockedByBrowserError`.
No pycaret engine here: heavy training belongs on a notebook server or a compute agent.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = ["BlockedByBrowserError", "Client", "LiteError", "connect"]
__version__ = "0.1.0"

API_PREFIX = "/api/v1"


class LiteError(Exception):
    """The API answered with an error."""

    def __init__(self, status: int, detail: Any) -> None:
        self.status = status
        self.detail = detail
        super().__init__(f"HTTP {status}: {detail}")


class BlockedByBrowserError(LiteError):
    """The request never left the browser (CSP ``connect-src`` or CORS)."""

    def __init__(self, origin: str, cause: str = "") -> None:
        self.origin = origin
        Exception.__init__(
            self,
            f"the browser blocked the request to {origin}: this notebook origin does not allow it "
            "(Content-Security-Policy connect-src or CORS). Ask the administrator to set "
            f"NOTEBOOK_API_ORIGIN={origin} on the notebooks origin and allow it in the API CORS list."
            + (f" ({cause})" if cause else ""),
        )
        self.status = 0
        self.detail = cause


async def _pyfetch(url: str, **kw: Any) -> Any:  # pragma: no cover - needs Pyodide
    try:
        from pyodide.http import pyfetch
    except ImportError as exc:
        raise LiteError(0, "mlflow_es_lite needs Pyodide (JupyterLite); use mlflow_es elsewhere") from exc
    return await pyfetch(url, **kw)


class _Part:
    def __init__(self, c: Client) -> None:
        self._c = c


class Datasets(_Part):
    async def list(self) -> list[dict[str, Any]]:
        return await self._c.request("GET", f"/workspaces/{self._c.workspace()}/data-sources")

    async def csv(self, dataset_id: str, max_bytes: int | None = None) -> str:
        """The dataset (or its first rows) as CSV text (capped by the server)."""
        q = f"?max_bytes={int(max_bytes)}" if max_bytes else ""
        return await self._c.request("GET", f"/data-sources/{dataset_id}/notebook-sample{q}", text=True)

    async def to_dataframe(self, dataset_id: str, max_bytes: int | None = None) -> Any:
        import io

        import pandas as pd  # shipped with Pyodide, imported lazily

        return pd.read_csv(io.StringIO(await self.csv(dataset_id, max_bytes)))


class Tracking(_Part):
    async def start_experiment(self, project_id: str, name: str) -> dict[str, Any]:
        return await self._c.request("POST", "/tracking/experiments", {"project_id": project_id, "name": name})

    async def start_run(self, experiment_id: str, name: str | None = None) -> dict[str, Any]:
        return await self._c.request("POST", "/tracking/runs", {"experiment_id": experiment_id, "name": name})

    async def log_metric(self, run_id: str, key: str, value: float, step: int = 0) -> dict[str, Any]:
        return await self.log_metrics(run_id, [{"key": key, "value": float(value), "step": step}])

    async def log_metrics(self, run_id: str, metrics: list[dict[str, Any]]) -> dict[str, Any]:
        return await self._c.request("POST", f"/tracking/runs/{run_id}/metrics", {"metrics": metrics})

    async def log_params(self, run_id: str, params: dict[str, Any]) -> dict[str, Any]:
        return await self._c.request("POST", f"/tracking/runs/{run_id}/params", {"params": params})

    async def finish(self, run_id: str, status: str = "succeeded") -> dict[str, Any]:
        return await self._c.request("POST", f"/tracking/runs/{run_id}/finish", {"status": status})


class Client:
    def __init__(self, api_key: str, base_url: str, workspace_id: str | None = None, fetch: Any = None) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.workspace_id = workspace_id
        self._fetch = fetch or _pyfetch
        self.datasets = Datasets(self)
        self.tracking = Tracking(self)

    def workspace(self) -> str:
        if not self.workspace_id:
            raise LiteError(0, "no workspace_id: pass it to connect()")
        return self.workspace_id

    async def request(self, method: str, path: str, body: Any = None, text: bool = False) -> Any:
        url = f"{self.base_url}{API_PREFIX}{path}"
        headers = {"X-API-Key": self.api_key, "Accept": "application/json"}
        kw: dict[str, Any] = {"method": method, "headers": headers}
        if body is not None:
            headers["Content-Type"] = "application/json"
            kw["body"] = json.dumps(body)
        try:
            resp = await self._fetch(url, **kw)
        except LiteError:
            raise
        except Exception as exc:  # pyfetch raises OSError / JsException when the browser blocks it
            raise BlockedByBrowserError(self.base_url, str(exc)) from exc
        if resp.status >= 400:
            try:
                detail = (await resp.json()).get("detail")
            except Exception:  # noqa: BLE001
                detail = await resp.string()
            raise LiteError(resp.status, detail)
        if text:
            return await resp.string()
        return await resp.json()


def _stored() -> dict[str, str]:
    try:
        import os

        with open(os.path.expanduser("~/.config/mymlflow/credentials.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        return {k: v for k, v in d.items() if isinstance(v, str)}
    except Exception:  # noqa: BLE001
        return {}


def connect(
    api_key: str | None = None,
    base_url: str | None = None,
    workspace_id: str | None = None,
    *,
    fetch: Any = None,
) -> Client:
    """Create a client. Without arguments, uses ``~/.config/mymlflow/credentials.json`` if present."""
    s = _stored()
    key = api_key or s.get("api_key")
    url = base_url or s.get("url")
    if not key or not url:
        raise LiteError(0, "api_key and base_url are required (a key from POST /workspaces/{id}/notebook-lite-key)")
    return Client(key, url, workspace_id or s.get("workspace_id"), fetch)
