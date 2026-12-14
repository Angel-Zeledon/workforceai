# Task SDKMCP — public Python SDK + MCP server

Worktree `sv2-sdkmcp`, branch `feat/studio-v2-sdkmcp` (base `83a68a55`). Not pushed, not merged.

Commits: `d6a3a6f5` SDK, `a381bfce` MCP server + workspace/lock, `32d66e8d` API `/mcp` mount, `1d74eebd` docs (READMEs, release notes, ADR).

## What landed

| Piece | Where | Notes |
|---|---|---|
| SDK `mlflow-es` (import `mlflow_es`) | `packages/sdk-python/` | Replaces the stale `requests` client. httpx only. Typed frozen dataclasses (`.raw` keeps the full payload), classified errors, retries, pagination, wait helpers. |
| Deprecated shim | `packages/sdk-python/pycaret_client/__init__.py` | `ControlPlane` = `mlflow_es.Client` subclass + `connect()`; warns. The old `client.py` (dict API) was removed. |
| MCP server `mlflow-es-mcp` (import `mlflow_es_mcp`) | `packages/mcp-server/` | Official `mcp` SDK **2.3** (`MCPServer`, the 2.x rename of FastMCP). stdio console script + stateless Streamable HTTP ASGI app. |
| Optional `/mcp` in the API | `services/api/pycaret_server/app.py`, `config.py` | `PYCARET_MCP_ENABLED` (default false), `PYCARET_MCP_API_URL` (default `http://127.0.0.1:8020`). No auth code touched: the mounted app calls the API over HTTP with the caller's key. Exact route `/mcp` (not `Mount`, which would 307 to `/mcp/`); lifespans composed. Boot fails with an install hint if enabled without the package. |
| Workspace / lock | root `pyproject.toml`, `uv.lock` | Members `packages/sdk-python`, `packages/mcp-server`. Lock adds mcp, mcp-types, httpx2, httpcore2, sse-starlette, opentelemetry-api, truststore, pywin32 (win), httpx2-jsfetch (emscripten); moves idna 3.13 -> 3.20 (httpx2 needs >=3.18). Nothing added to `pycaret-server` deps, so the API image is unchanged. |
| Docs | both READMEs, release-notes block (`#### Developer API: SDK and MCP server` under Studio v2 / Added), ADR 2026-11-21 at the top of DECISIONS.md | |

## SDK surface

`Client(base_url, api_key= | token=, api_prefix="/api/v1", api_key_header="X-PyCaret-Key", timeout, max_retries, http_client=)`, `Client.from_env()`, `Client.login()`, `client.request()` escape hatch.

- `auth`: `me`, `create_api_key(scopes=)`, `list_api_keys`, `revoke_api_key`
- `workspaces`, `projects`: list / iter / get / create
- `datasets`: list / iter / get / delete / `upload` (path, bytes, file object, DataFrame; CSV, Parquet, Excel routed by extension) / `upload_from_url` (pluggable fetcher) / `profile(target_column=)`
- `experiments.create(task, target, setup_params, fold_strategy, fold, session_id)`
- `runs`: create / get / list / iter / cancel / events / `wait` (exponential backoff, `RunFailedError`, `WaitTimeoutError`) / trials / leaderboard / best_trial / get_trial / predict_trial / download_trial
- `client.train(...)`: experiment + run (+ optional wait)
- `models`: register (trial promote) / list_pipelines / get_pipeline / input_schema / list / versions
- `deployments`: create / create_from_version / get (= status) / list / predict (one dict or list) / predict_by_name (alias) / batch_predict / get_batch / wait_batch / download_batch / prediction_logs / metrics
- `drift`: list / get / latest

Retry policy: 429 and 503 for every method; 500/502/504 and read timeouts only for idempotent methods (a POST that may have created a run is never resent); connect errors always. `Retry-After` (seconds or HTTP date) wins; hints above `max_retry_wait` (60 s) raise `RateLimitError` instead of sleeping. Redirects are never followed with credentials (presigned S3 URLs get a bare GET; httpx would only strip `Authorization`, not `X-PyCaret-Key`).

## MCP tools

| Tool | Annotations | Notes |
|---|---|---|
| `list_projects` | readOnly | workspaces + projects (workspace_id optional) |
| `list_datasets` | readOnly | `trainable` flag = kind `csv_upload` |
| `describe_dataset` | readOnly | profile trimmed for LLM context (<=200 columns, 5 sample rows) |
| `upload_dataset` | write, openWorld | exactly one of `url` / `csv_text` / `path`; `path` refused over HTTP; URL fetch refuses non-public IPs on every redirect hop, 200 MB cap |
| `start_training_run` | write, meta costly | preview unless `confirm=true`; task / target / models / sort_metric / fold_strategy / fold / setup_options |
| `get_run_status` | readOnly | status + trials_by_status counts |
| `get_leaderboard` | readOnly | ranked trials + best_trial_id (baseline included by default) |
| `register_model` | write | best trial by default; preview unless `confirm=true` |
| `deploy_model` | write, meta costly | slug pattern in schema; public-mode warning in preview; `confirm` gate |
| `predict` | write (logged), idempotent | <=1000 rows |
| `get_drift_report` | readOnly | latest report + score history |

No delete tools are exposed (AGENTS rule 5: the LLM never directly triggers a destructive action; costly ones are two-step).

Credential handling: stdio uses `MLFLOW_ES_API_KEY`. HTTP reads `Authorization: Bearer` on every call (401 + `WWW-Authenticate` before MCP parsing when absent); a `pck_` value is sent as the API key header, anything else as a bearer JWT. The platform URL comes only from server env, never the request. DNS-rebinding checks are opt-in via `MLFLOW_ES_MCP_ALLOWED_HOSTS` (the SDK's localhost default would reject proxied hosts).

## API contract assumptions (for DEVAPI)

1. Base path `/api/v1` — configurable (`api_prefix` / `MLFLOW_ES_API_PREFIX`).
2. API keys travel in `X-PyCaret-Key` — configurable (`api_key_header` / `MLFLOW_ES_API_KEY_HEADER`); setting it to `Authorization` sends `Bearer <key>`. **The MCP HTTP mode decides key-vs-JWT by the `pck_` prefix.** If DEVAPI accepts keys as `Authorization: Bearer pck_...`, set `MLFLOW_ES_API_KEY_HEADER=Authorization` and nothing else changes.
3. Scopes: today `read` (safe methods only) / `write` / none = full. The SDK passes `scopes` through untouched; new scope names need no SDK change. MCP read-only tools are all GETs, so a read key can use them.
4. Errors: FastAPI `{"detail": ...}`; `X-Request-ID` is read if present (the API does not send one yet — worth adding). 429 with `Retry-After` is honoured.
5. Pagination: every list endpoint returns a bare list or `{"items": [...]}` today. The iterator already follows `next_cursor`/`cursor` (re-sent as `?cursor=`) and `next` (absolute URL), and sends `page_size` as `?limit=`. If DEVAPI picks other names, adjust `mlflow_es/_pagination.py` (one place).
6. Routes used: `/auth/me`, `/auth/login`, `/auth/api-keys`, `/workspaces[/{id}]`, `/workspaces/{id}/projects[/{id}]`, `/workspaces/{id}/data-sources` + `/upload` `/upload-parquet` `/upload-excel` (multipart `file`, `name`, `description`, `sheet_name`), `/data-sources/{id}[/profile]`, `/projects/{id}/experiments`, `/experiments/{id}/runs`, `/runs/{id}` `/cancel` `/events` `/trials` `/trials/{id}` `/trials/{id}/predict` `/trials/{id}/download` `/trials/{id}/promote` (body `name`, `description`, `tags`, `notes`), `/workspaces/{id}/pipelines`, `/pipelines/{id}[/input-schema|/deployments]`, `/registered-models/...`, `/workspaces/{id}/deployments`, `/deployments/{id|slug}` `/predict` (`{"rows": [...]}`) `/batch` `/prediction-logs` `/metrics` `/drift-reports`, `/batch-jobs/{id}[/download]`, `/drift-reports/{id}`, `/inference/{ws}/{model}/predict`.
7. Statuses: run terminal = `succeeded|failed|cancelled`; batch the same.

## Server limitations found (not fixed here)

- Runs only train from `csv_upload` data sources (`runs/dispatch.py`: `kind != "csv_upload"` -> 400). Parquet/Excel uploads can be profiled but not trained on; MCP `list_datasets` exposes `trainable`.
- Most routes return untyped `dict`, so `/openapi.json` has no response schemas (why the SDK is hand-written, not generated).
- `/mcp` in-process mode makes loopback HTTP calls; each tool call holds an anyio worker thread while the API serves the inner request (fine at current scale, a separate container scales independently).

## Verification

- `uv run --no-sync pytest packages/sdk-python/tests/test_http.py packages/sdk-python/tests/test_resources.py -q` -> 35 passed (respx; retries, Retry-After, error classes, auth headers, env config, redirect credential stripping, uploads, pagination, wait backoff, flows, shim).
- `uv run --no-sync pytest packages/sdk-python/tests/test_integration_inprocess.py -q` -> 1 passed (~3 min): real FastAPI app via `TestClient` as the SDK transport: bootstrap -> API key -> workspace/project -> CSV upload -> profile -> train (`plan=create`, `lr`, `stratifiedkfold`, 3 folds) -> wait -> best trial -> download artifact -> register -> deploy -> predict 1 and 2 rows -> drift empty -> read-only key gets `PermissionDeniedError` on write.
- `uv run --no-sync pytest packages/mcp-server/tests -q` -> 20 passed (catalogue + annotations, confirm previews make zero API calls, credential forwarding per request for key and JWT over HTTP, 401 without bearer, API errors as tool errors, path upload refused over HTTP, SSRF guard).
- `uv run --no-sync pytest services/api/tests/test_mcp_mount.py -q` -> 2 passed (off by default -> 404; on -> 401 without bearer, tools/list, list_projects through REST with a real key, forged key -> tool error "invalid API key").
- Ruff check + format clean on all touched files. `uv lock --check` clean.

## How to test with Claude

1. `uv sync --all-packages --extra test` (or `pip install ./packages/sdk-python ./packages/mcp-server`).
2. Run the API (`uv run --package pycaret-server pycaret-server serve`, :8020), bootstrap, create an API key in Settings > API keys.
3. Claude Code, stdio: `claude mcp add mlflow-es --env MLFLOW_ES_URL=http://127.0.0.1:8020 --env MLFLOW_ES_API_KEY=pck_... -- uv run --directory <repo> mlflow-es-mcp`.
4. Claude Code, HTTP: `MLFLOW_ES_URL=http://127.0.0.1:8020 uv run mlflow-es-mcp --transport http --port 8765`, then `claude mcp add --transport http mlflow-es http://127.0.0.1:8765/mcp --header "Authorization: Bearer pck_..."`. Or `PYCARET_MCP_ENABLED=true` on the API and use `http://127.0.0.1:8020/mcp`.
5. Prompt: "List my projects and datasets, upload https://<public>/iris.csv as iris, describe it with target species, start a training run with stratified 5-fold CV (show me the preview first), then show the leaderboard, register and deploy the best model as iris-v1, and predict one row."
6. Claude Desktop snippets (stdio and `mcp-remote` bridge for HTTP) are in `packages/mcp-server/README.md`.

## Follow-ups

- Publish both packages to PyPI (maintainer step); `uvx mlflow-es-mcp` in the docs assumes it.
- API: send `X-Request-ID`; typed response models; allow parquet/excel sources in `dispatch_run`.
- Infra: if the `/mcp` mount is wanted in prod, install `mlflow-es-mcp` in `Dockerfile.api` and add `location = /mcp` to `nginx.ui.conf`; or adopt the compose `mcp` service from the README.
- OAuth for the remote MCP endpoint would let Claude Desktop add it as a native connector (no bridge).

## Fix round 1

Commits: `363654b3` (review fixes), `c133d8f9` (DEVAPI contract). Tests were written first and failed before each change.

### Review items

1. **SSRF / DNS rebinding (`mlflow_es_mcp/safe_fetch.py`).** Each hop is resolved once with an injectable resolver, and *every* answer must be public: no loopback, private, link-local or multicast address, and IPv4-mapped IPv6 is unwrapped first. The connection goes to the vetted IP, with the original name kept in `Host` and TLS SNI (`sni_hostname`), so httpx never resolves the name a second time. Also: `trust_env=False`, redirects followed by hand (at most 3) with every hop re-vetted, fail-fast on an oversized `Content-Length`, a size cap while streaming, one deadline for the whole fetch, and the body spooled to a temporary file that is deleted after upload. The SDK's own `fetch_url` also spools and checks `Content-Length`. Tests (`tests/test_safe_fetch.py`, 11): pinned IP plus Host/SNI; public 302 to `127.0.0.1` refused; rebinding resolver (public, then `169.254.169.254` on the second resolution) refused after one request; mixed answers refused; proxy env vars ignored (with `trust_env` the mock transport would be bypassed); Content-Length and streamed caps; bad schemes and literal private IPs.
2. **Docs and the mounted `/mcp`.** Remote examples now use the placeholder `https://mlflow.example.com/mcp`. The README has a "Where the remote endpoint lives" section and says `/mcp` is self-hosted and opt-in: install `mlflow-es-mcp` in the API image, set `PYCARET_MCP_ENABLED` and `PYCARET_MCP_ALLOWED_HOSTS`, and add the nginx `location = /mcp`. It is not enabled on app.mlflow.es.
   **Choice: in-process dispatch, not loopback.** `mlflow_es_mcp/inprocess.py` has a sync httpx transport that hands each REST request to the API's ASGI app through `anyio.from_thread.run`. The request carries the outer `/mcp` request's socket peer as `scope["client"]`, plus the edge proxy's `X-Forwarded-For`, `X-Real-IP` and `Forwarded` headers. The API's existing `client_ip` logic (with `PYCARET_TRUST_FORWARDED_FOR`), per-IP limits and the audit log therefore see the same caller as for a direct REST call, and no new header has to be trusted.
   - Rejected: a private "real client IP" header, because it adds a new trust path.
   - Rejected: loopback with exemptions, because per-caller limits would be lost.
   - Tools now run in a dedicated 16-thread anyio limiter. Otherwise a tool thread waiting on an in-process sync route could starve anyio's default pool and deadlock under load.
   - `PYCARET_MCP_API_URL` was removed; `PYCARET_MCP_ALLOWED_HOSTS` and `PYCARET_MCP_ALLOWED_ORIGINS` were added.
   - Test: `test_mcp_mount.py` checks that the audit row of an MCP-triggered upload has `ip_address == "testclient"`, the TestClient peer rather than loopback.
   - The separate container is still documented, for when MCP should scale or be limited independently. There the API sees the container's address, so limits belong at the proxy.
3. **`confirm=true` is a usability guard, not a security boundary.** This is stated in the MCP README (its own paragraph), in the ADR (new bullet), in the release note and in the server instructions. Authorization comes from key scopes, workspace roles and quotas.
4. **Minors.**
   - **Host/Origin validation on by default.** Accepted: loopback plus `MLFLOW_ES_MCP_ALLOWED_HOSTS` / `..._ORIGINS`. Others get 421 (Host) or 403 (Origin); an absent Origin is accepted. Tests cover 421, 403, an allowed origin, no origin, and localhost with no configuration.
   - **mcp-remote example.** Now `--header "Authorization:${AUTH_HEADER}"` with `AUTH_HEADER` set in `env`, so no argument contains a space (the Windows failure).
   - **Deploy preview.** It reads the pipeline (unknown id is a tool error) and lists the workspace's deployments for `slug_available`. It makes no writes; slugs used in other workspaces are only caught on deploy, and the preview says so.
   - **Downloads.** `download_trial` and `download_batch` with a path stream to `<target>.part` and rename on success; failures leave no file. URL downloads spool to disk.
   - **5xx errors.** 5xx bodies are no longer passed to the model, only the status and request id (the reviewer's minor 4).
   - **Windows file handles.** Upload file handles are closed after each attempt (a Windows unlink of the spooled file failed without this).

### DEVAPI contract (coded against `task-devapi-report.md`, not merged)

- **Key header.** The SDK default is now `X-API-Key` (`DEFAULT_API_KEY_HEADER`), still configurable. This tree's API only reads `X-PyCaret-Key`, so two places pin the legacy header, with a comment, until DEVAPI lands: `_build_mcp_app` in `app.py` and the in-process integration test. Both headers are accepted after the merge; the follow-up is to drop the pin.
- **Idempotency.** `runs.create(idempotency_key=None)` and `deployments.batch_predict(idempotency_key=None)` send `Idempotency-Key` (a fresh UUID, or the caller's value), reused on every retry. Requests carrying the key are retried like idempotent ones: on 500/502/503/504, on read timeouts and transport errors, and on 409 (the server's "same key in progress"). POSTs without a key (register, deploy, upload, create workspace) are still never resent after a 5xx.
- **Rate limits.** `client.rate_limit` holds `{"limit", "remaining", "reset"}` from `X-RateLimit-*`. `Retry-After` was already honoured.
- **Predictions.** `Prediction.values` flattens `[{index, prediction, probabilities?}]` (the deployment shape) or bare values (the trial shape).
- **Keys.** `auth.create_api_key` documents that minting needs a session and lists the scope vocabulary.
- **REST docs.** The READMEs point at `/api/docs` and `/api/v1/openapi.json`.
- **Scopes.** Each MCP tool carries `_meta["mlflow.es/scope"]`; the server instructions tell the model that a 403 means a missing scope.

| Tool | Scope needed |
|---|---|
| `list_projects`, `list_datasets`, `describe_dataset`, `get_run_status`, `get_leaderboard`, `get_drift_report` | `read` |
| `predict` | `predict` (or `write`) |
| `upload_dataset`, `start_training_run`, `register_model`, `deploy_model` | `write`. Previews of register and deploy only read, so they work with `read`. `auth_mode=public` also needs the workspace admin role. |
| (none) | `admin` is never needed; no MCP tool touches `/admin/*` or mints keys |

### Verification (fix round 1)

| Suite | Result |
|---|---|
| `packages/sdk-python/tests/test_http.py` | 25 passed |
| `packages/sdk-python/tests/test_resources.py` | 19 passed |
| `packages/sdk-python/tests/test_integration_inprocess.py` + `services/api/tests/test_mcp_mount.py` | 4 passed (the e2e now also streams the model to disk and uses `Prediction.values`) |
| `packages/mcp-server/tests/test_tools.py` + `test_http_app.py` | 25 passed |
| `packages/mcp-server/tests/test_inprocess.py` + `test_safe_fetch.py` | 12 passed |

Ruff check and format are clean on every touched file; `uv lock --check` is clean (no dependency changes this round).
