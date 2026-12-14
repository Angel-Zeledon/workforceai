"""Semantic models, from code: ``client.semantic``.

A semantic model describes tables (entities), how they join, and measures such as revenue or growth. Query
it by measure and dimension instead of writing joins::

    models = client.semantic.list(ws_id)
    out = client.semantic.query(
        ws_id, models[0]["id"],
        measures=["revenue"], dimensions=[{"entity": "orders", "column": "region"}],
        filters=[{"entity": "orders", "column": "status", "op": "eq", "value": "paid"}],
    )
    df = client.semantic.frame(ws_id, models[0]["id"], measures=["revenue"])    # needs pandas
    answer = client.semantic.ask(ws_id, models[0]["id"], "revenue by region last quarter")

The server applies the same governed metrics and row security as the web app.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport


class Semantic:
    """Semantic models of a workspace."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        """The workspace's semantic models (id, name, version, entity / measure counts)."""
        return list(self._http.json("GET", f"workspaces/{workspace_id}/semantic-models")["items"])

    def get(self, workspace_id: str, model_id: str, *, version: int | None = None) -> dict[str, Any]:
        """One model with its spec (entities, relationships, measures, hierarchies)."""
        return self._http.json(
            "GET",
            f"workspaces/{workspace_id}/semantic-models/{model_id}",
            params={"version": version} if version is not None else None,
        )

    def vocabulary(self, workspace_id: str, model_id: str) -> dict[str, Any]:
        """What a question or a query can name: entities and visible columns, measures, hierarchies."""
        return self._http.json("GET", f"workspaces/{workspace_id}/semantic-models/{model_id}/ask/schema")

    def query(
        self,
        workspace_id: str,
        model_id: str,
        *,
        measures: Sequence[str],
        dimensions: Sequence[dict[str, Any]] = (),
        filters: Sequence[dict[str, Any]] = (),
        order: Sequence[dict[str, Any]] = (),
        limit: int | None = None,
        version: int | None = None,
    ) -> dict[str, Any]:
        """Measures by dimensions. Returns ``{"columns", "rows", "row_count", "truncated", "warnings", "explain"}``."""
        request: dict[str, Any] = {"measures": list(measures)}
        if dimensions:
            request["dimensions"] = list(dimensions)
        if filters:
            request["filters"] = list(filters)
        if order:
            request["order"] = list(order)
        if limit is not None:
            request["limit"] = limit
        body: dict[str, Any] = {"request": request}
        if version is not None:
            body["version"] = version
        return self._http.json("POST", f"workspaces/{workspace_id}/semantic-models/{model_id}/query", json=body)

    def frame(self, workspace_id: str, model_id: str, **query: Any) -> Any:
        """The result of :meth:`query` as a pandas DataFrame (pandas is imported here, not at load)."""
        import pandas as pd

        result = self.query(workspace_id, model_id, **query)
        return pd.DataFrame(result["rows"], columns=[c["label"] for c in result["columns"]])

    def ask(self, workspace_id: str, model_id: str, question: str) -> dict[str, Any]:
        """A question in words: the AI model proposes a request, the server runs it. Returns
        ``{"request", "result", "summary", "error_code"}``; the request is advisory and can be run with :meth:`query`."""
        return self._http.json(
            "POST", f"llm/workspaces/{workspace_id}/semantic-models/{model_id}/ask", json={"question": question}
        )
