# `infra/helm` — Helm chart for Kubernetes

**Status:** stub. Target for V2 enterprise distribution.

When work starts here, this directory will contain a single Helm chart that
deploys the full Control Plane stack to a Kubernetes cluster:

```
infra/helm/pycaret/
├── Chart.yaml
├── values.yaml            # every knob an operator needs
├── values-dev.yaml        # minimal smoke deploy
├── values-prod.yaml       # opinionated prod
├── templates/
│   ├── api-deployment.yaml
│   ├── api-service.yaml
│   ├── web-deployment.yaml
│   ├── web-service.yaml
│   ├── worker-deployment.yaml
│   ├── deployment-runtime.yaml  # templated per user-deployment
│   ├── ingress.yaml
│   ├── configmap.yaml
│   ├── secret.yaml
│   ├── pvc.yaml
│   └── job-migrate.yaml         # alembic upgrade head on install
└── README.md
```

Chart should be installable by:

```bash
helm repo add pycaret https://charts.pycaret.org
helm install pycaret pycaret/pycaret --version 0.1.0 \
  --set postgresql.enabled=true \
  --set redis.enabled=true \
  --set externalS3.endpoint=https://s3.amazonaws.com
```

The chart in `pycaret/` already exists (see `infra/README.md`). The bundled
MinIO is disabled by default because `minio/minio` is no longer pullable from
Docker Hub; use `externalS3`.

See `docs/revamp/CONTROL_PLANE_SPEC.md § 18.4` for target.

## GPU compute agents (`gpuAgents`)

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
   gpuAgents:
     enabled: true
     replicaCount: 2
     image:
       repository: registry.example.com/mymlflow-agent-cuda
       tag: "0.1.0"
     gpusPerAgent: 1
   ```

| Value | Default | Meaning |
|---|---|---|
| `gpuAgents.enabled` | `false` | Render the Deployment |
| `gpuAgents.replicaCount` | `1` | Agent pods |
| `gpuAgents.image.repository` / `.tag` | placeholder / `global.imageTag` | The image built from `Dockerfile.agent-cuda` |
| `gpuAgents.tokenSecretRef` | `mymlflow-agent-token` / `token` | Secret with the agent token (`MLFLOW_AGENT_TOKEN`) |
| `gpuAgents.serverUrl` | `""` = `https://<global.domain>` | `MLFLOW_AGENT_URL` |
| `gpuAgents.gpusPerAgent` | `1` | Sets the `nvidia.com/gpu` limit of each pod |
| `gpuAgents.nodeSelector` | `nvidia.com/gpu.present: "true"` | GPU nodes only |
| `gpuAgents.tolerations` | `nvidia.com/gpu` `Exists` `NoSchedule` | Tolerate tainted GPU nodes |
| `gpuAgents.affinity` | `{}` | Optional pod affinity |
| `gpuAgents.resources` | 4 CPU / 16 Gi request, 64 Gi limit | CPU and memory (`nvidia.com/gpu` added from `gpusPerAgent`) |
| `gpuAgents.envCacheSize` | `50Gi` | emptyDir for `MLFLOW_AGENT_ENV_CACHE` (environment build cache) |
| `gpuAgents.shmSize` | `8Gi` | Memory-backed `/dev/shm` for data loaders and NCCL |
| `gpuAgents.advertiseFromPodIP` | `true` | `MLFLOW_AGENT_ADVERTISE_ADDR` = pod IP, for multi-node jobs |
| `gpuAgents.extraEnv` | `[]` | Extra env vars (name/value list) |

Multi-node jobs: rank 0's pod IP is the rendezvous address, so agent pods must
reach each other on the job's master port (default 29500); allow it in any
NetworkPolicy. Container-image environments (Docker socket) are not enabled in
these pods.
