# Design: experiment tracking from your own code ("from code" runs)

Branch feat/studio-v2-tracking. Surfaces: web, REST, (MCP: not in this task, see open questions).

## What
A developer who trains in a notebook or script logs a run (params, metrics over steps, tags, files,
final status) over HTTP with a workspace API key and sees it in the project's runs list next to the
AutoML runs, with a run page (params, step charts, files), a compare view and, for ONNX files, a
way to deploy through the existing deploy path.

## Data model (migration `d7a1c3e5b9f2`, on top of `b3e7c1a9d5f2`)
- `runs.source` (nullable `String(16)`): `"code"` for tracked runs, NULL for AutoML runs.
- `experiments.task = "tracking"` for experiments created by this feature (not a TaskType: the
  create-experiment route still rejects it; the UI hides the "train" actions for them).
- `tracking_runs` (run_id PK/FK, workspace_id, name, counters: params, tags, metric_points,
  metric_keys, files, file_bytes, last_metric_key/value).
- `tracking_kv` (run_id, kind `param|tag`, key) PK, value text.
- `tracking_metrics` (id, run_id, key, value, step, ts_ms) index (run_id, key, step).
- `tracking_files` (id, run_id, name = relative path, uri in the object store, size, sha256,
  content_type) unique (run_id, name).
Status: `running` -> `succeeded | failed | cancelled` (cancelled = killed).

## Native REST API (`/api/v1/tracking`, tag `tracking`)
| call | purpose |
|---|---|
| POST /tracking/experiments `{project_id, name}` | get-or-create an experiment (always 201; `created` says whether it was new) |
| GET /projects/{id}/tracking/experiments | list |
| POST /tracking/runs `{experiment_id, name?, tags?, params?}` | create a run (status running) |
| GET /tracking/runs/{id} | run + params + tags + last value of each metric + files |
| POST /tracking/runs/{id}/params, /tags, /metrics | log (batch endpoint takes all three: `/log-batch`) |
| GET /tracking/runs/{id}/metrics?key= | history (step, ts) of one or every metric, downsampled to `max_points` |
| POST /tracking/runs/{id}/finish `{status}` | succeeded / failed / cancelled |
| PUT /tracking/runs/{id}/files/{path} (raw body) | upload a file; GET same path downloads; GET /files lists |
| POST /tracking/runs/{id}/models `{file, name, input_columns?, classes?}` | register an ONNX file as a workspace model (deployable) |
| GET /tracking/compare?run_id=a&run_id=b | params diff + final metrics + series |

Roles: same as the rest: project editor to write, viewer to read. API key scope `track`.

## Auth, scope, demo
- New key scope `track`: allows the mutating tracking routes (and the compat routes) and nothing else.
  `write` implies `track` (it already implies everything the product writes). Reads of tracking
  routes accept `read` or `track`. A key still acts as its user, so project roles apply.
- Compat clients send the token as `Authorization: Bearer pck_...`; the tracking dependency accepts
  that for the compat routes only (a `pck_` bearer is resolved as an API key; a JWT works as usual).
- Demo accounts: 403 `demo_restricted` on every write route of both surfaces (demo.py).

## Caps (settings, all `PYCARET_TRACKING_*`)
params/run 500, tags/run 100, key 250 chars, param value 6000, tag value 5000, metric keys/run 500,
metric points/run 100 000, batch: 1000 metrics + 100 params + 100 tags, file 100 MB (and the plan's
per-dataset size), files/run 500, file bytes/run 500 MB, plus the workspace storage plan
(`check_storage_left`; tracking file bytes count in `_artifact_bytes`). Rate limits: the per-key
limit (600/min) already applies; additionally per user 1200 tracking writes/min, 600 new runs/h.
Non finite metric values are refused (JSON cannot carry them).

## Models and pickles (safety stance)
The server never unpickles anything a user sent. Serving loads pickles with cloudpickle, so a
user pickle would run code on our server: pickle / joblib files are stored as ordinary downloadable
files (always `application/octet-stream`, `attachment`, `nosniff`) and refused by the register
call with 422 `tracking_pickle_not_deployable`. ONNX is data, not code: the register call checks
it with `onnx` (no external-data tensors that could read server files) and `onnxruntime`
(loads, has inputs), then writes a server-made pickle of `OnnxPipeline` (our class, holding the
ONNX bytes) and a `Pipeline` row, so the unchanged deploy / predict / batch path serves it.
Input: one named input per column, or one tensor input plus `input_columns`. Needs the `export`
extra (`onnx`, `onnxruntime`); without it 503 `tracking_onnx_unavailable`.

## Compatibility layer (`/api/2.0/mlflow/...`, tag `tracking-compat`)
Wire format of the open-source MLflow tracking REST protocol, core logging calls only:
experiments/create, experiments/get-by-name, experiments/get, runs/create, runs/get, runs/update,
runs/log-metric, runs/log-parameter, runs/set-tag, runs/log-batch, metrics/get-history. Errors use
`{"error_code","message"}`. Naming: the experiment name `project/name` picks a project of the
workspace; a plain name goes to the project "Code runs" (created on first use). The workspace is the
key's workspace; an unbound key works only when the user belongs to exactly one workspace
(else 400 `tracking_workspace_ambiguous`).
NOT supported (404): runs/search, runs/delete/restore, experiments/search/update/delete,
model registry, logged models, artifact upload through the MLflow artifact API, basic auth,
log-inputs, tags delete, metrics bulk-interval. Use `/api/v1/tracking` for files.

## UI (en + es)
- Project runs list: badge "From code" and a name column for tracked runs; checkbox to pick 2-6 code
  runs, "Compare" button.
- `/runs/:id` for a code run: header (name, status, who, duration), tabs Metrics (line charts per
  metric over step, hover values), Params and tags (tables), Files (list + download + register ONNX),
  plus an "How to log" help card with curl/requests/fetch examples (plain HTTP).
- `/workspaces/:ws/projects/:p/tracking/compare?runs=a,b`: params diff table (differing rows first),
  final metrics table, overlayed charts per metric (one colour per run).
- Account > API keys: the "Tracking" scope option with HelpTip.

## Brand (owner decision)
The compat layer is described as "compatible with the open-source MLflow tracking REST protocol"
(nominative use, only for the subset implemented and tested). No "MLflow" in the product name, logo
or as our own feature name; UI says "log from your code" and mentions the protocol only in the help
text of the compatibility section.

## Open questions
- MCP tools for tracking (list runs / compare) not built here.
- Tracking experiments appear in the experiments list with task `tracking`.
- Ingress: `/api/2.0/` must route to the API (same upstream as `/api/v1/`).
