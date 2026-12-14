"""MCP server for the mymlflow.com platform.

Exposes training, registry, deployment, prediction and drift as MCP tools,
built on the ``mlflow_es`` SDK so it obeys the REST API's authorization.

* stdio: ``mlflow-es-mcp`` (key from ``MLFLOW_ES_API_KEY``)
* Streamable HTTP: :func:`mlflow_es_mcp.http_app.create_http_app`, a mountable
  ASGI app that authenticates each request with its bearer header.
"""

from __future__ import annotations

from mlflow_es_mcp._version import __version__
from mlflow_es_mcp.server import ServerConfig, build_server

__all__ = ["ServerConfig", "__version__", "build_server"]
