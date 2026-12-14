# Report: deploytargets (WAVE14)

Branch `feat/studio-v2-deploytargets`, worktree `.worktrees/sv2-deploytargets`. Not pushed. Design: `design-deploytargets.md`.

## Built
- Backend `pycaret_server/deploytargets/` (models, spec, service, adapters for kubernetes/KServe, sagemaker, azureml, vertex, cloudrun, vllm, edge) and `api/deploy_targets.py` (tag `deploy-targets`): targets CRUD/test, deployments, revisions, traffic, rollback, scaling, sync, delete(forget), GPU pools, serving-runtime apply-to-target and LLM gateway settings, edge export + preview.
- Validator gate on every deploy/revision/rollback path; approvals on non-rollback; ambient creds off by default; sealed credentials; https-only egress check.
- `external_deployments` by `model_ref`; vLLM serving-runtime engine with GPU pool; tick step; evaluation caps; Usage items; webhook events.
- UI en+es (Settings > Compute: targets, models, GPU pools; ServingRuntimes engine/pool/apply/LLM; MonitorTab model reference; Edge bundle card), HelpTip beside each input; docs en+es (5 pages), SDK `client.deploy_targets`, MCP read tools (4).

## Not done / limits
- Platform does not build or push images (customer CI builds the kit; the target pulls the image).
- Plain Kubernetes is blue/green only; no kubeconfig files (token only); no Terraform/Helm here (platform branch).
- Model pickers in the deploy dialog are plain id fields. TFLite/CoreML/TensorRT out of scope.
- vLLM endpoints have no auth: must stay private. vLLM/image engines without a platform model trip the validator gate unless a version or an emergency override is given.
- Adapter SDK calls only tested against fakes; no real cloud verified.
- **Tests status (honest):** earlier partial runs on pre-merge code: web deploy-ci1 140 passed / 4 failed (2 mine, fixed afterwards; 2 pre-existing i18n parity failures from the base), API+SDK+MCP deploy-2/3: 126 passed, 1 failed (`test_no_orphan_strings`: `report_rls_denied`, string from int22 with no raiser, not mine). After the final int22 merge and brace-repair commits NO run completed: deploy-4 / deploy-ci6 waited >30 min in the shared queue and were cancelled. Typecheck was last seen failing on a merge artefact (missing `}` in types.ts), fixed in a later commit but not re-verified. **Pending in prod / next rig run:** test_deploy_targets_api.py, test_error_codes.py, sdk test_deploy_targets.py, mcp test_tools.py, vitest DeployTargets/EdgeExportCard/MonitorTab.modelref/ServingRuntimes, `npm run typecheck`.
- Adapters were exercised only against fakes; no real cloud verified.

## Deps (all optional extras of pycaret-server)
deploy-k8s: kubernetes>=29 (Apache-2.0); deploy-aws: boto3>=1.34 (Apache-2.0); deploy-azure: azure-ai-ml>=1.20, azure-identity>=1.17, azure-mgmt-monitor>=6.0 (MIT); deploy-gcp: google-cloud-aiplatform>=1.60, google-cloud-run>=0.10, google-auth>=2.30 (Apache-2.0). Quantization uses onnxruntime (MIT) from the existing `export` extra; vLLM is only a container image reference (Apache-2.0), never imported.

## Env vars
PYCARET_DEPLOY_TARGET_AMBIENT_CREDENTIALS (false), PYCARET_DEPLOY_TARGET_RUN_INLINE (false), PYCARET_DEPLOY_TARGET_SYNC_SECONDS (60), PYCARET_DEPLOY_TARGET_SYNC_BATCH (25), PYCARET_DEPLOY_VLLM_IMAGE (vllm/vllm-openai:latest).

## Migration
`b715b3d3e5b2` down `n1b3d5f7a9c2` (single head).

## Seams
- scale branch `ExecutionBackend`: none duplicated; targets use their own adapter contract (`deploytargets/spec.py`).
- platform branch (RBAC/SCIM/Helm/Terraform): roles use existing admin/writer helpers; swap when RBAC lands.
- integrations: webhook events added to `VALID_EVENT_TYPES`.

## Owner questions
1. `docs/revamp/DECISIONS.md` should list the new optional extras (CLAUDE.md) but the brief forbids editing docs/revamp: ADR to add?
2. Should a customer-image build step (Kaniko/BuildKit) be offered, or stay customer CI?
3. Keep vLLM endpoints private-only, or add an auth proxy?
