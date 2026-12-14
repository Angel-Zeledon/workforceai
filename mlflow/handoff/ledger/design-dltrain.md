# design-dltrain: code-first training jobs, model packages, environments (WAVE 11)

Branch `feat/studio-v2-dltrain` (from int20 `dc771df7`), worktree `.worktrees/sv2-dltrain`.
Parity target: Azure ML command jobs, SageMaker training jobs, Vertex custom training, ClearML agents.
Own implementation; no `mlflow` dependency; no copied code, docs or UI.

## What already exists (extended, not duplicated)

| Piece | What it does today | How dltrain uses it |
|---|---|---|
| `agents/*`, `api/agent_protocol.py`, `api/compute_agents.py` | Bring-your-own compute: per-workspace agent token, outbound long-poll claim, heartbeat lease + cancel, event stream, signed short-lived download/upload URLs, quarantine of agent uploads, stale/timeout sweep | The only place a training job runs. New job kinds `custom_train`, `pkg_serve`, `pkg_batch` on the same `jobs` table, same claim loop, same signing, same quarantine. Agents advertise `capabilities` in `hello`; old agents never receive new kinds. |
| `agents/trust.py` | "the server never loads a byte that came from an agent" | Unchanged and applied to every package: non-ONNX packages are served on the agent, never by the API server. |
| `tracking` (`/tracking/*`, `/api/2.0/mlflow/*`) | Code-first runs: params, tags, metric history, files, ONNX registration | Each training job owns a tracking run. The job gets a short-lived workspace-bound API key with scope `track` (revoked when the job ends), so user code logs with our client into that run. |
| `git_repos` (`GitRepository` + PAT `Secret`) | Repo link per project (export) | Source of job code: the agent clones `url@ref` itself, the PAT travels only to the workspace's own agent inside the claim answer (never logged, never stored on the job). |
| `connections` (`Connection` + `Secret`) | Encrypted credentials | A job may list connections; the agent receives them as env vars `MLFLOW_CONN_<NAME>_*` (never written to logs or the job row). |
| `registry` (`RegisteredModel` / `RegisteredModelVersion`) | Named, versioned models | A package registers as a new version (`params._package` = flavor, signature, framework, gpu). Its `stored_path` is a quarantine key, so the server's loaders refuse it by construction. |
| ONNX path (`tracking/onnx_model`, `agents/onnx_check`) | ONNX graph parsed in an isolated child, built into a server-servable pipeline | ONNX-flavor packages (trained or imported) can become a server deployment through that path, using the existing REST/batch serving unchanged. |
| `runtime/gpu.py` | GPU detection | Agent `hello` reports GPU names + memory; scheduler matches resource requests against it. |
| `billing/plans` evaluation limits | Volume caps | New caps `max_concurrent_training_jobs` and `max_training_gpu_hours_per_month`. |
| feature store | not present on int20 | Inputs are typed (`dataset`, `data_source`); `feature_set` is a reserved kind for the integration once a feature-store branch lands. |

## Data model (migration `d7e1a3c5b9f2`, after `f1a3c5e7b9d2`)

- `training_environments`: workspace_id, name, version (per name, 1..n, immutable), kind `pip|conda|image`,
  python_version, spec (requirements text / conda YAML / image reference), gpu flag, description,
  `spec_hash` (sha256 of the canonical spec = build-cache key on agents), archived_at, created_by. Unique (ws, name, version).
- `training_code_bundles`: uploaded folders (zip / tar.gz): sha256, size, file_count, stored_path, created_by.
- `training_jobs`: workspace, project, name, status, source (git|upload), command, environment_id (or image only for BYOC),
  inputs, hyperparameters, env (plain), connection_ids, resources (cpu, memory_gb, gpu_count, gpu_type),
  distribution (`none` | `torchrun` with nodes, processes_per_node, master_port), agent pins, max_retries, attempt,
  timeout_seconds, tracking_run_id, register (name, description), package_id, gpu_seconds, error code/message,
  started/finished, retry_of, created_by.
- `model_packages`: workspace, name, flavor, framework + version, signature (inputs/outputs schema), files list,
  sha256, size, stored_path (quarantine), gpu flag, environment_id, origin (`training_job` | `import`),
  training_job_id, registered_model_version_id, onnx_pipeline_id (server-servable copy for ONNX),
  serving state (agent_id, job_id, status), created_by.
- `package_requests`: relay of a REST prediction to the serving agent (job_id, payload, status, response, expires_at).
- `jobs` (existing): one row per node and attempt (`kind=custom_train`, payload `{training_job_id, node_rank, attempt}`),
  `pkg_serve` (long-lived serving lease), `pkg_batch`. All carry `agent_id`; the in-process worker now refuses any job with an `agent_id`.

## REST (tag `training`, `/api/v1`)

```
GET/POST  /workspaces/{ws}/training-environments          list (all versions) / new version (same spec -> same row)
GET/DELETE /training-environments/{id}                    detail / archive
PUT       /workspaces/{ws}/training-code                  upload a folder (zip or tar.gz raw body) -> bundle
GET/POST  /workspaces/{ws}/training-jobs                  list (?project_id, ?status) / submit
GET       /training-jobs/{id}                             detail incl. nodes, attempt, tracking run, package
GET       /training-jobs/{id}/logs?after=&limit=          log lines (cursor), live while running
POST      /training-jobs/{id}/cancel | /retry             cancel all nodes / resubmit same spec
GET       /workspaces/{ws}/model-packages                 list
POST      /workspaces/{ws}/model-packages/import          import an externally trained model (raw body + query)
GET       /model-packages/{id}                            detail (flavor, signature, files, serving)
POST      /model-packages/{id}/serve | /stop              serve on a workspace agent (gpu flag) / stop
POST      /model-packages/{id}/predict                    REST prediction relayed to the serving agent (scope predict)
POST      /model-packages/{id}/batch                      score a dataset on an agent -> CSV; GET /package-batches/{job}/download
POST      /model-packages/{id}/server-model               ONNX flavor only: make a server-servable model (existing ONNX path)
```

Agent protocol additions (`/api/v1/agent`, agent token only, every route re-checks job ownership):

```
claim -> descriptor with "kind": trial | custom_train | pkg_serve | pkg_batch  (new kinds only to agents with the capability)
GET  /agent/work/{job}/files/{resource}   signed: code | input:<name> | package | batch-input
POST /agent/work/{job}/heartbeat           lease + gpu seconds; answers cancel
POST /agent/work/{job}/logs                log lines (bounded per job, workspace log budget)
PUT  /agent/work/{job}/uploads/{kind}      signed: package | batch-output (quarantine, storage quota)
POST /agent/work/{job}/finish              succeeded | failed (+ exit code, coded reason)
POST /agent/work/{job}/requests?wait=      serving: next prediction requests (long poll)
POST /agent/work/{job}/requests/{rid}      serving: the answer
```

## Model package format (ours)

Directory with `mymlflow-package.json` (`format: "mymlflow-package/1"`): `flavor` in
`sklearn | xgboost | lightgbm | catboost | pytorch | tensorflow | transformers | onnx | python_function`,
`files` (relative paths), flavor options (pytorch: `state_dict` + `module` "pkg.mod:Class" + init kwargs, or `torchscript`;
tensorflow: SavedModel dir or `.keras`; transformers: pipeline task + dir; native boosters: model file;
sklearn: pickle/joblib file), `signature` `{inputs: [{name, type, shape?}], outputs: [...]}`, `input_example` (optional),
`requirements`, `gpu` (bool: prefers CUDA when serving), `python_function` (`module:Class` with `load(path)` + `predict(df)`).
Writer: `mlflow_es.packages.save_package(...)` in the client package (no framework import at module load).
Loader: `pycaret_server/agents/package_loader.py` (agent side only): one `predict(rows)` wrapper over every flavor,
lazy imports, `cuda` when `gpu` and available. Server side only validates the JSON manifest
(`dltrain/package.py`: size, paths, flavor, signature types) — it never opens model files except ONNX through the sandbox.

## Execution on the agent (`agents/train_exec.py`)

1. Work dir under the agent's tmp; code = `git clone --depth 1 --branch <ref>` (token via `GIT_ASKPASS` env, never in the URL)
   or the signed bundle (safe extract: no absolute paths, no `..`, no links, file count + size caps).
2. Environment: `pip` -> venv cached under `MLFLOW_AGENT_ENV_CACHE/<spec_hash>` (build once, reuse = build cache);
   `conda` -> `conda env create -p <cache>/<hash>` when conda exists, else a coded failure; `image` -> `docker run` of the
   image with the work dir mounted (bring your own container; needs the docker socket, documented), GPU via `--gpus`.
3. Inputs downloaded to `inputs/<name>.csv`; hyperparameters in `hyperparameters.json` and `HP_<NAME>` env vars;
   `MLFLOW_TRACKING_URL`, `MLFLOW_RUN_ID`, `MLFLOW_TRACKING_TOKEN`, `MLFLOW_OUTPUT_DIR`, `MLFLOW_INPUT_DIR`.
4. Distributed: `torchrun --nnodes N --node_rank i --nproc_per_node P --master_addr <rank0 advertise addr> --master_port`
   (+ `MASTER_ADDR`, `MASTER_PORT`, `WORLD_SIZE`, `NODE_RANK` env). Rank-0 address = the agent's
   `MLFLOW_AGENT_ADVERTISE_ADDR` (reported in hello). Single node multi-GPU = nodes 1, processes = GPUs.
5. stdout/stderr lines streamed (batched, bounded); heartbeat thread answers cancel -> SIGTERM then SIGKILL; local timeout too.
6. On success rank 0 tars `outputs/` if it holds `mymlflow-package.json` and uploads it; server validates the manifest,
   registers the package and a registry version (when `register.name` is set).

Retries: a failed attempt (exit != 0, agent lost) re-queues every node while `attempt <= max_retries`; cancel never retries.
Gang rule: one node failing fails the attempt and cancels its siblings. Timeout: sweep fails the attempt past `timeout_seconds`.

## Security

- Jobs only on the workspace's own agents (pins checked against workspace + not revoked; never in-process: worker guard).
- Agent uploads (packages, batch outputs) are quarantined; nothing non-ONNX is loaded by the server.
- Job token: API key, scope `track` only, bound to the workspace, expires at the job deadline, revoked at finish.
- Git PAT and connection secrets only in the claim answer to the pinned agent; logs redact them (agent side).
- Imported pickles/joblib/torch files: stored quarantined, served only on agents (same rule as everywhere).
- Caps: bundle size/file count, package size, log lines/bytes per job (+ workspace daily log budget), nodes <= 8,
  GPUs per node <= 16, rate limits on submit/import/predict, demo accounts blocked (prefix restrictions).

## Evaluation caps (`PlanLimits`)

`max_concurrent_training_jobs` (evaluation 2) and `max_training_gpu_hours_per_month` (evaluation 10). GPU hours =
sum of gpu_count x running time per node (heartbeats). Submit is refused when the month is used up; a job's timeout is cut
to the hours left. Both show on Usage & limits.

## UI (en + es)

Project > Training jobs (list + "New training job" form: source, command, environment, inputs, hyperparameters,
resources, distribution, compute, retries, timeout, register) and job detail (status per node, live logs, metrics link to
the tracking run, package + registry version, cancel / retry). Workspace settings > Environments (versions, new version).
Model packages list + detail (signature, files, serve on an agent with GPU flag, test prediction, batch, import dialog).
HelpTips for every new term.

## Not in this cut (stated, not hidden)

- Monitoring/drift for agent-served packages (prediction logs) — next step: reuse `external_deployments` ingestion.
- Kubernetes-native job launcher (jobs still go through an agent; a GPU node pool in the Helm chart runs CUDA agents).
- Spot/preemptible handling beyond retries; hyperparameter sweeps over jobs (the existing tuning covers AutoML runs).
- Server-side image building: environments build on the agent (cache by spec hash), not in a registry.

## Open questions for the owner

1. Evaluation defaults: 2 concurrent jobs, 10 GPU hours / month on the user's own agents — keep, or 0 GPU hours?
2. BYOC needs the agent to reach the Docker socket (`-v /var/run/docker.sock`): acceptable to document as opt-in?

## Added after the controller message (2026-12-09)

- No VPS runs in this wave: tests written, static checks only (ast.parse, json.load of locales, no control chars).
- Import of externally trained models (pickle/joblib sklearn, PyTorch, TF/Keras, HF, native boosters, ONNX) into
  the registry: `POST /workspaces/{ws}/model-packages/import` (quarantined like agent uploads, served on agents; ONNX also
  server-servable).
- GPU runtime: `infra/docker/Dockerfile.agent-cuda` (CUDA variant of the compute-agent image, built by the operator)
  and a `gpuAgents` GPU node pool option in `infra/helm/pycaret` (nodeSelector / tolerations / `nvidia.com/gpu` limits).

## API contract (fixed; UI, client, MCP and docs follow it)

All under `/api/v1`. Roles: list/get = workspace member (viewer); create/cancel/retry/import/serve/stop/batch = editor
(workspace writer); environments create/archive = workspace writer. Demo accounts: writes refused.

TrainingEnvironment
`{id, workspace_id, name, version, kind: "pip"|"conda"|"image", python_version: str|null, spec: str, gpu: bool,
description: str|null, spec_hash: str, archived_at: str|null, created_at: str, created_by: str|null, jobs_using: int}`
- `GET /workspaces/{ws}/training-environments?include_archived=false` -> TrainingEnvironment[] (newest first, every version)
- `POST /workspaces/{ws}/training-environments` body `{name, kind, spec, python_version?, gpu?, description?}` -> 201 env
  (same name + same spec_hash as the latest version -> 200 with that version, no new row). `spec` = requirements.txt text
  (pip), environment.yml text (conda) or an image reference like `nvcr.io/nvidia/pytorch:24.05-py3` (image).
- `GET /training-environments/{id}`; `DELETE /training-environments/{id}` -> 204 (archive; 409 `training_environment_in_use` while an active job uses it)

TrainingCodeBundle: `PUT /workspaces/{ws}/training-code?filename=code.zip` raw body (zip or tar.gz, <= 200 MB, <= 5000 files)
-> 201 `{id, filename, sha256, size_bytes, file_count, created_at}`

TrainingJob
```
{id, workspace_id, project_id, name, status: "queued"|"running"|"succeeded"|"failed"|"cancelled",
 source: {kind: "git", repository_id, ref, subdir} | {kind: "upload", bundle_id, subdir},
 command: str, environment: {id, name, version, kind, gpu} | null,
 inputs: [{name, kind: "dataset"|"data_source", id}], hyperparameters: {str: str|number|bool},
 env: {str: str}, connection_ids: str[],
 resources: {cpu: int|null, memory_gb: number|null, gpu_count: int, gpu_type: str|null},
 distribution: {kind: "none"|"torchrun", nodes: int, processes_per_node: int, master_port: int},
 agent_ids: str[], max_retries: int, attempt: int, timeout_seconds: int,
 tracking_run_id: str|null, register: {name, description} | null,
 package_id: str|null, registered_model_id: str|null, registered_model_version: int|null,
 gpu_hours: number, error_code: str|null, error: str|null, retry_of: str|null,
 created_at, started_at|null, finished_at|null, created_by|null,
 nodes: [{rank, job_id, agent_id, agent_name, status, started_at, finished_at, exit_code: int|null}]}
```
- `GET /workspaces/{ws}/training-jobs?project_id=&status=&limit=100` -> TrainingJob[] newest first
- `POST /workspaces/{ws}/training-jobs` body:
  `{project_id, name, source, command, environment_id?, inputs?, hyperparameters?, env?, connection_ids?, resources?,
    distribution?, agent_ids?, max_retries? (0..5, default 0), timeout_minutes? (1..10080, default 240), register?}` -> 201 job
  (`agent_ids` omitted = the scheduler picks online agents that match `resources`; one agent per node)
- `GET /training-jobs/{id}`
- `GET /training-jobs/{id}/logs?after=0&limit=500` -> `{lines: [{seq, node, stream: "stdout"|"stderr"|"system", text, at}], next: int, done: bool}`
- `POST /training-jobs/{id}/cancel` -> job; `POST /training-jobs/{id}/retry` -> 201 new job (`retry_of` = old id)

ModelPackage
```
{id, workspace_id, name, flavor: "sklearn"|"xgboost"|"lightgbm"|"catboost"|"pytorch"|"tensorflow"|"transformers"|"onnx"|"python_function",
 framework: str|null, framework_version: str|null,
 signature: {inputs: [{name, type, shape?: int[]}], outputs: [{name, type, shape?}]} | null,
 files: [{path, size}], size_bytes, sha256, gpu: bool, environment_id: str|null,
 origin: "training_job"|"import", training_job_id: str|null,
 registered_model_id: str|null, registered_model_version: int|null, server_model_id: str|null,
 serving: {status: "off"|"starting"|"ready"|"failed", agent_id, agent_name, gpu, job_id, error} ,
 created_at, created_by}
```
- `GET /workspaces/{ws}/model-packages` -> ModelPackage[]; `GET /model-packages/{id}`
- `POST /workspaces/{ws}/model-packages/import?name=&flavor=&filename=&register=true&signature=<json>&gpu=false` raw body
  (one model file: .pkl/.joblib (sklearn), .pt/.pth (pytorch TorchScript), .keras/.h5 (tensorflow), .json/.ubj (xgboost),
  .txt (lightgbm), .cbm (catboost), .onnx; or a .zip / .tar.gz of a package folder, a SavedModel folder or a Hugging Face
  model folder) -> 201 package. A package archive with `mymlflow-package.json` keeps its own manifest.
- `POST /model-packages/{id}/serve` `{agent_id?, gpu?: bool}` -> package; `POST /model-packages/{id}/stop` -> package
- `POST /model-packages/{id}/predict` `{rows: [{...}]}` (<= 1000) -> `{predictions: any[], agent_id, latency_ms}` (scope `predict` ok)
- `POST /model-packages/{id}/batch` `{input: {kind, id}, agent_id?}` -> 202 `{job_id, status}`;
  `GET /model-packages/{id}/batches` -> `[{job_id, status, rows: int|null, created_at, finished_at, error}]`;
  `GET /package-batches/{job_id}/download` -> CSV
- `POST /model-packages/{id}/server-model` `{name?, input_columns?, classes?, task?}` -> pipeline (ONNX flavor only)

Usage & limits: two new `UsageItem`s when evaluation limits are on: `key: "training_jobs"` (unit count, concurrent) and
`key: "training_gpu_hours"` (unit `"hours"`, period month, current is a number with one decimal).
`PlanLimitsRead` gains `max_concurrent_training_jobs`, `max_training_gpu_hours_per_month`.

Compute agents: `ComputeAgentRead` gains `capabilities: string[]` and `advertise_addr: str|null`.

Job environment variables (documented for users): `MLFLOW_TRACKING_URL`, `MLFLOW_RUN_ID`, `MLFLOW_TRACKING_TOKEN`,
`MLFLOW_OUTPUT_DIR` (write `mymlflow-package.json` + files here to register a model), `MLFLOW_INPUT_DIR`
(`<name>.csv` per input), `MLFLOW_HYPERPARAMETERS` (path of hyperparameters.json), `HP_<NAME>`,
`MLFLOW_CONN_<NAME>_<FIELD>`, and for torchrun `MASTER_ADDR`, `MASTER_PORT`, `WORLD_SIZE`, `NODE_RANK`, `NNODES`.
Agent env: `MLFLOW_AGENT_ADVERTISE_ADDR` (address other agents use to reach this one for multi-node),
`MLFLOW_AGENT_ENV_CACHE` (environment build cache folder), `MLFLOW_AGENT_DOCKER=1` (allow image environments).
