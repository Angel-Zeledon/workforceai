# WAVE14 k8sexec: managed elastic compute on Kubernetes

Branch `feat/studio-v2-k8sexec` (worktree `.worktrees/sv2-k8sexec`), base int21 `8e3bde602`.
Design note: `design-k8sexec.md` (this folder). Nothing pushed, nothing deployed.

## Built

**Kubernetes access (`compute/k8s.py`)** — own REST client over httpx (the official `kubernetes`
package is Apache-2.0 but pulls ~10 transitive deps; we need ~10 calls). Kubeconfig parsing refuses
exec / auth-provider plugins (`kubeconfig_plugin`), file references and non-https servers;
in-cluster service account only when `PYCARET_K8S_ALLOW_IN_CLUSTER=1`. `MemoryKube` fake for tests
and `PYCARET_K8S_FAKE=1` demos. Permission check by SelfSubjectAccessReview.

**Data model (migration `k3c5e7a9b1d4`, down `n1b3d5f7a9c2`, single head)** — `compute_clusters`
(kubeconfig encrypted), `compute_pools` (purposes, node size, GPUs + resource name, selector,
tolerations, spot + provider preset, priority class, min/max nodes, idle / grace / queue seconds,
price), `compute_pool_nodes`, `project_compute_quotas`; `compute_agents.pool_id`,
`serving_runtimes.compute_pool_id`.

**Pool nodes = compute agents launched by the platform** (`compute/manifests.py`): Secret (agent
token) + Job (hardened pod, podIP advertised for torchrun, idle exit). Whole agent protocol reused:
training jobs (gangs), AutoML / tuning trials, packages.

**Scaler (`compute/scaler.py`, `system:compute-pool-scaler`, leader-gated)** — reconcile pods
(DisruptionTarget / Preempted / Evicted / vanished => preempted), bind by priority > fair share >
age, whole gang or nothing (rank 0 first; other ranks once rank 0 advertised its address), quota
and pool / evaluation caps, warm idle reuse, scale to `min_nodes` (0 = zero), queue timeout,
cluster errors marked on the cluster with work kept waiting (`wait` reason shown in the UI).

**Spot + checkpoint-resume** — env contract `MLFLOW_CHECKPOINT_DIR`, `MLFLOW_RESUME(=1)`,
`MLFLOW_RESUME_FROM`, `MLFLOW_ATTEMPT`, `MLFLOW_PREEMPTED`; agent `CheckpointSync` (rank 0, on
change every `interval_seconds` and once at the end, incl. after SIGTERM); `PUT/GET
/agent/work/{id}/checkpoint` (quarantine prefix, size cap, purged on success). Preemption (pod
state, or agent `finish reason=preempted`) resumes without using a retry, up to
`PYCARET_K8S_MAX_PREEMPTIONS`.

**Work targeting** — training jobs `compute: {pool_id | spot pick, spot, checkpoint}`; AutoML runs /
pipeline executions `compute_pool_id` (queue `pool`, bound by the scaler); notebook servers runtime
`kubernetes` (Secret+PVC+Pod+Service+NetworkPolicy, upstream = service DNS); serving runtimes on a
pool (Deployment+Service+HPA, gateway URL resolved from the pool's namespace).

**Quotas** — per project: priority, CPU / GB / GPUs / jobs at once on pools; per trial CPU / GB /
trials at once that **also apply to local workers** (AutoML trials via
`orchestrator.run_trial_job_limited`, ensemble jobs, in-process HPO trials): threadpoolctl + `n_jobs`
clamp, RSS watchdog (`trial_memory_limit`), project slots (`trial_slot_timeout`). Usage endpoint
and UI with meters (CPU, memory, GPUs, trials now, GPU hours this month, queued).

**REST** `api/compute_pools.py` (tag `managed-compute`, registered in openapi.py). **UI**
`pages/ComputePools.tsx` in Workspace settings > Compute (clusters, pools, nodes + queue with
wait reasons, scale down / on / off, quotas + usage editor), pool / spot / checkpoint fields in New
training job, usage meters, en+es, 8 HelpTips. **Docs** `docs/compute-agents/managed-compute(.es).md`.
**SDK** `client.compute` + `training_jobs.create(compute=...)`. **MCP** `list_compute_pools`,
`get_compute_usage` (read). **Helm** `templates/compute-executor-rbac.yaml` (guarded by
`computeExecutor.enabled`, no values.yaml change).

Tests: `services/api/tests/test_managed_compute.py` (client, manifests, REST + access, scaler
end to end, preemption + checkpoint resume, quotas, queue timeout, cluster errors, trial limits,
execution seam), `packages/sdk-python/tests/test_compute.py`, MCP `test_tools.py`,
`apps/web/src/pages/ComputePools.test.tsx`, `NewTrainingJob.test.tsx` (pool case).

## Not done / limits

- No preemption of running lower-priority work by higher-priority work (priority orders the queue only).
- Redis queue has no priority (pool work does not use Redis; local trial queues are unchanged).
- Local memory limit is per process: in the in-process executor several trials share one process, so it is an estimate (exact in a dedicated worker). Trial slots across workers count DB `running` trials (small race window between workers).
- `PoolExecutionBackend.map` / `map_predict` raise `compute_backend_not_wired`: needs a `scale_task` agent kind (scale branch).
- KEDA scale-to-zero for serving on a pool is left to the operator (one replica kept).
- No live cluster test; everything ran against the in-memory fake and httpx MockTransport.
- Node logs (`pod_log`) exist in the client but are not surfaced in the UI.

## Dependencies

None new. httpx (BSD-3), PyYAML (MIT) already deps; threadpoolctl (BSD-3) comes with scikit-learn;
psutil used only if present.

## Environment variables

`PYCARET_K8S_ALLOW_IN_CLUSTER` (0), `PYCARET_K8S_FAKE` (0), `PYCARET_K8S_AGENT_IMAGE`,
`PYCARET_K8S_AGENT_URL`, `PYCARET_K8S_SCALER_INTERVAL_SECONDS` (15),
`PYCARET_K8S_NODE_START_TIMEOUT_SECONDS` (900), `PYCARET_K8S_MAX_PREEMPTIONS` (10),
`PYCARET_K8S_CHECKPOINT_MAX_BYTES` (2 GiB), `PYCARET_K8S_CHECKPOINT_INTERVAL_SECONDS` (300),
`PYCARET_K8S_NOTEBOOK_STORAGE_GI` (20), `PYCARET_TRIAL_CPU_LIMIT`, `PYCARET_TRIAL_MEMORY_GB`,
`PYCARET_TRIAL_SLOT_WAIT_SECONDS` (3600). Agent: `MLFLOW_AGENT_IDLE_EXIT_SECONDS`,
`MLFLOW_AGENT_POOL_NODE`. Evaluation caps: `max_compute_clusters` 1, `max_compute_pools` 2,
`max_pool_nodes` 2, `max_pool_gpus` 1.

## Seams for the integrator

- **scale**: register `compute.execution.PoolExecutionBackend(session_factory, ws, pool_id)` as
  backend `kubernetes` in `scale.backends.get_backend`; map its `ApiError` to `ScaleError`. To make
  `map` real, add agent kind `scale_task` (pickled callable + item via upload/download routes) and
  call `submit_tasks()`.
- **platform (Helm)**: GPU block unification with `gpu-agent-deployment.yaml` not done; the new
  RBAC template uses only `computeExecutor.*` (defaults in-template). Add `computeExecutor` to
  values.yaml / values.schema when unifying. **Terraform**: node pools with spot labels / taints
  matching the presets (`cloud.google.com/gke-spot`, `eks.amazonaws.com/capacityType=SPOT`,
  `kubernetes.azure.com/scalesetpriority=spot`, or taint `mymlflow.io/spot`) and the GPU device plugin.
- **platform (RBAC)**: endpoints use workspace admin / member checks (`_require_admin` /
  `_require_access`); map to fine-grained permissions (`compute.manage`, `compute.quota`) there.
- **repro/costs**: `ComputePool.price_per_hour` + `compute_pool_nodes` (launched / stopped times,
  spot) give node-hours per pool and project; cost budgets can block launches in `scaler.schedule`
  (same place as quotas, `_set_wait(..., "budget")`).
- **automlplus**: AutoML modes dispatch through `runs.dispatch`; `compute_pool_id` is carried in the
  run snapshot (`snapshot.compute.type == "pool"`).

## Owner questions

1. Should higher-priority projects preempt running lower-priority pool work (evict + checkpoint), or is queue ordering enough?
2. Should evaluation accounts be allowed `in_cluster` access at all, or only kubeconfigs?
3. Keep the per-trial local limits opt-in (no default), or set defaults (e.g. 2 CPUs / 4 GB) for multi-tenant installs?
