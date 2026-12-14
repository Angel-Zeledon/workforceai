# Helm chart for Kubernetes

The chart in [`pycaret/`](pycaret/) deploys mymlflow to a Kubernetes cluster:
API, workers, a dedicated scheduler, the web app, an optional landing site,
and (optionally) PostgreSQL, Redis and MinIO inside the cluster. Chart
version 0.2.0, Helm 3.

```
pycaret/
  Chart.yaml  values.yaml  values-dev.yaml  values-prod.yaml
  values-examples/cert-manager-ingress.yaml
  templates/  api, scheduler, worker, gpu-worker, web, site, migrate-job,
              hpa, pdb, networkpolicy, ingress, serviceaccount,
              externalsecret, dependencies, NOTES.txt
```

The chart has not been run against every cluster setup. Install it in a
staging namespace first. The tests in `services/api/tests/test_helm_chart.py`
check the chart structure only; run `helm lint` and `helm template` too.

## Install

1. Create the namespace and the Secrets (the chart never creates secret values):

   ```bash
   kubectl create namespace mlflow
   kubectl -n mlflow create secret generic mlflow-secrets \
     --from-literal=jwt-secret="$(openssl rand -base64 48)" \
     --from-literal=secrets-key="$(openssl rand -base64 32)"
   ```

   Keep a copy of `secrets-key` outside the cluster. Without it, stored
   secrets cannot be read after a restore.

2. Write a values file (start from `values-dev.yaml` or `values-prod.yaml`) and install:

   ```bash
   helm install mlflow ./infra/helm/pycaret -n mlflow -f values-mine.yaml
   ```

## Components

| Component | Kind | Notes |
|---|---|---|
| api | Deployment + Service | Probes: startup/liveness `/healthz`, readiness `/readyz`. Optional HPA. |
| scheduler | Deployment (1 replica, `Recreate`) | Same image and command as the API with `PYCARET_SCHEDULER_ENABLED=true`. Not behind a Service. |
| worker | Deployment | Reads `worker.queues`. No probes (no HTTP port). Optional HPA. |
| gpu-worker | Deployment (`gpu.worker`, off by default) | Reads the `gpu` queue on GPU nodes. |
| gpu-agent | Deployment (`gpu.agents`, off by default) | CUDA compute agents for training jobs and model packages. |
| web | Deployment + Service | nginx on port 8080, user 101. |
| migrate | Job (Helm hook) | `pycaret-server migrate`. |
| postgres, redis, minio | StatefulSet + Service | Single instances, for dev or small installs. |

The scheduler runs in its own Deployment so that scaling the API never
starts the periodic scheduler twice. The API pods get
`PYCARET_SCHEDULER_ENABLED=false` when `scheduler.enabled=true`. The server
also takes a database leader lock for the scheduler; the split is defence in
depth. Set `scheduler.enabled=false` to run the scheduler inside the API
process (single API replica only).

## Upgrades and the migration job

`migrations.enabled` (default `true`) renders a Job with the Helm hook
annotations `pre-install,pre-upgrade`, delete policy
`before-hook-creation,hook-succeeded`. On `helm upgrade` the Job runs
`pycaret-server migrate` and Helm waits for it before replacing the
Deployments. If it fails, the upgrade stops and the old pods keep running.

```bash
helm upgrade mlflow ./infra/helm/pycaret -n mlflow -f values-mine.yaml --set global.imageTag=<new version>
kubectl -n mlflow logs job/mlflow-migrate   # only while a failed Job still exists
```

A pre-install hook runs before the chart's own resources exist. So:

See `docs/revamp/CONTROL_PLANE_SPEC.md § 18.4` for target.

- Secrets must exist before `helm install` (`secrets.existingSecret`, the
  per-key `*SecretRef` values, or the managed services' secrets). The
  chart's ServiceAccount and ExternalSecret are rendered as hooks too, so
  they exist in time; Helm keeps them and `helm uninstall` does not delete them.
- The in-cluster PostgreSQL does not exist on the first install. With
  `postgres.enabled=true` set `migrations.hooks: "post-install,pre-upgrade"`
  and do not use `--wait` on the first install (as `values-dev.yaml` does).
  With managed PostgreSQL the default `pre-install,pre-upgrade` is right.

Back up the database and the artifacts before an upgrade. Roll back with
`helm rollback`; migrations are not reverted automatically.

## External services

PostgreSQL, Redis and object storage are better as managed services in production.

```yaml
postgres: {enabled: false}
externalPostgres:
  existingSecret: mlflow-db   # Secret with the full URL under `key`
  key: url                    # or set externalPostgres.url (visible in manifests)
redis: {enabled: false}
externalRedis:
  existingSecret: mlflow-redis
externalS3:
  endpoint: https://s3.eu-west-1.amazonaws.com
  bucket: my-bucket
  region: eu-west-1
  existingSecret: mlflow-s3   # keys accessKey / secretKey; omit for IRSA
```

Without S3 credentials, pods use the identity of the ServiceAccount. Annotate
it for IRSA or workload identity with `serviceAccount.annotations`
(for example `eks.amazonaws.com/role-arn`). No static keys are stored.

## Secrets

Pick one:

1. `secrets.existingSecret: mlflow-secrets` with keys `jwt-secret` and
   `secrets-key` (names are `secrets.keys.*`).
2. `externalSecrets.enabled: true`: the chart renders an
   `external-secrets.io/v1beta1` ExternalSecret that builds that Secret from a
   `SecretStore` / `ClusterSecretStore` (`secretStoreRef`) using `remoteKeys`.
   The external-secrets operator must be installed.
3. The original `api.jwtSecretRef` and `api.encryptionKeyRef`.

## Autoscaling, disruption budgets, spreading

- `api.autoscaling.*` and `worker.autoscaling.*` create autoscaling/v2 HPAs
  (needs metrics-server). When enabled, the Deployment has no `replicas` field.
  Set `targetMemoryUtilizationPercentage: 0` to scale on CPU only. Do not
  set both targets to 0.
- `observability.podDisruptionBudget` creates PDBs for api, web and worker
  (`minAvailable`, or `maxUnavailable` if set). Disable it for single replicas.
- `topologySpread.enabled` spreads each component over nodes or zones.
- Per component: `nodeSelector`, `tolerations`, `affinity`; shared:
  `podAnnotations`, `podSecurityContext`, `securityContext`.

## GPU nodes (`gpu`)

One block holds everything that runs on GPU nodes. `gpu.nodeSelector`,
`gpu.tolerations`, `gpu.affinity` and `gpu.runtimeClassName` apply to every
GPU pod; `gpu.worker` and `gpu.agents` can be turned on separately. The NVIDIA
device plugin must be installed on the nodes.

### GPU worker pool (`gpu.worker`)

```yaml
gpu:
  nodeSelector: {nvidia.com/gpu.present: "true"}
  worker:
    enabled: true
    replicaCount: 1
    queues: gpu
    image: {repository: <registry>/<cuda api image>, tag: ""}
    resources:
      limits: {nvidia.com/gpu: 1}
```

Jobs go to this pool when they are sent to the `gpu` queue (AutoML runs with
GPU on, GPU ensembles).

### GPU compute agents (`gpu.agents`)

`templates/gpu-agent-deployment.yaml` (off by default) runs compute agents
with GPUs on a GPU node pool. Training jobs from code and served model
packages of a workspace run on that workspace's agents; nothing GPU-related
runs in the API or the worker.

1. Build the CUDA agent image yourself (it is not published; NVIDIA's CUDA
   base image is pulled under NVIDIA's own licence terms at build time):

   ```bash
   docker build -f infra/docker/Dockerfile.agent-cuda \
     --build-arg CUDA_TAG=12.6.3-cudnn-runtime-ubuntu24.04 \
     -t registry.example.com/mymlflow-agent-cuda:0.1.0 .
   ```

2. Add an agent in Workspace settings and store its token as a Secret:

   ```bash
   kubectl create secret generic mymlflow-agent-token --from-literal=token=<token>
   ```

3. Enable the pool (GPU nodes need the NVIDIA driver and device plugin):

   ```yaml
   gpu:
     agents:
       enabled: true
       replicaCount: 2
       image:
         repository: registry.example.com/mymlflow-agent-cuda
         tag: "0.1.0"
       gpusPerAgent: 1
   ```

| Value | Default | Meaning |
|---|---|---|
| `gpu.agents.enabled` | `false` | Render the Deployment |
| `gpu.agents.replicaCount` | `1` | Agent pods |
| `gpu.agents.image.repository` / `.tag` | placeholder / `global.imageTag` | The image built from `Dockerfile.agent-cuda` |
| `gpu.agents.tokenSecretRef` | `mymlflow-agent-token` / `token` | Secret with the agent token (`MLFLOW_AGENT_TOKEN`) |
| `gpu.agents.serverUrl` | `""` = `https://<global.domain>` | `MLFLOW_AGENT_URL` |
| `gpu.agents.gpusPerAgent` | `1` | Sets the `nvidia.com/gpu` limit of each pod |
| `gpu.nodeSelector` / `gpu.tolerations` / `gpu.affinity` / `gpu.runtimeClassName` | `{}` / `nvidia.com/gpu` `Exists` `NoSchedule` / `{}` / `""` | Shared GPU scheduling |
| `gpu.agents.resources` | 4 CPU / 16 Gi request, 64 Gi limit | CPU and memory (`nvidia.com/gpu` added from `gpusPerAgent`) |
| `gpu.agents.envCacheSize` | `50Gi` | emptyDir for `MLFLOW_AGENT_ENV_CACHE` (environment build cache) |
| `gpu.agents.shmSize` | `8Gi` | Memory-backed `/dev/shm` for data loaders and NCCL |
| `gpu.agents.advertiseFromPodIP` | `true` | `MLFLOW_AGENT_ADVERTISE_ADDR` = pod IP, for multi-node jobs |
| `gpu.agents.extraEnv` | `[]` | Extra env vars (name/value list) |

Multi-node jobs: rank 0's pod IP is the rendezvous address, so agent pods must
reach each other on the job's master port (default 29500); allow it in any
NetworkPolicy. Container-image environments (Docker socket) are not enabled in
these pods.

## Ingress and certificates

The defaults create an `nginx` ingress with a cert-manager annotation.
[`values-examples/cert-manager-ingress.yaml`](pycaret/values-examples/cert-manager-ingress.yaml)
shows a Let's Encrypt `ClusterIssuer` and the matching ingress values,
including long timeouts for the live training view.

## NetworkPolicy

`networkPolicy.enabled: true` (default `false`) denies all ingress to the
release's pods, then allows: the ingress controller (namespace in
`networkPolicy.ingressController.namespaceSelector`) to web and api; web to
api; api, workers, scheduler and the migration job to the in-cluster
postgres, redis and minio. Server pods also get an egress allow-list: DNS,
the release's own pods, and `networkPolicy.egress.allowedCidrs` on
`allowedPorts` (default 443, 5432, 6379), because the API calls identity and
AI providers. Narrow `allowedCidrs` to your own ranges when you can. Your
cluster needs a CNI that enforces NetworkPolicy.

## Air-gapped installs

1. Mirror the images (api/worker, web, optional site, and postgres/redis if
   you use the in-cluster ones) to a registry the cluster can reach.
2. Set `api.image.repository`, `worker.image.repository`,
   `web.image.repository` (and `scheduler.image`, `gpu.worker.image` if you
   override them) to the mirrored names, and `global.imageTag`.
3. If the registry needs credentials, create an image pull Secret and set
   `global.imagePullSecrets: [{name: <secret>}]`.
4. Use `postgres.image` and `redis.image` for mirrored dependency images, or
   point to services inside your network.
5. Without internet access, point `externalS3.endpoint` to your internal
   S3-compatible store and narrow `networkPolicy.egress.allowedCidrs`.

## Values reference (new and main keys)

| Key | Default | Meaning |
|---|---|---|
| `fullnameOverride` | `""` | Short resource names. |
| `global.imagePullSecrets` | `[]` | Pull Secrets for private registries. |
| `serviceAccount.create / name / annotations` | `true / "" / {}` | ServiceAccount, cloud identity annotations. |
| `podAnnotations`, `nodeSelector`, `tolerations`, `affinity` | empty | Shared by all chart pods; components can override scheduling keys. |
| `topologySpread.*` | off | Spread constraints. |
| `podSecurityContext`, `securityContext` | non-root uid 10001 | API-image pods. `web.*` and `site.*` use uid 101. |
| `secrets.existingSecret`, `secrets.keys.*` | `""`, `jwt-secret` / `secrets-key` | One Secret with both keys. |
| `externalSecrets.*` | off | Render an ExternalSecret. |
| `migrations.enabled / hooks / hookWeight / backoffLimit / activeDeadlineSeconds / resources` | `true / pre-install,pre-upgrade / 0 / 3 / 600` | Migration Job. |
| `scheduler.enabled / image / resources / startupProbe` | `true` | Dedicated scheduler. |
| `api.autoscaling.*`, `worker.autoscaling.*` | off | HPAs. |
| `api.extraEnv`, `worker.extraEnv`, `gpu.worker.extraEnv`, `gpu.agents.extraEnv` | `[]` | Extra container env. |
| `worker.terminationGracePeriodSeconds` | 120 | Time to finish a job on shutdown. |
| `gpu.*` | off | GPU nodes: `gpu.worker` (gpu queue) and `gpu.agents` (CUDA compute agents). |
| `externalPostgres.existingSecret / key`, `externalRedis.existingSecret / key` | `""`, `url` | Connection URL from a Secret. |
| `externalS3.existingSecret / accessKeyKey / secretKeyKey` | `""` | S3 credentials, or none for IRSA. |
| `networkPolicy.*` | off | Network policies. |
| `observability.podDisruptionBudget.maxUnavailable` | `""` | Use instead of `minAvailable`. |
