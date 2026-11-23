# mlflow-es-mcp — MCP server for the mlflow.es platform

> **Internal package. It is not published on PyPI.** Users never install it: they connect to the hosted server at `https://app.mlflow.es/mcp` (self-hosted: `https://<your-domain>/mcp`) with `Authorization: Bearer <API key>`. Do not publish this package or tell anyone to run `uvx`/`pip install` for it.

Lets Claude (or any [Model Context Protocol](https://modelcontextprotocol.io)
client) work with your mlflow.es workspace: find and upload datasets, train
and compare models, register and deploy the best one, predict, and read drift.

mlflow.es is used in exactly three ways: the web app, the REST API and this MCP
server. Every tool call is an ordinary REST call made with **your** API key, so the platform's
permissions (workspace roles, read-only keys, plan quotas) apply exactly as in
the app. The server stores no credentials of its own.

## Install

```bash
pip install mlflow-es-mcp          # or: uvx mlflow-es-mcp
# from a checkout of this repo:
pip install ./packages/mcp-server
```

Create an API key in the app under **Settings > API keys** (`pck_...`). Give
the assistant the narrowest scope that does the job (see the Scope column
below): a `read` key can explore and monitor, `read` + `predict` can also
score, and only a `write` key can upload, train, register or deploy.

## Tools

| Tool | What it does | Hints | Scope |
|---|---|---|---|
| `list_projects` | Workspaces and their projects | read-only | `read` |
| `list_datasets` | Datasets in a workspace (rows, columns, trainable) | read-only | `read` |
| `describe_dataset` | Profile: types, missing values, quality, leakage, suggested task | read-only | `read` |
| `upload_dataset` | New dataset from a URL, inline CSV, or a local path (stdio only) | writes | `write` |
| `start_training_run` | Experiment + compare run (task, target, models, fold strategy, setup options) | costly, `confirm` | `write` |
| `get_run_status` | Run status and per-trial progress | read-only | `read` |
| `get_leaderboard` | Ranked trials with CV metrics; best trial id | read-only | `read` |
| `register_model` | Register a trial (best by default) as a model version | `confirm` | `write` (preview: `read`) |
| `deploy_model` | Online endpoint for a registered pipeline | costly, `confirm` | `write` (preview: `read`; `public` also needs the workspace admin role) |
| `predict` | Score rows (up to 1000) against an endpoint | logged | `predict` (or `write`) |
| `get_drift_report` | Latest drift report and score history for a deployment | read-only | `read` |

Each tool also advertises its scope in `_meta` as `mlflow.es/scope`. The API
enforces it; a missing scope comes back as a tool error quoting the API's
403 message.

Read-only tools carry `readOnlyHint: true`. Tools marked `confirm` do nothing
unless called with `confirm: true`: without it they return a preview of what
would happen (the deploy preview also checks that the pipeline exists and the
slug is free), so you can approve it first. There are no delete tools.

**`confirm` is a usability guard, not a security boundary.** It is an ordinary
tool argument: it asks the model to show you the consequence before acting,
but a model (or any MCP client) can send `confirm: true` on the first call.
What a caller can actually do is decided by the platform, on every call: the
API key's scopes (a `read`-only key cannot train, register or deploy), the
workspace role (only admins can create `public` endpoints) and plan quotas.
Give an assistant the least-privileged key that does the job, and keep your
MCP client's per-tool approval prompts on for write tools.

## Where the remote endpoint lives

There is no shared hosted MCP endpoint yet. The remote (HTTP) examples below
use `https://mlflow.example.com/mcp` as a placeholder for **your** deployment:
either the standalone server (`mlflow-es-mcp --transport http`, see
[Running the HTTP server](#running-the-http-server)) or the opt-in `/mcp`
route of a self-hosted platform API
([Inside the platform API](#inside-the-platform-api-mcp)). Until one of
those is set up, use the local stdio server, which works against
`https://app.mlflow.es` (or any self-hosted URL) today.

## Use with Claude Code

Local (stdio):

```bash
claude mcp add mlflow-es --env MLFLOW_ES_API_KEY=pck_... -- uvx mlflow-es-mcp
# self-hosted: add --env MLFLOW_ES_URL=https://mlflow.example.com
```

Remote (Streamable HTTP; key sent per request):

```bash
claude mcp add --transport http mlflow-es https://mlflow.example.com/mcp \
  --header "Authorization: Bearer pck_..."
```

Or commit a project-scoped `.mcp.json` that reads the key from each
developer's environment:

```json
{
  "mcpServers": {
    "mlflow-es": {
      "type": "http",
      "url": "https://mlflow.example.com/mcp",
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
connectors expect OAuth, which this server does not offer yet). Keep the
header value in an environment variable and the argument free of spaces:
on Windows, Claude Desktop splits arguments that contain a space, so
`"Authorization: Bearer pck_..."` inline breaks there.

```json
{
  "mcpServers": {
    "mlflow-es": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://mlflow.example.com/mcp",
               "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer pck_..." }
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
| `MLFLOW_ES_API_KEY_HEADER` | both | `X-API-Key` (`X-PyCaret-Key` for older servers) |
| `MLFLOW_ES_MCP_ALLOWED_HOSTS` | HTTP | loopback only. Comma-separated `Host` values to accept (`name` or `name:*`); others get 421. Set it to your public host name behind a proxy. |
| `MLFLOW_ES_MCP_ALLOWED_ORIGINS` | HTTP | loopback only. Browser `Origin`s to accept; others get 403. Requests without `Origin` (non-browser clients) are accepted. |

In HTTP mode the platform URL always comes from the server's environment,
never from the request, and the bearer value is forwarded as an API key when
it starts with `pck_`, otherwise as a session token.

## Running the HTTP server

```bash
MLFLOW_ES_URL=https://app.mlflow.es MLFLOW_ES_MCP_ALLOWED_HOSTS=mcp.example.com \
  mlflow-es-mcp --transport http --host 0.0.0.0 --port 8765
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

Self-hosted and opt-in; it is **not** enabled on `app.mlflow.es`. Three steps:

1. Install `mlflow-es-mcp` into the API image (it is not a `pycaret-server`
   dependency), e.g. add `./packages/sdk-python ./packages/mcp-server` to the
   final `uv pip install` in `infra/docker/Dockerfile.api`.
2. Set `PYCARET_MCP_ENABLED=true` and `PYCARET_MCP_ALLOWED_HOSTS=<your public
   host>` (and `PYCARET_MCP_ALLOWED_ORIGINS` if a browser client needs it).
   The API refuses to boot with the flag on and the package missing.
3. Route `/mcp` to the API: add `location = /mcp { proxy_pass
   http://pycaret_api; }` to `infra/docker/nginx.ui.conf` (same upstream as
   `/api/`).

The embedded server does not call the API over loopback HTTP. Each tool's
REST calls are dispatched **in process** into the API's ASGI app, with the
MCP caller's socket address as the request peer and the edge proxy's
`X-Forwarded-For` / `X-Real-IP` / `Forwarded` headers copied from the `/mcp`
request. The API's own client-IP logic, per-IP rate limits and audit log
therefore see the same caller as for a direct REST call (and
`PYCARET_TRUST_FORWARDED_FOR` keeps its meaning); no new header is trusted.
Tool calls run in their own thread pool (16 at a time) so they cannot starve
the API's sync routes of worker threads.

Prefer the separate container below when MCP traffic should scale, deploy
or be rate-limited independently of the API.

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
      MLFLOW_ES_MCP_ALLOWED_HOSTS: mlflow.example.com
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

The container needs no secrets. It calls the API over the compose network,
so the API sees the container's address as the client: give it its own rate
limits at the proxy, or use the in-API route above when per-caller limits in
the API matter. Restrict its outbound network if you can; see the URL-fetch
notes below.

## Security notes

- Local file uploads (`path`) work only over stdio, where "local" is your own
  machine. Over HTTP they are refused.
- URL uploads are downloaded by the MCP server without your credentials.
  Every hop (redirects included, at most three) is resolved once, every
  answer must be a public address, and the connection is pinned to that
  vetted IP (TLS SNI and `Host` keep the name), so DNS rebinding cannot swap
  in an internal address. Proxy environment variables are ignored, an
  oversized `Content-Length` fails before the body is read, and the body is
  spooled to a temporary file with a size cap (200 MB) and a deadline.
- `deploy_model` with `auth_mode: "public"` creates an endpoint anyone can call;
  the platform allows it for workspace admins only, and the preview warns.

## Development

```bash
uv run --no-sync pytest packages/mcp-server/tests -q
```
