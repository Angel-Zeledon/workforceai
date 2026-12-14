# WAVE13-NOTEBOOKS report

Branch `feat/studio-v2-notebooks` (from int20 dc771df7). Design: `design-notebooks.md`. No VPS runs. Tests were written, not run (local static checks only), except the pure unit file (`test_notebook_servers_unit.py`, 51 passed locally) and `test_error_codes.py` (7 passed).

## Delivered
- Real server-side notebooks: one Jupyter (or code-server) server per user and workspace on the workspace's compute agents. Agent runtime (prod: command queue plus outbound WebSocket tunnel, no inbound ports) or docker (dev). Never on the API host in prod (config validation enforces it).
- Sizes small..xlarge and gpu-small, limited by plan and by agent hardware; idle auto-shutdown, max age, persistent per-user home volume; hours metered per workspace-month.
- Kernels pre-authenticated: short-lived, workspace-bound key (scopes write+track, or read+track), written to `~/.config/mymlflow/credentials.json`, refreshed before expiry, revoked on stop. Kernel keys cannot start/open servers or mint keys.
- Proxy through the API with HMAC tickets and an HttpOnly cookie scoped to the proxy path, separate notebook origin, WebSocket relay with Origin check, body cap, platform credentials stripped.
- Audit: notebook.server.start/running/stopping/stop/idle_stop/failed/open, lite key, device approve/token, version restore.
- Evaluation caps: 1 server, 40 h/month, 30 runs/month, 2 CPU, 4 GB, 50 versions; none on licensed installs.
- Management: immutable versions with dedup and retention, diff, restore; git push/pull via git_repos; parameterised jobs (parameters / injected-parameters tags) run in a hardened throwaway papermill container on an agent, output stored; schedule kind `notebook_run`; pipeline-step description; .py export.
- CLI device sign-in (`/auth/device/*`, 30-day key), `mymlflow` CLI, SDK `client.notebooks`, credentials-file fallback.
- JupyterLite: `mlflow_es_lite` pure-Python wheel built by `infra/notebooks/build_lite_sdk.py`, optional API origin in CSP, 8 h read-only key, limits banner.
- Web UI (en+es), MCP read tools, docs (`docs/notebooks`), Dockerfile.notebook-server, Caddy example.

## Dependencies and licenses
No new API dependencies. Image only: jupyterlab, jupyter-server, ipykernel, papermill, nbclient (BSD-3); code-server optional (MIT).

## Notes for integration
- PIPEDAG: a `kind: "notebook"` step calls `pycaret_server.notebooks.jobs.submit_run` (see `GET /notebooks/{id}/pipeline-step`).
- Tunnel broker is in-process: multi-replica API needs a Redis broker (or sticky routing for `/tunnel` and `/proxy`).
- Kubernetes: `runtime.kubernetes_manifests` is a builder only; a controller is not wired.
- Reaper uses APScheduler; leader lock is wave12 work.
- Migration `n1b3d5f7a9c2` (down `f1a3c5e7b9d2`).
- Existing Notebooks/NotebookEditor/NotebooksLite vitest files now render new banners/actions and need a run.
- Run at the end: pytest `test_notebook_*`, `test_public_api`, `test_session33_notebooks`, `test_notebooks_*`; vitest web; sdk-python and mcp-server tests.

## DONE / NOT DONE (wrap-up)
DONE (committed on feat/studio-v2-notebooks: cf3a4ffd web, 2548da1b backend+tests, 7e167415 SDK/CLI/lite/infra/MCP/docs, ecfddba3 allow-origin fix):
- Everything listed under "Delivered" above. No edits under docs/revamp (verified, diff vs dc771df7 empty).
- Locally run: unit file (51 passed), test_error_codes (7 passed), ast/json/control-char checks.

NOT DONE:
- Redis-backed tunnel broker (controller request): the broker is still in-process, so multi-replica API needs sticky routing for `/agent/notebooks/servers/*/tunnel` and `/notebook-servers/*/proxy` until this lands. Planned design: owner key `nbt:owner:{server_id}` (TTL, refreshed), pub/sub channel per replica, a RemoteConnection (TunnelConnection subclass with replica-prefixed stream ids) publishing frames to the owner, owner routes agent frames back by stream id; `broker.resolve()` async used by proxy.py; gated on runs_backend == "redis"; test with two brokers sharing fakeredis (BSD; add to dev deps). Helm note to add alongside.
- Helm notes for notebooks (agent flag, origin, ingress for nb origin).
- Not run: API tests (test_notebook_servers_api, test_notebook_management_api), SDK/MCP/web tests, existing Notebooks/NotebookEditor/NotebooksLite vitest, test_public_api.
- Possible follow-up: CLI key scopes (write+track) vs routes needing session; confirm entrypoint health path `<base>/api/status`.

## Session 2026-12-09 (Mac)
Built (branch feat/studio-v2-notebooks):
- Tunnel broker with a pluggable bus: `notebooks/tunnel_bus.py` (`MemoryBus` fake, `RedisBus` via redis.asyncio, late import) and `TunnelBroker` in `notebooks/tunnel.py`. Owner key `nbt:owner:{server_id}` (TTL, compare-and-refresh Lua), channels `nbt:in:{replica}` / `nbt:out:{replica}`. Another replica gets a relaying `TunnelConnection` (stream ids `<replica>.<n>`); the owner routes agent frames back over one ordered outbox. `broker.resolve()` (async) is used by `proxy.py`; the agent tunnel route uses `aregister/aunregister`. Default (`auto` + RUNS_BACKEND=inprocess) is the old in-process behaviour. `server_view.connected` uses status when distributed.
- `stop_idle_notebooks(db, older_than, workspace_id=None)` in `notebooks/servers.py` (seam for repro/costs; reason `idle`, audit `notebook.server.idle_stop`, commits, returns ids). No HTTP endpoint added.
- Tests (not run): `services/api/tests/test_notebook_tunnel_broker.py` (two/three replicas over MemoryBus: http, websocket, isolation, owner moves/clears, lost tunnel error, settings, idle stop). No fakeredis (not a dev dep); the bus fake is in-module.
- Docs en+es (`docs/notebooks/README*.md`: multi-replica + idle seam), Helm `values.yaml` commented env lines (no sticky sessions needed).
New env vars: `PYCARET_NOTEBOOK_TUNNEL_BROKER` (auto|memory|redis, default auto), `PYCARET_NOTEBOOK_TUNNEL_OWNER_TTL_SECONDS` (default 30, 6-600). No new deps (redis>=5 already in the `redis`/`prod` extra), no migration.
NOT DONE / notes: real Redis path untested (no Redis in static session); if the owner replica dies mid-stream, in-flight relayed streams end by timeout (60 s); agent-lost does not publish a close. Streams opened before an owner move are not migrated. Ingress still needs WebSocket + long read timeout for the notebook origin.
Seam: repro/costs should call `stop_idle_notebooks` from its scheduler tick.

## Branch tests (Docker) 2026-12-09
Branch runs cancelled; covered by campaign c1.
