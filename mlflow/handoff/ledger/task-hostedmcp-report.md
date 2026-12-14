# Task HOSTEDMCP report: hosted MCP at https://app.mlflow.es/mcp

Worktree `.worktrees/sv2-hostedmcp`, branch `feat/studio-v2-hostedmcp` (base `a79805a5`). Not pushed, not merged. No migration. No new package is resolved: `mcp` and its dependencies were already in `uv.lock` (2026-11-21 ADR); they now enter the API image (mcp 2.3.0, mcp-types, httpx2, httpcore2, sse-starlette, opentelemetry-api, truststore, jsonschema stack if absent). The lock diff is metadata only.

Commits: `8cf6a903` workspace-bound keys, `87170b8b` GET /agent-tools, `e83c2cb1` MCP tools, `b3a070ba` gate, `b1fc7693` image / nginx / packaging, `b57e0e3c` operations, `8776c44e` web.

## 1. Production image and routing

- `Dockerfile.api`: third-party deps of the MCP package from the same frozen lock (`uv sync --inexact --package mlflow-es-mcp --no-default-groups --no-install-workspace`), then both internal packages with `uv pip install --no-deps -e ./packages/...`. The build fails if `mlflow_es` does not come from `/app/packages`. Dry-run of both `uv sync` commands done on the reduced tree with uv 0.11.26 (the image pins 0.11.7; not built here: no Docker).
- Dependency confusion closed: `mlflow-es` left `[project.dependencies]` of mcp-server and is a workspace source in the uv group `internal` (groups never reach package metadata), so no `pip install` of anything in the repo can look the names up. Both packages carry `Private :: Do Not Upload`. `tests/test_packaging.py` guards metadata, lock, Dockerfile and README. README no longer has any install command.
- nginx: `location = /mcp` (buffering off, 600 s timeouts, 5m body, cookies stripped, same X-Forwarded-For as `/api/`), `/mcp/` rewritten internally, `/.well-known/oauth-*` and `openid-configuration` answer 404 (the SPA fallback answered 200 HTML, which breaks MCP clients that probe OAuth after a 401). Config not run through `nginx -t` here.
- Stateless Streamable HTTP with JSON responses: no sessions, any number of API processes. Limits live in Redis (shared); only the per-key concurrency cap is per process. `GET`/`DELETE` = 405.
- Host allowlist: loopback + host of `PYCARET_PUBLIC_BASE_URL` (automatic) + `PYCARET_MCP_ALLOWED_HOSTS`. `docker-compose.prod.yml` passes the three `PYCARET_MCP_*` variables.

## 2. Security

| Topic | State |
|---|---|
| Credential | `Authorization: Bearer pck_...` only, checked in the database on every request by `mcp_gate.McpGate` before any MCP code. Session JWTs, cookies, `X-API-Key`, query strings refused. Repeated header refused. Fails closed (503). |
| Authorization | Every tool call is an in-process REST request with the same key: same scopes, roles, quotas, per-key limit, audit row (user agent `mlflow-es-mcp/<v> (<client>)`). |
| Workspace-bound keys (P3) | **Implemented.** Keys minted with `workspace_id`: filter on `WorkspaceMember` (the source of every authorization decision) and `NotebookSession` on the request session, superuser bypass dropped, `admin` scope refused (422), account / admin / workspace-creation routes 403 `api_key_limited_to_one_workspace`. A sweep test sends a bound key to every route with ids of another workspace of the same owner. Web: "Workspace" select when creating a key, shown in the list. Legacy bound rows (refused until now) become limited, not widened. |
| Rate limits | Per IP 240/min (also unauthenticated), rejected keys 20 per 5 min per IP, per key 120/min, 4 calls in progress per key and process, plus the existing 600/min per key on the inner REST calls. All configurable. |
| Demo / unverified / inactive | Refused at the gate (403 / 401). Demos cannot mint keys anyway. |
| Destructive | No delete tools. train / register / deploy need `confirm=true`. `auth_mode=public` removed from the MCP deploy tool. |
| Results | `data_notice` first in every result, instructions say results are data, C0/C1 + bidi + Unicode tag characters stripped, strings cut at 500, result over 200k characters refused, lists paged, 5xx bodies hidden, ids validated by pattern (a `../` cannot reach another route). |
| Audit fix | The audit middleware was going to store every `/mcp` POST body (CSV text, prediction rows, unauthenticated probes = DB flood). `/mcp` is now skipped; the inner REST call has its own row. |
| DoS fixes | SDK retries off in hosted mode (a 429 with Retry-After would have parked a tool thread up to 60 s); URL download 25 MB, 2 at a time, only after checking access to the workspace; 4 MiB request body. |
| Egress | Only `upload_dataset(url=)`: pinned public IP, 3 redirects, no proxies. Error no longer says which private address a name resolves to. |
| Logs | Test and uvicorn log check: no `pck_` anywhere. |

Not done: allowlist of deployments per key (memo 3.1), OAuth (Claude Desktop / claude.ai native connectors need it), filtering `tools/list` by scope, "do not store inputs" switch.

## 3. Tools (17)

New: `list_workspaces`, `list_pipelines`, `list_runs`, `list_models`, `list_deployments`, `describe_deployment`. Existing: list_projects, list_datasets, describe_dataset, upload_dataset, start_training_run, get_run_status, get_leaderboard, register_model, deploy_model, predict (now returns `ignored_columns`), get_drift_report.

New REST: `GET /api/v1/agent-tools` and `/agent-tools/{slug}` (scope `predict` or `read`, so a predict-only key can discover what it may call): title, description, task, target, version, columns (type, required, categories of low-cardinality text), example. No training row is exposed: medians, categories, placeholders. Columns are only in the detail route (reading them loads the dataset), a small difference from the memo's contract.

## 4. Verification

- `packages/mcp-server/tests` + `test_mcp_mount.py` + `test_agent_tools.py`: 71 passed. `test_mcp_mount` includes the official `ClientSession` over in-process ASGI.
- SUITE
- Web: ApiKeysScreen + settings.i18n 22 passed, tsc 0, eslint 0. `AccountAdminHubs.test.tsx` 3 failures are not from this change (two labels already contain "predict"; superuser text).
- Real uvicorn + official client on a socket: 401 / 405 / 421 / 403, JSON-RPC batch 400, then upload -> profile -> train -> register -> deploy -> list/describe/predict with a predict-only bound key; key absent from the log.
- ruff clean on touched files (`api/google_auth.py` I001 is not from here).

Fixed on the way: `test_public_api::test_api_key_cannot_mint_keys...` and `test_api_key_mode_checks_the_keys_workspace` relied on scope-less keys having write/predict.

## Deploy (controller)

1. Merge `feat/studio-v2-hostedmcp`. Conflict with NOSDK / APIFUZZ only in `packages/mcp-server/README.md`: keep this branch's file.
2. Build api and web images as usual (no migration). `docker run --rm <api image> python -c "import mlflow_es_mcp, mlflow_es; print(mlflow_es.__file__)"` must print `/app/packages/sdk-python/...`. `docker run --rm --add-host api:127.0.0.1 <web image> nginx -t`.
3. Environment of `api` only (compose.yml or `billing.env`-style env_file): `PYCARET_MCP_ENABLED=true`, `PYCARET_MCP_ALLOWED_HOSTS=app.mlflow.es` (optional when `PYCARET_PUBLIC_BASE_URL=https://app.mlflow.es`, which is set). Leave `PYCARET_MCP_ALLOWED_ORIGINS` empty. `PYCARET_TRUST_FORWARDED_FOR=true`, hops 2 as today.
4. `./dc.sh up -d api web`. Caddy needs nothing (it already sends the whole app host to web).
5. Smoke: OPERATIONS.md "Hosted MCP endpoint", with a throwaway key (scope read, limited to one workspace):

```bash
KEY=pck_...; URL=https://app.mlflow.es/mcp
H='-H content-type:application/json -H accept:application/json,text/event-stream'
curl -sS -o /dev/null -w '%{http_code}\n' $H -d '{}' $URL                 # 401
curl -sS -o /dev/null -w '%{http_code}\n' $URL                            # 405
curl -sS $H -H "Authorization: Bearer $KEY" $URL -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}'
curl -sS $H -H "Authorization: Bearer $KEY" -H 'MCP-Protocol-Version: 2025-06-18' $URL -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | grep -o '"name":"[a-z_]*"' | sort   # 17
curl -sS -o /dev/null -w '%{http_code}\n' https://app.mlflow.es/.well-known/oauth-protected-resource   # 404
```

Rollback: unset `PYCARET_MCP_ENABLED`, recreate api. Merge OPENSIGNUP before public sign-up opens (it bounds run parameters, which the training tool forwards).

## Findings for other tasks

1. **`/api/` in `nginx.ui.conf` has no `client_max_body_size`**, so nginx's 1 MB default applies while the API accepts 64 MB uploads and batch files. Dataset uploads over 1 MB through the web should be getting 413 in production unless the live file differs. Check; suggest a scoped location for data-source upload and batch routes (not all of `/api/`, whose JSON bodies are buffered).
2. Predictions of a text target come back as encoded numbers (`0` / `1`, target yes/no) with no label map; an agent cannot say which is which. `describe_deployment` should carry `classes` once the mapping is stored.
3. Docs pages (apps/site mcp/server, NOSDK branch) list 11 tools: add the six new ones, the workspace-limited key and the OAuth limitation.
4. Squatting: registering the two names on PyPI as empty placeholders is an owner decision; not needed technically any more.

## Release-notes / ADR text

ADDED: hosted MCP endpoint (`/mcp`), 6 discovery tools, `GET /agent-tools`, workspace-limited API keys. CHANGED: the MCP server is internal and not published; `deploy_model` cannot create public endpoints. ADR: workspace binding is enforced on the membership table of the request session rather than per route; MCP admission lives in the API (not in the MCP package), because it needs the key table and the shared limiter.
