# mlflow-es-mcp: the MCP server behind `/mcp`

> **Internal package. Not published on any package index.** Users never install
> it: they connect to the hosted server at `https://labs.mymlflow.com/mcp`
> (self-hosted: `https://<your-domain>/mcp`) with an API key. Do not publish it
> and do not tell anyone to `pip install` or `uvx` it: the names `mlflow-es` and
> `mlflow-es-mcp` are not registered, so whoever registers them would be
> running code on that person's machine.

Lets any [Model Context Protocol](https://modelcontextprotocol.io) client work
with a mymlflow.com workspace: find data and models, train, register, deploy and
predict. Every tool call is an ordinary REST call made with the caller's own
API key, so scopes, workspace roles and evaluation caps apply exactly as in the
app. The server holds no credentials.

## Connect

Create an API key in the app (**Account > API keys**, `pck_...`) with the
narrowest scopes that do the job. An agent that only uses models needs just
`predict`. A key can also be limited to one workspace.

```bash
claude mcp add --transport http mlflow https://labs.mymlflow.com/mcp \
  --header "Authorization: Bearer pck_..."
```

```json
{
  "mcpServers": {
    "mlflow": {
      "type": "http",
      "url": "https://labs.mymlflow.com/mcp",
      "headers": { "Authorization": "Bearer ${MLFLOW_API_KEY}" }
    }
  }
}
```

Clients that only accept OAuth for remote servers (for example the built-in
connectors of Claude Desktop and claude.ai) cannot send a key header; use a
client that can, or the `mcp-remote` bridge.

## Tools

| Tool | What it does | Hints | Scope |
|---|---|---|---|
| `list_workspaces` | Workspaces the key can use | read-only | `read` |
| `list_projects` | Workspaces and their projects | read-only | `read` |
| `list_datasets` | Datasets in a workspace (rows, columns, trainable) | read-only | `read` |
| `describe_dataset` | Profile: types, missing values, quality, leakage, suggested task | read-only | `read` |
| `list_pipelines` | Training pipelines designed in a project | read-only | `read` |
| `list_runs` | Training runs of a project with their best model | read-only | `read` |
| `tracking_list_experiments` | Experiments that hold runs logged from code | read-only | `read` |
| `tracking_search_runs` | Search tracked runs by filter and order (params, last metric values) | read-only | `read` |
| `tracking_get_run` | One tracked run: params, tags, metrics, notes, datasets, models, files | read-only | `read` |
| `tracking_metric_history` | A metric over steps for one tracked run | read-only | `read` |
| `tracking_compare_runs` | Params and metrics of 2 to 20 tracked runs side by side | read-only | `read` |
| `tracking_list_reports` | Saved experiment reports of a workspace | read-only | `read` |
| `get_run_status` | Run status and per-trial progress | read-only | `read` |
| `get_leaderboard` | Ranked trials with CV metrics; best trial id | read-only | `read` |
| `get_automl_insights` | Leaderboard insights: CV vs holdout, time, latency, size, recommendations | read-only | `read` |
| `get_model_blueprint` | A trained model as a graph of steps with parameters | read-only | `read` |
| `get_automl_search_log` | What the AutoML search tried and why it stopped | read-only | `read` |
| `get_model_documentation` | Technical documentation of a model (HTML, from the workspace template) | read-only | `read` |
| `list_models` | Registered model versions that can be deployed | read-only | `read` |
| `list_deployments` | Deployed models the key can call | read-only | `predict` or `read` |
| `describe_deployment` | Input columns, types, categories and an example request | read-only | `predict` or `read` |
| `predict` | Score rows (up to 1000) | logged | `predict` |
| `get_drift_report` | Latest drift report and score history | read-only | `read` |
| `check_model_on_new_data` | Score new labelled data with a trained model or deployment: original vs new metrics, verdict, business view, input drift (nothing is retrained) | starts a background check | `write` |
| `get_new_data_check` | Status and result of a check on new data | read-only | `read` |
| `list_validation_reports` | Validation and monitoring reports of a model or deployment, with their traffic lights | read-only | `read` |
| `get_validation_report` | Every test of one report (value, light, limits), the conclusion and its hash check | read-only | `read` |
| `get_model_validation` | Independent validation status of a deployment: validator, findings, emergency override | read-only | `read` |
| `get_reason_codes` | Adverse-action reason code table of a deployment (codes, texts, method, last check) | read-only | `read` |
| `list_feature_views` | Feature store catalogue: features, entity keys, freshness, drift | read-only | `read` |
| `get_feature_view` | One feature view: features, statistics, drift, freshness, what uses it | read-only | `read` |
| `get_online_features` | Newest published feature values for up to 100 entities | read-only | `read` |
| `get_feature_store_backends` | Online stores of the server (database, Redis), cache settings | read-only | `read` |
| `list_feature_streams` | Streaming feature ingestions of a view: state, rows, rejections | read-only | `read` |
| `list_feature_transforms` | On-demand transform sets with their formulas | read-only | `read` |
| `list_quarantined_rows` | Rows a validation suite set aside, with the rules they broke | read-only | `read` |
| `get_training_set_sql` | Warehouse SQL of a point-in-time training set, or why it cannot run there | read-only | `read` |
| `list_training_jobs` | Training jobs of a workspace (your own code on your compute agents): status, nodes, GPU hours, package | read-only | `read` |
| `get_training_job` | One training job: nodes, error, last log lines, tracking run, package and registry version | read-only | `read` |
| `list_compute_pools` | Managed compute pools of a workspace: node size, GPUs, spot, nodes up, work waiting, clusters (no credentials) | read-only | `read` |
| `get_compute_usage` | Per project: compute quota and priority, what it uses now, GPU hours this month, work waiting | read-only | `read` |
| `list_model_packages` | Model packages (trained by a job or imported): flavor, origin, serving status, registry version | read-only | `read` |
| `list_training_environments` | Environment versions for training jobs: kind, Python, GPU, spec, archived | read-only | `read` |
| `list_environment_builds` | Container images agents built or pulled for an environment version: digest, source, base image, size, uses | read-only | `read` |
| `get_training_registry` | The container registry agents push built environment images to: address and user name (never the password) | read-only | `read` |
| `get_model_monitor` | Model-monitoring settings, baseline, rules and last run of a deployment | read-only | `read` |
| `list_monitor_windows` | Monitoring windows with their metrics (drift, quality, accuracy) | read-only | `read` |
| `list_monitor_alerts` | Alerts opened by the monitoring rules | read-only | `read` |
| `list_prediction_explanations` | Sampled explanations of production rows | read-only | `read` |
| `get_rai_overview` | What can be assessed for a model (explanations, error analysis, balance) | read-only | `read` |
| `get_rai_scorecard` | Responsible AI scorecard of a model as data | read-only | `read` |
| `get_run_reproducibility` | Data hash, code commit, environment, seeds and determinism warnings of a run, plus its reproductions | read-only | `read` |
| `get_run_cost` | What a run cost, per trial | read-only | `read` |
| `get_deployment_cost` | What serving a deployment costs (month, last 30 days, per day) | read-only | `read` |
| `get_cost_summary` | Compute and LLM cost of a workspace over a period, grouped | read-only | `read` |
| `check_fairness` | Per-group results and bias checks on the holdout (stored for the model report) | stores the analysis | `write` |
| `get_fairness_summary` | Stored fairness evidence of a model version (stable JSON: decision-level rates, four-fifths flags, monitoring history) | read-only | `read` |
| `upload_dataset` | New dataset from a URL or inline CSV | writes | `write` |
| `start_training_run` | Experiment + compare run | costly, `confirm` | `write` |
| `register_model` | Register a trial (best by default) as a model version | `confirm` | `write` (preview: `read`) |
| `deploy_model` | Online endpoint for a registered version | costly, `confirm` | `write` (preview: `read`) |

`write` implies `read` and `predict`. Each tool advertises its scope in `_meta`
as `mymlflow.com/scope`; the API enforces it.

There are **no delete tools**, and no tool can make an endpoint public (only a
workspace admin can, in the web app). Tools marked `confirm` change nothing
unless called with `confirm: true`; without it they return a preview.

**`confirm` is a usability guard, not a security boundary.** A model can send
`confirm: true` on the first call. What a caller can do is decided on every
call by the key's scopes, its owner's role and the evaluation caps. Give an assistant
the least-privileged key and keep your client's per-tool approval on.

## How it is hosted

The platform API serves it at `/mcp` when `PYCARET_MCP_ENABLED=true`
(`services/api/pycaret_server/app.py`). `infra/docker/Dockerfile.api` installs
this package and `packages/sdk-python` from the repository, and
`infra/docker/nginx.ui.conf` routes `/mcp`. Deploy steps and the smoke test are
in `OPERATIONS.md`, section "Hosted MCP endpoint".

- **Stateless Streamable HTTP, JSON responses.** No session to pin, so any
  number of API processes can answer. `POST` only: `GET` and `DELETE` get 405.
- **Admission** (`pycaret_server/mcp_gate.py`) runs before any MCP code:
  `Authorization: Bearer pck_...` checked against the database on every
  request (no cookies, no session tokens, no query string), demo and
  unverified accounts refused, per-IP and per-key rate limits, a tight limit
  on rejected keys, and at most 4 calls in progress per key and process.
- **Host and Origin** must be allowlisted (421 / 403): loopback, the host of
  `PYCARET_PUBLIC_BASE_URL`, and `PYCARET_MCP_ALLOWED_HOSTS` / `_ORIGINS`.
- **REST calls are dispatched in process** into the API's ASGI app with the
  caller's socket address and proxy headers, so per-IP limits and the audit
  log see the real caller. Tools run in their own 16-thread pool and never
  retry, so they cannot starve the API. The audit log shows
  `mlflow-es-mcp/<version>` as user agent; the MCP envelope is not stored.
- **Results are data.** Each one starts with `data_notice`; control, bidi and
  Unicode tag characters are removed, strings over 500 characters are cut, and
  a result over 200,000 characters is refused. 5xx bodies are never passed on.
- **Ids are validated** before they reach a URL path.
- **Egress** happens in one place, `upload_dataset(url=...)`: every hop is
  resolved once, all answers must be public, the connection is pinned to that
  address, at most three redirects, no proxy variables, 25 MB
  (`PYCARET_MCP_MAX_URL_UPLOAD_BYTES`), two downloads at a time, and only after
  the caller's access to the workspace was checked.

## Development

Two more transports exist for development: a local stdio server (one user,
may read local files) and a standalone HTTP server.

```bash
MLFLOW_ES_API_KEY=pck_... MLFLOW_ES_URL=http://127.0.0.1:8020 uv run mlflow-es-mcp
MLFLOW_ES_URL=http://127.0.0.1:8020 uv run mlflow-es-mcp --transport http --port 8765
uv run --no-sync pytest packages/mcp-server/tests -q
```

The standalone server has no admission control of its own: do not expose it.

| Variable | Used by | Default |
|---|---|---|
| `MLFLOW_ES_URL` | both | `https://labs.mymlflow.com` |
| `MLFLOW_ES_API_KEY` | stdio | required |
| `MLFLOW_ES_API_PREFIX` | both | `/api/v1` |
| `MLFLOW_ES_API_KEY_HEADER` | both | `X-API-Key` |
| `MLFLOW_ES_MCP_ALLOWED_HOSTS` / `_ORIGINS` | HTTP | loopback only |

`mlflow-es` (the internal client, `packages/sdk-python`) is deliberately not in
this package's `dependencies`; it is a uv workspace source in the `internal`
dependency group. `tests/test_packaging.py` keeps it that way.
