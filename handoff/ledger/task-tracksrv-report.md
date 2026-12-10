# TRACKSRV report — experiment tracking at parity (wave 12)

Branch `feat/studio-v2-tracksrv` (worktree `.worktrees/sv2-tracksrv`), base int20 `dc771df7`, head `f63fc330`, not pushed, worktree clean.
Design note: `LEDGER/design-tracksrv.md`. Agent rules: `LEDGER/brief-tracksrv-agents.md`.

**Nothing was executed.** Per the brief there was no pytest, vitest, tsc, npm or VPS run. Only static checks ran over all 150 changed files: `ast.parse`, `json.load`, a control-character scan, en/es key parity of the changed locales, HelpTips of at most 320 characters, no Spanish `_many` keys, a single Alembic head (`c4e8a2f6d1b3`), and every new ApiError code having en+es strings. Expect a round of small fixes on the first CI run, both pytest and the web typecheck.

## What was built

**Data model (migration `c4e8a2f6d1b3`, after `f1a3c5e7b9d2`, reversible, SQLite batch ops)**
- On runs: `parent_run_id`, `notes`, `deleted_at`.
- New tables:
  - `tracking_experiments` (tags, soft delete)
  - `tracking_metric_latest` (back-filled)
  - `tracking_inputs`
  - `tracking_logged_models` and `tracking_model_files`
  - `registered_model_aliases`
  - `tracking_reports` and `tracking_report_versions`
  - `tracking_imports`
- New registry fields: `deployable`, `source`, `logged_model_id` and `kv_tags`.

**Native API: `api/tracking_v2.py`, plus extensions in `api/tracking.py` and `tracking/service.py`**
- Experiments: lifecycle (list, rename, tag, delete, restore).
- Runs:
  - Nested runs: no loops, depth capped, same workspace only.
  - Notes, soft delete and restore of runs (writes to a deleted run get 409), and tag removal.
- Search with a filter language (`tracking/search.py`): metrics, params, tags, attributes and datasets, with order by and page tokens.
- Dataset inputs, linked to dataset versions through a lineage edge.
- Artifacts:
  - Folder browsing.
  - Previews: image, CSV, JSON, text, HTML (sandboxed in the UI) and confusion matrix.
  - Raster images served inline under a sandbox CSP.
  - Presigned URLs on S3-compatible stores; the local store falls back to the API.
- Logged models: create, streamed file upload, finalize, register.
- Compare: 2 to 20 runs.

**Protocol compatibility ("compatible with clients that speak the MLflow REST protocol")**
- Files: `tracking_compat.py`, `tracking_compat_artifacts.py`, `tracking_compat_models.py`, `tracking_compat_registry.py` and `tracking/registry_compat.py`.
- Experiments and runs: search, lifecycle and the special tags (runName, parentRunId, note.content).
- Metrics, inputs and logging: paged history, bulk interval, batch logging, log-inputs and log-model.
- Artifacts: the proxied artifact service at `/api/2.0/mlflow-artifacts/artifacts` (upload, list, download, delete), with upload caps, an nginx location, scopes and demo rules.
- Logged models.
- Registry: registered models, versions, stages, aliases, tags, search and get-download-uri.
- A second agent checked methods, paths and field names against the public REST reference and fixed two mismatches (`d3005c38`).
- Tests replay hand-written fixtures in `services/api/tests/fixtures/mlflow_protocol/`. The `mlflow` package is not used anywhere, not even in tests.

**Reports** (`api/tracking_reports.py`, `tracking/reports.py`)
- Six block types (markdown, chart, table, params_diff, scatter, parallel) with strict validation.
- Every save is a new version, with pruning.
- Self-contained HTML export with inline SVG and a strict CSP, and PDF export through the in-house `pdfdoc`.
- Exports show only runs the reader may see.

**Import** (`api/tracking_import.py`, `tracking/importer.py`, `tracking/import_wandb.py`)
- From an MLflow-protocol server, through our own httpx client:
  - Imports experiments, runs (with nesting, notes, inputs and metric history), artifacts within the caps, and registry metadata (versions are never deployable).
  - The SSRF guard reuses `security/egress.py`.
  - The token is never stored.
- From W&B CSV and JSON history exports.
- Background job, up to 20 per workspace per day, one running at a time per workspace.

**Python SDK** (`packages/sdk-python/mlflow_es/tracking/`)
- Client and fluent API.
- `log_model` with flavor, signature and input example, and `register_model`.
- System metrics: CPU, RAM, disk and network through `/proc` or psutil, and GPU through `nvidia-smi`.
- Autolog for sklearn (GridSearch children capped at 50), xgboost, lightgbm, catboost, lightning, keras and the HF Trainer.
- Tests use fake modules.

**MCP**: six read tools: `tracking_list_experiments`, `tracking_search_runs`, `tracking_get_run`, `tracking_metric_history`, `tracking_compare_runs` and `tracking_list_reports`.

**Web (en+es)**
- Tracking runs table: filter box, column chooser, group by, nested rows and bulk delete/restore.
- Run page: Notes, Inputs and Models tabs, an artifact browser with previews, and chart smoothing, log y and step/time axes.
- Compare 2 to 20 runs: params diff, overlaid charts, parallel coordinates, scatter, confusion matrices side by side, and system metrics.
- Reports list and editor with versions and export.
- An import dialog, mounted in the Reports header.
- Usage page: the two tracking quotas.
- Registry page: Deploy is hidden for versions made from code.

**Evaluation caps**
- Two new PlanLimits: `max_tracking_runs` (2 000) and `max_tracking_bytes` (1 GB). The cap applied is `min(server cap × plan scale, plan limit)`.
- New usage items: `tracking_runs` and `tracking_storage`.
- Logged-model bytes count toward storage, purge and the artifact size.

**Security**
- Nothing logged from code is ever loaded by the server.
- Versions made from code have `deployable=False` and a sentinel `stored_path`.
- Guards are in deploy-from-version (409 `registry_version_not_deployable`), challengers and `batch_predictions._artifact_uri`.
- Demo accounts:
  - Blocked on every tracking write, including the mlflow-artifacts and workspace reports/imports prefixes.
  - Searches sent as POST are exempt, since they only read.
- Report edits and registry writes need the `write` scope; a `track`-only key cannot do them.

**Docs**
- Four site pages in en and es: track experiments, the MLflow REST protocol, import runs, and reports.
- Release-notes text: see the section at the end of this report (the `docs/revamp/` edit was reverted, per the controller).

## Tests written (not run)

- **Server:**
  - `test_tracking_parity.py`
  - `test_tracking_search.py`
  - `test_tracking_compat_runs.py`
  - `test_tracking_compat_registry.py`
  - `test_tracking_reports.py`
  - `test_tracking_import.py`
  - Updates to `test_tracking.py` (compare cap 20) and `test_tracking_compat.py`.
- **SDK:** `test_tracking_client.py`, `test_tracking_fluent.py`, `test_system_metrics.py`, `test_autolog.py`.
- **MCP:** `tests/test_tools.py`.
- **Web (vitest):**
  - TrackingRuns, runsQuery, ArtifactBrowser, chartMath, StepLineChart options, TrackedRunPage
  - TrackingCompare, ParallelCoordinates, ScatterPlot, compareData
  - Reports, ReportEditor, ImportRunsDialog, trackingReports
  - Updates to stableNav and Layout tests.

## New dependencies

| Package | Version | Licence | Where |
|---|---|---|---|
| psutil | >=5.9 | BSD-3-Clause | optional extra `system` of the Python SDK only; it falls back to `/proc` without it |

There are no other new dependencies, Python or npm. The PDF export uses the in-house `pdfdoc`, and the import client uses httpx, which was already a dependency.

## Deviations and known limits

- **Protocol deviations:**
  - `INVALID_STATE` is answered with HTTP 400, not 500.
  - `next_page_token` is omitted on the last page.
  - Our stages are staging, production and archived: "None" maps to staging, and moving a version to Production always archives the previous one.
  - `experiments/create` with an existing name returns that experiment instead of `RESOURCE_ALREADY_EXISTS`.
  - Multipart artifact uploads are not offered; clients fall back to a single PUT.
  - `get-download-uri` is empty for AutoML versions.
- **Versions from code** can be downloaded but never deployed. Deploying one needs an ONNX registration of the run, as before.
- **SDK:** `log_artifact` loads the whole file in memory, under the 50 MB per-file cap. The fluent active run is per thread.
- **Reports:**
  - A `params_diff` block lists only the parameters that differ, and says how many were hidden.
  - In the PDF, scatter and parallel blocks become tables.

## Decisions for the owner

1. **SDK in the docs.** brief-common says the docs never mention an SDK, but wave 11/12 asks for SDK methods. The site docs describe REST and the protocol only. The SDK is documented in its own README.
   - The protocol page names the env vars `MLFLOW_TRACKING_URI` and `MLFLOW_TRACKING_TOKEN`, which belong to third-party clients. Keep them or drop them?
2. **Sidebar.** There is a new "Reports" item, so the main nav has eight items instead of seven. To revert, remove it from `MAIN_NAV` and restore the two nav tests.
3. **Duplicate experiment names** through the protocol: should they stay lenient (return the existing experiment), or become strict (`RESOURCE_ALREADY_EXISTS`)?
4. **Imports:** the per-day limit is not scaled for evaluation accounts, and only one import runs at a time per workspace.

## Controller answers (2026-12-09) and status

1. **Env var names on the protocol page:** kept, as answered. I did not re-check the wording before the wrap-up. The English page already says "MLflow is a trademark of its owner … mymlflow has its own server and its own code; it is not that project's server."
2. **Reports in the sidebar:** kept.
3. **Duplicate `experiments/create`:** DONE (`1cd06c8a`).
   - It now answers HTTP 400 `RESOURCE_ALREADY_EXISTS`, and a deleted experiment still holds its name.
   - `get-by-name` finds the experiment, including when it is deleted.
   - New test `test_get_or_create_clients_find_the_existing_experiment` covers the get-or-create pattern, a project-prefixed name, the duplicate and the deleted case.
   - New error code `tracking_experiment_exists` with en and es strings.
4. **Import evaluation cap (5 a day, shown on Usage):** NOT DONE, because the wrap-up was called first. See the plan below.
5. **`docs/revamp/` edit:** reverted (`f63fc330`). The release-note text is at the end of this report.

## DONE

- Data model and migration `c4e8a2f6d1b3`.
- Native tracking API (`api/tracking_v2.py`).
- Search language.
- Inputs, artifacts and previews, logged models.
- The non-deployable guard.
- Evaluation caps on runs and storage.
- Protocol compatibility for runs, artifacts, logged models and the registry, checked against the public reference.
- Reports, with HTML and PDF export.
- Import from a protocol server and from W&B exports.
- SDK tracking with autolog and system metrics.
- MCP read tools.
- Web UI, en and es.
- Site docs, en and es.
- Duplicate-create behaviour.
- Tests written for all of the above, none run.
- Static checks pass.

## NOT DONE

- **Evaluation cap on imports.**
  - Planned approach:
    - Add a PlanLimits field `max_tracking_imports_per_day`, 5 for evaluation, in `config.py`.
    - Check it in `api/tracking_import.py` through `tracking.service.workspace_cap(db, ws, "max_tracking_imports_per_day", settings.tracking_max_imports_per_day)`, replacing the current unscaled per-day check.
    - Add a UsageItem `tracking_imports` (today's count) in `api/billing.py`.
    - In the web app: UsagePlan label, icon and help in `UsagePlan.tsx` and `types.ts`, plus `settings.json` and `help/workspace.json` in en and es.
    - Add a test.
  - Already in place: the per-day setting `tracking_max_imports_per_day` (20) and one concurrent import per workspace.
- **No test, typecheck or build has been run** (brief rule). The first CI run will need fixes.

## Release-note text (for whoever owns `docs/revamp/`)

#### Experiment tracking at parity (tracksrv, 2026-12-09)

- `ADDED` — **Tracking data model (migration `c4e8a2f6d1b3`, after `f1a3c5e7b9d2`).** Nested runs (`tracking_runs.parent_run_id`), run notes, soft delete of runs and experiments, latest value per metric (`tracking_metric_latest`, back-filled) for search and ordering, dataset inputs, logged models and their files, registry aliases and key/value tags, reports with versions, import jobs. Registry versions gain `deployable`, `source`, `logged_model_id`.
- `ADDED` — **Native tracking API** (`api/tracking_v2.py`, tag `tracking`): experiments list/rename/tag/delete/restore; run rename/notes/parent, delete/restore, tag removal; `POST /tracking/runs/search` with a filter language (`metrics.auc > 0.8 AND params.model = 'xgb'`, `tags.*`, `attributes.*`, `datasets.*`), order by and page tokens (`tracking/search.py`); dataset inputs linked to dataset versions (lineage edge); artifact browsing by folder, previews (image, CSV, JSON, text, sandboxed HTML, confusion matrix), inline raster images with a sandbox CSP, presigned links on S3-compatible stores; logged models (create, streamed file upload, finalize, register). Compare takes 2 to 20 runs and lists confusion matrices and `system/*` metrics.
- `ADDED` — **Wire compatibility with clients that speak the MLflow REST protocol** (`tracking_compat*.py`): experiment and run search/lifecycle, paged metric history and bulk intervals, batch logging, dataset inputs, the proxied artifact service under `/api/2.0/mlflow-artifacts/`, logged models, and the model registry (registered models, versions, stages, aliases, tags, search, download URI). Implemented from the public REST reference behaviour only; tests replay hand-written fixtures; the `mlflow` package is not a dependency, not even for tests. MLflow is a trademark of its owner and is named descriptively.
- `ADDED` — **Reports** (`api/tracking_reports.py`, `tracking/reports.py`, tag `tracking-reports`): markdown, chart, table, params diff, scatter and parallel-coordinates blocks over selected runs, every save a version, export to self-contained HTML (inline SVG) and PDF (own PDF writer).
- `ADDED` — **Import** (`api/tracking_import.py`, `tracking/importer.py`, tag `tracking-import`): experiments, runs (nesting, notes, inputs, metric history), artifacts and registry metadata from a server speaking the MLflow REST protocol through our own client (SSRF guard via `security/egress.py`, token never stored), and W&B CSV/JSON exports.
- `ADDED` — **Python SDK tracking** (`packages/sdk-python/mlflow_es/tracking/`): client and fluent API (nested runs, params, metrics, tags, notes, artifacts, inputs, `log_model` with flavor, signature and input example, register), system metrics sampler (CPU, RAM, GPU via `nvidia-smi`; optional `psutil` extra), autologging hooks for scikit-learn, XGBoost, LightGBM, CatBoost, Lightning, Keras and the Hugging Face Trainer.
- `ADDED` — **Web**: project tracking runs table (filter box, column chooser, group by, nested rows, bulk delete/restore), run page notes/inputs/models tabs and artifact browser with previews, chart smoothing / log scale / step-time axis, compare 2 to 20 runs (params diff, overlaid charts, parallel coordinates, scatter, confusion matrices side by side, system metrics), Reports list and editor, import dialog. en + es.
- `ADDED` — **MCP read tools**: `tracking_list_experiments`, `tracking_search_runs`, `tracking_get_run`, `tracking_metric_history`, `tracking_compare_runs`, `tracking_list_reports`.
- `ADDED` — **Evaluation caps** `max_tracking_runs` (2 000) and `max_tracking_bytes` (1 GB) in `PlanLimits`, shown on the usage page as `tracking_runs` and `tracking_storage`; logged-model bytes count toward storage and purge.
- `SECURITY` — **Registry versions made from code are never deployable.** The server never loads files logged from code: such versions store a sentinel path (`tracking-model:<id>` / `tracking-run:<id>/<path>`), deploy-from-version answers 409 `registry_version_not_deployable`, challengers and batch predictions ignore them, and the model page hides Deploy.
- `DOCS` — Site pages (en + es): track experiments from your code, clients that speak the MLflow REST protocol, import runs, reports.
- `DEPS` — `psutil>=5.9` (BSD-3-Clause) as the optional `system` extra of the Python SDK only. No other new dependency.

- `CHANGED` — Protocol `experiments/create` on a taken name answers RESOURCE_ALREADY_EXISTS (HTTP 400); clients look the name up with `experiments/get-by-name` first.

## Session 2026-12-09 (Mac)

Static checks only (ast.parse, JSON load, no control bytes); no test, typecheck or build run.

### Done
- **Evaluation cap on imports (5 a day per workspace).** New PlanLimits field `max_tracking_imports_per_day` (evaluation = 5, others unset). `api/tracking_import.py` now takes the lower of the install setting `tracking_max_imports_per_day` (20) and the plan limit through `tracking.service.workspace_cap`. Over the cap: HTTP 429, code `tracking_import_limit_per_day` (already had en + es text with `{{max}}`), `Retry-After` header. Non-evaluation workspaces (no plan limit) keep only the install setting.
- **Usage page:** new UsageItem `tracking_imports` ("Imports started today", count in the last 24 h; `tracking.service.workspace_imports_today`), with label, icon and HelpTip (`workspace.quotaTrackingImports`) in en + es.
- **Import UI:** the dialog already renders the localised server error in a `role="alert"` paragraph, so the message with the limit shows there.
- **Tests (written, not run):** pytest `test_evaluation_cap_of_five_imports_a_day`, `test_evaluation_import_cap_default_is_five`, `test_without_an_evaluation_limit_the_install_setting_rules` in `services/api/tests/test_tracking_import.py`; vitest "shows the evaluation cap of imports with the limit in the message" in `ImportRunsDialog.test.tsx`.
- **RESOURCE_ALREADY_EXISTS** was already done (`1cd06c8a`). No other small item left NOT DONE.

### Seam: repro (integrator wires)
`services/api/pycaret_server/tracking/repro_hook.py::record_run_repro(db, run, user_id, workspace_id, payload)` calls the repro branch's `repro.service.record_client` (the service behind `POST /runs/{id}/repro`), lazily imported, no-op if repro is absent, 409 (already recorded) swallowed. Integrator: call it right after run creation where a tracking-API run carries a `repro` payload (`tracking/service.create_run` callers, `api/tracking_compat.py` `runs/create`). SDK side: `mlflow_es.tracking.start_run` should POST the payload to `/runs/{id}/repro` best effort (never fail the run). Payload fields: git_commit, git_dirty, git_repo, data_hash, data_ref, packages, python_version, platform, image_digest, seeds, hardware. Not wired in this branch (repro is a separate branch).

### New deps / env vars / migrations
None. PlanLimits field is JSON-configured (`PYCARET_PLAN_LIMITS`), no migration.

### Release-note text
- `ADDED` Evaluation cap `max_tracking_imports_per_day` (5) on imports, shown on the usage page as `tracking_imports`.

## Branch tests (Docker) 2026-12-09
Branch runs cancelled; covered by campaign c1.
