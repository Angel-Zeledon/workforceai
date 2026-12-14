"""Saved queries, kept as data: ``client.queries``.

Run an analyst's saved query from code, get it as a pandas DataFrame, or keep its result as a
versioned dataset (once or on a schedule) that models can train on::

    rows = client.queries.run(ws_id, query_id, params={"since": "2026-01-01"})
    df = client.queries.frame(ws_id, query_id)                 # needs pandas
    recipe = client.queries.materialize(ws_id, query_id, frequency="daily")
    client.queries.versions(ws_id, recipe["id"])

Every run goes through the same read-only guard, row cap and timeout as the SQL editor. A
materialisation runs as its owner, and the dataset keeps the row security of its source.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport


class Queries:
    """Saved queries of a workspace and their materialisations."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    # --------------------------------------------------------------- read

    def list(self, workspace_id: str, *, q: str | None = None) -> list[dict[str, Any]]:
        """Saved queries (optionally searched by name)."""
        out = self._http.json(
            "GET", f"workspaces/{workspace_id}/queries/saved", params={"q": q} if q else None
        )
        return list(out["items"])

    def get(self, workspace_id: str, query_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"workspaces/{workspace_id}/queries/saved/{query_id}")

    def run(
        self,
        workspace_id: str,
        query_id: str,
        *,
        params: Mapping[str, Any] | None = None,
        limit: int | None = None,
        version: int | None = None,
    ) -> dict[str, Any]:
        """Run a saved query. Returns ``{"columns", "rows", "row_count", "truncated", ...}``.

        ``params`` are typed values for the query's parameters; they are bound, never pasted as text.
        """
        body: dict[str, Any] = {"params": dict(params or {})}
        if limit is not None:
            body["limit"] = limit
        return self._http.json(
            "POST",
            f"workspaces/{workspace_id}/queries/saved/{query_id}/run",
            json=body,
            params={"version": version} if version is not None else None,
        )

    def frame(
        self,
        workspace_id: str,
        query_id: str,
        *,
        params: Mapping[str, Any] | None = None,
        limit: int | None = None,
    ) -> Any:
        """The result of a saved query as a pandas DataFrame (pandas is imported here, not at load)."""
        import pandas as pd

        result = self.run(workspace_id, query_id, params=params, limit=limit)
        return pd.DataFrame(result["rows"], columns=[c["name"] for c in result["columns"]])

    # ------------------------------------------------------ materialisation

    def materialize(
        self,
        workspace_id: str,
        query_id: str,
        *,
        name: str | None = None,
        params: Mapping[str, Any] | None = None,
        row_limit: int | None = None,
        run_now: bool = True,
        frequency: str = "off",
        hour: int | None = None,
        weekday: int | None = None,
    ) -> dict[str, Any]:
        """Keep the query's result as a versioned dataset; ``frequency`` is off, hourly, daily or weekly (UTC)."""
        body = {
            "name": name,
            "params": dict(params or {}),
            "row_limit": row_limit,
            "run_now": run_now,
            "frequency": frequency,
            "hour": hour,
            "weekday": weekday,
        }
        return self._http.json(
            "POST", f"workspaces/{workspace_id}/queries/saved/{query_id}/materialize", json=body
        )

    def materialize_pivot(
        self,
        workspace_id: str,
        pivot_id: str,
        *,
        name: str | None = None,
        run_now: bool = True,
        frequency: str = "off",
        hour: int | None = None,
        weekday: int | None = None,
    ) -> dict[str, Any]:
        """The same for a saved pivot."""
        body = {
            "name": name,
            "run_now": run_now,
            "frequency": frequency,
            "hour": hour,
            "weekday": weekday,
        }
        return self._http.json(
            "POST", f"workspaces/{workspace_id}/pivots/{pivot_id}/materialize", json=body
        )

    def materializations(
        self, workspace_id: str, *, source_kind: str | None = None, source_id: str | None = None
    ) -> list[dict[str, Any]]:
        params = {
            k: v for k, v in {"source_kind": source_kind, "source_id": source_id}.items() if v
        }
        return list(
            self._http.json(
                "GET", f"workspaces/{workspace_id}/materializations", params=params or None
            )["items"]
        )

    def run_materialization(self, workspace_id: str, materialization_id: str) -> dict[str, Any]:
        """Run a recipe now; a new dataset version is written only when the data changed."""
        return self._http.json(
            "POST", f"workspaces/{workspace_id}/materializations/{materialization_id}/run"
        )

    def schedule(
        self,
        workspace_id: str,
        materialization_id: str,
        frequency: str,
        *,
        hour: int | None = None,
        weekday: int | None = None,
    ) -> dict[str, Any]:
        return self._http.json(
            "PUT",
            f"workspaces/{workspace_id}/materializations/{materialization_id}/schedule",
            json={"frequency": frequency, "hour": hour, "weekday": weekday},
        )

    def versions(self, workspace_id: str, materialization_id: str) -> list[dict[str, Any]]:
        """The dataset versions a recipe has written, newest first."""
        out = self._http.json(
            "GET", f"workspaces/{workspace_id}/materializations/{materialization_id}/versions"
        )
        return list(out["items"])

    def delete_materialization(self, workspace_id: str, materialization_id: str) -> None:
        self._http.json(
            "DELETE", f"workspaces/{workspace_id}/materializations/{materialization_id}"
        )
