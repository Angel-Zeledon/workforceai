# Design: experiment tracking at parity (TRACKSRV, wave 12)

Branch feat/studio-v2-tracksrv (worktree sv2-tracksrv, from int20 dc771df7). Own implementation from the
behaviour public docs describe (MLflow tracking REST reference, W&B / Comet / Azure ML / Vertex Experiments
concept pages). No `mlflow` package (not even for tests), no copied code, docs text or UI.

## What exists (found, extended, not duplicated)
- `tracking/service.py` + `api/tracking.py` (`/api/v1/tracking`): experiments (task `tracking`), runs
  (`Run.source="code"` + `tracking_runs` counters), params/tags (`tracking_kv`), metric points
  (`tracking_metrics`), files (`tracking_files`, object store, streamed upload, 50 MB/file), ONNX register
  (sandboxed) -> `Pipeline`, compare 2-6, caps + rate limits + plan_scale (0.1 on evaluation).
- `api/tracking_compat.py` (`/api/2.0/mlflow`): 11 logging calls; Bearer `pck_` keys; protocol error body.
- Registry `RegisteredModel` / `RegisteredModelVersion` (staging/production/archived, approvals, rollback).
  Danger found: `batch_predictions.py` unpickles `version.stored_path` -> a registry version made from user
  files must never be loadable: new `deployable` flag + guard in deploy-from-version, challengers, batch.
- `Dataset` (versioned snapshot of a DataSource) = "dataset version" to link runs to (dataval branch adds
  more; we only reference `datasets.id`).
- Object store: `presigned_url()` exists (S3 signs, local returns None).
- `model_report/pdfdoc.py`: own PDF writer (no dependency) -> report PDF export.
- SDK `mlflow_es` (AutoML only), MCP server `packages/mcp-server/mlflow_es_mcp` (no tracking tools).
- Web: `TrackedRunPage`, `TrackingCompare`, `components/tracking/StepLineChart`, `ProjectRuns` badge.

## Data model: ONE migration `c4e8a2f6d1b3` on `f1a3c5e7b9d2` (reversible, SQLite batch ops)
- `tracking_runs` + `parent_run_id` (FK runs SET NULL, index), `notes` Text, `deleted_at` DateTime.
- `tracking_experiments` (experiment_id PK FK CASCADE, workspace_id FK CASCADE idx, tags JSON, deleted_at).
  Rows are created lazily (get-or-create on first write of tags / delete).
- `tracking_metric_latest` (run_id FK CASCADE, key, value, step, ts_ms; PK run_id+key; idx key+value):
  last value per key (highest step, then latest logged). Maintained in `log_batch`; backfilled in the
  migration from `tracking_metrics`. Used by search/order-by and `final_metrics`.
- `tracking_inputs` (id PK autoinc, run_id FK CASCADE idx, dataset_id FK datasets SET NULL idx nullable,
  name, digest, source_type, source Text, schema JSON, profile JSON, context, created_at;
  unique run_id+name+digest+context).
- `tracking_logged_models` (uuid id, workspace_id, experiment_id FK CASCADE, run_id FK runs SET NULL,
  name, flavor, model_type, status pending|ready|failed, signature JSON, input_example JSON, params JSON,
  tags JSON, metrics JSON, file_count, file_bytes, created_by, timestamps, deleted_at).
- `tracking_model_files` (uuid id, model_id FK CASCADE, name, uri, size_bytes, sha256, content_type;
  unique model_id+name). Bytes count in the workspace tracking bytes (see caps).
- Registry: `registered_model_versions` + `deployable` Bool (server_default true), `source` String(1024),
  `logged_model_id` FK SET NULL, `kv_tags` JSON; `registered_models` + `kv_tags` JSON;
  `registered_model_aliases` (registered_model_id FK CASCADE, alias, version_id FK CASCADE; PK model+alias).
  A version made from a logged model: `deployable=false`, `stored_path="tracking-model:<id>"` (not an
  object-store URI), status `staging`.
- `tracking_reports` (uuid, workspace_id, project_id SET NULL, title, current_version, created_by,
  updated_by, timestamps) + `tracking_report_versions` (uuid, report_id CASCADE, version, title,
  content JSON, note, created_by, created_at; unique report_id+version).
- `tracking_imports` (uuid, workspace_id, project_id, kind mlflow|wandb, source (URL, never the token),
  status queued|running|succeeded|failed|partial, options JSON, counts JSON, error, created_by,
  started_at, finished_at, timestamps).

## Native REST (`/api/v1/tracking`, tag `tracking`; new tags `tracking-reports`, `tracking-import`)
Same auth as today: key scope `track` writes / `read` reads; project editor to write, viewer to read;
demo blocked on writes; registry and import writes need `write`. Every new error coded en+es.

Experiments: `GET /tracking/experiments?workspace_id=|project_id=&view=active|deleted|all`,
`PATCH /tracking/experiments/{id}` {name?, description?, tags?{k:v}}, `DELETE /tracking/experiments/{id}`
(soft), `POST /tracking/experiments/{id}/restore`.

Runs: `POST /tracking/runs` adds `parent_run_id`, `notes`; `PATCH /tracking/runs/{id}` {name?, notes?};
`DELETE /tracking/runs/{id}` (soft), `POST .../restore`; `DELETE /tracking/runs/{id}/tags/{key}`;
`GET /tracking/runs/{id}` adds `parent_run_id`, `notes`, `children` (count), `inputs`, `models`,
`deleted`. `POST /tracking/runs/{id}/inputs` {datasets:[{dataset_id?, name?, digest?, source_type?,
source?, schema?, profile?, context?}]} (dataset_id must be a dataset of the same workspace).
`GET /tracking/runs/{id}/metrics?key=&max_points=` unchanged (points have step + timestamp).

Search: `POST /tracking/runs/search` {experiment_ids[] (1..50) | project_id, filter, order_by[] (<=5),
max_results (1..1000, default 100), page_token, view: active|deleted|all, include: [params,tags,metrics]}
-> {runs:[{id, name, experiment_id, status, started_at, finished_at, duration_ms, parent_run_id,
created_by, params{}, tags{}, metrics{k:value}}], next_page_token, total}.
Filter language (`tracking/search.py`, own parser): clauses joined by `AND`; left side
`metrics.<k>` | `params.<k>` | `tags.<k>` | `attributes.<a>` | `datasets.<name|digest|context>`
(keys with spaces/dots in backticks or quotes); operators `= != < <= > >=` (metrics/numeric attrs),
`= != LIKE ILIKE IN NOT IN` (strings), `IS NULL` / `IS NOT NULL`; values: numbers, 'single' or "double"
quoted strings, `('a','b')` lists. Attributes: run_id, run_name, status (accepts our names and
RUNNING/FINISHED/FAILED/KILLED), start_time, end_time (ms), duration, user_id, parent_run_id,
experiment_id. order_by: `<field> [ASC|DESC]`, runs without the key last; tie-break start_time DESC, id.
Page token = opaque base64 JSON {offset, fp} (fp = hash of the query; mismatch -> 400). Coded 422
`tracking_search_invalid` with `position`/`reason` params. Max 20 clauses.

Artifacts: existing `PUT/GET /runs/{id}/files/{path}`; new `GET /runs/{id}/artifacts?path=<dir>` (one
level: dirs + files, like a file browser), `DELETE /runs/{id}/files/{path}`,
`GET /runs/{id}/files-url/{path}` -> {url, expires_in, direct} (presigned object-store URL when the store
signs, else the API download URL), `GET /runs/{id}/preview/{path}` -> {kind: image|csv|json|text|html|
confusion_matrix|binary, ...} (CSV: first 200 rows x 50 cols parsed with csv module; JSON <= 2 MB parsed;
text/html <= 1 MB returned as text; images: kind image + URL of `raw`), `GET /runs/{id}/raw/{path}`
inline ONLY for png/jpeg/gif/webp (+ `Content-Security-Policy: sandbox`, nosniff); everything else stays
attachment. HTML is rendered by the UI in `<iframe sandbox srcdoc>` (no scripts, no same-origin).
Confusion matrix convention: a JSON file `{"labels":[...], "matrix":[[...]]}` under
`confusion_matrices/<name>.json` (SDK `log_confusion_matrix`).

Logged models: `POST /tracking/models` {experiment_id?, run_id?, name, flavor, model_type?, signature?,
input_example?, params?, tags?} (status pending), `PUT/GET /tracking/models/{id}/files/{path}`,
`GET /tracking/models/{id}/artifacts?path=`, `POST /tracking/models/{id}/finalize` {status ready|failed},
`GET /tracking/models/{id}`, `GET /tracking/experiments/{id}/models`, `DELETE /tracking/models/{id}`,
`POST /tracking/models/{id}/register` {registered_model_name, description?, tags?} -> registry version
(`deployable=false` unless it is an ONNX that goes through the existing sandboxed ONNX path: phase 2).
Signature JSON: {inputs:[{name,type}], outputs:[...]}; input_example <= 64 KB JSON.

Compare: `GET /tracking/compare?run_id=...` now 2..20 runs; adds `attributes` and per run
`confusion_matrices` (file names) and `system_metrics` keys (keys starting `system/`).

Reports (tag `tracking-reports`): `GET/POST /workspaces/{ws}/tracking/reports`,
`GET/PUT/DELETE /tracking/reports/{id}` (PUT = new version), `GET /tracking/reports/{id}/versions`,
`GET /tracking/reports/{id}/versions/{n}`, `GET /tracking/reports/{id}/export?format=html|pdf&version=`.
Content = {blocks:[{type: markdown, text} | {type: chart, run_ids[], metric, x: step|time, smoothing,
log_y} | {type: table, run_ids[], columns[]} | {type: params_diff, run_ids[]} | {type: scatter,
run_ids[], x, y} | {type: parallel, run_ids[], columns[]}]} (<= 100 blocks, <= 256 KB, <= 20 runs per
block, runs must be visible to the reader). "Live": the UI loads current run data; export renders a
snapshot (HTML self-contained with inline SVG, no scripts; PDF via `pdfdoc`). Viewer reads, editor writes.

Import (tag `tracking-import`, `write` scope): `POST /workspaces/{ws}/tracking/imports/mlflow` {url,
token?, username?, password?, project_id, experiment_names?[], max_runs (<=5000), include_artifacts,
include_models} -> job (background thread, own REST client, SSRF-guarded like URL data import, per-file
and total byte caps, timeouts); `POST /workspaces/{ws}/tracking/imports/wandb` (multipart: runs CSV
export and/or JSON history files) ; `GET /workspaces/{ws}/tracking/imports`, `GET /tracking/imports/{id}`.
Credentials are used for the job only, never stored.

## Compatibility (`/api/2.0/mlflow`, `/api/2.0/mlflow-artifacts`) — "compatible with clients that speak
the MLflow REST protocol" (descriptive use only)
Add: experiments/search, update, delete, restore, set-experiment-tag; runs/search, delete, restore,
delete-tag, log-inputs, log-model (stored as a tag, like the reference), runs/outputs;
metrics/get-history (paginated), metrics/get-history-bulk-interval; artifacts/list;
`mlflow-artifacts/artifacts/<exp>/<run>/artifacts/<path>` GET/PUT/DELETE + list
(`artifact_uri = mlflow-artifacts:/<exp>/<run>/artifacts`), logged models (create, get, finalize,
delete, search, tags set/delete, params, artifact list/up/download under
`mlflow-artifacts:/<exp>/models/<id>/artifacts`); registered-models (create, get, rename, update,
delete, search, get-latest-versions, set/delete tag, alias set/delete/get), model-versions (create, get,
update, delete, search, transition-stage, set/delete tag, get-download-uri). Stage map: None/Staging ->
staging, Production -> production (governance: admin only, same as direct promote), Archived ->
archived. Tag `mlflow.parentRunId` -> parent_run_id, `mlflow.note.content` -> notes,
`mlflow.runName` -> name. Tests: hand-written request/response fixtures (JSON files), no mlflow package.

## SDK (`packages/sdk-python/mlflow_es/tracking/`)
`client.tracking`: experiments, runs (start_run context manager, nested), log_param(s)/metric(s)
(batched, background flush thread), set_tag(s), notes, log_artifact(s) (files/dirs), download,
log_input(dataset), log_model (flavor + signature inferred from pandas/numpy + input example) +
register_model, search_runs(filter, order_by) iterator, log_confusion_matrix, log_figure/log_image,
system metrics sampler (CPU, RAM, disk, net via psutil if installed else /proc; GPU via nvidia-smi
query; every 10 s, keys `system/...`), autolog(): sklearn, xgboost, lightgbm, catboost,
pytorch-lightning, keras, HF Trainer — own hooks (patch fit / train / inject callbacks), libs imported
lazily, `disable=True` undoes patches. No new hard dependency (httpx only); psutil optional.

## UI (en+es, HelpTips, light/dark, 375 px)
- Project "Tracking" page `/workspaces/:ws/projects/:p/tracking`: experiment picker, runs table driven by
  search (filter box with syntax help + quick chips), column chooser (attributes/params/metrics/tags,
  saved per experiment in localStorage), sort, group by a param/tag (collapsible groups with counts and
  mean of the sort metric), nested runs expandable, select N -> Compare, delete/restore.
- Run page (code runs): notes (markdown editor, saved), parent/children links, inputs (datasets with
  link), models (logged models + register), metrics tab with smoothing (EMA slider), log scale,
  x = step | time | relative time, system metrics section, artifact browser (tree + preview:
  image/CSV table/JSON tree/text/HTML sandboxed iframe/confusion matrix).
- Compare (2..20): params diff (only differing toggle), metric charts overlaid, parallel coordinates,
  scatter (x/y any param or metric), confusion matrices side by side.
- Reports list + editor (blocks, live charts/tables from selected runs, versions history, export HTML/PDF).
- Import dialog (MLflow server URL + token, or W&B files) with job status.

## Caps (settings `PYCARET_TRACKING_*`; evaluation = `plan_scale` 0.1 + PlanLimits)
New PlanLimits for evaluation: `max_tracking_runs` 2 000, `max_tracking_bytes` 1 GB (shown in usage),
reports 20 / workspace (`tracking_max_reports_per_workspace` 200 x scale), 200 versions per report,
imports 5 / day / workspace, import max runs 5 000 (evaluation 500), import bytes = tracking bytes left.
Search: 1000 results/page, 20 clauses, rate limit reads. Logged models: 50 files, file cap as run files.

## Not done here (interfaces noted)
- Deploying non-ONNX logged models (server never unpickles user bytes; ONNX path is the deploy path).
- Multipart artifact upload of the protocol (large files go through the normal PUT, capped).
- dataval lineage graph: we write `Lineage` edges dataset -> run when a run input names a dataset_id
  (relation `used_by`), via the existing `record_lineage` helper.
