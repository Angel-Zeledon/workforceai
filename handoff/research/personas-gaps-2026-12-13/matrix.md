# Persona capability matrix (2026-12-13)

Owner goal: everything a data engineer (DE), data scientist (DS), data analyst (DA), ML engineer (MLE) and agentic engineer (AE) needs, closely joined, in one app.

## Scope and method

- Ground truth is "after integration": `.worktrees/sv2-int22` (int21 + platform + wave14 + enterprise + llmbase + leaderlock, HEAD `ac1c737b1`) plus the committed state of the in-flight branches analyst-dash, analyst-sql, analyst-reports, analyst-pivot, bi-semantic, bi-rls, agentcore, byomodel, helptips and deploytargets.
- Statuses were checked in the code: routers (`@router.*`), route registry `WEB/nav/routes.ts`, `WEB/App.tsx`, the pages and the services. Branch reports were used only for limits. Several of them are stale: the agentcore, analyst-dash, analyst-pivot and bi-semantic reports say "paused", but their branch logs show later commits with backend and UI.
- Read-only audit. Nothing was executed. Almost all wave 10-14 code has never been run (parity-gaps §0), so REAL means "written end to end", not "verified".

**Statuses**
- **REAL:** API and UI both exist in int22, or in an in-flight branch with both committed. In-flight items are tagged **IF:**`branch`.
- **PARTIAL:** one of these holds:
  - backend only (no UI), or UI only;
  - limited scope;
  - committed but not wired.
- **ABSENT:** not in any source.

**Abbreviations**
- `SRV/` = `services/api/pycaret_server/`
- `WEB/` = `apps/web/src/`
- `SDK/` = `packages/sdk-python/mlflow_es/`
- `MCP/` = `packages/mcp-server/mlflow_es_mcp/`

Paths are inside `sv2-int22` unless a branch is named.

## Summary counts

| Persona | REAL | PARTIAL | ABSENT | Rows |
|---|---|---|---|---|
| Data engineer | 13 | 14 | 3 | 30 |
| Data scientist | 21 | 11 | 2 | 34 |
| ML engineer | 21 | 10 | 2 | 33 |
| Data analyst | 12 | 12 | 5 | 29 |
| Agentic engineer | 14 | 9 | 10 | 33 |

How the counts read:
- DS and MLE are the most complete. Their gaps are mostly "API exists, no UI" and "never run against a real service".
- DE has pieces but no transform layer: no SQL models, backfill or declarative apply.
- DA depends on 6 in-flight branches that do not yet talk to each other.
- AE has strong LLMOps but almost no agent lifecycle: agents cannot yet be triggered, published, evaluated or given memory.

---

## 1. Data engineer (DE)

| # | Capability | Status | Evidence | What is missing |
|---|---|---|---|---|
| 1 | Connect relational databases and warehouses (Postgres, MySQL, SQL Server, Oracle, Redshift, Snowflake, BigQuery, Databricks) | REAL | `SRV/datasources/*_driver.py`, `api/connections.py`, `WEB/pages/Connections.tsx` | Never tested against live services. Redshift, SQL Server and Oracle are labelled experimental. |
| 2 | Files and object storage (CSV, Excel, Parquet, URL, S3/GCS/Azure) | REAL | `datasources/{csv,excel,parquet,object,http}_driver.py`, `object_backends.py`, `AddDataDialog.tsx` | No Delta, Iceberg or Hudi table formats. |
| 3 | SaaS connectors | PARTIAL | `shopify`, `woocommerce`, `hubspot`, `klaviyo` and `holded` drivers | Commerce and CRM only. No Google Sheets, Salesforce, Stripe, GA4, ads platforms, Jira, Zendesk, and no generic "REST API to table" builder with pagination and auth. |
| 4 | Scheduled refresh / sync of a source | PARTIAL | `api/data_refresh.py` (auto-refresh, schema-change detection, accept dataset), `DataRefreshCard.tsx` | Full re-pull only. No incremental cursor (updated_at or id watermark), no merge/upsert, no per-table sync modes. |
| 5 | CDC / streaming into tables | PARTIAL | Streams exist only for serving (`serving_ops/streams/`) and features (`featstore/streaming.py`) | No Kafka/Debezium/Postgres logical-replication source that lands rows as a dataset. |
| 6 | SQL transformations as modelled tables (dbt-like: SQL model, `ref`, tests, materialised table/view, DAG built from refs) | ABSENT | Saved queries are read-only (IF:analyst-sql `queries/`) | The whole transform layer. Today a DE can read and validate but not build derived tables. |
| 7 | Visual data preparation recipes | REAL | `SRV/dataprep/`, `pages/PrepareData.tsx`, recipe column lineage (`api/lineage_governance.py:48`) | n/a |
| 8 | Python transform whose output becomes a dataset | PARTIAL | pipedag `python`/`notebook` steps run on dltrain/notebook agents (`pipedag/steps.py:652,690`, `seams.py`) | The step output is not registered as a dataset version. It stays a job artifact. |
| 9 | DAG orchestration (cron, webhook, git-push, data-arrival and drift triggers, retries, cache, rerun-from-step, versions) | REAL | `api/orchestration.py`, `SRV/pipedag/`, `pages/Orchestration*.tsx` | n/a |
| 10 | Data-oriented step library | PARTIAL | Handlers: `data_load`, `validate`, `prepare`, `train`, `notebook`, `evaluate`, `register`, `approval`, `deploy`, `batch_predict`, `notify`, `condition` (`pipedag/steps.py`) | Every step is about ML. There is no `sql`, `extract/sync`, `export/write`, `sensor/wait-for`, `dbt-model` or `for-each partition` step. |
| 11 | Backfill and partition-aware runs (run the DAG for a date range) | ABSENT | n/a | Date-partition parameters, backfill UI, catch-up. |
| 12 | Hand off to Airflow/Prefect/Kubeflow | PARTIAL | `GET /orchestration/pipelines/{id}/export`, `packages/airflow-provider-mymlflow`, `packages/prefect-mymlflow` | The provider packages are not in the uv workspace. The exports trigger and follow runs but do not re-implement steps. |
| 13 | Data quality rules, gates, quarantine, GE/pandera import | REAL | `SRV/dataval/{rules,quarantine,importers}.py`, `DataValidationPanel.tsx`, `DataValidationQuarantine` | n/a |
| 14 | Data contracts with freshness | PARTIAL | `POST /data-contracts/check` (`api/data_contracts.py:56`) | Ad-hoc check only. No stored contract per dataset, no schedule, no SLA breach alert, and no UI (`WEB/api` has no client). |
| 15 | Freshness and volume observability on sources | PARTIAL | `DataSource.last_refresh_status/refresh_failures` (`db/models.py`) | No freshness SLA, no "stale" badge across consumers, no volume-anomaly check per refresh. |
| 16 | Immutable dataset versions | REAL | `dataval/versions.py`, `DataVersionsPanel.tsx` | n/a |
| 17 | Data catalog (search, descriptions, tags, owner/steward, column docs, PII class, certified, glossary) | PARTIAL | `DataSource` has only `name`, `kind`, `config`, `description`; `pages/AllDatasets.tsx` is a list | Tags, owners, column descriptions, sensitivity classes, certification, glossary terms and catalog search are all missing. |
| 18 | Lineage source to dataset version to run to model to deployment to predictions; column lineage of recipes; OpenLineage export; Unity Catalog/Purview sync | REAL | `dataval/lineage.py` (`KINDS`), `api/lineage_governance.py`, `components/govern2/Govern2Lineage.tsx`, `CatalogConnectionsCard.tsx` | Stops at ML assets. See unity.md §1 for the missing node kinds. |
| 19 | Profiling | REAL | `pages/DataProfile.tsx`, `profile_signals` | n/a |
| 20 | Large data (partitioned Parquet, DuckDB pushdown, Spark source, sampling) | PARTIAL | `SRV/scale/` | Spark is a source only. Training uses samples. Ray/Dask have never been run. |
| 21 | Feature pipelines (definitions, PIT offline, online, materialisation, streaming, on-demand) | REAL | `SRV/featstore/` (`streaming.py`, `transforms.py`, `warehouse.py`), `pages/FeatureStore.tsx`, `FeaturePlatformPanels.tsx` | Latency unproven. |
| 22 | Write results back (reverse ETL / to warehouse tables) | PARTIAL | `crm_push.py` (people fields to CRM) | No write of predictions or transformed data to a DB table, warehouse or bucket prefix. |
| 23 | Secrets and connections | REAL | `pages/Secrets.tsx`, `Connections.tsx`, sealed credentials | n/a |
| 24 | Git as the source of truth for pipelines | PARTIAL | `api/git_repos.py`, git-push trigger, YAML export, `notebooks/gitsync.py` | A pipeline is not synced from a repo path, and there is no PR preview or diff of a pipeline against main. |
| 25 | Compute for heavy jobs (K8s executor, pools, quotas) | REAL | `api/compute_pools.py`, `pages/ComputePools.tsx` (k8sexec) | Node logs are not in the UI. Never run on a live cluster. |
| 26 | SQL editor with schema browser and visual builder | REAL IF:analyst-sql | `pages/Queries.tsx`, `SRV/queries/`, `api/queries.py` | No syntax highlighting. No server-side CSV. |
| 27 | Alerting on pipeline failures | PARTIAL | `notify` step, webhooks, per-user email switches (`notifications.py`) | No in-app inbox, no on-call integration, no per-pipeline failure subscription UI. |
| 28 | Job environments and images | REAL | `dltrain/environments.py`, devx image build and registry (`TrainingEnvironments.tsx`) | Conda is not in the CUDA image. |
| 29 | Declarative project bundle (YAML of sources, contracts, pipelines, schedules; `plan`/`apply` from CI) | ABSENT | SDK resources exist, plus a per-pipeline YAML export | One "workspace as code" format with diff and apply. |
| 30 | Cost per pipeline or source | PARTIAL | `SRV/costs/` per run, project and deployment | Not rolled up per DAG pipeline or per refresh. |

## 2. Data scientist (DS)

| # | Capability | Status | Evidence | What is missing |
|---|---|---|---|---|
| 1 | Jupyter servers on agents (sizes, idle stop, versions, parametrised jobs, code-server, SSH) | REAL | `SRV/notebooks/`, `pages/NotebookServers.tsx`, `Notebooks.tsx`, `NotebookEditor.tsx` | No SSH on K8s or in Helm. No R/RStudio. |
| 2 | In-browser notebooks | REAL | `NotebooksLite.test.tsx`, `WEB/notebooks/` | Runs without pycaret (by design). |
| 3 | EDA, profile, explore modal | REAL | `DataProfile.tsx`, `DatasetExploreModal.tsx`, `data_doctor` | n/a |
| 4 | Statistical tests (t-test, ANOVA, ...) saved per project | REAL | `pages/Analyses.tsx`, `api/analyses.py` | n/a |
| 5 | Visual ML pipeline (Pipeline Studio) | REAL | `PipelineStudio*.tsx`, `api/pipeline_specs.py` | n/a |
| 6 | AutoML (classification, regression, clustering, anomaly, forecast, text, image embeddings, recsys, uplift) | REAL | `api/automl*.py`, `SRV/{recsys,uplift,texts,images}` | n/a |
| 7 | Feature engineering (auto FE, text features) | REAL | `api/autofe.py`, `AutoFeaturePanel.tsx`, `api/text_features.py` | n/a |
| 8 | Custom metrics in leaderboard, HPO and monitoring | PARTIAL | dlauto (REST/SDK) | No UI toggle in the new-run form (dlauto report). |
| 9 | Neural nets in AutoML; bring-your-own estimator | PARTIAL | `SRV/neural`, `SRV/byoest`, dlauto | No UI. A BYO estimator runs on agents only. |
| 10 | HPO studies (TPE, CMA-ES, NSGA-II, pruners, charts) | REAL | `api/hpo.py`, `pages/Optimization*.tsx`, `HpoCharts.tsx` | n/a |
| 11 | Code-first tracking SDK, MLflow-compatible server, autolog | PARTIAL | `api/tracking_compat*.py`, `SDK/tracking` | The conformance harness has never run against mlflow 2.x/3.x clients (trackcompat report). NaN metrics get a 422. |
| 12 | Compare and diff runs | PARTIAL | `TrackingCompare.tsx`, `TrialCompare.tsx`; `GET /runs/{a}/diff/{b}` (`api/runs.py:612`) | Run Diff has no UI (no client in `WEB/api`). |
| 13 | Run-metric dashboards and threshold alerts | PARTIAL | `pages/Dashboards.tsx` (trackcompat) at `/workspaces/:wsId/dashboards` | The route is missing from `nav/routes.ts` (orphan, no breadcrumb or nav). IF:analyst-dash adds a different page with the same path and file name (collision, unity.md §4). |
| 14 | Custom training jobs (GPU, torchrun, environments) | REAL | `api/training.py`, `pages/TrainingJobs.tsx`, `NewTrainingJob.tsx` | n/a |
| 15 | Templates (experiment configs, use-case gallery) | REAL | `ExperimentTemplates.tsx`, `UseCaseTemplates.tsx` | n/a |
| 16 | Dataset versions pinned to runs | REAL | repro and dataval seam (`seams.py`) | n/a |
| 17 | Use feature-store training sets (PIT) | REAL | `featstore/offline.py` | n/a |
| 18 | Explainability (SHAP, PDP/ICE, what-if, counterfactuals, error analysis, reason codes) | REAL | `SRV/{xai,whatif,rai,reasoncodes}`, monitor2 | n/a |
| 19 | Fairness and bias mitigation | PARTIAL | `api/fairness*.py`, `components/fairness` | The mitigation panel has no UI (dlauto report). |
| 20 | Forecasting workbench and backtests | REAL | `ForecastWorkbench.tsx`, `api/backtests.py` | No hierarchical reconciliation and no deep TS models. |
| 21 | Causal inference beyond uplift | PARTIAL | `api/uplift.py` | No EconML-style estimators. |
| 22 | Vision fine-tune (detection, segmentation) | PARTIAL | `api/vision_finetune.py`, `SRV/visionft` | No wizard UI. |
| 23 | Labeling with active learning | REAL | `pages/Labeling*.tsx`, `api/labeling.py` | No audio or video. |
| 24 | Reports, model card, AutoDoc | REAL | `Reports.tsx`, `ReportEditor.tsx`, `ModelCard.tsx`, `api/autodoc.py` | n/a |
| 25 | Collaboration (comments, mentions) | PARTIAL | `api/comments.py:63` targets `experiment`, `pipeline_spec`, `run`, `registered_model`, `deployment` | No comments on datasets, notebooks, dashboards, queries, agents, prompts or DAGs. No watch/follow. |
| 26 | Git repositories | REAL | `api/git_repos.py`, `GitRepositories.tsx` | n/a |
| 27 | `mymlflow run/submit` from CLI, MLproject | REAL | devx (`SDK/cli`) | Agent pins are by id only. |
| 28 | Reproducibility record and reproduce | REAL | `api/repro.py` | n/a |
| 29 | Cost and time estimate before running | PARTIAL | `POST /runs/estimate` (`api/runs.py:239`) | No UI. |
| 30 | Hand a model to MLE (register, request approval, validator) | REAL | `api/registry.py`, `model_approvals.py`, `ValidationInbox` | n/a |
| 31 | Share results with business (share links, public forms) | REAL | `api/shares.py`, `api/public_forms.py` | n/a |
| 32 | Pull an analyst's saved query or pivot into a dataframe or dataset | PARTIAL | IF:analyst-sql `run_saved_query` seam | No "materialise as dataset version" and no SDK `queries.run`. |
| 33 | AI assistant inside notebooks (advisory code suggestions) | ABSENT | n/a (no LLM hook in `WEB/notebooks`, `SRV/notebooks`) | Copilot exists for pipelines only (`api/copilot.py`). |
| 34 | Real-time notebook co-editing | ABSENT | n/a | Backlog in parity-gaps. |

## 3. ML engineer (MLE)

| # | Capability | Status | Evidence | What is missing |
|---|---|---|---|---|
| 1 | Registry (versions, aliases, stages, tags, signature) | REAL | `api/registry.py:322`, `RegisteredModels.tsx`, `RegisteredModelDetail.tsx` | n/a |
| 2 | Approvals and independent validator gate | REAL | `model_approvals.py`, `api/model_validation.py` | n/a |
| 3 | Evidence pack, hash-chained audit, signed artifacts, SIEM streams | REAL | `SRV/evidence`, `artifact_integrity`, `api/audit_streams.py` | n/a |
| 4 | CI/CD (GitHub check status, registry events as webhooks) | REAL | `govern2/ci.py`, `govern2/events.py` | n/a |
| 5 | Online REST endpoints | REAL | `api/deployments.py`, `Deployments.tsx` | n/a |
| 6 | Dedicated runtime, batching, async | REAL | `SRV/serving_runtime`, `ServingRuntimes.tsx` | n/a |
| 7 | Canary, blue/green, shadow challengers | REAL | `serving_ops/gateway.py`, `api/challengers.py` | n/a |
| 8 | Batch and scheduled predictions (partitioned, resumable) | REAL | `api/batch_predictions.py`, `api/prediction_schedules.py`, `scale/batch.py` | n/a |
| 9 | Streaming inference (Kafka, Redis) | REAL | `serving_ops/streams/` | n/a |
| 10 | Deploy to external targets (K8s/KServe, SageMaker, Azure ML, Vertex, Cloud Run) with status sync and rollback | PARTIAL | IF:deploytargets `SRV/deploytargets/`, `pages/DeployTargets.tsx` | The platform does not build images. K8s is token-only and blue/green only. Tested against fakes only. The model picker is a plain id field. |
| 11 | Autoscaling controlled by the platform | PARTIAL | Generated HPA/KEDA YAML (`serving_ops/manifests.py`); k8sexec keeps 1 replica | No scale-to-zero controller. |
| 12 | GPU serving pool and vLLM runtime | PARTIAL | IF:deploytargets `deploytargets/vllm.py`, `GpuPools.tsx` | The vLLM endpoint has no auth (must stay private). |
| 13 | Edge and quantised export | PARTIAL | IF:deploytargets `deploytargets/edge.py`, `EdgeExportCard.tsx` | No TFLite, CoreML or TensorRT. |
| 14 | Bring-your-own model upload (sandboxed load) | REAL IF:byomodel | `SRV/model_upload/`, `api/model_uploads.py`, `ImportModelDialog.tsx` | n/a |
| 15 | Framework model packages (HF, TF, torch) served on agents | REAL | `api/model_packages.py`, `ModelPackages.tsx` | Relay latency 50-250 ms. |
| 16 | Monitoring (drift, performance, late labels, attribution drift) | REAL | `SRV/monitor2`, `api/model_monitor.py`, Deployments `health` tab | n/a |
| 17 | Embedding, text and LLM-output drift | PARTIAL | featstore2 / online judge rules | No image-embedding drift dashboard. |
| 18 | Closed-loop retrain on alert breach | PARTIAL | pipedag drift trigger, `retraining.py` | "On breach run pipeline X" is not a first-class link from the monitor UI. Unverified end to end. |
| 19 | SLO and load test | REAL | `SRV/serving_ops` | n/a |
| 20 | Online features at predict | REAL | `deployment_feature_lookups` | Latency unproven. |
| 21 | K8s executor, pools, quotas, priorities, spot and checkpoint contract | REAL | k8sexec (`api/compute_pools.py`) | No preemption. Never run on a live cluster. |
| 22 | Environment images registry (digest per run) | REAL | devx | n/a |
| 23 | Cost showback and budgets with brake | REAL | `api/costs.py`, `Costs.tsx` | n/a |
| 24 | Dry-run predict, payload contract, enriched predictions | PARTIAL | enterprise (`ent-dryrun`, `ent-contract`) | API only: no client in `WEB/api`. |
| 25 | Multi-replica HA (leader lock with epoch fencing) | REAL | `leader.py`, `scheduler_lock.py`, `api/queue_admin.py` | Redis paths never exercised. |
| 26 | Helm and Terraform | PARTIAL | `infra/helm`, `infra/terraform` | Never validated by their own tools. |
| 27 | Cross-workspace or cross-installation promotion | REAL | `govern2/transfer.py` | n/a |
| 28 | One-click rollback | REAL | `DeploymentVersionsCard.tsx`, deploytargets rollback | n/a |
| 29 | Prediction logs with `trace_id` | REAL | enterprise (`prediction_logs`) | n/a |
| 30 | On-call notifications | PARTIAL | Webhooks, deployment action rules (Slack/Telegram, `webhooks.py:56`) | No PagerDuty/Opsgenie/Teams. No in-app inbox. |
| 31 | Fleet ops view (all endpoints: SLO, drift, cost, errors on one screen) | PARTIAL | Deployments `health` tab | Per-deployment cards only. No fleet table with sort and filter. |
| 32 | Scheduled model-health report to stakeholders | ABSENT | IF:analyst-reports sources = governed metric and ask plan (`analyst_reports/sources.py`) | No deployment/monitoring source. |
| 33 | Write predictions to a table or data source for downstream use | ABSENT | Only downloads and CRM push | See unity.md §6 (handoff MLE to DA). |

## 4. Data analyst (DA)

| # | Capability | Status | Evidence | What is missing |
|---|---|---|---|---|
| 1 | Connect or upload data | REAL | see DE 1-3 | n/a |
| 2 | Ask your data (natural language to query plan, chart and sentence; guided builder without LLM) | REAL | `api/ask_data.py`, `AskDataPanel.tsx` | n/a |
| 3 | Governed metric definitions with approval | REAL | `pages/MetricDefinitions.tsx`, `api/metrics.py` | n/a |
| 4 | "Why it changed" key drivers | REAL | `SRV/drivers`, `api/drivers.py` | n/a |
| 5 | SQL editor, visual builder, saved parameterised queries | REAL IF:analyst-sql | `pages/Queries.tsx`, `api/queries.py` | No highlighting. |
| 6 | Pivot and explore (date buckets, top-N, totals, percentages) | REAL IF:analyst-pivot | `pages/Explore.tsx`, `SRV/pivot/`, `api/pivot.py` | Unverified. |
| 7 | Dashboard builder (panels, global filters, versions, read-only share link) | REAL IF:analyst-dash | `pages/Dashboards.tsx`, `DashboardPage.tsx`, `SRV/dashboards/`, `api/dashboards.py` | Collides with the trackcompat `Dashboards.tsx` and its route. Panel sources: data source, saved query, metric (`dashboards/spec.py:33`); no pivot or semantic source. |
| 8 | Chart types | PARTIAL | `KINDS = kpi, table, bar, line, pie, text` (`dashboards/spec.py`) | No scatter, area, stacked, combo, map, heatmap, funnel or gauge. No conditional formatting. |
| 9 | Cross-filter and drill-through | ABSENT | bi-rls report "drill / cross-filter specs were not built" | Both. |
| 10 | Semantic model (entities, relationships, measures, time intelligence) | PARTIAL | IF:bi-semantic `SRV/semantic/`, `api/semantic.py`, `pages/SemanticModels.tsx` (Settings) | Dashboards, pivot and SQL do not consume it. Entity targets have no consumer (bi-rls report). |
| 11 | Scheduled reports and threshold alerts (email HTML+CSV, signed webhook) | PARTIAL | IF:analyst-reports `SRV/analyst_reports/`, Settings > Automation `#scheduled-reports` | Sources are only metric and ask plan. Dashboards and saved SQL are not plugged in. Buried in Settings. |
| 12 | Row-level security and signed embedding | PARTIAL | IF:bi-rls `SRV/bi_security/`, `RowSecurityCard.tsx`, `EmbedTokensCard.tsx` | Enforced only in the ask_data executor. SQL, pivot, dashboards and raw downloads are not guarded. Emailed reports have no per-recipient viewer. |
| 13 | Export (CSV, Excel, PDF, image) | PARTIAL | Browser CSV (analyst-sql); HTML/PDF of tracking reports | No dashboard PDF or PNG. No Excel export of a query or pivot. |
| 14 | Customers (RFM, ABC, cohorts, overdue) | REAL | `pages/Customers.tsx` | n/a |
| 15 | Generic funnels and retention | PARTIAL | Cohorts in Customers only | Funnel and retention on any event table. |
| 16 | A/B and statistical tests | REAL | `Analyses.tsx` | n/a |
| 17 | No-code forecasting of a metric | REAL | `StartFlow.tsx`, `ForecastWorkbench.tsx` | n/a |
| 18 | Model predictions as a queryable table in BI | ABSENT | n/a | Prediction sink to data source (unity.md §6). |
| 19 | Ask your documents | REAL | `pages/Knowledge.tsx`, `api/knowledge.py` | n/a |
| 20 | Data apps and public forms | REAL | `api/public_forms.py`, `SRV/pubform` | n/a |
| 21 | Spreadsheet sources | PARTIAL | Excel upload | No live Google Sheets (`design-sheets.md` exists but no driver in `datasources/`). |
| 22 | Calculated fields | PARTIAL | dataprep formula; semantic measures (IF) | No per-dashboard or per-pivot calculated column. |
| 23 | Comments and annotations on dashboards | ABSENT | `comments.py` targets exclude dashboards | n/a |
| 24 | Mobile view | PARTIAL | `MobileTabBar.tsx`; PWA plan (`plan-after-int22.md`) | Dashboard mobile layout. |
| 25 | Dashboard themes and templates | ABSENT | n/a | n/a |
| 26 | Find "which table has X" (catalog search) | PARTIAL | `AllDatasets.tsx` list | See DE 17. |
| 27 | Ask DS for a model (request handoff) | ABSENT | Analyst role lacks `experiment.write` (`authz.py:106`) | No request object, no "send to data science". |
| 28 | Freshness shown on dashboards | PARTIAL | `DataSource.last_refresh_at` exists | Not shown on panels. No stale warning. |
| 29 | Analyst role matching the BI work | PARTIAL | `analyst = READ + analysis.write, llm.use, report.share` (`authz.py:106`) | No permission keys for dashboards, queries, semantic models or row security. Each branch uses its own writer check (`require_workspace_writer`). |

## 5. Agentic engineer (AE)

| # | Capability | Status | Evidence | What is missing |
|---|---|---|---|---|
| 1 | LLM gateway (providers, fallback, budgets, rate limits, cost, keys, streaming) | REAL | `SRV/llm_endpoints/`, Models tab `llms` (`components/llm/LlmPanel.tsx`) | n/a |
| 2 | Prompt registry (versions, aliases, diff, render, lineage) | REAL | `api/genai_prompts.py`, `components/genai/PromptsPanel.tsx`, `SDK/genai.py` | n/a |
| 3 | Playground tied to prompt versions and traces | REAL | `ragops_agents.py` (`/ragops/playground`, `/playground/from-trace`) | n/a |
| 4 | Tracing (OTLP receiver, trace viewer, masking) | REAL | `api/genai_traces.py`, `TracesPanel.tsx`, `TraceDetailView.tsx` | n/a |
| 5 | MLflow-protocol trace and prompt routes (`mlflow.genai` code points at us) | ABSENT | trackcompat report "Not done" | n/a |
| 6 | Offline evaluation sets, runs, compare | REAL | `api/llm_eval.py`, `components/llmeval/` | n/a |
| 7 | LLM judges, rubrics, online evaluation with sampling and alerts | REAL | `genai_traces.py` judge jobs, `OnlineEvalPanel.tsx`, `/ragops/rubrics` | n/a |
| 8 | Session (multi-turn) judges, tool-call metrics, conversation simulation | REAL | `api/ragops_agents.py` | n/a |
| 9 | Traces to eval set | REAL | `POST /genai/traces-to-eval-set` (`genai_traces.py:784`) | n/a |
| 10 | Guardrails per endpoint (PII, toxicity, jailbreak, JSON schema) with events | REAL | `api/ragops_guard.py`, RagOps `guardrails` tab | n/a |
| 11 | RAG pipelines (chunking policy, pgvector HNSW or brute force, lexical hybrid, query/ask, evaluate, deploy as endpoint) | REAL | `api/ragops.py`, `ragops/{vindex,lexical,policies}.py`, `pages/RagOps.tsx` | Two document stores side by side: Knowledge (Settings) and RAG pipelines. |
| 12 | Document source connectors and sync (S3/GCS/Azure prefix, web crawl, Drive, SharePoint, Confluence) | ABSENT | Upload, text and from-knowledge only (`ragops/service.py:184-275`) | n/a |
| 13 | Reranking and query rewriting | ABSENT | No rerank in `ragops/` | n/a |
| 14 | Fine-tune (LoRA/QLoRA, classification, NER) on GPU agents, evaluate, register, deploy | REAL | `api/finetune.py`, seam wired (`seams.py:82`) | No DPO or RLHF. |
| 15 | Foundation-model catalog hosted on our GPUs (vLLM) | PARTIAL | `foundation-models` routes; IF:deploytargets vLLM | No auth on vLLM. Depends on the GPU pool. |
| 16 | Agent definitions (versioned immutable spec: instructions, model, tools, limits, approval policy) | PARTIAL | IF:agentcore `SRV/agent_runtime/{spec,models}.py`, `api/agent_runtime.py` | Never run. Web `components/agentrt/AgentsPanel.tsx` is uncommitted and minimal, and sits as a Models tab. |
| 17 | Deployed models as agent tools (discovery, JSON-schema manifest) | REAL | `api/agent_tools.py` (int22); `GET /deployments/{slug}/tool-manifest` IF:agentcore | n/a |
| 18 | MCP server exposing the platform | REAL | `MCP/server.py`, `http_app.py` (hosted MCP) | n/a |
| 19 | Agents consuming external MCP tools | PARTIAL | IF:agentcore spec MCP declarations with an egress allow list | Unverified. Off by default (empty allow list). |
| 20 | Human approval of write/destructive tool calls; destructive never auto | PARTIAL | IF:agentcore `agent_runtime/approvals.py`, `/agent-approvals` | Not in a unified inbox. Never run. |
| 21 | Agent run traces in the GenAI trace store | PARTIAL | IF:agentcore `agent_runtime/tracing.py` (`register_trace_sink`) | Sink to genai traces declared, not verified. |
| 22 | Triggers (schedule, event, webhook, from a pipeline step) | ABSENT | Seam only: `dispatch.start_run(trigger=...)` (design-agentcore §6) | n/a |
| 23 | Publish an agent (REST/OpenAI-compatible endpoint, chat UI, embeddable widget, MCP tool) | ABSENT | Design says "nothing else needed" but nothing is built | n/a |
| 24 | Memory / state across sessions (thread store, long-term memory) | ABSENT | n/a | n/a |
| 25 | Multi-agent (agent calls agent, depth cap) | PARTIAL | IF:agentcore `agent.call` tool | Unverified. |
| 26 | Agent evaluation (task datasets, trajectory checks, regression gate before a new version goes live) | ABSENT | llm_eval targets endpoints, not agent versions | n/a |
| 27 | Cost and tokens per agent; caps | PARTIAL | IF:agentcore run columns `tokens_in/out`, `cost_micro`; PlanLimits `max_agents/runs/steps` | Not in the Costs page. |
| 28 | Red teaming / adversarial suites | ABSENT | Simulation exists but has no attack library | n/a |
| 29 | Semantic cache on the gateway | ABSENT | `llm_endpoints/` has no response cache | n/a |
| 30 | Visual agent/workflow builder | ABSENT | n/a | A form plus a JSON spec only. |
| 31 | Framework instrumentation (LangGraph, OpenAI Agents SDK, LlamaIndex to our traces) | PARTIAL | Generic OTLP receiver | No documented or tested adapters or autolog helpers in `SDK/genai.py`. |
| 32 | Agent identity (own key and scope, not the initiator's token) | PARTIAL | IF:agentcore runs as the initiator (seam `token_for`) | Owner decision pending. |
| 33 | In-product copilot (advisory) | REAL | `api/copilot.py`, `AIAdvisorWidget.tsx`, `CopilotBox.tsx` | n/a |
