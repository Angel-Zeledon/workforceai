# WAVE11-DLTRAIN report

Branch `feat/studio-v2-dltrain` (worktree `sv2-dltrain`), based on int20 `dc771df7`. Design: `design-dltrain.md`.

Status: code, tests, docs and infra are written and committed as `ec45713e` (107 files), with controller follow-ups 1–4 in `22c8b5d7` (WIP commit made on the controller's wrap-up order; worktree clean). Per the controller ("haz las pruebas al final") no VPS run was submitted and no pytest / vitest / tsc / npm ran. The only checks run were static: `ast.parse` of every changed `.py` file with warnings as errors, `json.load` of every changed JSON file (locales included), no control bytes below 0x20 other than TAB, LF and CR in any changed file, and an offline run of the error-code scanner.

## What was built

### 1. Custom training jobs
- **Environments registry.** Versioned pip, conda or image environments live in `dltrain/environments.py` and `api/training.py`. The same spec returns the same version. Versions can be archived but are kept for old jobs. Agents cache built environments by spec hash (`MLFLOW_AGENT_ENV_CACHE`).
- **Code source.** Either a git repository and ref (`GitRepository`, whose PAT reaches the agent through `GIT_ASKPASS` and is never put in the URL), or an uploaded zip or tar.gz. Uploads are listed safely (no absolute paths, `..` or links, with size and file caps) and stored, and are never run on the server.
- **Job contents.** A job carries:
  - the command, inputs (datasets or uploaded data sources, delivered as `inputs/<name>.<ext>`) and hyperparameters (`HP_*` plus `MLFLOW_HYPERPARAMETERS`);
  - environment variables, with platform names reserved;
  - connections, whose secrets reach the agent as `MLFLOW_CONN_<NAME>_*`;
  - a CPU / RAM / GPU count and type request, a retry count (the whole set of nodes is retried) and a timeout.
- **Placement.** Jobs run only on the workspace's agents that report the `custom_train` capability and fit the request. You can pin agents or let the server pick the least busy. Old agents never receive the new job kinds. The API worker now refuses any job that has an `agent_id`.
- **Tracking.** Each job gets a tracking run (hyperparameters are logged as params). Each node claim mints a `track`-only API key for that workspace, which expires at the deadline and is revoked when the job ends.
- **Logs, status, cancel and retry.** Logs stream line by line, capped per job and by the workspace's daily log budget. A sweep catches timeouts, lost nodes and removed or offline agents.
- **Agent side** (`agents/train_exec.py`): safe extraction, environment build, torchrun or docker wrapping, log shipping, heartbeat and cancel, timeout. On success, rank 0 tars `output/` and uploads it if it contains `mymlflow-package.json`.

### 2. Model format and serving
- **Format.** `mymlflow-package/1` (`dltrain/package.py`) supports the flavors pytorch (torchscript or state_dict), tensorflow, transformers, xgboost, lightgbm, catboost, sklearn, onnx and python_function. It also carries a signature, options, requirements and an input example.
- **Quarantine.** Packages from jobs or imports are stored under the agent quarantine prefix. The server only lists the archive and reads the JSON manifest; it never loads the model files.
- **Import** of externally trained models (`POST /workspaces/{ws}/model-packages/import`): pickle / joblib (sklearn, also pickled boosters), `.pt` / `.pth` TorchScript, `.keras` / `.h5`, native XGBoost / LightGBM / CatBoost files, ONNX, or a zip / tar.gz of a package folder, SavedModel or Hugging Face folder. A registry version is created by default.
- **Generic python-function wrapper** on the agent (`agents/package_loader.py`, lazy framework imports, GPU aware).
- **REST serving** on an agent: `/serve` (with a GPU flag), `/stop`, and `/predict` (at most 1000 rows, `predict` scope, relayed through the `package_requests` table, bounded wait).
- **Batch scoring** on an agent produces a CSV download.
- **ONNX on the server.** ONNX packages can become server models (`/server-model`) through the existing sandboxed ONNX path.

### 3. Distributed training
- **torchrun.** On one node it uses `processes_per_node` (one per GPU by default). Across nodes the server gives one agent per node, and `MASTER_ADDR` is rank 0's `advertise_addr` (`MLFLOW_AGENT_ADVERTISE_ADDR`). A multi-machine job is refused when rank 0 has no address. The agent sets `MASTER_PORT`, `WORLD_SIZE`, `NODE_RANK` and `NNODES`.
- **Bring your own container.** An `image` environment runs the job through `docker run` (with `--gpus all` when GPUs are requested, and host network for multi-node). This only works when the agent is started with `MLFLOW_AGENT_DOCKER=1` and has docker access.

### 4. Infra
- `infra/docker/Dockerfile.agent-cuda` is a CUDA runtime base with Python 3.13 via uv. It runs as a non-root user and includes git.
- The Helm `gpuAgents` values and `templates/gpu-agent-deployment.yaml` add a GPU node pool: node selector and tolerations, an `nvidia.com/gpu` limit, the pod IP as the advertised address, a memory-backed shm and an environment cache volume.

### Surfaces
- **REST** has a new tag `training` with a description in `openapi.py`. The agent protocol lives under `/agent/work/...` (tag `compute-agent`).
- **Usage items** `training_jobs` (count) and `training_gpu_hours` (unit `hours`, monthly) are added. `PlanLimitsRead` gains the two caps. `ComputeAgentRead` gains `capabilities` and `advertise_addr`.
- **Storage.** Packages and code bundles count toward storage (`_artifact_bytes`).
- **Demo accounts** are blocked from the new write routes.
- **Python client (helper):**
  - resources `training_environments`, `training_jobs` (with `upload_code`, `follow_logs` and `wait`) and `model_packages`;
  - `mlflow_es.packages`: `save_package`, `infer_signature`, `read_manifest`;
  - `mlflow_es.tracking.JobRun.from_env()`, so code logs to the job's run;
  - tests.
- **MCP (helper):** read tools `list_training_jobs`, `get_training_job`, `list_model_packages` and `list_training_environments`, with tests and README rows.
- **Web UI (helper), en and es:** Training jobs list, new job and detail pages (with logs), Environments under settings, Model packages list and detail plus an import dialog, routes and nav, agent capabilities on the Compute agents page, an hours unit in Usage, help tips, and vitest tests.
- **Docs (helper), en and es:** `training/custom-jobs`, `distributed`, `environments` and `model-packages`, plus the nav, MCP tool rows and a Kubernetes "GPU compute agents" section.
- **Errors.** Every new code has en and es strings in `errors.json`. Codes that are only stored are in `EXTRA` of `tests/_error_codes.py`. The offline scan found no missing or orphan strings and no unknown placeholders.
- **Migration** `d7e1a3c5b9f2` (after `f1a3c5e7b9d2`, single head, reversible, generic types only) creates six tables: `training_environments`, `training_code_bundles`, `training_jobs`, `training_job_logs`, `model_packages` and `package_requests`.
- **Release-notes** entry added (append only).

## Tests written (not run)
- `services/api/tests/test_dltrain.py` has 22 tests:
  - environment versions and dedupe;
  - unsafe and invalid code archives;
  - placement (no capable agent, old agent, GPU request, reserved env);
  - multi-node address and master_addr;
  - evaluation cap;
  - old agents never get jobs;
  - full job flow (signed code download, job key logs only to its run, heartbeat, logs, package upload, registry version, key revocation);
  - bad package;
  - gang retry then failure and retry route;
  - cancel reaching the agent;
  - timeout and lost-node sweep;
  - cross-agent isolation;
  - the worker guard;
  - the purge keeping packages;
  - imports;
  - serve, relay and stop;
  - server-model only for ONNX;
  - storage accounting;
  - scopes and demo rules;
  - capability filtering;
  - agent helpers (safe extraction, env vars, torchrun command).
- The helpers added SDK tests (`packages/sdk-python/tests/test_training.py`), MCP tests and vitest files.

**Totals: none run.** By the owner's decision, the tests run at the end on the integrated branch.

## New dependencies
None. The CUDA image is built FROM `nvidia/cuda` (NVIDIA Deep Learning Container License). It is operator-built, not shipped by us, and the Dockerfile says so. Framework libraries (torch, tensorflow, transformers, xgboost, lightgbm, catboost, onnxruntime) are imported lazily on the agent only, and come from the user's environment.

## Follow-ups (controller decisions 1–4), commit `22c8b5d7`

### DONE
- (1) **Serving in the package's own environment.** `agents/package_exec.py` builds the package's environment with the same `prepare_environment` and env cache (keyed by `spec_hash`) that training jobs use. It then loads the model in a separate worker process (`agents/package_loader.py` runs as a JSON-lines stdio server). Image environments run with `docker run`. When the package has no environment, the agent checks the manifest `requirements`. If its own Python meets them, it loads the model in-process. Otherwise it builds a pip environment from those requirements plus pandas, cached by sha256. `environment_id` can be set on import (query) and on serve (body), and is passed through the API, the SDK (`import_file(environment_id=)` and `serve(environment_id=)`) and the claim descriptor. It must be an environment of the same workspace that is not archived.
- (2) **Delete route.** `DELETE /api/v1/model-packages/{id}` returns 204 and needs workspace write access.
  - It returns 409 `model_package_in_use` with `reason` = `serving`, `deployed`, `production` or `server_model` while the package is in one of those states.
  - Otherwise it removes the registry version (repointing the model's current version), the batch artifacts, the relay requests, the package row and the stored objects.
  - It writes an AuditLog row with `model_package.delete`.
  - The en/es error strings, the web delete card with its confirm dialog and a vitest case, the SDK `packages.delete()`, and the en/es docs section are all in.
  - **ONNX bytes counted:** a new column, `model_packages.server_model_bytes` (in the same dltrain migration, server_default 0), is added to `_artifact_bytes` while the server model exists. It is not double-counted when the same blob is deduplicated across packages.
- (3) **Tests written, not run.** These are not yet confirmed against the real routes; see NOT DONE.
  - `tests/test_dltrain_e2e.py`: uvicorn on a free 127.0.0.1 port with the same DB, and the real `run_agent` loop over HTTP. It uploads a CSV and a git-less zip with `train.py`. The job uses the SDK (`JobRun.from_env` metrics plus `save_package`) and registers a registry version. The test checks the metrics endpoint, then serves the package, predicts through the relay, and stops.
  - `tests/test_dltrain_frameworks.py`: sklearn pickle, sklearn joblib, an xgboost booster (json), a lightgbm booster, and an ONNX MatMul graph. Torch, Keras and transformers are skipped if not installed; transformers also needs `MLFLOW_TEST_HF_MODEL_DIR`. Each case runs import → serve → claim → `package_exec.open_model` → predictions equal to the original model's.
  - `tests/test_dltrain.py` gains 6 tests: delete plus audit plus storage decrement, delete refused while serving and in production, serving with `environment_id`, `requirements_met` / `environment_for`, and the stdio worker.
- (4) **docs/revamp reverted.** `git diff dc771df7 -- docs/revamp` is empty. The release-note text is below.

### NOT DONE / not verified
- Nothing executed (no pytest, vitest, tsc, docker or helm). Static checks only: ast.parse of all 41 changed .py files (they parse; no control bytes), json.load of the locales, and the offline error-code scan (no missing or orphan codes, placeholders ⊆ params).
- The e2e and framework tests were written against routes I checked only partly before the wrap-up. Checked: data-source upload (multipart `file` + `name`), training-code PUT `?filename=`, the JobIn fields, `/logs` `lines[].text`, and the job fields `package_id` / `registered_model_version` / `tracking_run_id`. Not checked: the exact key names in the `_describe_package` environment payload (`id`, `spec_hash`), which `test_serving_uses_the_package_environment` asserts. Expect small fixes on the first run.
- The SDK test for `environment_id` on serve/import and for `packages.delete()` was not added (`packages/sdk-python/tests/test_training.py` is unchanged for these).
- Web types: `ModelPackage`/serve in `api/training.ts` do not expose `environment_id` in the UI (there is no env picker on serve). The API and SDK accept it.
- The demo restriction for DELETE is assumed to be covered by the existing `/model-packages/` prefix rule in `_DLTRAIN`. No explicit test.
- Unchanged from before: conda is not in the CUDA image; the predict relay polls the DB (about 50–250 ms added).

## Release-note text (for docs/revamp/release_notes_pycaret4.md, to be added by the maintainer)
- ADDED: Code-first training jobs on workspace compute agents: upload a folder or use a git repository, pick a versioned environment (pip, conda or container image), hyperparameters, inputs and plain env vars (secrets through connections). Logs stream live, metrics go through the SDK, and the output package is registered as a registry version.
- ADDED: Distributed training with torchrun across several agents (gang placement, master address, node retry), and bring-your-own container (agents with `MLFLOW_AGENT_DOCKER=1`).
- ADDED: Environments registry (versioned, deduplicated by spec hash, archivable) and an agent environment cache.
- ADDED: Model packages (`mymlflow-package/1`): sklearn, xgboost, lightgbm, catboost, pytorch, tensorflow/keras, transformers, onnx and python_function. Import of models trained elsewhere. Serving and batch scoring on agents through an outbound-only relay; the ONNX flavor becomes a server-served model.
- ADDED: Package serving runs in the package's own environment (built once and cached on the agent); `environment_id` on import and serve.
- ADDED: `DELETE /api/v1/model-packages/{id}`, refused while served, deployed or in production, and audited.
- ADDED: Evaluation caps for concurrent training jobs and monthly GPU hours; package and ONNX server-model bytes count in storage.
- BUILD: CUDA compute-agent image (`Dockerfile.agent-cuda`) and a Helm `gpuAgents` node-pool option.
- TESTS: dltrain API tests, a live-server end-to-end test with the real agent loop, and per-framework import tests (frameworks skipped when not installed).
- DEPS: none.

## Decisions for the owner
1. **Evaluation caps** are 2 concurrent training jobs and 10 GPU hours per month (`PlanLimits.max_concurrent_training_jobs` and `max_training_gpu_hours_per_month`). GPU time is charged per heartbeat as GPUs × wall time, and a job's timeout is cut to the hours left.
2. **The server never loads non-ONNX model bytes.** Serving framework models needs an online agent with `pkg_serve`. This keeps the quarantine rule intact.
3. **Agents run training jobs and serve packages by default** (`MLFLOW_AGENT_CAPABILITIES=custom_train,pkg_serve`). An empty value keeps an agent on AutoML trials only. Training jobs execute the user's code on the user's machine, which is the point of the feature. The server still never runs it.
4. **Container jobs (BYOC)** need `MLFLOW_AGENT_DOCKER=1` and a Docker socket on the agent, so they are opt-in on that machine.
5. **The tracking key for a job** is a real `track`-scoped API key owned by the job's submitter. It is limited to one workspace, expires at the job deadline plus 1 h, and is revoked when the job ends.

## Session 2026-12-09 (Mac)

Static checks only (ast.parse with warnings as errors, json.load of locales, no control bytes). No pytest, vitest or tsc run.

### Done
- **Environment picker** (`apps/web/src/components/training/EnvironmentPicker.tsx`): choose an active version, see archived versions in a disabled "Archived (read-only)" group with a notice when the current value is archived, and create a new pip/conda/image version inline (name, kind, spec, GPU) that is selected on success. Used in:
  - New training job (replaces the old select),
  - serving a package (`ModelPackageDetail`; `environment_id` is only sent when it differs from the package's own),
  - the import dialog (`environment_id` query param).
  `api/training.ts` gained `environment_id` on `PackageImportParams` and `serve`. Strings in `env.picker.*` en+es; the help tip reuses `training.environmentKind` (already <= 320 chars). Vitest: new `EnvironmentPicker.test.tsx` (list, archived read-only, validation, create and select) and a serve-with-environment case in `ModelPackageDetail.test.tsx`.
- **SDK tests** (`packages/sdk-python/tests/test_training.py`, respx mocks like the rest of the file): `environment_id` on `import_file` and `serve`, `packages.delete()` and the 409 `model_package_in_use` refusal. Environments, jobs, uploads and logs were already covered.

### Still NOT DONE
- Nothing executed. The 409 assertion in the SDK delete test is deliberately loose (exception type depends on `mlflow_es.errors`); tighten on first run.
- `ModelPackageDetail`/import tests that do not mock `trainingEnvironmentsApi` will see the picker's query fail silently (select shows only the empty option). Check on first vitest run.
- The environment picker is not on the pipeline editor or HPO form yet (those branches do not exist here); reuse `<EnvironmentPicker wsId id value onChange emptyLabel />`.
- Unchanged from before: no explicit demo-account test for DELETE; conda is not in the CUDA image.

### Seams for the integrator
Server entry point for everything below is `pycaret_server.dltrain.jobs.submit(db, user, ws_id, body, retry_of=None) -> TrainingJob`. `body` is the same dict as `POST /workspaces/{ws}/training-jobs` (project_id, name, source, command, environment_id, inputs, hyperparameters, env, connection_ids, resources, distribution, agent_ids, max_retries, timeout_minutes, register). It enforces placement, evaluation caps (`check_limits`) and mints the tracking run. Read status from `TrainingJob.status` / `.tracking_run_id`; node jobs via `node_jobs()`.
1. **pipedag `python/custom-training` step.** The step executor builds the body above from its node params, calls `submit`, and polls the job (or subscribes to the logs route) until `succeeded` / `failed` / `cancelled`. Outputs: `package_id`, `registered_model_version`, `tracking_run_id`. Cancel of the DAG run must call the cancel route for the job. Inputs from upstream datasets map to `inputs: [{name, kind: "dataset", id}]`.
2. **hpo `TrialLauncher`.** A launcher that, per trial, calls `submit` with the trial's parameters in `hyperparameters` (they reach the code as `HP_*` and `MLFLOW_HYPERPARAMETERS`, and are logged as run params), `max_retries=0`, and reads the objective from the job's tracking run metrics (the code uses `mlflow_es.tracking.JobRun.from_env()`). Concurrency must respect `PlanLimits.max_concurrent_training_jobs` (default 2 in evaluation) — treat the `plan limit` error code as "wait", not "fail trial".
3. **finetune `JobSubmitter`.** Same call with `distribution={kind: "torchrun", nodes, processes_per_node}` and a GPU `resources` request, an `image` or pip environment carrying transformers/peft, and `register={name}` so the result lands as a registry version of flavor `transformers`. GPU hours are charged per heartbeat.
4. **Helm `gpuAgents` vs platform `gpuWorker`.** `gpuAgents` (this branch, `templates/gpu-agent-deployment.yaml`) are compute **agents**: outbound-only, run user code and serve packages, advertise `MLFLOW_AGENT_CAPABILITIES=custom_train,pkg_serve`, use `Dockerfile.agent-cuda`. A platform `gpuWorker` (if another branch adds one) is a server-side worker that runs platform-owned jobs (trusted images) and must never run user training code. Keep the two values blocks and Deployments separate; do not point `gpuWorker` at the agent token. If both are wanted on one GPU pool, share the `nodeSelector`/`tolerations` defaults only.

### Decisions for the owner
- Archived environments stay visible but unselectable in the picker; serving a package whose own environment is archived needs a different version picked (the server refuses archived ones).

## Branch tests (Docker) 2026-12-09
- dltrain-py1 (test_dltrain*, test_error_codes, test_public_api, sdk test_training, mcp test_tools): 22 failed, 1250 passed, 4 skipped. All 22 had one root cause: `HelloBody` in api/agent_protocol.py dropped `capabilities` and `advertise_addr`, so agents never reported custom_train/pkg_serve. Fixed (committed on feat/studio-v2-dltrain: "dltrain: accept capabilities and advertise_addr in the agent hello body").
- dltrain-ci1 (web tsc/eslint/vitest): killed by OOM (exit 137), not a test failure.
- Reruns dltrain-py2 / dltrain-ci2 never ran (rig queue); cancelled per coordinator: branch runs cancelled; covered by campaign c1. The fix is therefore unverified in Docker.
- No pre-existing failures identified.
