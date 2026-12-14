# Unity: what makes the ecosystem feel disconnected (2026-12-13)

Companion to `matrix.md`. The previous waves built features one persona at a time. The gaps below are the seams between them. Paths are in `.worktrees/sv2-int22` unless a branch is named. `SRV/` = `services/api/pycaret_server/`, `WEB/` = `apps/web/src/`.

## 1. Lineage across the whole chain

### What exists

`SRV/dataval/lineage.py` builds the graph on the fly from foreign keys plus stored `Lineage` edges (`e.source_kind/e.target_kind`, `stored=True`). It caps at 5000 nodes. Its `KINDS` are:

`data_source`, `dataset_version`, `pipeline_spec`, `experiment`, `run`, `trial`, `registered_model_version`, `pipeline`, `deployment`, `prediction_run`, `batch_prediction`, `external_model_version`.

govern2 adds:
- column lineage of recipes;
- cross-workspace transfers;
- OpenLineage export;
- Unity Catalog / Purview sync.

The prompt registry has its own separate lineage (`GET /genai/prompts/{id}/lineage`).

### What is missing (each kind needs a node and its edges)

| Missing node kind | Where it lives | Edges it should have |
|---|---|---|
| feature view / feature set / training set | `SRV/featstore` | dataset_version → feature view → run, and feature view → deployment (online lookups) |
| DAG pipeline and pipeline run | `SRV/pipedag` | pipeline run → produced run / dataset version / deployment |
| notebook and notebook job | `SRV/notebooks` | notebook → run (tracking from code) |
| training job, model package, uploaded model | `SRV/dltrain`, `SRV/model_upload` (IF:byomodel) | job → package → deployment |
| saved query, pivot, semantic model, dashboard, scheduled report | IF:analyst-sql/pivot/dash/reports, IF:bi-semantic | data source / metric → query → dashboard → report |
| governed metric | `api/metrics.py` | data source → metric → dashboard / report / ask |
| knowledge doc, RAG pipeline, LLM endpoint, prompt version, eval set, guardrail | `SRV/ragops`, `SRV/llm_endpoints`, `api/genai_prompts.py`, `api/llm_eval.py` | docs → RAG pipeline → endpoint; prompt version → endpoint / agent |
| agent, agent version, agent run, tool call | IF:agentcore `SRV/agent_runtime` | deployment / RAG endpoint / query → (tool) → agent version → agent run |
| labeling project | `SRV/labeling` | dataset_version → label project → dataset_version |

### Proposal

1. One entity registry, `SRV/entities/registry.py`. For each kind it holds:
   - the model class and workspace column;
   - the display name field;
   - a URL builder for the web;
   - the read permission.
2. Lineage, search (§3), activity (§7) and comments all use that registry.
3. Features record edges by inserting `Lineage` rows at the moment the link is made. The table already exists, so no feature has to change the graph builder.
4. Extend `KINDS`. The impact summary in `lineage.impact()` gains counts for dashboards, reports and agents. A change to a column then answers "which dashboards and agents break".
5. The Lineage UI moves from the Models tab to the entity's own page: a "Lineage" side panel on every detail page.

## 2. One home that links everything

### Today

- `/workspaces/:id` is the Projects list (`WorkspaceDetail.tsx`). `/workspaces/:id/home` redirects there (`App.tsx:209`).
- `/start` is the business-question flow (`StartFlow.tsx`).
- The project overview (`ProjectDetail.tsx`) shows only recent runs and pipelines, plus a Tools menu with Notebooks, Analyses and Members.
- Data, models, deployments, dashboards, queries, RAG and agents are workspace-scoped. Some lists filter by `?project=` (`RegisteredModels.tsx`), most do not.

### Proposal

- **Workspace Home**, a role-based page (§5). It shows:
  - "Continue where you left off": the last opened entities, from `user_states`;
  - "Needs your attention": the unified inbox (§7);
  - pinned items;
  - health tiles: failing pipelines, drifting endpoints, stale sources, pending approvals.
- **Project as a folder of everything**:
  - Add `project_id` (nullable) to dashboards, saved queries, semantic models, RAG pipelines, agents, DAG pipelines and notebooks where it is missing.
  - The project overview gets tabs by kind (Data, Notebooks, Experiments, Models, Endpoints, Dashboards, Agents), a README/brief and a members strip.
  - Workspace lists keep a project filter chip that is consistent everywhere (one shared `ProjectFilter` component).

## 3. Global search

### Today

- `CommandPalette.tsx` only searches:
  - route-registry pages;
  - Settings sections;
  - projects of the current workspace.
- No backend search route exists. The only `/search` routes are MLflow-protocol ones (`tracking_compat*.py`).

### Proposal

- Route: `GET /workspaces/{ws}/search?q=&kinds=`. It searches over the entity registry (name, description, tags, column names of data sources).
- Engine:
  - Postgres: full text plus `pg_trgm` (PostgreSQL license, a server extension, no Python dependency).
  - SQLite: falls back to `LIKE`.
- Results are filtered by the same authz funnel.
- The palette gains entity results ("Datasets", "Models", "Dashboards", "Agents" groups) and recent items.
- Cap: rate limit per user, top 50.

## 4. Naming collisions (one concept, one word; one word, one concept)

| Word in the UI or code | Means today | Collision | Proposal (en / es) |
|---|---|---|---|
| Dashboards | trackcompat run-metric boards (`pages/Dashboards.tsx`, route `/workspaces/:wsId/dashboards`, not in nav) | IF:analyst-dash adds the **same file name and same route** for BI dashboards | BI keeps "Dashboards / Paneles". Run boards become "Run charts / Gráficas de runs", a tab of Runs. Rename the trackcompat file `RunBoards.tsx` and route `/runs/boards`. **Must be fixed at integration.** |
| Reports | versioned tracking documents (nav "Reports") | Scheduled reports (Settings > Automation), model report, AutoDoc | "Reports / Informes" = documents. Scheduled ones = "Subscriptions / Suscripciones", shown on the dashboard or report itself, not in Settings. |
| Pipelines | Pipeline Studio ML recipe (nav "Pipelines"); `Pipeline` DB row = trained artifact; Orchestration = DAG pipelines | Three meanings | "Recipes / Recetas" (studio), "Workflows / Flujos" (DAG), "Model" (artifact). |
| Agents | compute agents (`SRV/agents`, Settings > Compute) | AI agents (IF:agentcore, Models tab "Agents") | Compute = "Workers / Equipos de cómputo". AI = "Agents / Agentes". |
| Models / Saved models | registry (nav label "Saved models") | Model packages, uploaded models, foundation models, LLM endpoints in the same section | "Models" = registry for all model kinds (AutoML, package, upload, fine-tune). LLM endpoints move to the AI section. |
| Deployments / Serving runtimes / Deploy targets / External deployments | 4 pages for "where a model runs" | Spread over nav, Settings > Compute and the deploytargets pages | "Endpoints / Endpoints". Targets are a field of an endpoint, not a separate place. |
| Knowledge vs RAG pipelines | two document stores | Same job | Knowledge = default RAG pipeline of the workspace. One page. |
| Runs / Experiments / Tracking runs / Training jobs / Trials | 5 nouns | Users cannot tell AutoML runs from code runs | "Runs / Ejecuciones" with a source facet (AutoML, code, job, HPO). Trials stay inside a run. |
| Analyses vs Analyst | stats tests page vs analyst role / BI | Confusing in es ("Análisis") | "Statistical tests / Pruebas estadísticas". |
| Start with a question | `/start` | Competes with Home | Fold into Home as the first card for DA/business personas. |

## 5. Information architecture per persona

### Today

- `MAIN_NAV` (`WEB/nav/routes.ts:336`): Start, Projects, Overview, Data (child Feature store), Pipelines, Runs, Models, Deployments, Reports, plus Settings.
- Settings holds **16 sections** (`nav/settingsSections.ts`), several of them daily-work places:
  - Knowledge, Metrics, Automation (schedules and scheduled reports), Compute (now also deploy targets and GPU pools), Templates, Integrations (LLM).
- Models has **7 tabs**: registry, approvals, lineage, LLMs, finetune, prompts, traces. IF:agentcore adds Agents as an 8th.
- In-flight branches add more nav items:
  - Data gets Queries and Explore;
  - Reports gets Dashboards;
  - Settings gets Semantic models and Row security.
- An AE has no section of their own. Their tools sit under "Saved models" and Settings.

### Proposed sidebar: 7 groups plus Settings

Each persona preset decides the order, which groups start collapsed, and the home page. Nothing is hidden by permission alone; the preset only reorders and collapses.

| Group (en / es) | Items |
|---|---|
| Home / Inicio | role home (below) |
| Data / Datos | Sources, Datasets and versions, Catalog, Quality and contracts, Feature store, Transformations (new), Labeling |
| Analyze / Analizar | Ask, SQL, Explore (pivot), Dashboards, Metrics, Semantic models, Subscriptions and alerts |
| Build / Construir | Projects, Notebooks, Recipes (studio), Runs, Optimization, Training jobs, Statistical tests |
| AI / IA | LLM endpoints (gateway), Prompts, Playground, RAG and knowledge, Agents, Evaluations, Traces, Guardrails, Fine-tuning |
| Ship / Desplegar | Models (registry, approvals), Endpoints, Batch and schedules, Monitoring (fleet), Costs |
| Automate / Automatizar | Workflows (DAG), Schedules, Triggers, Webhooks |
| Settings | Admin-only things: members, roles, security, identity, connections, secrets, compute workers, environments, usage, integrations |

### Persona presets and their home pages

Stored as `user_states` key `ui.persona`, set at signup or first run and changeable in Account.

| Persona | Expanded groups | Home tiles |
|---|---|---|
| DE | Data, Automate | Source freshness, failing workflow runs, quality violations, contract breaches, recent schema changes |
| DS | Build, Data | Recent runs and notebooks, running jobs, best models per project, datasets updated since last run |
| DA | Analyze, Data | Pinned dashboards, subscriptions, recent questions, metric changes ("why it changed" suggestions) |
| MLE | Ship, Automate | Fleet table (SLO, drift, errors, cost), pending approvals, retrain decisions, deploy target sync errors |
| AE | AI, Ship | Endpoint cost and latency, online eval scores, guardrail events, agent runs waiting for approval, failing evals |

Mobile (PWA plan): the bottom bar shows Home plus the persona's 3 most used groups. "More" opens the rest.

## 6. Hand-offs between personas

| Hand-off | Today | Missing piece |
|---|---|---|
| DE to everyone: "this table is ready" | Datasets list; no owner, certification or freshness badge | Catalog (owner, certified, freshness SLA) so consumers can trust a table. Lineage edges from transforms. |
| DA question to DS model | DA can Ask, pivot or dashboard. The analyst role has no `experiment.write` (`authz.py:106`). StartFlow runs canned cases only. | 1. **Request** object ("Ask data science"): question, target metric, linked saved query or dashboard, due date. It creates a draft project with the dataset materialised and notifies DS. 2. **Materialise saved query or pivot as a dataset version** (scheduled). Today `run_saved_query` returns rows only. |
| DS model to MLE deploy | Register, request approval, validator, evidence, deploy. REAL. | Handoff checklist on the model page: signature, contract, validator result, evidence, dry-run (dry-run and contract are API only). |
| MLE deployment to DA dashboard of predictions | Predictions live in prediction logs, batch outputs and CRM push. Dashboards read only data sources, saved queries and metrics (`dashboards/spec.py:33`). Scheduled reports read only metric and ask plan. | **Prediction sink:** batch, scheduled or logged predictions land as a data source (append, partitioned by date) with lineage edges. Dashboards and reports also get a "deployment KPIs" source (volume, latency, drift, business outcome). |
| MLE or DS model to AE agent tool | `GET /agent-tools` (int22) plus tool manifest (IF:agentcore) | Tool catalog in the agent editor listing deployments, RAG endpoints, governed metrics (ask with row security) and saved queries as typed tools, each with a risk class. Lineage edge tool to agent. |
| AE agent to DA and business | n/a | Publish an agent as a chat page or embed (signed embed token from bi-rls) and as a dashboard "Ask" panel. |
| Anyone to anyone: "look at this" | Comments on 5 kinds, `@mentions` resolve members | Comments on every registry kind. Mentions land in the in-app inbox. Share-to-member with a message. |

## 7. Notifications and activity

### Today

- Per-user email switches: run failed, run finished, drift, cost (`notifications.py`, `AccountSettings`).
- Webhooks for many events.
- Deployment action rules to Slack and Telegram.
- Approvals appear in at least 4 separate places:
  - model approvals plus validation inbox (Models tab);
  - workspace transfers;
  - agent approvals (IF:agentcore);
  - pipeline `approval` step.
- The audit log is admin-only.
- No bell, no feed, no watch.

### Proposal

| Piece | What it does |
|---|---|
| Event bus | One `emit(event)` next to `webhooks.fire_event`: actor, verb, entity kind/id, workspace, project, payload. Stored as `activity_events` with a retention cap per plan. |
| In-app inbox | Bell in the shell. It holds mentions, approvals assigned to me, failures of things I own or watch, and requests. Read/unread state. Each item gets an email digest (daily or instant) and an optional Slack, Teams or PagerDuty route. |
| Unified approvals | `GET /workspaces/{ws}/approvals` aggregates model, validation, agent tool calls, pipeline approval steps and transfers. Each decision goes through its own existing route, so no authz is duplicated. |
| Activity feed | A per-workspace, per-project and per-entity "what changed" timeline, filtered by read permission. Replaces the need to open the audit log. |
| Watch / follow | Any entity. Owners watch by default. |

## 8. Permission coherence

### Today

`authz.py` holds a central catalogue of 24 permissions in 5 tiers and 10 built-in roles.

| Gap | Detail |
|---|---|
| Roles that are the same | `ml_engineer`, `data_scientist` and `member` are identical editors (`authz.py:103-105`). |
| Roles that do not exist | There is no `data_engineer` role and no AI/agent engineer role. |
| Permission keys that do not exist | None for: dashboards, saved queries, pivots, semantic models, row-security policies, DAG pipelines (only `schedule.manage`), feature store, agents (run, approve, manage), RAG pipelines, guardrails. |
| Each branch invents its own check | analyst-reports uses `require_workspace_writer`; agentcore ships its own `agent_runtime/permissions.py`; analyst-sql defines "SQL-run role" rules. |
| Row security covers one path | It is enforced only in the ask_data executor (IF:bi-rls). SQL, pivot, dashboards and dataset downloads bypass it (bi-rls report "Gaps"). |
| Agent identity | Agents act as the initiator (IF:agentcore). There is no agent identity of their own for audit. |

### Proposal

- Add keys:
  - `data.transform`, `pipeline.manage`;
  - `dashboard.write`, `query.run`, `query.write`, `semantic.manage`, `rowsec.manage`;
  - `agent.write`, `agent.run`, `agent.approve`;
  - `llm.eval`, `rag.manage`.
- Built-in roles (job profiles):

| Role | Permissions |
|---|---|
| `data_engineer` | build data, pipelines, connections |
| `data_scientist` | build ML, run queries, no deployment |
| `ml_engineer` | operate deployments |
| `analyst` | queries, dashboards, semantic read |
| `ai_engineer` | LLM, RAG, agents, evals, no model production |

- Migrate the existing identical roles without loss: the editor stays the ceiling for current members.
- One `secure_frame` and `secure_sql` funnel for every read path (bi-rls `rowsec.py`).
- `tests/test_authz_routes.py` must classify every new route (CI gate).

## 9. Onboarding per persona

### Today

- `GetStartedChecklist.tsx` is ML-only: data source, then spec, then run, then a succeeded run.
- The DA path is `StartFlow.tsx` (canned business questions).
- Academy (`api/academy.py`) and use-case templates are generic.
- There is no persona question anywhere (grep for "persona" finds only search keywords).

### Proposal

- First-run question: "What do you mostly do?" with the 5 personas, multi-select allowed. It sets the preset (§5).
- A checklist per persona. Every step ticks itself from real API data, as the current checklist does.

| Persona | Checklist |
|---|---|
| DE | connect source, then schedule refresh, then add a quality rule, then build a transform, then a workflow |
| DS | notebook or recipe, then run, then compare, then register |
| DA | connect, then ask, then dashboard, then subscribe |
| MLE | approve, then deploy, then monitor, then alert to retrain |
| AE | add LLM provider, then prompt, then RAG or agent, then eval, then guardrail, then publish |

- One sample pack per persona, built on the existing sample data (`api/sample_data.py`):

| Persona | Sample pack |
|---|---|
| DE | demo Postgres-like source plus a transform |
| DA | demo dashboard plus metric |
| AE | demo knowledge plus agent with a read-only tool |

- Evaluation accounts get all of it, within PlanLimits caps.
- Every new screen carries "(?)" tips en+es (`helpCoverage.test.ts` from helptips).

## 10. Smaller seams that leak

| Seam | Detail |
|---|---|
| Features with an API but no UI | Run diff (`api/runs.py:612`), estimate (`api/runs.py:239`), dry-run and payload contract (enterprise), data contracts check, custom metrics, neural/BYO toggles, fairness mitigation, vision fine-tune wizard, node logs of K8s jobs. |
| Routes outside the registry | trackcompat Dashboards are an orphan route: no breadcrumb, no nav, no palette entry (`routeCoverage.test.ts` should catch this; check why it did not). |
| Hot shared files | Every in-flight branch edits `api/billing.py`, `pages/UsagePlan.tsx`, `db/models.py`, `api/deployments.py` and `artifact_integrity` in the same way. A registry pattern would end the repeated conflicts: each feature registers its PlanLimits fields and Usage rows from its own module. |
| Settings used as a workplace | Knowledge, Metrics, Semantic models, Scheduled reports, Deploy targets and GPU pools are daily-work places living in Settings. Settings should keep admin configuration only. |
