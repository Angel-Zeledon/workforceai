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

| Feature (in flight) | Placeholder | Where to add the real lesson |
|---|---|---|

When a placeholder is filled in: remove it from `course.json`, delete both locale files of the placeholder, update the
tables above, and run `node scripts/i18n.mjs stamp` equivalents (or recompute `sourceHash`) for the Spanish file.

## AI agents for data teams (`ai-agents-for-data-teams`)

A fourth, cross-profession course for the agents side of the product (the former WorkforceAI app, now part of
mymlflow). Every step has a "For your role" section with data engineers, data scientists and data analysts, and an
"If you come from..." section. Steps are `kind: concept` without an `app` block until the merged app's routes for
these screens exist in `APP_SECTIONS`; then add the block.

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
