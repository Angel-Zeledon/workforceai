# Design: server-side notebooks, notebook management and IDE (WAVE13-NOTEBOOKS)

Branch `feat/studio-v2-notebooks` (from int20 dc771df7). Migration `n1b3d5f7a9c2` after `f1a3c5e7b9d2`.

## What exists (extended, not duplicated)
- `api/notebooks.py` + `notebooks/{base,docker,local,factory}.py`: `Notebook` rows (content in the object store),
  `NotebookSession` (one docker container per notebook; dev only, no proxy, same `data_dir` for everybody, forbidden in prod
  with public signup). JupyterLite (`infra/docker/Dockerfile.notebooks`, own origin, Pyodide, no SDK, CSP `connect-src 'self'`).
- Compute agents (`agents/*`, `api/agent_protocol.py`): outbound-only, long-poll, token `mlfa_`, train jobs only.
- `git_repos` (`git/service.py`): PAT push of configs, hardened `_git`, egress checks. `ScheduledJob` + APScheduler.
- API keys (`pck_`, hashed, `expires_at`, scopes, workspace binding), SDK `mlflow_es` reads `MLFLOW_ES_URL` / `MLFLOW_ES_API_KEY`.
- Evaluation limits: `PlanLimits` + `billing/account_limits.py`.
The old per-notebook session API stays untouched (dev/legacy). Everything new is additive.

## 1. Real server-side notebooks ("notebook servers")
A **notebook server** = one JupyterLab (Jupyter Server, BSD-3) per (user, workspace), SageMaker-Studio-space / Vertex-instance style.
- `NotebookServer` row: size, image flavor (`jupyterlab` | `code-server`), runtime, agent, status machine
  `pending -> starting -> running -> stopping -> stopped | failed`, idle timeout, activity, home volume name, minted-key id.
- **Runtimes** (`notebooks/runtime.py`), chosen by `PYCARET_NOTEBOOK_SERVER_RUNTIME`:
  - `agent` (production default): the server runs **on one of the workspace's compute agents**. The API never executes user code.
    Work reaches the agent through a **command queue** (`NotebookCommand`, claimed by long poll on `/agent/notebooks/commands/claim`;
    start/stop/refresh-credentials/run-notebook). The agent runs `docker run` with a hardened argv built by
    `build_container_args` (non-root, `--cap-drop ALL`, `no-new-privileges`, pids/mem/cpu limits, optional `--gpus`, named
    per-user volume, **no published port beyond 127.0.0.1 of the agent host**).
  - `docker` (dev/self-host single box): same argv, executed by the API host. Refused when `environment=prod` + public signup (existing rule).
  - `k8s`: `kubernetes_manifests()` renders Pod + PVC (+ NetworkPolicy); applied by the chart's notebook controller (note for integration).
- **No open ports / proxy through the API.** Browser -> API `/notebook-servers/{id}/proxy/...` (HTTP + WebSocket), authenticated by an
  HMAC **proxy ticket** (HttpOnly cookie scoped to that path, 1 h). For `agent` runtime the agent opens an **outbound WebSocket tunnel**
  `/agent/notebooks/servers/{id}/tunnel`; the API multiplexes request/response/ws frames over it (`notebooks/tunnel.py`). For
  `docker` the API reaches `127.0.0.1:port` directly. Jupyter runs with `base_url` = the proxy path and a random token that only the
  API (and agent) know; the API injects it. Only the owner may open a server.
- **Separate origin (XSS isolation).** Notebook output is untrusted JS. `PYCARET_NOTEBOOK_SERVER_ORIGIN` (e.g. `https://nb.mymlflow.com`)
  serves proxy routes only; `open` returns a 60 s `enter` ticket URL on that origin that sets the cookie there. Prod startup
  validation requires it (https, different from the app origin) when servers are enabled. The proxy refuses requests whose `Host`
  is not that origin.
- **Kernel auth.** On start the API mints a **short-lived workspace-bound API key** (`pck_`, name `notebook-server:<id>`, scopes
  `write`+`track` or `read`+`track` for read-only access, TTL `notebook_server_key_ttl_seconds`, default 8 h, never `admin`). It is
  handed to the agent in the (encrypted-at-rest) command payload as `MLFLOW_ES_URL` / `MLFLOW_ES_API_KEY`; the SDK (`mlflow_es`) and
  engine are preinstalled in the image. The key acts as the user, so data-source / project permissions apply unchanged. Revoked on
  stop, renewed by a `refresh_credentials` command before expiry. Kernel keys cannot start servers or mint keys
  (`SESSION_ONLY` route overrides).
- **Idle shutdown + metering** (`reap`, scheduled every minute): activity = proxy traffic + agent-reported Jupyter `last_activity` /
  busy kernels; idle > `idle_timeout_seconds` (default 1 h, min 5 min, max 24 h) or age > max lifetime -> stop. Usage is metered per
  (workspace, month) in `NotebookUsage`.
- **Sizes** (`notebooks/sizes.py`): `small` 1 CPU/2 GB, `medium` 2/4, `large` 4/16, `xlarge` 8/32, `gpu-small` 4/16 + 1 GPU. Overridable
  by JSON setting. Validated against the plan caps and the agent's reported hardware (`info.cpu_count/ram_gb/gpus`).
- **Persistent home**: named volume `mlfes-nb-<ws8>-<user8>` (never shared), reattached on every start.
- **Audit**: `record_event` rows `notebook.server.start|stop|idle_stop|open|failed|limit` with workspace/user/agent/size.
- **Evaluation caps** (PlanLimits, evaluation = hard caps, self-hosted licence = none): `max_notebook_servers` (concurrent per
  workspace) 1, `max_notebook_hours_per_month` 40, `max_notebook_runs_per_month` 30, `max_notebook_cpu` 2, `max_notebook_memory_mb`
  4096, `max_notebook_versions` 50 per notebook. 402/429 with `notebook_*_limit` codes.

## 2. JupyterLite made useful (and honest)
- `packages/sdk-python/mlflow_es_lite`: pure-Python, zero-dependency wheel built by `infra/notebooks/build_lite_sdk.py`, bundled with
  `--piplite-wheels`. Uses `pyodide.http.pyfetch`; the app can show a banner "limits of browser notebooks".
- Opt-in only: `NOTEBOOK_API_ORIGIN` (nginx CSP `connect-src`) + API CORS for the notebook origin. The user creates an **8 h read+track
  key bound to the workspace** (`POST /workspaces/{ws}/notebook-lite-key`, session only) and pastes it with
  `mlflow_es_lite.connect(...)`. Without the origin the module explains why the API is unreachable. Limits are stated in UI + docs:
  no pycaret engine, no GPU, no background execution, 20 MB samples, memory of the tab.

## 3. Notebook management
- **Versions** (`NotebookVersion`): every save appends an immutable version (sha256 dedup, `message`, `source` = save|git|restore|run);
  list/get/restore/diff (cell-level). Retention cap per plan. The existing `PUT /content` keeps its contract and now also records a version.
- **Git sync** (`notebooks/gitsync.py`): reuses `git/service` (hardened `_git`, egress, PAT); `POST /notebooks/{id}/git/push|pull`.
  Outputs are stripped on push by default. Pull imports as a new version (source `git`).
- **Notebook jobs** (`NotebookRun`, papermill-like): `POST /notebooks/{id}/runs {parameters, version?, agent_id?}`. Parameters are
  injected as a cell tagged `injected-parameters` after the cell tagged `parameters` (papermill convention, own implementation);
  the agent runs it with `papermill` (BSD-3, agent image) or `nbclient` fallback, uploads the executed `.ipynb` (+ optional html);
  stored as output with sha256, status/exit, cell errors, duration. **Scheduling** = `ScheduledJob(kind="notebook_run")` through
  the existing scheduler (cron/interval, honours `min_schedule_seconds`). Never executed on the API host: no agent -> `notebook_no_agent` (409).
- **Notebook -> pipeline step** (`notebooks/pipeline_step.py`): `GET /notebooks/{id}/pipeline-step` returns a declarative step spec
  `{kind:"notebook", notebook_id, version, parameters:{name:{type,default}}, outputs, resources}` derived from the `parameters` cell,
  and a `.py` export. **Interface note for PIPEDAG (wave12):** the DAG executor should treat `kind: "notebook"` as a step whose runner
  is `NotebookRunService.submit(notebook_id, version, parameters, agent_id)`; result = `NotebookRun` with `output_uri`.

## 4. IDE
- Image flavor `code-server` (MIT, optional) runs behind the same proxy (same auth/tunnel); JetBrains/VS Code Remote documented via
  **SSH-less** approach: VS Code *Tunnels* are not used; instead `mymlflow` CLI.
- **CLI `mymlflow`** (in `mlflow_es.cli`, entry point): `login` = OAuth-device-style flow (`/auth/device/code`, browser approval page,
  `/auth/device/token` polling; stores a user API key in `~/.config/mymlflow/credentials.json`, 0600), `whoami`, `logout`,
  `servers list|start|stop|open`, `runs submit`, `ide devcontainer` (writes `.devcontainer/devcontainer.json` + `.env.example` for local
  dev with the SDK), `ide vscode` (settings snippet). Docs en+es for local SDK dev.

## Out of scope / notes for integration
- Redis-backed tunnel broker for multi-replica API (broker is in-process; sticky routing or single replica documented). Scheduler leader lock is wave12.
- Image `notebook-server` Dockerfile (`infra/docker/Dockerfile.notebook-server`) is provided; building/publishing is an ops step.
- Helm notebook controller for `k8s` runtime: manifests only.

## New dependencies
None in the API. Image-only: jupyterlab, jupyter-server, ipykernel (BSD-3), papermill (BSD-3), nbclient (BSD-3), code-server (MIT, optional).
