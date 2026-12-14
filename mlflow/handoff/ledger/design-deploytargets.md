# Design: deploytargets (WAVE14) - deploy where the customer runs

## What existed (checked first, extended not duplicated)
- `exports/kit.py`: the deployment kit zip (Docker, ECS, SageMaker, ACA, Cloud Run, k8s manifests). Kept: the platform applies the **container the kit builds**; building/pushing the image stays the customer's CI (the platform has no registry credentials and no docker daemon). A target deployment takes `image`.
- `serving_ops/manifests.py`: HPA/KEDA/GPU YAML for a serving runtime. Extended with an `engine` (standard|vllm), node selectors from a GPU pool, and an apply route that server-side-applies those manifests to a Kubernetes target.
- `api/external_deployments.py`: monitoring-only registrations needing a platform `trial_id`. Extended: `model_ref` (name, version, uri, framework, task, target, columns) instead of a trial; creation logic moved into `register()` (shared with deploy targets' `monitor: true`).
- `validation.require_validated` + `model_approvals`: reused for every deploy / revision / traffic increase / rollback (rollback=True).
- `exports/onnx_export.py`: ONNX conversion. Extended by `deploytargets/edge.py` (quantization + edge bundle).
- `serving_ops/tick.py`: gets one more step, `deploy_targets` status sync.

## Model
`deploy_targets` (connection: kind, config, Fernet-sealed credentials) -> `target_deployments` (name, engine kit|vllm|image,
autoscale, resources, gpu_pool, state, remote) -> `target_revisions` (immutable spec + percent). `gpu_pools` (capacity,
node selector). `serving_runtimes` gains engine/engine_config/gpu_pool_id. `external_deployments` gains model_ref.
Migration `b715b3d3e5b2` (down `n1b3d5f7a9c2`).

## Adapter contract (`deploytargets/spec.py`)
The orchestration computes `Wanted` (<= 2 live revisions with percentages + autoscale) and an adapter makes the target match:
`check()`, `reconcile(wanted, remote) -> Seen`, `observe(name, remote) -> Seen`, `teardown(name, remote)`. Rollback = reconcile an older
stored spec; traffic = reconcile new percentages. Adapters: kubernetes (plain Deployments: blue/green via Service selector; KServe:
canaryTrafficPercent), sagemaker (variants + weights, Application Auto Scaling), azureml (deployments + endpoint traffic, Azure Monitor
autoscale), vertex (deployed models + traffic split), cloudrun (revisions + traffic). SDKs only inside adapters, optional extras, mocked in tests
(`set_adapter_factory`). Capability matrix refused loudly: `target_autoscale_unsupported`, `deploy_target_split_unsupported`.

## Rules
- Validator gate + approvals on every deploy path; ambient (server) cloud credentials OFF by default (`PYCARET_DEPLOY_TARGET_AMBIENT_CREDENTIALS`).
- Credentials sealed, never returned/logged/audited; env with cloud keys refused; Kubernetes via token only (no kubeconfig: it can run programs); https only (egress check).
- Apply/teardown run on a worker thread (`PYCARET_DEPLOY_TARGET_RUN_INLINE` for tests); the serving tick syncs status, finishes slow rollouts and resumes cut-off applies.
- Evaluation caps: 1 target, 2 target deployments, 2 replicas, 2 GPUs per pool (PlanLimits `max_deploy_targets`, `max_target_deployments`, `max_target_replicas`, `max_gpu_pool_gpus`).
- vLLM (Apache-2.0) is only a container the platform describes (`deploytargets/vllm.py`); never imported. Gateway: `GET /serving-runtimes/{id}/llm` returns the provider body.
- Edge: onnxruntime dynamic quantization (MIT), parity check on the run's rows (refuse `edge_quantization_mismatch` unless accepted), ORT-format optional, no TFLite/CoreML/TensorRT.

## REST (tag `deploy-targets`)
See `api/deploy_targets.py` docstring. Webhook events: `deploy_target.deployed|failed|rolled_back`.
