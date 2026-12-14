# Parity gaps after wave 13 (audit, 2026-12-09)

Read-only audit. Inputs: `handoff/research/dsmle-gaps-2026-12-09/{inventory,competitors-a,competitors-b}.md`, the 22 task reports in this folder (including the "Session 2026-12-09 (Mac)" sections) and spot greps of `.worktrees/sv2-int21` (the integrated wave 11/12 state) and the wave 13 worktrees. Scope: ML platform for DS/MLE; no BI dashboards; WorkforceAI ignored.

How to read the table:
- Status is ABSENT or PARTIAL after the 22 branches land. Anything those branches closed is listed in the last section so it is not re-planned.
- Size: S under 1 week, M 1-3 weeks, L over 3 weeks for one agent.
- Competitor initials: MLF MLflow, AZ Azure ML, SM SageMaker, VX Vertex, DBX Databricks, WB W&B, CO Comet, CL ClearML, DR DataRobot, H2O, DK Dataiku, ZN ZenML, KF Kubeflow.
- Evidence paths are relative to `services/api/pycaret_server/` unless stated. "Report" means the task report in this folder.

## 0. Gate before any new feature: nothing has been executed

Almost every wave 10-13 branch says "no pytest / vitest / tsc / ruff run" (owner rule "haz las pruebas al final"). Exceptions: `hpo` engine tests (99 passed), `notebooks` unit file (51 passed), `pipedag` subset (6 of 8). So every REAL below is "written, unrun". This is not a feature, but it is the largest parity risk: a buyer comparing with MLflow/SageMaker judges what works.

| Item | Size | Branch |
|---|---|---|
| Merge 11 wave 13 branches into int21 (migrations re-chain: at least 9 branches use `down_revision f1a3c5e7b9d2`, and `a7c3e9b1d5f2` was claimed by several), run full pytest/vitest/tsc/eslint/site build, fix first-run breakage | L | `feat/studio-v2-int22` |
| Wire the unwired seams (list below) | M | same branch |

Unwired seams that leave a feature PARTIAL until connected:
- `finetune` `JobSubmitter` to `dltrain.jobs.submit` (Report finetune "Integration notes for DLTRAIN"): fine-tuning on GPU agents does nothing until wired.
- `hpo` `TrialLauncher` to `dltrain` (Report dltrain "Seams" 2): HPO of custom training scripts.
- `pipedag` step `python/custom-training` to `dltrain.jobs.submit` (Report dltrain seam 1) and `kind: notebook` step to `notebooks.jobs.submit_run`.
- `repro.service.record_client` call from tracking runs (`tracking/repro_hook.py`, Report tracksrv "Seam: repro"); `register_dataset_version_resolver` from dataval (Report repro seam 1); `costs.notebook_hook.check_notebook_start` from `api/notebooks.py`.
- Helm: platform `gpuWorker` and dltrain `gpuAgents` are two blocks to merge; `helm.tf` value keys unchecked against `values.yaml` (Report platform "Not done").
- Two scheduler-leader mechanisms (platform reconcile job vs pipedag `scheduler_lock.py`): keep one.
- `valreport/compute.split()` vs `runs/holdout.py` (two holdout definitions).

## 1. Compute, remote execution and cost (largest remaining structural gap)

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| Managed elastic compute: job submitted to a cluster that scales up and down (K8s Job per training job, node-pool autoscaling, queue priorities, preemption) | AZ compute clusters, SM training jobs/HyperPod, VX custom jobs, DBX, CL autoscaler, KF Trainer, ZN k8s orchestrator | BYO compute agents with `custom_train` capability, gang placement, torchrun, retries, CUDA agent image, Helm `gpuAgents` (`dltrain/jobs.py`, `agents/train_exec.py`, `infra/helm/.../gpu-agent-deployment.yaml`; Report dltrain) | No platform-launched pods: someone must run and keep agents alive. No `Kubernetes`/cloud executor; `notebooks/runtime.kubernetes_manifests` is a builder only (Report notebooks "Kubernetes: ... controller is not wired"). No agent pool autoscale/scale-to-zero. | PARTIAL | L | `k8sexec` |
| Spot / preemptible with checkpoint resume | SM managed spot, AZ low-priority, VX spot, CL, KF | Whole-job retry on node loss (Report dltrain "retry count") | No spot flag, no checkpoint/resume contract, no cost-aware placement | ABSENT | M | `k8sexec` |
| Per-job CPU/RAM limits and quotas, priority, fair share | AZ, SM Task governance, CL, KF Kueue | `resources` request on custom jobs; `max_concurrent_training_jobs`, GPU-hours cap (dltrain); AutoML trials only time limits (`runs/time_limit.py`) | AutoML/HPO trials have no CPU/mem limits; no per-project quotas or priorities | PARTIAL | M | `k8sexec` |
| Distributed AutoML/HPO and data-parallel training backends (Ray, Dask, Spark) | AZ Spark, SM, VX, DBX Spark/Ray, KF, CL | `scale/backends.py` `ExecutionBackend` with Local/Queue/Ray/Dask; DuckDB extra in image; Spark only as a data source (Report scale) | Ray/Dask/Spark never exercised; HPO and AutoML do not use `ExecutionBackend`; Spark is not a training backend; Dask full fit scatters from server | PARTIAL | M | `k8sexec` (HPO/AutoML on Ray) |
| Run-my-script remotely from CLI/IDE (`execute_remotely`, `az ml job create`, `wandb launch`) | AZ, SM, VX, CL, WB Launch, ZN, KF | Upload zip or git ref + command via REST/UI; SDK `client.training`; `mymlflow` CLI is for notebooks/device login (`SDK/mlflow_es`, Report notebooks) | No `mymlflow run`/`submit` CLI that packages cwd, picks env/compute and streams logs; no `MLproject`-style file | PARTIAL | M | `devx` |
| Container image per run / image build and registry for environments | AZ environments (ACR build), SM, VX, CL, KF, DK | Environments registry (pip/conda/image spec by hash, agent cache) (`dltrain/environments.py`) | Platform never builds or stores an image; image per run not recorded (`Run.image_digest` only from agent hello, Report repro); conda not in CUDA image | PARTIAL | M | `devx` |
| VS Code / remote IDE, SSH to a running notebook server | AZ, SM Code Editor, VX Workbench, DBX, CL, DK | code-server option on notebook servers (Report notebooks "code-server optional (MIT)") | Not exposed in UI as first-class; no SSH/VS Code remote tunnel; R/RStudio absent | PARTIAL | S | `devx` |
| Cost showback per run, project, deployment and LLM | AZ, SM, DBX, CL, MLF gateway | `costs/` estimates, budgets with block/pause, idle detection, CSV, alert webhooks + emails, Usage page (Report repro) | Prices start at zero (user estimate, by design); no real cloud bill import; no GPU-type price table preloaded | PARTIAL | S | `k8sexec` |

## 2. Experiment tracking and MLflow conformance

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| Verified compatibility with the real `mlflow` client (log, search, artifacts, registry, models, `mlflow.autolog()`) | AZ, SM, DBX (all speak MLflow) | Wide protocol surface: search, artifacts proxy, logged models, registry, aliases, stages (`api/tracking_compat*.py`, `tracking/registry_compat.py`; Report tracksrv) | Tests replay hand-written fixtures; the `mlflow` package is not used anywhere, not even in tests. Never validated against 2.x and 3.x clients. Multipart artifact upload not offered | PARTIAL | M | `trackcompat` |
| MLflow 3 GenAI client APIs (`mlflow.genai.load_prompt`, `search_traces`, `mlflow.genai.evaluate`, MLflow `/api/3.0/mlflow/traces`) | MLF, DBX, SM MLflow apps | OTLP receiver (`/api/v1/tracking/otlp/v1/traces`), own prompt/trace REST, own client `client.prompts.load` (`api/genai_*.py`; Report genaiops) | No MLflow-protocol route for traces or prompts, so existing MLflow GenAI code does not point at us | ABSENT | M | `trackcompat` |
| Import from MLflow beyond metadata; deployable models from MLflow/W&B | AZ, DBX, SM | Run import from MLflow-protocol server and W&B CSV/JSON; registry metadata imported, versions "never deployable" (`tracking/importer.py`) | No model-file import that becomes servable (dltrain `model-packages/import` handles pickles/ONNX/HF but is not joined to the MLflow importer) | PARTIAL | S | `trackcompat` |
| Run-level alerts and custom dashboards/panels, rich media and tables (W&B `alert`, Tables; Comet panels) | WB, CO, CL | Reports with 6 block types, HTML/PDF export, compare 2-20 runs, group-by, parallel coordinates (Report tracksrv) | No threshold alerts on a live run metric; no user-defined dashboards of panels; no logged tables/media with query UI; no run groups/sweep panels | PARTIAL | M | `trackcompat` |
| Autologging coverage | MLF, WB, CO, CL | sklearn, xgboost, lightgbm, catboost, lightning, keras, HF Trainer (Report tracksrv) | Raw PyTorch, statsmodels, Spark ML, Prophet/sktime; fake-module tests only | PARTIAL | S | `trackcompat` |
| Real-time collaboration on runs/notes | WB, CO | Comments on experiments/specs/runs (`api/comments.py` target types) | Not on models/deployments; no mentions digest | PARTIAL | S | `govern2` |

## 3. Deployment and serving

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| One-click deploy to external targets (K8s/KServe, SageMaker endpoint, Azure ML online endpoint, Vertex endpoint, Cloud Run) with status sync | AZ, SM, VX, DBX, KF, ZN | Export kits (Docker, ECS, SageMaker, ACA, Cloud Run, k8s manifests) (`exports/kit.py`); K8s manifests with HPA/KEDA/GPU generated for the standalone runtime (`serving_ops/manifests.py`); "external deployments" only receive predictions (`api/external_deployments.py`) | Platform never applies manifests or calls cloud APIs; no target connection type, no status sync, no rollback on target | PARTIAL | L | `deploytargets` |
| Self-managed autoscaling of runtimes | AZ, SM, VX, DBX serverless | Dedicated runtime process, dynamic batching, SLO, canary, blue/green, async, Kafka/Redis consumers, load test (`serving_runtime/`, `serving_ops/`; Report serving) | Autoscaling exists only as generated HPA/KEDA YAML; platform process launcher is on-demand; no GPU serving pool beyond manifest | PARTIAL | M | `deploytargets` |
| Edge / quantized export | SM Neo, VX, AZ | ONNX export (`api/runs.py:1164`) | No quantization, no TFLite/CoreML/TensorRT, no edge runtime | PARTIAL | M | `deploytargets` |
| Serving of framework models on the platform (torch, TF, HF) | all | dltrain serves packages on agents through an outbound relay (50-250 ms polling overhead, 1000 rows) (Report dltrain) | Server never loads non-ONNX bytes by design; relay latency makes it unsuitable for online low-latency | PARTIAL | M | `deploytargets` (agent-side direct runtime) |
| Batch inference endpoints at scale | AZ, SM, VX | Partitioned batch, resume, agent consumers (Report scale) | Untested; agent partition protocol never run | PARTIAL | S | gate (`int22`) |
| LLM/foundation-model serving catalog (hosted open models on our GPUs) | AZ, SM JumpStart, VX Model Garden, DBX FM APIs | Catalog + import + deploy to gateway endpoint or agent command (Report finetune); gateway for providers, vLLM/Ollama as upstream | No managed GPU model hosting (vLLM runtime we launch); depends on `k8sexec` | PARTIAL | M | `deploytargets` |

## 4. AutoML and model breadth

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| Custom metrics in AutoML and tuning | AZ, SM, DR, H2O, DK | Monitoring custom metrics via safe formula (`monitor2/formula.py`); engine `add_metric` (`ENG/core/experiment.py:2758`) | Not exposed to training/leaderboard/HPO objectives | ABSENT | S | `dlauto` |
| Neural networks inside AutoML (tabular DL, PyTorch/Keras) | AZ, SM Autopilot, DR, H2O DL, DBX | Engine has them; `Dockerfile.api` omits `deep` extras; custom jobs run any DL on agents (dltrain) | Not in AutoML leaderboard on the platform image | ABSENT (AutoML) | M | `dlauto` |
| Image/NLP AutoML beyond frozen embeddings: fine-tuned image classification, object detection, segmentation, NER | VX, AZ, SM Canvas, DR, H2O | Embeddings + tabular head (`images/embedder.py`, `texts`); LLM LoRA/QLoRA, classification, NER fine-tune on agents (Report finetune) | Vision fine-tuning (explicitly out: "No vision/embedding fine-tuning (catalog only)"); detection/segmentation absent; fine-tuning not wired to GPU (seam) | PARTIAL | L | `dlauto` |
| GPU for AutoML trials | AZ, SM, VX, DBX | `use_gpu` plumbing, `gpu` queue (`runs/dispatch.py:584`) | API image is CPU only (`xgboost-cpu`, no cuML); no GPU worker image besides agent | PARTIAL | M | `dlauto` |
| Bias mitigation applied to the model (reweighing, threshold optimizer, constraints) | AZ Fairlearn, SM Clarify, DR, H2O | Decision-level fairness, CIs, schedule, advisory text only (`fairness/`; Report fairness2 (e)) | Mitigation that retrains or post-processes | PARTIAL | M | `govern2` |
| Causal inference / uplift tooling | AZ EconML, DK | Uplift route and RAI counterfactuals (Report monitor2) | EconML-style causal; "not built" (design-monitor2.md:187) | PARTIAL | M | backlog |
| Forecasting depth (hierarchies, deep TS, probabilistic) | VX, DBX, DR, H2O | Rolling-origin backtest, intervals, panel (Report automlplus) | Hierarchical reconciliation only "a note"; no deep TS models | PARTIAL | M | backlog |
| Model-agnostic "bring your own model into leaderboard" (user estimator in AutoML) | DR custom tasks, H2O recipes, DK | Model Library toggles engine models (`api/model_library.py`) | Custom estimator/recipe upload | ABSENT | M | backlog |

## 5. Feature store and data

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| Streaming / push feature ingestion and on-demand (request-time) transforms | DBX, VX, SM, AZ | Offline PIT joins (`merge_asof`), online store in app DB, scheduled materialization, drift, lineage, deployment lookups (Report featstore, `featstore/offline.py`, `online.py`) | Streaming ingestion, on-demand transforms, Redis/low-latency online backend, in-warehouse PIT joins ("Not built" in Report featstore) | PARTIAL | M | `featstore2` |
| Feature serving at /predict with sub-10 ms and scale | DBX, VX, SM | `deployment_feature_lookups` using DB table | Latency/scale unproven; no caching | PARTIAL | S | `featstore2` |
| Data validation depth (Great Expectations / pandera parity) | AZ (signals), DBX, DK, DR | 10 rule types, suggestions, per-stage gates, scheduled kind, alerts (Report dataval) | Row quarantine, custom Python rules, expectation import, streaming validation ("Not built" in design-dataval.md) | PARTIAL | M | `featstore2` (data quality part) |
| Column-level and cross-workspace lineage, catalog integration (Purview, Unity Catalog) | AZ Purview, DBX UC, VX Knowledge Catalog, SM DataZone | Lineage graph by FK + edges, impact analysis, dataset versions immutable (Report dataval) | Column-level, cross-workspace, external catalog sync, OpenLineage export | PARTIAL | M | `govern2` |
| Large data beyond memory for training (out-of-core / Spark) | DBX, AZ, VX | Partitioned Parquet, DuckDB pushdown, samples, partitioned batch (Report scale) | Training still on samples + refit; no distributed trainer; Spark as backend not built | PARTIAL | L | `k8sexec` |
| Data connectors verified live (Snowflake, BigQuery, Redshift, SQL Server, Oracle) | all | Snowflake/BigQuery hardened with key-pair auth, batched Arrow (Beta); S3/GCS/Azure/Databricks/HF/W&B (Report integrations) | Never tested against real services; Redshift, SQL Server, Oracle still experimental; Google Sheets source absent; Delta Sharing absent | PARTIAL | M | `integ2` |
| Labeling beyond current scope | SM Ground Truth, H2O Label Genie, DK | Projects, consensus, kappa, spans/boxes, active learning, LLM pre-label reuse, annotator role, export as version (Report labeling) | Audio/video, vendor workforce, model-in-the-loop pre-label from our trained models (only TF-IDF logistic and LLM extract); annotator role is not a hard lockdown | PARTIAL | M | backlog |

## 6. GenAI / LLMOps

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| RAG builder and vector store (index, chunking policy, retrieval eval, hybrid search) | AZ, SM, VX, DBX Vector Search, DK | "Ask your documents" (`rag/`: chunker, embedder, retrieval, answer); vectors as DB blobs with numpy brute force (`db/models.py:2982`) | No user-defined RAG pipeline, no ANN/pgvector index, no retrieval metrics, no RAG as deployable app | PARTIAL | L | `ragops` |
| Guardrails and safety filters on gateway | VX, SM Bedrock, DBX AI Gateway, DR, DK LLM Mesh | Gateway with fallback, budgets, rate limits, cost, PII masking in traces (`llm_endpoints/`, `genai/masking`) | Input/output policy checks (PII, toxicity, jailbreak), per-endpoint guardrail config | ABSENT | M | `ragops` |
| Agent evaluation and multi-turn / session eval, simulated conversations | MLF 3.10, VX, DBX | Judge runs on traces, online evaluation rules with sampling/alerts, session id captured (Report genaiops) | Multi-turn judge across a session, trace-level tool-call metrics, simulation, rubric library | PARTIAL | M | `ragops` |
| Prompt playground and side-by-side compare against registry prompts | MLF, WB Weave, CO Opik, DBX | Prompt registry (versions, aliases, diff, render, lineage); playground exists on gateway endpoint detail (`components/llm/EndpointDetail.tsx`) | Not joined to registry prompt versions or to trace-to-prompt "open in playground" | PARTIAL | S | `ragops` |
| Fine-tune beyond LLM LoRA | VX, SM, DBX | LoRA/QLoRA, classification, NER, provider-hosted (OpenAI protocol only) (Report finetune) | Hosted fine-tuning for non-OpenAI providers, DPO/RLHF, evaluation-gated promotion | PARTIAL | M | backlog |

## 7. Registry, governance and platform

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| Promotion across workspaces / environments (dev to prod registry, cross-account) | DBX UC, SM, AZ registries, VX | Aliases, stages, signature, code lineage, deployment links, validator gate, evidence pack, approvals (Report tracksrv, validator, evidence) | One registry per workspace; no copy/promote between workspaces or installations, no signed model transfer | ABSENT | M | `govern2` |
| Registry events and CI triggers (webhooks on version/stage, Event Grid, EventBridge) | MLF webhooks, AZ, SM | Webhook events for many surfaces including `validation.override`, `fairness.flag`, `genai.alert`, serving, SLO (Reports) | No explicit registry version-created / alias-moved event verified; no GitHub PR status/check back | PARTIAL | S | `govern2` |
| Audit/export to SIEM and immutable log storage | AZ, SM CloudTrail, DBX | Signed evidence pack, hash-chained audit log, export (Report evidence; `audit_export.py`) | Streaming sink (syslog/Splunk/S3 Object Lock); chain begins at upgrade, no WORM | PARTIAL | S | `govern2` |
| Network-level enterprise controls (private networking, customer-managed keys) | AZ, SM, VX | Egress guard, secrets key, Helm NetworkPolicy, Terraform AWS (Report platform) | Terraform GCP/Azure not done; Helm/Terraform never validated by their tools; no BYOK/KMS integration | PARTIAL | M | `k8sexec` |
| SAML single logout, signed AuthnRequest, passkeys as primary | AZ/DBX | SAML SP, SCIM 2.0, TOTP/WebAuthn, custom roles, group sync, installation MFA (Report platform) | SLO, signed requests, passkey login | PARTIAL | S | `govern2` |
| Multi-replica correctness | all managed | Pubsub bridge, cache TTL, scheduler leader lock, tunnel broker over Redis (Reports platform, pipedag, notebooks) | Redis paths never exercised; only in-process pool tested | PARTIAL | S | gate (`int22`) |

## 8. Monitoring and responsible AI (residual)

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| Drift on text, image embeddings and LLM outputs | DR, VX v2, DBX profiling | Tabular PSI/JS, quality, prediction drift, attribution drift, late labels, hysteresis alerts (`monitor2/`; Report monitor2) | Embedding/text/image drift, LLM output drift beyond online judge rules | PARTIAL | M | `featstore2` or backlog |
| Closed-loop retraining on new labelled data with auto-promotion gates | DR, SM Pipelines, AZ | Pipelines with drift/data-arrival/webhook triggers, evaluate-vs-champion gate, approvals (Report pipedag) | Not wired to monitor2 alerts as a first-class "on breach run pipeline X"; verify end to end | PARTIAL | S | gate (`int22`) |
| Monitoring external-endpoint predictions (SageMaker/Azure/Vertex hosted) | VX v2, DR | `external_deployments` receive predictions and actuals but need a platform `trial_id` | Register a model by reference without a platform trial | PARTIAL | S | `deploytargets` |

## 9. Developer experience and integrations (residual)

| Capability | Competitors | What we have | What is missing | Status | Size | Branch |
|---|---|---|---|---|---|---|
| SDK parity for new features | all | SDK resources for most wave 11-13 features; `mlflow_es.tracking` fluent client | Many SDK tests unwritten or unrun; no typed async client; no R/Java clients | PARTIAL | S | gate |
| Airflow/Prefect/Kubeflow exports | AZ, VX, KF, ZN | Exports + provider packages, GitHub Actions/GitLab CI templates (Report pipedag) | Packages not in uv workspace; trigger-and-follow only (steps are not re-implemented) | PARTIAL | S | backlog |
| Visual pipeline for non-code users | DK Flow, AZ designer, DR | Visual DAG editor + linear Pipeline Studio (Report pipedag) | Condition/foreach UX unproven; not run in browser | PARTIAL | S | gate |

## Closed by wave 10-13 (do not re-plan)

Verified from reports (all unrun):
- Nested runs, search language, notes, soft delete, artifacts browser, logged models, reports with versions, MLflow-protocol server breadth, run import, SDK tracking client with system metrics (tracksrv).
- Registry aliases, tags, signature; code lineage and environment capture (tracksrv, repro).
- HPO: random/grid/TPE/CMA-ES/NSGA-II, pruners, constraints, multi-objective, UI ranges and charts, agent worker (hpo).
- Custom training jobs, environments, distributed torchrun, model import (pickle/ONNX/HF/TF), serving on agents (dltrain).
- DAG pipelines with triggers, leader lock, exports (pipedag).
- Dedicated serving runtime, canary/blue-green rollouts, SLO, async, Kafka/Redis streams, load test (serving).
- Feature store offline + online DB (featstore); data validation, immutable versions, lineage graph (dataval); labeling with active learning (labeling).
- Model monitoring v2, SHAP/PDP/ICE, counterfactuals, error analysis, scorecard (monitor2); reason codes; fairness at the decision; validation report; independent validator; signed evidence pack and audit chain.
- Prompt registry, OTLP tracing, trace judge, online evaluation, masking (genaiops); fine-tune catalog and jobs (finetune); S3/GCS/Azure/Databricks/HF/W&B connectors (integrations).
- Real notebooks on agents, versions, parametrised jobs, CLI device sign-in (notebooks); reproducibility record, reproduce, cost estimates, budgets, idle stop (repro).
- AutoML modes, search log, insights, blueprint, AutoDoc, glass-box notebook, imbalance and lag/target-encoding steps (automlplus).
- RBAC permission catalogue, custom roles, 2FA, SAML, SCIM, Helm chart, Terraform AWS, multi-replica audit (platform); partitioned data, DuckDB pushdown, agent batch scoring (scale).

## WAVE14 proposal (max 8 feature branches; assumes the section 0 gate lands first)

Ranked by importance for a DS/MLE buyer.

1. `feat/studio-v2-k8sexec`: managed elastic compute.
   - Kubernetes executor next to compute agents: a training job, HPO trial, notebook server or serving runtime becomes a K8s Job/Pod from a kubeconfig or in-cluster connection, with node selectors, GPU, spot tolerations and checkpoint-resume contract.
   - Agent pools with scale-to-zero and idle shutdown; per-project quotas, priorities and CPU/RAM limits also for AutoML/HPO trials.
   - Register `ExecutionBackend` for Ray/Dask on that executor and route HPO and AutoML trials through it.
   - Merge Helm `gpuWorker` and `gpuAgents`; Terraform GCP and Azure modules; validate chart and modules with their own tools.
2. `feat/studio-v2-devx`: code-first developer workflow.
   - `mymlflow run/submit` CLI that packages the working dir (or git ref), picks environment and compute, streams logs and links the tracking run; an `MLproject`-compatible file.
   - Image build and store for environments (digest recorded per run), conda in the CUDA image, image per run in repro.
   - First-class VS Code (code-server) and SSH tunnel on notebook servers; autologging for raw PyTorch, statsmodels and Spark ML.
3. `feat/studio-v2-trackcompat`: MLflow conformance and tracking extras.
   - Test suite that installs the real `mlflow` 2.x and 3.x clients against the server (log, search, artifacts, registry, `autolog`, multipart upload); fix deviations listed in Report tracksrv.
   - MLflow-protocol routes for traces and prompts so `mlflow.genai` code works; make MLflow-imported model files servable via the dltrain package importer.
   - Run-metric threshold alerts, user-defined dashboards of panels, logged tables and media.
4. `feat/studio-v2-deploytargets`: deploy where the customer runs.
   - Target connections (K8s/KServe, SageMaker, Azure ML online, Vertex, Cloud Run) that apply the kit, sync status and roll back; register external endpoints by model reference without a platform trial.
   - Autoscaling configured by the platform, not just YAML; GPU serving pool for framework models and a vLLM runtime for foundation models.
   - Quantized ONNX and an edge export option.
5. `feat/studio-v2-dlauto`: model breadth.
   - Custom metrics exposed to AutoML leaderboards, HPO and monitoring through one definition.
   - Neural nets in AutoML (tabular DL) with GPU image, and fine-tuned image classification plus object detection on agents (wired to the dltrain executor).
   - Bring-your-own estimator/recipe into the leaderboard; bias mitigation applied to a model (reweighing, threshold optimizer).
6. `feat/studio-v2-featstore2`: feature platform and data quality depth.
   - Streaming ingestion reusing `serving_ops/streams` consumers; on-demand transforms at request time; Redis backend and cache for online serving; in-warehouse PIT joins.
   - Validation: row quarantine, custom rules without code execution (expression language from `pipedag/expr.py`), Great Expectations/pandera suite import.
   - Embedding/text drift in monitor2.
7. `feat/studio-v2-ragops`: GenAI completion.
   - RAG pipeline builder with pgvector/ANN index, chunk/embedding policy, retrieval evaluation and deployment as an endpoint.
   - Guardrails (PII, toxicity, jailbreak, JSON schema) on the gateway with per-endpoint config and trace flags.
   - Multi-turn/session judges, tool-call metrics, conversation simulation; playground tied to registry prompt versions and traces.
8. `feat/studio-v2-govern2`: registry and governance closeout.
   - Promote/copy a model between workspaces or installations with signature and evidence; registry events (version created, alias moved) as webhooks plus CI status back to GitHub.
   - Column-level and cross-workspace lineage with OpenLineage export; catalog sync (Unity Catalog/Purview).
   - Audit stream to SIEM/S3 Object Lock; SAML single logout, signed AuthnRequest; comments on models and deployments.

Backlog (not in WAVE14): causal inference (EconML), hierarchical/deep forecasting, audio/video labeling, DPO/RLHF fine-tuning, R/RStudio, Delta Sharing, Google Sheets source, real-time notebook co-editing.
