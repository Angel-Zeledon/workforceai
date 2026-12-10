"""``PyCaretHook``: builds the API client from an Airflow connection (type ``pycaret``).

Connection: Host = control plane URL (``https://pycaret.example.com``), Password = bearer
token (API key or session token), Extra (JSON) = ``{"api_prefix": "/api/v1"}`` (optional).
"""

from __future__ import annotations

import json
from typing import Any

from airflow_provider_mymlflow.client import PyCaretApi

try:  # Airflow is optional at import time (tests, packaging).
    from airflow.hooks.base import BaseHook
except ImportError:  # pragma: no cover - exercised when Airflow is absent

    class BaseHook:  # type: ignore[no-redef]
        @classmethod
        def get_connection(cls, conn_id: str) -> Any:
            raise RuntimeError("Apache Airflow is not installed; pass base_url= and token= to the hook")


class PyCaretHook(BaseHook):
    conn_name_attr = "pycaret_conn_id"
    default_conn_name = "pycaret_default"
    conn_type = "pycaret"
    hook_name = "PyCaret"

    def __init__(
        self,
        pycaret_conn_id: str = default_conn_name,
        *,
        base_url: str | None = None,
        token: str | None = None,
        transport: Any = None,
    ) -> None:
        super().__init__()
        self.pycaret_conn_id = pycaret_conn_id
        self._base_url = base_url
        self._token = token
        self._transport = transport
        self._api: PyCaretApi | None = None

    @classmethod
    def get_ui_field_behaviour(cls) -> dict[str, Any]:
        return {
            "hidden_fields": ["schema", "port", "login"],
            "relabeling": {"host": "Control plane URL", "password": "Token"},
        }

    def get_conn(self) -> PyCaretApi:
        if self._api is None:
            url, token, prefix = self._base_url, self._token, "/api/v1"
            if not (url and token):
                conn = self.get_connection(self.pycaret_conn_id)
                url = url or conn.host
                token = token or conn.password
                extra = conn.extra_dejson if hasattr(conn, "extra_dejson") else json.loads(conn.extra or "{}")
                prefix = extra.get("api_prefix", prefix)
            if not url or not token:
                raise ValueError("the pycaret connection needs a Host (URL) and a Password (token)")
            self._api = PyCaretApi(url, token, api_prefix=prefix, transport=self._transport)
        return self._api

    def test_connection(self) -> tuple[bool, str]:
        try:
            self.get_conn()._json("GET", "/auth/me")
            return True, "Connection successful"
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
