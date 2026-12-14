# Profession tracks: feature to lesson map

Three role-based courses live next to `foundations` and `dsmle`:

| Course id | For | Path |
|---|---|---|
| `data-engineer` | Data engineers | `content/courses/data-engineer/` |
| `data-scientist` | Data scientists | `content/courses/data-scientist/` |
| `data-analyst` | Data analysts | `content/courses/data-analyst/` |

Format is the same as `dsmle`: `course.json` (modules, steps, en/es titles), one MDX per step and locale
(`<course>/<locale>/<module>/<step>.mdx`), checkpoint in the frontmatter, no quizzes. Every lesson ends with an
"If you come from..." section (factual comparisons in our own words, product names only for comparison, no logos
or screenshots, no text copied from other products' documentation). Spanish files carry `sourceHash` of the
English file (sha1, first 12 hex characters; same as `scripts/i18n.mjs`).

Lessons whose slug is listed under "Coming soon" are placeholders (kind `concept`, no walkthrough). Fill one in
by giving it the normal lesson shape (intro, idea, steps, mistakes, comparison), changing `kind` to `app`, adding
the `app` block, and moving it into the module where it belongs.

## Feature to lessons (shipped on the base)

| Feature | Data engineer | Data scientist | Data analyst |
|---|---|---|---|
| Connections, secrets, database tables and queries | `sources/connect-a-source` | | |
| File, link and sample imports; dataset versions and compare | `sources/import-and-versions` | | |
| Data profile (Overview, Columns, Quality, Sample) | `quality/profile-and-doctor` | | `know-your-data/read-a-data-profile` |
| Data doctor (leaks, IDs, rare classes) | `quality/profile-and-doctor` | `training-data/leak-free-training-data` | |
| Check suites, Block/Warn, quarantine, GX and pandera import | `quality/checks-and-quarantine` | | |
| Refresh schedule, schema-change hold | `freshness/keep-data-fresh` | | |
| Feature store, point-in-time training sets | `features/feature-store` | `training-data/leak-free-training-data` | |
| Large data, partitions, partitioned scoring | `scale/large-data` | | |
| DAG pipelines, triggers, exports | `pipelines/dag-pipelines` | | |
| Lineage, impact, column lineage, OpenLineage, data contract check | `governance/lineage-and-contracts` | | |
| Drift, freshness, check schedules, Monitor tab | `governance/monitor-data-health` | | |
| Prepare data recipes, clean copy, hand-off | `handoff/hand-data-to-ds-and-da` | | |
| Notebooks (browser), notebook servers, VS Code, SSH | | `notebooks/notebooks-and-servers` | |
| Tracking from code, MLflow-protocol clients, run filters, notes | | `tracking/track-with-your-mlflow-client` | |
| Reports, run dashboards, metric alerts, import runs | | `tracking/compare-and-report` | |
| AutoML modes, Autopilot, leaderboard | | `search/automl-and-autopilot` | |
| Optimization studies | | `search/hyperparameter-studies` | |
| Training jobs, environments, GPUs, distributed | | `deep-learning/training-jobs-and-gpus` | |
| Responsible AI: explain, error analysis, fairness, reason codes | | `responsible/explain-and-check-fairness` | |
| Data labeling | | `responsible/label-data` | |
| Reproducibility record, reproduce run, costs | | `reproducibility/reproduce-and-cost` | |
| Registry, approvals, rollback | | `handoff/register-and-hand-off` | |
| Prompts, traces, LLM test sets | | `handoff/genai-evaluation-basics` | |
| Start with a question | | | `questions/start-with-a-question` |
| Ask your data and builder | | | `questions/ask-your-data` |
| My customers (segments, best customers, cohorts, overdue) | | | `know-your-data/my-customers` |
| SQL models, references, materialisation and backfill | `transforms/sql-models-and-backfill` | | |
| Connectors and incremental sync (cursor and keys) | `sources/connectors-and-incremental-sync` | | |
| Stored data contracts, freshness and breach alerts | `freshness/data-contracts` | | |
| Catalog, owners, sensitivity, glossary and certification | `governance/catalog-and-glossary` | | |
| Global search, lineage side panel, manual links and inbox | `governance/search-lineage-and-inbox` | | |
| Model upload (joblib, pickle, boosters, ONNX) and sandbox check | | `handoff/upload-a-trained-model` | |
| Run diff, what probably moved a metric | | `tracking/compare-two-runs` | |
| Time and cost estimate before a run, training job ceiling | | `reproducibility/estimate-before-you-train` | |
| Deployed models as agent tools (read risk, trace) | | `agents/models-as-agent-tools` | |
| Metric definitions | `handoff/hand-data-to-ds-and-da` (suggest drafts) | | `governed-metrics/governed-metrics` |
| Why it changed, recurring summaries | | | `governed-metrics/why-it-changed` |
| Chart types, public read-only share links | | | `share/charts-and-shared-results` |
| Clients and view links (agency) | | | `share/client-portal` |
| Sheets and Excel `=PREDECIR()` | | | `spreadsheets/predict-in-sheets-and-excel` |
| Batch predictions | | | `predictions-tables/batch-predictions-as-tables` |
| Scheduled predictions, private link, webhook | | | `predictions-tables/scheduled-lists-and-exports` |
| Impact, action rule, control group, real results | | | `impact/measure-business-impact` |
| SQL editor, parameters, saved queries and their versions | | | `workbench/sql-editor-and-saved-queries` |
| Pivots, segment comparison, cohorts and funnels | | | `workbench/pivots-cohorts-and-funnels` |
| Dashboards, filters, versions and snapshot links | | | `workbench/dashboards-and-snapshots` |
| Semantic model (tables, relationships, measures) | | | `governed-metrics/semantic-models` |
| Row security and View as | | | `share/row-security` |
| Scheduled reports and alerts (email, webhook) | | | `predictions-tables/scheduled-reports-and-alerts` |

## Coming soon (placeholders, fill when each feature lands)

No placeholders remain: every feature in the tracks has a lesson. A new placeholder goes in its course's `coming-soon` module.

## Engineering tracks (`ml-engineer`, `agentic-engineer`)

| Feature | Course | Lesson |
|---|---|---|
| Import and sandbox check of a trained model | `ml-engineer` | `models/import-and-check-a-model` |
| Registry versions, approvals and rejections | `ml-engineer` | `registry/registry-and-approvals` |
| Endpoints, challengers, shadow, canary, blue/green rollouts | `ml-engineer` | `serving/deploy-canary-and-shadow` |
| Deploy targets (Kubernetes, SageMaker, Azure ML, Vertex AI, Cloud Run) | `ml-engineer` | `targets/deploy-targets-in-the-cloud` |
| Drift, data quality, real accuracy, monitoring windows | `ml-engineer` | `operations/drift-and-model-monitoring` |
| SLOs, error budgets, Fleet, autoscaling, GPU pools | `ml-engineer` | `operations/slos-fleet-and-autoscaling` |
| Compute agents, distributed training, Kubernetes manifests | `ml-engineer` | `compute/compute-agents-and-kubernetes` |
| Prediction tracing and artifact integrity | `ml-engineer` | `trust/prediction-tracing-and-artifact-integrity` |
| LLM gateway, endpoints, budgets | `agentic-engineer` | `gateway/llm-endpoints-and-budgets` |
| Guardrails, answer cache, routing | `agentic-engineer` | `gateway/guardrails-cache-and-routing` |
| Prompt registry, versions and aliases | `agentic-engineer` | `knowledge/prompt-registry` |
| RAG sources, pipelines and retrieval | `agentic-engineer` | `knowledge/rag-sources-and-retrieval` |
| Agent builder, tools, risk classes, approvals | `agentic-engineer` | `agents/build-an-agent` |
| Publishing agents (endpoint, chat page, MCP) | `agentic-engineer` | `agents/publish-an-agent` |
| Test sets, judges, red team | `agentic-engineer` | `quality/test-sets-and-red-team` |
| Traces, sessions and MLflow-protocol clients | `agentic-engineer` | `observe/traces-and-mlflow-clients` |
| Costs, budgets and caps | `agentic-engineer` | `observe/costs-and-caps` |

## Office (`product: office`)

Every `course.json` carries `"product": "office" | "labs"`. The Labs product (mymlflow Labs, "Laboratorio" in
Spanish) owns every course above and the theory lessons. The Office product (mymlflow Office, "Oficinas" in Spanish,
at office.mymlflow.com) owns the four courses below. Office courses have no exam: each step ends with a checkpoint.
An Office step links to its screen with `app: { product: office, path: "/asistente" }` in the frontmatter (the
link is `OFFICE_URL + path`); a step that spans several screens stays `kind: concept`.

Office courses: `ai-agents-for-data-teams` (cross-profession, below) and three taken from the user guide of the
Office app (`landing/guide-src` in the workforceai repo, 21 pages; the English file is the source and the Spanish
one carries `sourceHash`): `office-getting-started` (employees), `office-department-leaders` and `office-management`.

| Guide page (slug) | Course | Step |
|---|---|---|
| getting-started | `office-getting-started` | `start/getting-started` |
| first-week | `office-getting-started` | `start/first-week` |
| your-chat | `office-getting-started` | `daily-work/your-chat` |
| the-office | `office-getting-started` | `daily-work/the-office` |
| files-and-chats | `office-getting-started` | `daily-work/files-and-chats` |
| projects | `office-getting-started` | `daily-work/projects` |
| approvals | `office-getting-started` | `daily-work/approvals` |
| work-where-you-are | `office-getting-started` | `anywhere/work-where-you-are` |
| field-view | `office-getting-started` | `anywhere/field-view` |
| shop-and-coins | `office-getting-started` | `anywhere/shop-and-coins` |
| my-department | `office-department-leaders` | `department/my-department` |
| departments | `office-department-leaders` | `department/departments` |
| practice-mode | `office-department-leaders` | `department/practice-mode` |
| my-template | `office-department-leaders` | `department/my-template` |
| create-an-agent | `office-department-leaders` | `agents/create-an-agent` |
| skills | `office-department-leaders` | `agents/skills` |
| capabilities | `office-department-leaders` | `agents/capabilities` |
| agent-traces | `office-department-leaders` | `agents/agent-traces` |
| company-view | `office-management` | `company/company-view` |
| settings | `office-management` | `company/settings` |
| approvals-and-security | `office-management` | `control/approvals-and-security` |

### AI agents for data teams (`ai-agents-for-data-teams`)

A cross-profession course for the agents side of the product. Every step has a "For your role" section with data
engineers, data scientists and data analysts, and an "If you come from..." section. Steps with a single main
screen carry the `app` block with the Office route (`/asistente`, `/connections`, `/empresa`, `/crear-agente`);
the rest span several screens and stay `kind: concept`.

| Feature | Step |
|---|---|
| One chat with routing to department agents, three views | `agents-at-work/one-chat-for-every-request` |
| Connection catalog, own database (read-only SQL), per-tool risk, on-behalf-of | `connect/connect-your-data-sources` |
| The platform's own MCP server (OAuth PKCE, levels, destructive confirmation) | `connect/drive-the-platform-over-mcp` |
| Agent builder, importer, capability kits | `build/build-or-import-an-agent` |
| Evaluations, environments, safety tests, emergency stop | `build/evaluate-and-promote-an-agent` |
| Tool risk and approvals, traces, sources, SIEM | `trust/approvals-traces-and-sources` |
| Own keys or local models, model policy, budgets | `models-and-data/choose-the-model` |
| Masking, zero retention, residency, retention by document type | `models-and-data/protect-sensitive-data` |
| Voice mode and the interface assistant | `everyday/voice-mode-and-voice-control` |
| Department templates, glossary, calendar | `everyday/templates-glossary-and-calendar` |
