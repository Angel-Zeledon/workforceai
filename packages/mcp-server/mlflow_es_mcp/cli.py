"""``mlflow-es-mcp`` console script.

stdio (default; what Claude Desktop / Claude Code launch)::

    MLFLOW_ES_API_KEY=pck_... mlflow-es-mcp

Streamable HTTP (remote, multi-tenant; credential per request)::

    MLFLOW_ES_URL=http://api:8000 mlflow-es-mcp --transport http --host 0.0.0.0 --port 8765
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from mlflow_es.client import ENV_API_KEY

from mlflow_es_mcp._version import __version__
from mlflow_es_mcp.server import ServerConfig, build_server


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mlflow-es-mcp", description="MCP server for the mymlflow.com platform."
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port")
    parser.add_argument("--path", default="/mcp", help="HTTP endpoint path")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    config = ServerConfig.from_env()
    if args.transport == "stdio":
        if not config.api_key:
            # stderr: stdout is the MCP channel in stdio mode.
            print(f"mlflow-es-mcp: set {ENV_API_KEY} to an mymlflow.com API key", file=sys.stderr)
            return 2
        build_server(config, mode="stdio").run("stdio")
        return 0

    import uvicorn

    from mlflow_es_mcp.http_app import create_http_app

    uvicorn.run(create_http_app(config, path=args.path), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
