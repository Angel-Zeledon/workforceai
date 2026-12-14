# Work packages to close the persona gaps (2026-12-13)

Inputs: `matrix.md` (row ids like DE-6 and AE-22) and `unity.md` (sections like U§6).

Size: S is under 1 week for one agent, M is 1-3 weeks, L is over 3 weeks.

Conflict risk: how likely the package collides with the other packages of the same wave, judged on file footprint.

`SRV/` = `services/api/pycaret_server/`, `WEB/` = `apps/web/src/`.

## Constraints every package carries

1. **License-clean.** No `mlflow` package. No copied code, text or UI. New dependencies must be MIT, BSD, Apache, ISC or PSF, must be optional extras where possible, and must be listed for an ADR (the owner decides the `docs/revamp` question raised by deploytargets).
2. **Languages.** Everything ships in en and es: UI strings, coded errors, docs pages under `apps/site/content/docs/{en,es}`.
3. **Help tips.** A "(?)" `HelpTip` or `HelpLabel` on every field, column and concept. `i18n/helpCoverage.test.ts` must pass.
4. **Evaluation accounts.** Every feature is enabled, with caps in `PlanLimits` and a Usage row. Absent means unlimited on paid installs.
5. **LLM is advisory.** LLM output is a proposal that the user approves. Destructive actions are never automatic, including those of agents.
6. **4-core VPS.** Heavy work runs:
   - pushed down to the source (SQL, DuckDB);
   - or on compute workers or K8s pools (`k8sexec`, `dltrain`);
   - never as unbounded work in the API process.
7. **Merge hygiene.**
   - New tables go in the package's own `models.py`, the pattern used by `deploytargets` and `agent_runtime`, not appended to `db/models.py`.
   - One pre-assigned Alembic revision id per package, all off the int22 head. The integrator adds one merge migration.
   - Error codes are appended to `errors.json` en/es in a block named after the package.

## Prerequisite gate P0: integrate the in-flight branches (not a new feature)

Size: L. Persona: DA, AE, MLE.

Scope:
- Merge into int22:
  - analyst-dash, analyst-sql, analyst-reports, analyst-pivot;
  - bi-semantic, bi-rls;
  - agentcore (commit its uncommitted web files first);
  - byomodel, helptips, deploytargets.
- Fix the **Dashboards collision** (U§4):
  - rename trackcompat `pages/Dashboards.tsx` to `RunBoards.tsx`;
  - move its route to the Runs section;
  - BI keeps `/dashboards`.
- Alembic: one merge migration over all heads. Check the earlier duplicate id `c4e6a8b0d2f1`: analyst-sql renamed to `e7b3d9f1a5c8`, verify.
- Wire the cross-branch seams. Each branch was built blind to the others:

| Seam | Wiring |
|---|---|
| Scheduled reports sources | dashboards and saved queries (`analyst_reports/sources.py`, `ReportSource`) |
| Dashboard panel sources | add `pivot` and semantic `measure` (`dashboards/spec.py`) |
| Row security | bi-rls `secure_frame`/`secure_sql` inside the queries, pivot and dashboards executors and the dataset downloads (DA-12) |
| Embed page | dashboards public page uses the bi-rls embed token |
| Agent tool catalog | include `GET /deployments/{slug}/tool-manifest`, already in agentcore |

- Run the full campaign: pytest, vitest, tsc, eslint, site build.

Files: the merge itself plus `dashboards/`, `queries/`, `pivot/`, `analyst_reports/sources.py`, `bi_security/`, `App.tsx`, `nav/routes.ts`.

Must finish before wave 1 branches are cut, so they start from one base.

---

## Packages, ordered by value

### 1. `entity-graph`: entity registry, full lineage, global search

Personas: all. Closes U§1, U§3, DE-17 (part), DA-26.

Scope:
- `SRV/entities/registry.py`. Per kind: model, workspace and project columns, name field, web URL builder, read permission.
- Extend lineage `KINDS` and builders (`dataval/lineage.py`) with:
  - featstore views and training sets, DAG pipeline runs, notebooks and jobs;
  - model packages and uploads, saved queries, dashboards, reports, metrics;
  - RAG pipelines, LLM endpoints, prompt versions, eval sets;
  - agents and agent versions.

  Where an FK is missing, edges are stored as `Lineage` rows.
- Extend `impact()` with counts of dashboards, reports and agents.
- `GET /workspaces/{ws}/search`: Postgres FTS plus `pg_trgm` (a server extension, no Python dependency), `LIKE` fallback on SQLite, authz-filtered, rate limited.
- Command palette shows entity groups and recents.
- A `LineageSidePanel` component that any detail page can mount.

Files: new `SRV/entities/`, `api/search.py`, `dataval/lineage.py`, `api/lineage_governance.py` (small), `WEB/components/CommandPalette*.tsx`, new `WEB/components/lineage/LineageSidePanel.tsx`, `WEB/api/search.ts`.

Depends on: P0.

Size: M. Conflict risk: Low. Other packages only insert `Lineage` rows, through a helper `entities.link(db, src, dst, relation)` that this package publishes in its first commit.

### 2. `nav-personas`: information architecture, persona presets, role homes

Personas: all. Closes U§2, U§4 (renames), U§5, DS-13 (orphan route).

Scope:
- New sidebar groups (U§5) in `MAIN_NAV`.
- Move these out of Settings and Models into their groups:
  - the Models tabs LLMs, Prompts, Traces, Finetune and Agents go to the AI group;
  - Knowledge, Metrics, Semantic, Scheduled reports, Deploy targets.

  Each old URL keeps a redirect, extending `LEGACY_SETTINGS_REDIRECTS`.
- Apply the renames en+es (U§4 table).
- Persona preference `ui.persona` (multi) stored in `user_states`, with a picker in Account and at first run.
- Role home pages `pages/home/{De,Ds,Da,Mle,Ae}Home.tsx`, built from existing list APIs, plus "Continue where you left off".
- `/workspaces/:id` becomes Home. Projects moves to `/projects`.
- Mobile bottom bar per persona (feeds the PWA plan).

Files: `WEB/nav/routes.ts`, `nav/settingsSections.ts`, `components/Layout.tsx`, `MobileTabBar.tsx`, `App.tsx`, `i18n/locales/*/nav.json`, `pages/RegisteredModels.tsx` (tab removal), `pages/WorkspaceSettings.tsx`, new `pages/home/*`, `pages/AccountSettings.tsx`. Small backend: `user_states` key allow-list.

Depends on: P0 (all routes present).

Size: L. Conflict risk: **High** on `routes.ts`, `App.tsx` and `Layout.tsx`. Rule for the wave: this package **owns** those files. Other wave-1 packages put their new pages in their own folders, add a single route line and nav entry, and list them in their report. The integrator resolves those as append-only conflicts.

### 3. `pred-to-data`: predictions and model health as data

Personas: MLE, DA, DE. Closes MLE-32, MLE-33, DA-18, DE-22, U§6.

Scope:
- **Prediction sink.** A batch job, a prediction schedule or the sampled prediction log writes to an append-only data source `predictions_<endpoint>`:
  - partitioned by date;
  - with input ids, score, reason codes;
  - with the model version and `trace_id`;
  - with a lineage edge deployment → data source.
- Write-back destinations as optional connectors: Postgres, Snowflake, BigQuery tables and object-storage prefixes. They reuse the drivers' connections, use insert/merge only (never DDL drop), and require explicit opt-in per connection.
- New source kinds for dashboards and scheduled reports: "deployment KPIs" (volume, latency p95, error rate, drift status, cost, business outcome when actuals exist).
- Dashboard template "Model in production".
- Caps: rows per day, retention.

Files: new `SRV/pred_sink/`, `pred_schedules/` (hook), `batch_predictions.py` (hook), `datasources/{postgres,snowflake,bigquery}_driver.py` (add `write_frame`), `dashboards/query_seam.py`, `analyst_reports/sources.py`, `WEB/components/deploy/PredictionSinkCard.tsx`.

Depends on: P0, entity-graph helper (soft).

Size: M. Conflict risk: Medium. It touches the drivers; DE `de-transforms` also adds `write_frame`. **Assign `write_frame` in the drivers to this package**, and de-transforms consumes it.

### 4. `requests-materialize`: DA to DS hand-off and query to dataset

Personas: DA, DS, DE. Closes DA-27, DS-32, U§6 (row 2).

Scope:
- **Request** object (`/workspaces/{ws}/requests`): question, target metric, linked saved query, pivot or dashboard, priority, due date, assignee, status flow `open → accepted → in progress → delivered`.
- "Accept" creates a draft project with the materialised dataset and a brief. "Deliver" links the model, endpoint or dashboard back.
- The LLM may draft the brief; this is advisory.
- **Materialise** a saved query or pivot as an immutable dataset version, once or on a schedule (reuses `dataval/versions.py` and the schedules tick). Lineage query → dataset_version.
- SDK `client.queries.run()` and `client.requests.*`.
- Buttons "Ask data science" on the Ask, SQL, Explore and Dashboard pages.

Files: new `SRV/requests/`, `api/requests.py`, `queries/` (materialise), `pivot/service.py` (materialise), `SDK/queries.py`, `SDK/requests.py`, `WEB/pages/Requests.tsx`, small button components in `components/queries`, `components/explore`, `components/dashboards`.

Depends on: P0.

Size: M. Conflict risk: Low-Medium (button inserts on analyst pages; nothing else in wave 1 edits them).

### 5. `inbox-activity`: notifications, activity feed, unified approvals, watch

Personas: all. Closes U§7, DE-27, MLE-30 (part).

Scope:
- `activity_events` table and an `emit()` helper, called from `webhooks.fire_event` (one hook point) plus mentions.
- `GET /me/inbox`, read state, watch/unwatch, digests (instant or daily) through the existing mailer.
- Routes for Slack and Teams incoming webhooks and PagerDuty Events v2. These are plain HTTPS through the egress guard, with no SDK dependency.
- `GET /workspaces/{ws}/approvals` aggregator (model, validation, agent, pipeline step, transfer). Decisions still go through their own routes.
- Activity timeline component for workspace, project and entity.
- Retention caps in PlanLimits.

Files: new `SRV/activity/`, `api/inbox.py`, `api/approvals_inbox.py`, `webhooks.py` (1 hook), `notifications.py` (digest), `api/comments.py` (mention hook), `WEB/components/inbox/*` (bell, drawer, `ActivityTimeline`), `WEB/api/inbox.ts`.

Depends on: P0 (agent approvals exist), entity-graph (URLs; it can stub until then).

Size: M. Conflict risk: Low-Medium. The bell mounts in `Layout.tsx`, which nav-personas owns: this package ships `<InboxBell/>` and nav-personas mounts it.

### 6. `agents-ship`: from agent runtime to a shippable product

Personas: AE (also DA and MLE as consumers). Closes AE-16, 20-27, 32, U§6 (agent rows).

Scope:
- Full Agents UI as its own page:
  - spec editor with form and JSON, versions with diff;
  - tool catalog: platform tools, deployments, RAG endpoints, governed metrics through ask with row security, saved queries;
  - run viewer with steps and trace;
  - approvals.
- **Triggers:** schedule, event (on the activity bus once inbox-activity lands; a webhook stub before that), inbound webhook, pipedag `agent` step.
- **Publish:**
  - an OpenAI-compatible chat endpoint per agent alias, behind the gateway budget and guardrails;
  - a hosted chat page and an embeddable widget using the bi-rls signed embed tokens;
  - an MCP tool exposure.
- **Memory:** thread store (conversation history per thread id, capped) and an optional long-term memory as a RAG pipeline per agent. No new vector dependency.
- **Agent evaluation:** task datasets (input, expected outcome or rubric), trajectory checks (required or forbidden tools), and a regression gate that must pass before an alias moves to a new version. Reuses llm_eval judges.
- Agent identity option: an agent API key with its own scopes (the owner decision is still pending; default stays "as initiator").
- Cost per agent in the Costs page.

Files: `SRV/agent_runtime/*`, `api/agent_runtime.py`, new `agent_runtime/{triggers,publish,memory,evals}.py`, `pipedag/steps.py` (one `@handler("agent")`), `llm_endpoints/gateway.py` (agent route), `WEB/pages/Agents.tsx`, `WEB/components/agentrt/*`, SDK and MCP resources.

Depends on: P0 (agentcore merged).

Size: L. Conflict risk: Medium. `pipedag/steps.py` is shared with de-transforms, but both only append a handler (low). `gateway.py` is shared with nothing in wave 1.

### 7. `de-transforms`: transform layer, incremental sync, backfill, contracts

Personas: DE (also DA and DS as consumers). Closes DE-4, 6, 8, 10, 11, 14, 15.

Scope:
- **SQL models:** a versioned SQL file per model with `ref('other_model')` and `source('conn','table')`, materialised as a view, table or incremental table.
  - Runs pushed down to the warehouse connection.
  - DuckDB for file and uploaded sources.
  - Each run produces a dataset version.
  - The DAG is built from refs.
  - Tests per model reuse dataval rules.
  - Clean-room: dbt-like behaviour, no dbt code, no dbt dependency.
- **Incremental sync** for sources: cursor column, merge on key, per-table sync mode (`data_refresh.py`).
- **Backfill** for DAG workflows: date-range parameter, partition runs, concurrency cap.
- New pipedag steps: `sql_model`, `sync_source`, `export` (uses `write_frame` from pred-to-data), `wait_for` (freshness sensor), `for_each` (partitions).
- **Stored data contracts** per dataset: schema, freshness SLA, volume bounds. They are checked on refresh and on schedule; a breach becomes an alert, a webhook, and an activity event when available. UI on the dataset page.
- Freshness badge on datasets.

Files: new `SRV/transforms/`, `api/transforms.py`, `data_refresh.py`, `api/data_contracts.py` (stored contracts), new `SRV/contracts/`, `pipedag/steps_data.py` (new module registering handlers, so `steps.py` stays untouched), `pipedag/service.py` (backfill), `WEB/pages/Transforms.tsx`, `WEB/components/contracts/*`, Orchestration backfill dialog.

Depends on: P0. pred-to-data for `export` (soft: ship `export` last or behind the seam).

Size: L. Conflict risk: Medium. `data_refresh.py` and `pipedag/service.py` are touched by no other wave-1 package.

### 8. `api-only-ui`: surface finished backends

Personas: DS, MLE. Closes DS-8, 9, 12, 19, 22, 29; MLE-24; DE-25 (node logs).

Scope:
- Run Diff view: RunDetail, then compare, then the diff tab.
- Cost and time estimate in the new-run form and NewTrainingJob.
- Dry-run predict and payload-contract tab on DeploymentDetail.
- Custom metric, neural and BYO-estimator toggles in `AlgorithmsStep`.
- Fairness mitigation panel.
- Vision fine-tune wizard.
- K8s node and pod logs on TrainingJobDetail.

All UI, en+es, with help tips and vitest.

Files: `WEB/pages/RunDetail.tsx`, `NewExperiment.tsx`, `NewTrainingJob.tsx`, `TrainingJobDetail.tsx`, `DeploymentDetail.tsx`, `components/AlgorithmsStep*.tsx`, `components/fairness/*`, new `components/visionft/*`, `WEB/api/*.ts` clients.

Depends on: none beyond int22.

Size: M. Conflict risk: Low (pages nobody else in wave 1 touches).

### 9. `perm-coherence`: one permission model across all features

Personas: all (admins). Closes U§8, DA-29, AE-32 (part).

Scope:
- New permission keys and built-in job-profile roles (`data_engineer`, `ai_engineer`; `data_scientist` and `ml_engineer` narrowed, with a migration that maps current holders to an equivalent custom role so nobody loses access).
- Classify every route added in P0 and wave 1 in `tests/test_authz_routes.py`.
- Replace ad-hoc `require_workspace_writer` and branch-local permission maps with `authz.require`.
- Row security on every raw read path.
- Role matrix UI update (`WorkspaceRoles.tsx`).

Files: `authz.py`, `api/workspace_roles.py`, many `api/*.py` (one-line changes), `agent_runtime/permissions.py`, `bi_security/rowsec.py`, `WEB/pages/WorkspaceRoles.tsx`.

Depends on: wave 1 merged (it must see all routes).

Size: M. Conflict risk: High if run in parallel. **Wave 2, first.**

### 10. `catalog`: trusted data

Personas: DE, DA, DS. Closes DE-17, DA-26, DA-28, U§6 (row 1).

Scope:
- Tags, owner and steward, certified flag, column descriptions, sensitivity classes (PII etc.; suggestions by rules plus advisory LLM), glossary terms linked to columns and metrics.
- Catalog page with facets on top of `entity-graph` search.
- Freshness and quality score per dataset (from de-transforms contracts and dataval).
- Push tags to the Unity Catalog / Purview connections (govern2).

Files: new `SRV/catalog/`, `api/catalog.py`, `govern2/catalogs.py` (push), `WEB/pages/Catalog.tsx`, `components/catalog/*`.

Depends on: entity-graph, de-transforms (soft).

Size: M. Conflict risk: Low.

### 11. `bi-depth`: analyst parity extras

Personas: DA. Closes DA-8, 9, 13, 15, 21, 22, 23, 25, 28.

Scope:
- Chart kinds: scatter, area/stacked, combo, heatmap, funnel, gauge, map (with an MIT/BSD tile-free choropleth on bundled GeoJSON). Conditional formatting.
- Cross-filter between panels and drill-through to a detail dashboard or the Explore page.
- Calculated fields per dashboard (the safe formula engine from `monitor2/formula.py` / `semantic/formula.py`).
- Dashboard comments and annotations (via the entity registry).
- Themes and templates.
- PDF and PNG export, rendered on a worker (no headless browser in the API container: a worker image or agent).
- Generic funnel and retention panels.
- Live Google Sheets source (OAuth through the existing Google auth; optional extra).
- Per-recipient row security for emailed reports.
- Stale-data badge on panels.

Files: `SRV/dashboards/*`, `WEB/components/dashboards/*`, `datasources/gsheets_driver.py`, `analyst_reports/delivery.py`.

Depends on: P0, entity-graph (comments).

Size: L (split into bi-depth-a: charts, cross-filter, calc; and bi-depth-b: export, sheets, comments, themes). Conflict risk: Low.

### 12. `rag-connectors`: documents in, better retrieval, cheaper gateway

Personas: AE. Closes AE-12, 13, 29; merges Knowledge and RAG (U§4).

Scope:
- Document sources with scheduled sync:
  - object-storage prefixes (reuse `object_backends`);
  - web crawl with robots.txt, egress guard and page caps;
  - optional extras for Google Drive, SharePoint and Confluence (Apache/MIT client libraries or plain REST).
- Incremental re-embedding.
- Optional cross-encoder reranker, run on a worker or agent when configured; otherwise lexical plus vector fusion.
- Query rewriting as an advisory LLM step.
- Semantic cache on the gateway: an exact plus embedding-similarity cache per endpoint, opt-in, PII-masked keys, capped.
- Knowledge becomes the default RAG pipeline (with a migration).

Files: `SRV/ragops/*` (new `sources.py`, `rerank.py`), `SRV/rag` (Knowledge shim), `llm_endpoints/gateway.py` (cache hook), `WEB/pages/RagOps.tsx`, `pages/Knowledge.tsx`.

Depends on: P0.

Size: M. Conflict risk: Medium with agents-ship on `gateway.py` (run in a different wave, or agree on hook points).

### 13. `onboarding-personas`

Personas: all. Closes U§9.

Scope:
- First-run persona question.
- A checklist per persona, driven by real data.
- One sample pack per persona.
- Academy tracks per persona.
- Empty states that say the next step.
- Guided tours (no new dependency; reuse Dialog and the popover primitives).

Files: `components/GetStartedChecklist.tsx` (refactor into a per-persona config), `api/sample_data.py`, `api/academy.py`, `pages/home/*` (from nav-personas).

Depends on: nav-personas.

Size: M. Conflict risk: Low.

### 14. `genai-compat`: meet code-first AE where they are

Personas: AE, DS. Closes AE-5, 28, 31; DS-11 (verification).

Scope:
- MLflow-protocol trace and prompt routes, with wire shapes taken from a real-client run inside the test rig. The `mlflow` package is used only inside the Docker test rig, never shipped; confirm with the owner that this is acceptable under the license rule.
- Run the conformance harness for 2.x and 3.x and fix the deviations.
- Instrumentation guides and helpers for LangGraph, OpenAI Agents SDK and LlamaIndex, through OTLP semantic conventions (docs plus small SDK helpers, no framework dependency).
- Red-team suite: an attack library (prompt injection, jailbreak, PII exfiltration, tool misuse) run through the simulation engine against an endpoint or agent, with a report and a gate.

Files: `api/tracking_compat*.py`, new `api/genai_compat.py`, `SDK/genai.py`, `ragops_agents.py` (red-team), docs.

Depends on: P0.

Size: M. Conflict risk: Low.

### 15. `ops-fleet`

Personas: MLE. Closes MLE-11, 17, 18, 31.

Scope:
- Fleet table: every endpoint with SLO, drift, errors, cost and owner, sortable and filterable, plus bulk actions with confirmation.
- "On breach run workflow X" as a first-class link from monitor alerts to pipedag.
- Scale-to-zero and autoscale controller for pool-hosted runtimes (KEDA-compatible, operator opt-in).
- Embedding and text drift dashboard.

Files: `pages/Deployments.tsx` (fleet tab), `SRV/monitor2`, `serving_ops/manifests.py`, `k8sexec` pool code.

Depends on: P0.

Size: M. Conflict risk: Medium with nav-personas (the Deployments page moves); wave 2.

### 16. `collab-notebooks`

Personas: DS, DE. Closes DS-25, 33, 34.

Scope:
- Comments on every registry kind, via the entity registry.
- Notebook AI assistant: advisory cell suggestions through the LLMRouter, user inserts and runs.
- Real-time co-editing: Yjs is MIT, so it is license-OK. Gate this behind an owner decision because it adds a WebSocket service.

Size: M-L. Wave 3.

### Backlog (not planned in waves 1-2)

- Causal estimators (DS-21).
- Hierarchical and deep forecasting.
- Audio and video labeling.
- DPO/RLHF.
- R/RStudio.
- Delta/Iceberg tables (DE-2).
- CDC/Debezium sources (DE-5). Revisit after de-transforms.
- Declarative workspace bundle `plan/apply` (DE-29). Needs transforms, contracts and catalog first.
- Visual agent builder (AE-30).
- Dashboard themes marketplace.

---

## Proposed first wave (8 parallel packages after P0)

| # | Package | Persona focus | Size | Owns, exclusively in this wave | Touches lightly (append-only) |
|---|---|---|---|---|---|
| 1 | `entity-graph` | all | M | `SRV/entities/`, `api/search.py`, `dataval/lineage.py`, `CommandPalette*` | `app.py`, `openapi.py` |
| 2 | `nav-personas` | all | L | `nav/routes.ts`, `App.tsx`, `Layout.tsx`, `MobileTabBar.tsx`, `nav.json`, `pages/home/*`, `RegisteredModels.tsx` tabs, `WorkspaceSettings.tsx` | `user_states` allow-list |
| 3 | `pred-to-data` | MLE, DA | M | `SRV/pred_sink/`, driver `write_frame`, `dashboards/query_seam.py`, `analyst_reports/sources.py` | `pred_schedules/`, `batch_predictions.py` hooks |
| 4 | `requests-materialize` | DA, DS | M | `SRV/requests/`, `queries/` materialise, `pivot/service.py`, `pages/Requests.tsx` | buttons in analyst components |
| 5 | `inbox-activity` | all | M | `SRV/activity/`, `api/inbox.py`, `api/approvals_inbox.py`, `components/inbox/*` | `webhooks.py`, `notifications.py`, `comments.py` hooks |
| 6 | `agents-ship` | AE | L | `SRV/agent_runtime/*`, `api/agent_runtime.py`, `pages/Agents.tsx`, `components/agentrt/*` | `llm_endpoints/gateway.py` route, one pipedag handler |
| 7 | `de-transforms` | DE | L | `SRV/transforms/`, `SRV/contracts/`, `api/data_contracts.py`, `data_refresh.py`, `pipedag/steps_data.py`, `pipedag/service.py` | consumes `write_frame` |
| 8 | `api-only-ui` | DS, MLE | M | `RunDetail`, `NewExperiment`, `NewTrainingJob`, `TrainingJobDetail`, `DeploymentDetail`, `AlgorithmsStep*`, fairness and visionft components | `WEB/api/*` clients |

### Why these 8

- Together they remove the biggest "feels disconnected" causes:
  - lineage and search (1);
  - navigation (2);
  - the 3 hand-offs that do not exist today: predictions to BI (3), DA to DS (4), notifications (5).
- They give the two weakest personas their core: AE ships agents (6), DE gets a transform layer (7).
- (8) is cheap value: features that are already built and simply invisible.

### Collision rules for wave 1

| Rule | Detail |
|---|---|
| Shell files | `nav-personas` alone edits `routes.ts`, `App.tsx` and `Layout.tsx` in depth. Others add one route line and one nav entry each and note them in their report. The integrator keeps all of them, as append-only conflicts. |
| Shared hot files | Append-only blocks, each tagged with the package name: `db/models.py` (avoid entirely: use the package's own models module), `app.py` router includes, `openapi.py` tags, `billing/plans.py` plus `api/billing.py` plus `UsagePlan.tsx` caps, `errors.json` en/es, `help/*.json`. |
| Driver `write_frame` | Belongs to `pred-to-data`. `de-transforms` codes against the signature `write_frame(conn, table, frame, mode="append" \| "merge", keys=None)` and ships `export` last. |
| `pipedag` | `agents-ship` appends one `@handler("agent")` in `steps.py`. `de-transforms` puts its handlers in the new `steps_data.py` and imports it from `pipedag/__init__.py`. No other package edits pipedag. |
| Lineage edges | Packages 3, 4, 6 and 7 write edges through `entities.link(...)`. Until entity-graph lands, they insert `Lineage` rows directly: the same table and columns. |
| Inbox events | Packages call `activity.emit(...)` through a no-op stub when the module is absent (`try`-import seam), so wave-1 order does not matter. |
| Alembic | Revision ids are pre-assigned per package, all off the P0 merge head. One integrator merge migration. |
| Tests | Each package writes its tests. The integrated campaign runs them together (one shared rig, per plan-after-int22). |

### Wave 2 (after wave 1 is integrated)

1. `perm-coherence`
2. `catalog`
3. `bi-depth-a`, then `bi-depth-b`
4. `rag-connectors`
5. `onboarding-personas`
6. `genai-compat`
7. `ops-fleet`

### Wave 3

`collab-notebooks` and the backlog, then the PWA, UI review and responsive plan already queued in `plan-after-int22.md`. Doing the PWA after `nav-personas` avoids building the mobile shell twice.
