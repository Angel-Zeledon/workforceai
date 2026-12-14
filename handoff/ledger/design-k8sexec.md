# design-k8sexec — managed elastic compute (WAVE14)

Branch `feat/studio-v2-k8sexec` (worktree `.worktrees/sv2-k8sexec`), base int21 `8e3bde602`.

## What exists (checked, extended, not duplicated)

| Area | Found | Extension |
|---|---|---|
| Compute agents (`agents/*`, `api/compute_agents.py`) | BYO machine runs `pycaret-server agent`, outbound long-poll claim, trial / `custom_train` / `pkg_serve` / `pkg_batch` / `hpo_worker` kinds, per-agent token (sha256 stored) | A **pool node is a compute agent the platform launches**: the scaler mints an agent token, puts it in a K8s Secret and starts a K8s Job running the same agent image (`agent --pool-node`). Every job kind that already runs on agents runs on pools with no new protocol. `compute_agents.pool_id` marks platform-owned agents (hidden from the BYO list actions). |
| dltrain placement (`dltrain/jobs.place`) | picks online agents that `fits()` the resources, gang = one agent per node | `compute.pool_id` on a job: nodes are queued **unbound** (`queue="pool"`, `agent_id=NULL`); the scaler binds the whole gang at once (all nodes or none) and fills `spec.agent_ids`. |
| Retries (`node_failed`) | whole-gang retry counts against `max_retries` | Preemption (`training_node_preempted`) retries the gang **without** using a retry, up to `k8s_max_preemptions`, and resumes from the last checkpoint. |
| Notebook servers (`notebooks/servers.py`, `runtime.kubernetes_manifests` builder only) | `agent` runtime (docker on agent) or dev `docker` | New runtime `kubernetes`: Pod + PVC + Service + NetworkPolicy + Secret applied by the API through the pool's cluster; upstream = service DNS. The manifest builder is reused (and extended with placement). |
| Serving runtimes (`serving_ops/launcher.py`, `manifests.kubernetes`) | `external` (operator applies YAML) or `process` | New launcher kind `kubernetes`: the platform applies the same Deployment + Service into the runtime's pool (`serving_runtimes.compute_pool_id`). |
| AutoML trials (`runs/dispatch._spawn_trials`) | in-process / Redis / one pinned agent | `compute.pool_id` on a run: trial jobs `queue="pool"`, bound by the scaler to pool nodes (trial capability). |
| HPO (`hpo`, seams `DltrainTrialLauncher`) | `external` launcher = one training job per trial | Launcher spec may carry `compute.pool_id` → each trial job lands on the pool. In-process HPO trials get the project's trial CPU / memory limits. |
| Limits (`runs/time_limit.py`, dltrain caps, notebook caps) | time only for trials; workspace caps | Per-project quotas (CPU, memory, GPUs, concurrent jobs, priority, per-trial CPU / memory) applied to pool scheduling **and** to local AutoML / HPO trials (thread caps + memory guard + concurrency slot). |
| scale `ExecutionBackend` (not in base) | Protocol `name/check/describe/map/map_predict` | `compute/execution.py` `PoolExecutionBackend`: same Protocol, `check/describe` real, `map` = one `pool_task` job per item for importable `pycaret_server.*` functions with JSON items. Integrator registers it in `scale.backends` as `"kubernetes"`. |

## Kubernetes client

Own small REST client on `httpx` (`compute/k8s.py`): the official `kubernetes` package is Apache-2.0 but pulls
~10 transitive deps (google-auth, websocket-client, oauthlib, requests-oauthlib, durationpy...) for the handful of
calls needed. Credentials: **in-cluster** (service-account token + CA, only when `PYCARET_K8S_ALLOW_IN_CLUSTER=1`)
or **kubeconfig** text (stored encrypted; token, client certificate, CA; exec/auth-provider plugins are refused with
a coded error). Calls: version, create/get/delete/list Job, Pod, Service, Secret, PVC, NetworkPolicy, Deployment,
pod log tail, SelfSubjectAccessReview. Tests use `httpx.MockTransport` and an in-memory fake.

## Data model (migration `k3c5e7a9b1d4`, down `n1b3d5f7a9c2`)

* `compute_clusters`: workspace, name, kind (`in_cluster|kubeconfig`), kubeconfig_enc, context, namespace,
  status (`unknown|ok|error`), status_detail, server_version, checked_at, created_by.
* `compute_pools`: workspace, cluster, name, purposes (json: `training`, `automl`, `notebooks`, `serving`),
  image, cpu, memory_gb, gpu_count, gpu_type, gpu_resource (`nvidia.com/gpu`), node_selector (json),
  tolerations (json), spot (bool), spot_provider (`gke|eks|aks|generic`), priority_class, min_nodes, max_nodes,
  idle_seconds (scale to zero), grace_seconds, max_queue_seconds, price_per_hour (user estimate, for cost showback
  seam), enabled, created_by.
* `compute_pool_nodes`: pool, workspace, agent_id, k8s_name, status (`launching|running|idle|draining|stopped|failed|preempted`),
  job_id (bound unit of work), gang_key, reason, launched_at, ready_at, last_busy_at, stopped_at, spot.
* `project_compute_quotas`: project (unique), workspace, priority (`low|normal|high`), max_cpu, max_memory_gb,
  max_gpus, max_concurrent_jobs, trial_cpu, trial_memory_gb, max_concurrent_trials.
* `compute_agents.pool_id` (nullable FK), `serving_runtimes.compute_pool_id` (nullable FK).

## Scheduling (`compute/scaler.py`, scheduler tick every `k8s_scaler_interval_seconds`, leader-gated)

1. Reconcile nodes with the cluster (list Jobs/Pods by label `mymlflow.io/pool=<id>`): running / succeeded /
   failed / gone; a pod with a `DisruptionTarget` condition, reason `Preempted`/`Evicted`/`NodeShutdown` or a
   vanished node is **preempted**: its running work fails with `training_node_preempted` (resumable) and the
   node is stopped (agent token revoked).
2. Pending work = queued `jobs` rows with `queue="pool"` and the pool id, grouped by gang (training job id +
   attempt) — ordered by project priority, then fair share (the project using least of its quota now), then age.
3. A gang starts only when: every node fits the pool's per-node size, the pool has room (`max_nodes` and the
   evaluation cap), and the project's quota has room (cpu / memory / gpus / concurrent jobs). Otherwise it waits with
   a reason shown in the queue (`quota`, `pool_full`, `cluster_error`). Waiting longer than `max_queue_seconds`
   fails it with `compute_pool_queue_timeout`.
4. Bind to idle nodes first (warm), else launch new nodes (one per gang member).
5. Scale down: idle nodes beyond `min_nodes` for `idle_seconds` are deleted (scale to zero when `min_nodes=0`).
   The agent also exits on its own after `MLFLOW_AGENT_IDLE_EXIT_SECONDS` (belt and braces).

No preemption of running lower-priority work (noted).

## Spot / preemptible + checkpoint-resume contract

* Pool `spot=true` adds the provider's node selector + toleration (GKE `cloud.google.com/gke-spot`, EKS
  `eks.amazonaws.com/capacityType=SPOT`, AKS `kubernetes.azure.com/scalesetpriority=spot`, generic = custom).
  A job asks `compute.spot = never|prefer|require`; `prefer` picks the cheapest fitting pool.
* Contract for job code: `MLFLOW_CHECKPOINT_DIR` (write checkpoints there), `MLFLOW_RESUME=1` +
  `MLFLOW_RESUME_FROM` when a previous attempt left one, `MLFLOW_ATTEMPT`, `MLFLOW_PREEMPTED=1` on a resumed
  preemption. SIGTERM arrives `grace_seconds` before the kill: save then.
* The agent (rank 0) uploads the folder as a tar.gz every `checkpoint_interval_seconds` when it changed, and once
  more on exit/SIGTERM (`PUT /agent/work/{id}/checkpoint`); the next attempt downloads it
  (`GET /agent/work/{id}/checkpoint`). Stored at `checkpoints/<ws>/<training_job>/latest.tar.gz`, never opened by
  the server, size cap `k8s_checkpoint_max_bytes`, counted as storage.

## Quotas for local AutoML / HPO trials (local worker too)

`compute/trial_limits.py`, wired in `orchestrator._execute_trial_job` and the in-process HPO trial runner:
* CPU: `threadpoolctl.threadpool_limits(trial_cpu)` + `n_jobs` clamped to `trial_cpu` (contextvar read in
  `_fit_experiment_from_payload`).
* Memory: a watchdog samples process RSS (psutil if present, else `/proc/self/statm`); past baseline + limit it
  stops the trial thread like the time limit (coded `trial_memory_limit`). Exact on a dedicated worker
  (one job per process); a guard (not a hard cgroup) inside the shared API process. Pods get real limits.
* Concurrency: `max_concurrent_trials` per project — a trial waits for a slot (bounded wait, cancel-aware).
* Defaults from settings `PYCARET_TRIAL_CPU_LIMIT` / `PYCARET_TRIAL_MEMORY_GB` when no project quota.

## API (tag `managed-compute`; agent routes under `compute-agent`)

```
GET/POST   /workspaces/{ws}/compute/clusters          member / admin
PATCH/DELETE /compute/clusters/{id}                    admin
POST       /compute/clusters/{id}/check                admin: version + namespace permissions
GET/POST   /workspaces/{ws}/compute/pools              member / admin
GET/PATCH/DELETE /compute/pools/{id}                   member / admin
GET        /compute/pools/{id}/nodes                   member
POST       /compute/pools/{id}/scale-down              admin: stop idle nodes now
GET        /compute/pools/{id}/manifest                admin: what a node pod looks like (no secrets)
GET        /workspaces/{ws}/compute/queue              member: pending work + wait reason
GET        /workspaces/{ws}/compute/usage              member: per project usage vs quota, pool usage
GET        /workspaces/{ws}/compute/quotas             member
PUT/DELETE /projects/{id}/compute-quota                workspace admin
PUT/GET    /agent/work/{id}/checkpoint                 agent
```
Training job body: `compute: {pool_id?, spot?, checkpoint?: {enabled, interval_seconds}}`; run body
`compute: {pool_id}`; notebook server start `pool_id`; serving runtime `compute_pool_id`.

Evaluation caps (PlanLimits): `max_compute_clusters` 1, `max_compute_pools` 2, `max_pool_nodes` 2 (nodes running
at once per workspace), `max_pool_gpus` 1. Usage page lists pools and pool nodes.

## UI

Workspace settings > Compute gets a "Managed compute (Kubernetes)" area (admin edits, members read):
clusters (add kubeconfig / in-cluster, check), pools (form: size, GPU, spot, scale to zero, min/max nodes, purposes),
nodes per pool, queue, quotas per project (table with edit) and usage bars. New-training-job form: "Run on"
pool select + spot + checkpoint. HelpTips: pool, scale to zero, spot, checkpoint, quota, priority, trial limits.

## Seams for others

* **platform**: Helm RBAC for the API service account (Role on jobs, pods, pods/log, services, secrets, pvcs,
  networkpolicies, deployments in the executor namespace) — template `compute-executor-rbac.yaml` added, guarded by
  `computeExecutor.enabled`; merging `gpuWorker`/`gpuAgents` and Terraform node pools (GPU + spot node groups with
  the labels/taints above) left to platform.
* **scale**: register `PoolExecutionBackend` as `"kubernetes"` in `scale.backends` (`get_backend`).
* **repro/costs**: `compute_pool_nodes` (launched/stopped, pool `price_per_hour`, spot) is the per-node cost source.
* **deploytargets**: reuses `compute/k8s.py` client and cluster connections for KServe / plain K8s targets.
* Redis queue priority (local worker order) not changed: priorities apply to pool scheduling and slot waits.
