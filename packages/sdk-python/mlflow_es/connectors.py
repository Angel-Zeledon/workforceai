"""Connectors from a notebook: connect to any source, browse it, preview it and import it.

The same driver registry the web app uses answers every call, so a connection created here
shows up in the gallery and the reverse. Credentials are stored as a workspace secret and
never come back in a response.

    ws = client.workspaces.list()[0].id
    secret = client.connectors.create_secret(ws, name="mongo-pw", value="...")
    conn = client.connectors.create(
        ws, name="orders-db", kind="mongodb", secret_id=secret["id"],
        config={"host": "db.example.com", "database": "shop"},
    )
    client.connectors.test(ws, conn["id"])            # {"ok": True, ...}
    client.connectors.tables(ws, conn["id"])          # ["customers", "orders"]
    client.connectors.describe(ws, conn["id"], "orders")
    df = client.connectors.read(ws, conn["id"], table="orders", limit=1000)
    ds = client.connectors.import_table(ws, conn["id"], table="orders",
                                        options={"incremental_key": "updated_at"})
"""

from __future__ import annotations

from typing import Any

from mlflow_es.models import Dataset
from mlflow_es.resources import _Resource


class Connectors(_Resource):
    """Connections to databases, NoSQL stores, cloud services, spreadsheets and APIs."""

    # ------------------------------------------------------------ catalogue

    def catalog(self) -> dict[str, Any]:
        """Every source: group, form fields, capabilities, licence, whether its client is installed."""
        return self._http.json("GET", "/connectors/catalog")

    def kinds(self, group: str | None = None) -> list[str]:
        """Kind names of the sources (optionally one gallery group, e.g. ``"nosql"``)."""
        rows = self.catalog().get("connectors", [])
        return sorted(
            r["kind"]
            for r in rows
            if r.get("registered") and (group is None or group == r.get("group") or group in r.get("also_in", []))
        )

    # ----------------------------------------------------------- connections

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        body = self._http.json("GET", f"/workspaces/{workspace_id}/connections")
        return body if isinstance(body, list) else []

    def create_secret(
        self, workspace_id: str, *, name: str, value: str, kind: str = "db_password"
    ) -> dict[str, Any]:
        """Store a credential (password, token, key JSON). The value is never returned."""
        return self._http.json(
            "POST",
            f"/workspaces/{workspace_id}/secrets",
            json={"name": name, "value": value, "kind": kind},
        )

    def create(
        self,
        workspace_id: str,
        *,
        name: str,
        kind: str,
        config: dict[str, Any] | None = None,
        secret_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name, "kind": kind, "config": config or {}}
        if secret_id:
            body["secret_id"] = secret_id
        return self._http.json("POST", f"/workspaces/{workspace_id}/connections", json=body)

    def test(self, workspace_id: str, connection_id: str) -> dict[str, Any]:
        """``{"ok": bool, "error_code": ..., "error": ...}``; a failure carries a stable code."""
        return self._http.json("POST", f"/workspaces/{workspace_id}/connections/{connection_id}/test")

    def delete(self, workspace_id: str, connection_id: str) -> None:
        self._http.json("DELETE", f"/workspaces/{workspace_id}/connections/{connection_id}")

    # -------------------------------------------------------------- browsing

    def tables(self, workspace_id: str, connection_id: str) -> list[str]:
        """Tables, collections, indexes, key patterns or sheets the connection can read."""
        body = self._http.json("GET", f"/workspaces/{workspace_id}/connections/{connection_id}/tables")
        return list(body.get("tables", [])) if isinstance(body, dict) else []

    def describe(self, workspace_id: str, connection_id: str, table: str) -> list[dict[str, Any]]:
        """Columns of one table (a sample-based inference for NoSQL)."""
        body = self._http.json(
            "GET",
            f"/workspaces/{workspace_id}/connections/{connection_id}/describe",
            params={"table": table},
        )
        return list(body.get("columns", [])) if isinstance(body, dict) else []

    def preview(
        self,
        workspace_id: str,
        connection_id: str,
        *,
        table: str | None = None,
        query: str | None = None,
        limit: int = 10,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """First rows of a table or of a read-only SQL query (at most 50 rows)."""
        body: dict[str, Any] = {"limit": limit}
        if table:
            body["table"] = table
        if query:
            body["query"] = query
        if options:
            body["options"] = options
        return self._http.json(
            "POST", f"/workspaces/{workspace_id}/connections/{connection_id}/preview", json=body
        )

    def read(self, workspace_id: str, connection_id: str, **kwargs: Any) -> Any:
        """The preview as a pandas DataFrame (needs pandas; same arguments as :meth:`preview`)."""
        import pandas as pd

        out = self.preview(workspace_id, connection_id, **kwargs)
        columns = [c["name"] for c in out.get("columns", [])]
        return pd.DataFrame(out.get("sample_rows", []), columns=columns or None)

    # ---------------------------------------------------------------- import

    def import_table(
        self,
        workspace_id: str,
        connection_id: str,
        *,
        table: str | None = None,
        query: str | None = None,
        name: str | None = None,
        options: dict[str, Any] | None = None,
        snapshot: bool = True,
    ) -> Dataset:
        """Register a table, collection or query as a data source and copy it as version 1.

        ``options`` may hold ``filter``, ``projection``, ``limit``, ``sample_size`` and, to bring
        only new rows on every refresh, ``incremental_key`` (and ``incremental_unique_key``).
        """
        body: dict[str, Any] = {"connection_id": connection_id, "snapshot": snapshot}
        if table:
            body["table"] = table
        if query:
            body["query"] = query
        if name:
            body["name"] = name
        if options:
            body["options"] = options
        return Dataset.from_dict(
            self._http.json("POST", f"/workspaces/{workspace_id}/data-sources/from-connection", json=body)
        )

    def refresh(self, data_source_id: str) -> dict[str, Any]:
        """Read the source again (an incremental key brings only the new rows)."""
        return self._http.json("POST", f"/data-sources/{data_source_id}/refresh")
