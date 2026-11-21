# mlflow-es-mcp — MCP server for the mlflow.es platform

Lets Claude (or any [Model Context Protocol](https://modelcontextprotocol.io)
client) work with your mlflow.es workspace: find and upload datasets, train
and compare models, register and deploy the best one, predict, and read drift.

It is built on the [`mlflow-es`](../sdk-python/README.md) SDK. Every tool call
is an ordinary REST call made with **your** API key, so the platform's
permissions (workspace roles, read-only keys, plan quotas) apply exactly as in
the app. The server stores no credentials of its own.

## Install

```bash
pip install mlflow-es-mcp          # or: uvx mlflow-es-mcp
# from a checkout of this repo, before it is on PyPI:
pip install ./packages/sdk-python ./packages/mcp-server
```

Create an API key in the app under **Settings > API keys** (`pck_...`). Use a
key with only the `read` scope if the assistant should not be able to train or
deploy.

## Tools

| Tool | What it does | Hints |
|---|---|---|
| `list_projects` | Workspaces and their projects | read-only |
| `list_datasets` | Datasets in a workspace (rows, columns, trainable) | read-only |
| `describe_dataset` | Profile: types, missing values, quality, leakage, suggested task | read-only |
| `upload_dataset` | New dataset from a URL, inline CSV, or a local path (stdio only) | writes |
| `start_training_run` | Experiment + compare run (task, target, models, fold strategy, setup options) | costly, `confirm` |
| `get_run_status` | Run status and per-trial progress | read-only |
| `get_leaderboard` | Ranked trials with CV metrics; best trial id | read-only |
| `register_model` | Register a trial (best by default) as a model version | `confirm` |
| `deploy_model` | Online endpoint for a registered pipeline | costly, `confirm` |
| `predict` | Score rows (up to 1000) against an endpoint | logged |
| `get_drift_report` | Latest drift report and score history for a deployment | read-only |

Read-only tools carry `readOnlyHint: true`. Tools marked `confirm` do nothing
unless called with `confirm: true`: without it they return a preview of what
would happen, so you can approve it first. There are no delete tools.

## Use with Claude Code

Local (stdio):

```bash
claude mcp add mlflow-es --env MLFLOW_ES_API_KEY=pck_... -- uvx mlflow-es-mcp
# self-hosted: add --env MLFLOW_ES_URL=https://mlflow.example.com
```

Remote (Streamable HTTP; key sent per request):

```bash
claude mcp add --transport http mlflow-es https://app.mlflow.es/mcp \
  --header "Authorization: Bearer pck_..."
```

Or commit a project-scoped `.mcp.json` that reads the key from each
developer's environment:

```json
{
  "mcpServers": {
    "mlflow-es": {
      "type": "http",
      "url": "https://app.mlflow.es/mcp",
      "headers": { "Authorization": "Bearer ${MLFLOW_ES_API_KEY}" }
    }
  }
}
```

## Use with Claude Desktop

`claude_desktop_config.json` (Settings > Developer > Edit config), local stdio:

```json
{
  "mcpServers": {
    "mlflow-es": {
      "command": "uvx",
      "args": ["mlflow-es-mcp"],
      "env": {
        "MLFLOW_ES_API_KEY": "pck_...",
        "MLFLOW_ES_URL": "https://app.mlflow.es"
      }
    }
  }
}
```

Remote server through the `mcp-remote` bridge (Desktop's built-in remote
connectors expect OAuth, which this server does not offer yet):

```json
{
  "mcpServers": {
    "mlflow-es": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://app.mlflow.es/mcp",
               "--header", "Authorization:Bearer ${MLFLOW_ES_API_KEY}"],
      "env": { "MLFLOW_ES_API_KEY": "pck_..." }
    }
  }
}
```

Then ask, for example: *"List my datasets, profile churn.csv with target
`churned`, compare models with stratified 5-fold CV, and show me the
leaderboard."*

## Configuration

| Variable | Used by | Default |
|---|---|---|
| `MLFLOW_ES_URL` | both | `https://app.mlflow.es` |
| `MLFLOW_ES_API_KEY` | stdio | required |
| `MLFLOW_ES_API_PREFIX` | both | `/api/v1` |
| `MLFLOW_ES_API_KEY_HEADER` | both | `X-PyCaret-Key` |
| `MLFLOW_ES_MCP_ALLOWED_HOSTS` / `..._ALLOWED_ORIGINS` | HTTP | unset (DNS-rebinding checks off; every request needs a bearer key anyway) |

In HTTP mode the platform URL always comes from the server's environment,
never from the request, and the bearer value is forwarded as an API key when
it starts with `pck_`, otherwise as a session token.

## Running the HTTP server

```bash
MLFLOW_ES_URL=https://app.mlflow.es mlflow-es-mcp --transport http --host 0.0.0.0 --port 8765
# endpoint: http://<host>:8765/mcp  (stateless, JSON responses, 401 without a bearer key)
```

As an ASGI app inside your own service:

```python
from mlflow_es_mcp.http_app import create_http_app, lifespan
from mlflow_es_mcp.server import ServerConfig

mcp_app = create_http_app(ServerConfig(base_url="http://api:8020"), path="/mcp")
# Starlette / FastAPI: add it as a route and enter `lifespan(mcp_app)` in yours.
```

### Inside the platform API (`/mcp`)

`pycaret-server` can serve it at `/mcp` when `mlflow-es-mcp` is installed in
the image and `PYCARET_MCP_ENABLED=true`. The mounted server calls the API
over `PYCARET_MCP_API_URL` (default `http://127.0.0.1:8020`) with the caller's
key, so no auth code is shared. Off by default.

### As a separate container (compose)

Add to `infra/docker/docker-compose.prod.yml` (or an override file) and route
`/mcp` to it from the ingress:

```yaml
  mcp:
    image: python:3.13-slim
    working_dir: /src
    command: >
      sh -c "pip install --no-cache-dir ./packages/sdk-python ./packages/mcp-server &&
             mlflow-es-mcp --transport http --host 0.0.0.0 --port 8765"
    volumes:
      - ../..:/src
    environment:
      MLFLOW_ES_URL: http://api:8020
      MLFLOW_ES_MCP_ALLOWED_HOSTS: app.mlflow.es
    depends_on:
      api:
        condition: service_healthy
    restart: unless-stopped
```

In the bundled ingress, Caddy sends the app domain to the `web` nginx, which
proxies `/api/` to the API. Route `/mcp` before that:

```caddyfile
{$PYCARET_APP_DOMAIN:localhost} {
    handle /mcp {
        reverse_proxy mcp:8765
    }
    handle {
        reverse_proxy web:8080 {
            flush_interval -1
        }
    }
}
```

For the in-API mount instead, add `location = /mcp { proxy_pass
http://pycaret_api; }` to `infra/docker/nginx.ui.conf` (same upstream as
`/api/`).

The container needs no secrets. Restrict its outbound network if you can:
`upload_dataset(url=...)` already refuses private and loopback addresses on
every redirect hop, and egress rules are the second layer.

## Security notes

- Local file uploads (`path`) work only over stdio, where "local" is your own
  machine. Over HTTP they are refused.
- URL uploads are downloaded by the MCP server without your credentials and
  must resolve to public addresses.
- `deploy_model` with `auth_mode: "public"` creates an endpoint anyone can call;
  the platform allows it for workspace admins only, and the preview warns.

## Development

```bash
uv run --no-sync pytest packages/mcp-server/tests -q
```
