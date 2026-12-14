# Managed compute: pools on your Kubernetes cluster

Español: [managed-compute.es.md](managed-compute.es.md)

A **compute pool** is a group of nodes that mymlflow starts on your Kubernetes cluster when
work is waiting and stops when they have been idle for a while. Every node is a
[compute agent](README.md) that the platform launches for you, so everything an agent can
run, a pool can run: training jobs (also distributed with torchrun), AutoML and tuning
trials, and packaged models. Notebook servers and serving runtimes can run on a pool too,
as their own pods.

## 1. Connect a cluster

**Workspace settings > Compute > Managed compute > Connect a cluster.**

- **Kubeconfig**: paste a kubeconfig with a bearer token or a client certificate. Exec and
  auth-provider plugins and paths to files are refused (the server never runs a program or
  reads a file named by a user). The kubeconfig is checked, stored encrypted and never
  shown again.
- **This server's own access**: only when the operator set `PYCARET_K8S_ALLOW_IN_CLUSTER=1`
  (the API runs in the cluster and its service account may create pods).

Give the account a `Role` in one namespace (default `mymlflow-compute`) with `create`,
`get`, `list`, `delete` on `jobs`, `pods`, `pods/log`, `services`, `secrets`,
`persistentvolumeclaims`, `networkpolicies`, `deployments` and `horizontalpodautoscalers`,
and `patch` on `deployments`, `services`, `secrets` and `horizontalpodautoscalers`. **Check** reads the cluster version and asks Kubernetes
(SelfSubjectAccessReview) whether each permission is there. The Helm chart ships the
Role as `compute-executor-rbac.yaml` (off unless `computeExecutor.enabled=true`).

## 2. Add a pool

| Field | Meaning |
|---|---|
| Runs | training jobs, AutoML and tuning trials, notebook servers, serving runtimes |
| CPUs / memory / GPUs per node | what each node asks Kubernetes for (requests = limits) |
| GPU type | matched against what a job asks for (`A100`, `L4`, ...) |
| Minimum / maximum nodes | `0` minimum = **scale to zero** |
| Stop idle nodes after | minutes without work before a node is stopped |
| Spot nodes | adds the node selector and toleration of the cloud (GKE, EKS, AKS) or a generic `mymlflow.io/spot` taint |
| Node selector, tolerations, priority class | placement, through the API (`PATCH .../compute/pools/{id}`) |

The server must be reachable from the pods: set `PYCARET_PUBLIC_BASE_URL` or, for an
in-cluster address such as `http://mymlflow-api.mymlflow:8020`, `PYCARET_K8S_AGENT_URL`
(plain `http` is accepted from pool nodes for cluster-local names only).

## 3. Send work to a pool

- **Training job**: pick the pool in **New training job > Resources**, or send
  `"compute": {"pool_id": "...", "spot": "prefer", "checkpoint": {"enabled": true}}`.
  Without `pool_id`, `spot: "prefer"|"require"` lets the server pick the cheapest fitting pool.
- **AutoML run**: `compute_pool_id` in the run body (the pool must run AutoML trials).
- **Notebook server**: with `PYCARET_NOTEBOOK_SERVER_RUNTIME=kubernetes`, `pool_id` in the
  start body (or the cheapest fitting notebooks pool). The API must reach
  `<pod>.<namespace>.svc.cluster.local`.
- **Serving runtime**: `PUT /workspaces/{ws}/compute/serving/{runtime}` with `{"pool_id": ...}`
  creates its Deployment, Service and HPA in the pool's namespace. The runtime's
  environment Secret `mymlflow-serving-env` is the operator's, as with Helm.

## How scheduling works

Every 15 seconds (one replica, the scheduler leader) the scaler:

1. checks every node's pod. A pod that was preempted, evicted or vanished marks the node
   **preempted**: its training node is resumed on another node without using one of the
   job's retries (up to `PYCARET_K8S_MAX_PREEMPTIONS`), its AutoML trial goes back to the queue;
2. places waiting work by **project priority** (high, normal, low), then **fair share** (the
   project using least of its CPU quota), then age. A multi-node job starts only when all
   its nodes fit. Idle nodes are reused before new ones are launched;
3. fails work that waited longer than the pool's maximum queue time
   (`compute_pool_queue_timeout`);
4. stops idle nodes past the idle time, down to the minimum.

The pool's **Nodes and queue** view tells why something waits: a project limit (CPU,
memory, GPUs, jobs), the pool is full, the server address is not set, or the cluster is
not reachable.

## Spot nodes and checkpoints

The node gets `SIGTERM` (the pool's grace period) before the cloud takes it. With
checkpoints on, the job's code sees:

| Variable | Meaning |
|---|---|
| `MLFLOW_CHECKPOINT_DIR` | write checkpoints here (any files) |
| `MLFLOW_RESUME=1`, `MLFLOW_RESUME_FROM` | an earlier attempt left a checkpoint; it is already in the folder |
| `MLFLOW_ATTEMPT` | the attempt number |
| `MLFLOW_PREEMPTED=1` | an earlier attempt was preempted |

Rank 0 uploads the folder as one archive every few minutes when it changed, and once more
when the code exits. The archive is kept under the quarantine prefix (never opened by the
server) and deleted when the job succeeds.

## Project quotas

**Workspace settings > Compute > Project quotas and usage** shows, per project, what its
pool nodes hold now, the trials it trains on this server, the GPU hours of the month and
the work waiting. An admin sets:

- **Priority** (low, normal, high);
- **CPUs, memory, GPUs and jobs at once** on pools: work above them waits;
- **CPUs and memory per trial, trials at once**: these also apply to AutoML and tuning
  trials trained by this server's own workers. Threads (BLAS, OpenMP, `n_jobs`) are capped
  and a trial over its memory stops with `trial_memory_limit`. Installation defaults:
  `PYCARET_TRIAL_CPU_LIMIT`, `PYCARET_TRIAL_MEMORY_GB` (the lower value applies).

## Evaluation accounts

Evaluation accounts get every feature with: 1 cluster, 2 pools, 2 pool nodes running at
once and 1 GPU per node.

## Server settings

| Variable | Default | Meaning |
|---|---|---|
| `PYCARET_K8S_ALLOW_IN_CLUSTER` | `0` | lend the server's own service account to workspaces |
| `PYCARET_K8S_AGENT_IMAGE` | the agent image | image of pool nodes (a pool can set its own) |
| `PYCARET_K8S_AGENT_URL` | public URL | address pool nodes use to reach the API |
| `PYCARET_K8S_SCALER_INTERVAL_SECONDS` | `15` | scaler tick |
| `PYCARET_K8S_NODE_START_TIMEOUT_SECONDS` | `900` | a node that never comes online is failed |
| `PYCARET_K8S_MAX_PREEMPTIONS` | `10` | resumes after preemption per job |
| `PYCARET_K8S_CHECKPOINT_MAX_BYTES` | 2 GiB | largest checkpoint archive |
| `PYCARET_K8S_CHECKPOINT_INTERVAL_SECONDS` | `300` | default upload interval |
| `PYCARET_K8S_NOTEBOOK_STORAGE_GI` | `20` | home volume of a notebook server on a pool |
| `PYCARET_TRIAL_CPU_LIMIT`, `PYCARET_TRIAL_MEMORY_GB` | none | per-trial limits on this server's workers |
| `PYCARET_TRIAL_SLOT_WAIT_SECONDS` | `3600` | how long a trial waits for a project slot |
