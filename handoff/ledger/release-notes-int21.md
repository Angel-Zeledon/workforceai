# Release notes collected at INT21a (waves 8-10)

These entries were written by the branches into docs/revamp/release_notes_pycaret4.md, which CLAUDE.md treats as an archive. INT21a reverted those edits and keeps the text here for placement in the current release notes later. Entries marked *(drafted by INT21a)* are written from the branch reports because the branch added no note.

## onboard (feat/studio-v2-onboard @ ae0d4bf5)

- `ADDED` — **Start with a question (WAVE8-ONBOARD, GTM-4).** A business-question-first start for people without a data person: `/workspaces/:wsId/start` ("Start with a question" is the first item of the main sidebar list, which now has 8 items — nav tests updated on purpose; mobile More, question cards on an empty workspace, "Continue where you left off" on the workspace home). Eight plain-word questions (who will leave, sales next weeks, who gets the discount, what to recommend, why sales changed, late invoices, leads, restock) map to existing features (customer pack, use-case templates with a holiday calendar, uplift, recommender, Why it changed). The data step lists the columns each question needs, offers an example file, example data, upload, store/database connection or an existing table, guesses columns from English/Spanish names, says what is missing in business words and runs the data doctor (one-click suggested fixes). Runs use the matching template's model selection on the user's own columns (recommended steps, id column dropped, target never a step column; forecasting renames the template steps and sets date/series/calendar). The answer opens on the existing Impact / Who it helps / forecast / My customers / Why it changed / Recommender screens. Agency mode: a client select puts the created project under the client. Progress is ids only in localStorage (`mlflow.flow.start.<user>.<ws>`, wiped at sign-out); no migration, no new tracking. API: `GET /use-case-templates` items gain `model_selection`; `POST .../use-case-templates/{id}/use` accepts `client_id` (404 `client_not_found`; refused by the shared `agency.core.require_agency` gate when agency mode is off, so it follows whatever decides agency mode). Small reuse hooks: My customers reads `?source=&tab=&customer=&date=&amount=&product=` and analyses once; Why it changed reads `?metric=&date=`; Who it helps reads `?treatment=`; AddDataDialog passes the created data source for uploads and connections. New example data `caso_campana` (seed 1114, 3,000 rows, `datasets/caso_campana.csv` + `index.csv`): a made-up past discount campaign with a random ~30% control group (`recibio_oferta`, `compro`); "Who should get the discount?" adds it as "Example campaign (sample data)" (reused if already added) and runs the normal own-data path, then opens Who it helps with `?treatment=recibio_oferta`. Column guessing: the "who got it" column beats coupon counts, id columns are never a measure/outcome/treatment, the discount outcome must be a whole word ("compro", "bought"). The recommender question shows "Building your recommendations… This takes about a minute" while it trains. Docs en+es: getting-started/start-from-a-question.

## statuspage (feat/studio-v2-statuspage @ 5541de04)

- `ADDED`, `CHANGED` — **Public status page, round 2 (STATUSPAGE).** The 5-minute prober now covers Web app, API (DB ping), Predictions (read-only store check), Training (oldest queued job age) and Email (SMTP connect, no send), records up / degraded / down with latency per day in `status_samples` (new columns, migration `a7c3e9d1b5f2`) and prunes past 90 days. Superusers publish incidents in English and Spanish (`/admin/status/incidents`, new tables `status_incidents` / `status_incident_updates`, no LLM). `GET /public/status` adds `down`, latency, per-day state and incidents (ETag, cacheable); the Atom feed lists incidents (`?lang=en|es`) instead of failed days. The `database` component is folded into `api`. Links from the app sidebar, mobile menu, legal footer and the marketing site footer; docs `security/status` (en+es). Files: `status_page.py`, `api/public_status.py`, `api/status_admin.py`, `StatusPage.tsx`, `StatusIncidentsAdmin.tsx`.

## metrics (feat/studio-v2-metrics @ 96ef5386)

- `ADDED` — **Governed metric definitions (METRICS, BA-P12).** Workspace Settings > Metric definitions: a metric has a name with en/es synonyms, a data source, an aggregation (sum, count, count distinct, average, ratio of two metrics), a formula from a safe grammar (columns, numbers, + - * /, parentheses, abs, coalesce, max, min; our own parser, no SQL, no eval), default filters (the Ask-your-data filter grammar), a time column, unit and currency, an owner and a status (draft or approved; only workspace owners and admins approve). Editing an approved metric creates version N+1 as a draft while N stays in force. Drafts for net sales, orders, customers and average order value are suggested from the columns of an orders-like source (`POST /data-sources/{id}/metric-definitions/suggest`, customer-pack column detection). Ask your data matches question words to APPROVED definitions, gives the model the definitions as read-only context and a new plan aggregation `{"fn": "metric"}` run by our executor; each answer stores `metric_info` (definition, version, approver, or ad hoc and why) and the UI shows "Using definition: ..." or says it fell back to an ad-hoc computation. Key drivers take `metric_definition` (a slug) and list approved, compatible metrics in the picker. New tables `metric_definitions`, `metric_versions` and `data_chat_turns.metric_info` (migration a7c3e1d5b9f2); REST routes with tag `metrics`; audit events metrics.create, metrics.edit, metrics.approve, metrics.archive, metrics.suggest; MCP read tools `list_metric_definitions` and `get_metric_definition`; demo accounts cannot write. The LLM can never create, edit or approve a definition. Docs: guides/data/metric-definitions (en, es). Tests: `test_metrics_*.py`, `test_tools.py`, `MetricDefinitions.test.tsx`.

## llmconf (feat/studio-v2-llmconf @ c71aeaa8)

# Wave 9 — 2026-12-09 — Evidence-based confidence for Label and extract

## CHANGED

- `CHANGED, BREAKING` — **Label and extract no longer reports the AI's self-reported confidence.** Output column `<prefix>confidence` (0..1) is replaced by `<prefix>confidence_band` (high / medium / low), `<prefix>reasons` and `<prefix>reviewed`. The model's own number stays internal as one weak signal (it can only lower a band). Files: `llm_extract/core.py`, `runner.py`, `api/llm_extract.py`.

## ADDED

- `ADDED` — **Deterministic checks per field** (allowed labels, type coercion, extracted text / numbers / dates must appear in the source text) and an optional **second independent reading** (reversed order, other wording) whose disagreement lowers the band. Share of rows chosen on start (`agreement_fraction`); estimated extra tokens shown before the run; counted in the budget and the daily cap.
- `ADDED` — **Review queue and calibration**: `GET /extract-jobs/{id}/review`, `POST /llm/extract-jobs/{id}/review`, `DELETE /llm/extract-jobs/{id}/review/{row}`, `GET /extract-jobs/{id}/export.csv`; observed accuracy per band with a 95% Wilson interval. Migration `a7d3e5f1b2c4` (`llm_extract_jobs.reviews`). Settings `extract_agreement_auto_rows`, `extract_agreement_sample`, `extract_review_sample`, `extract_review_page`.
- `DOCS` — Label-and-extract guide (en, es) and help texts; 5 new coded errors.
- `TESTS` — `test_llm_confidence.py`, updated `test_llm_extract.py`, helper tests in `labelExtract.helpers.test.ts`.


## wsowner (feat/studio-v2-wsowner @ 2f547f61)

- `ADDED`, `CHANGED` — **Workspace ownership transfer (GTM-5).** The owner of a workspace (`Workspace.created_by`, which limits and storage are counted on) can now change: `POST /workspaces/{id}/ownership/transfers` (owner or superuser; a member or an email, `leave_workspace`, `confirm_impact` required) emails the recipient in English and Spanish and shows a banner in the app; the recipient accepts or declines within 7 days (`/workspace-transfers/{id}/accept|decline`, `GET /workspace-transfers` for the banner), the owner cancels, only one offer is open per workspace, expiry is evaluated on read. On accept the recipient becomes owner (member role `owner`), the old owner becomes admin or leaves, the old owner's API keys bound to the workspace are revoked, and the owned-workspace cap of the recipient applies. `GET .../ownership/impact` lists the keys, connections and secrets involved (names only; secrets stay in the workspace, never copied). `POST .../ownership/recover` lets a superuser assign a member as owner when the owner's account is gone, with a reason in the audit log. Guardrails: the members API refuses to remove or demote the owner, and `DELETE /auth/me` refuses while the user owns a workspace that has other members (`you_own_workspaces_names`). Audit events `workspace.ownership.{propose,cancel,accept,decline,recover}`. New table `workspace_ownership_transfers` (migration `a7c3e9b1d5f2`). Web: Settings > General > Owner, banner on every page, `/workspace-transfers/:id`; docs en+es; new codes en+es. Tests `test_ownership.py`, `WorkspaceOwnership.test.tsx`.

## reasoncodes (feat/studio-v2-reasoncodes @ b70c82e8)

- `ADDED` — **Adverse-action reason codes for decision deployments.** Per-deployment reason code table (en+es, workspace-editable, deterministic suggested defaults, protected inputs never returned), top-N reasons for adverse rows from Shapley / one-at-a-time / points-below-best contributions against a holdout baseline, shown in the predict response, batch files and scheduled lists, plus a holdout stability check, a printable en+es notice, `/deployments/{id}/reason-codes` REST routes (tag `reason-codes`), an MCP `get_reason_codes` read tool, a Deployment overview card, migration `65138dce9648 (was a7c3e9b1d5f2, renamed at INT21b: collided with wsowner)` and a Model validation docs section. Code: `services/api/pycaret_server/reasoncodes/`, `api/reason_codes.py`, `apps/web/src/components/deploy/ReasonCodesCard.tsx`.


## evidence (feat/studio-v2-evidence @ 5a86b02a)

- `ADDED` — **Evidence pack for auditors (wave 10, EVIDENCE).** `POST /deployments/{id}/evidence-packs` starts a background job (`jobs` kind `evidence_pack`, table `evidence_packs`) that bundles identity (artifact SHA-256, training data version and hash, hyperparameters, features, code versions), model card, fairness, holdout evaluations, approvals, decision rules, deployment history, drift, monitoring and the period's audit entries into a ZIP with `manifest.json` (SHA-256 per file) and `manifest.sig.json` (Ed25519, key derived from `PYCARET_EVIDENCE_SIGNING_KEY`, else the secrets key). Pluggable providers in `pycaret_server/evidence/` (`@evidence_provider`, list in `PROVIDER_MODULES`). `POST /evidence/verify`, `python -m pycaret_server.evidence.verify`, `GET /evidence/public-key`; UI tab Evidence + page `/evidence/verify`; MCP `list_evidence_packs`; docs section Model validation. Owners, admins and validators only; generate, download and verify are audited.
- `ADDED`, `SECURITY` — **Tamper-evident audit log.** New `audit_logs` rows carry `chain_scope`, `chain_actor`, `chain_seq`, `prev_hash`, `entry_hash` (SHA-256 chain per workspace, set in a `before_flush` hook; Postgres advisory lock, SQLite `BEGIN IMMEDIATE`); `GET /workspaces/{id}/audit-chain/verify`. Migration `e7c3a9b1d5f2` (after `f1a3c5e7b9d2`), no backfill: the chain starts at the first row written after the upgrade.




# Release notes collected at INT21b (waves 10-13)

Text from each branch's report ("Release-note text") or from its reverted `docs/revamp/` edit; drafted from the report where a branch had neither. reasoncodes and evidence are above (INT21a).

## fairness2 (feat/studio-v2-fairness2 @ 29391996)

### ADDED
- **Fairness at the decision.** Approval rate, adverse impact ratio with the four-fifths flag, approval difference and error rates (FNR/TPR/FPR, equal opportunity) per group at the cut-off actually used (explicit, deployment rule, saved decision or model default), with Wilson / Newcombe / log-ratio confidence intervals and minimum group sizes (statuses flag / inconclusive / ok / insufficient).
- Age bands, any category, user-defined groups (API); test-only columns from a separate data source joined by id after scoring, never in the model frame.
- Scheduled fairness checks of live decisions (`fairness_check` jobs, history, `fairness.flag` webhook and email). Stable summary schema `mymlflow.fairness.summary` v1 (REST + MCP `get_fairness_summary`). Mitigations are advisory text only.
- Docs: Model validation > Fairness at the decision (en+es).
### INTERNAL
- Migration `d3a5c7e9b1f2`. Included in evidence packs at INT21b (`validation/fairness_summary.json`, `operations/fairness_checks.json`).

_Drafted at INT21b from the branch report._

## finetune (feat/studio-v2-finetune @ 814c78f4)

### ADDED
- **Fine-tuning and foundation models.** A curated catalog of open models with license level (yes / conditions / no), gated flag and VRAM needs; live Hub lookup through the egress guard; import into the registry (non-commercial models need an explicit license acknowledgement).
- Fine-tune jobs on your GPU agents: classification, NER, LLM LoRA and QLoRA, base and tuned model scored on the same held-out split; provider-hosted fine-tuning for OpenAI-compatible APIs. Weights never leave the agent (`agent://` / `provider://` registry paths).
- Base-vs-tuned comparison, deploy to the LLM gateway or as an agent command. Evaluation cap `max_finetune_jobs_per_month` = 3. SDK `foundation_models` / `finetuning`, MCP `list_foundation_models`, `list_finetune_jobs`. Web tab Models > Fine-tuning (en+es). Docs `api/finetune`.
### INTERNAL
- Migration `fa1e7c3b9d21`. At INT21b the fine-tune training runs as a dltrain training job (see "INT21b seams").

_Drafted at INT21b from the branch report._

## labeling (feat/studio-v2-labeling @ e52bac0b)

- `ADDED` — **Data labeling (own implementation).** Projects over a dataset version for table rows, texts and images (single and multi-label, text spans, bounding boxes) with a label schema, instructions and keyboard shortcuts; annotators and reviewers per project plus a new workspace role `annotator` that only sees assigned items; several annotators per item with percent agreement, Cohen / Fleiss kappa and reviewer adjudication; suggestions from a deployed model, a finished AI extraction job or an import (always marked as suggestions); active learning (TF-IDF + logistic regression ranking, retrain hook every N labels); progress dashboard; export as a new immutable dataset version with who / when / source / pre-label columns. REST `/labeling/*` (tag `labeling`), SDK `client.labeling`, MCP `list_labeling_projects` and `get_labeling_progress`, UI en / es, docs. Evaluation cap `max_labeling_items` (2,000 by default on evaluation). Migration `a7d3e9c1b5f2`. No new dependency.

## dataval (feat/studio-v2-dataval @ 30e8e8c7)

- `ADDED` — **Data validation suites, immutable dataset versions with diff, lineage graph with impact (WAVE11-DATAVAL).** Suites of rules (column/type, nulls, unique, range, allowed set, regex, row count, freshness, PSI/KS distribution, cross-column) with suggestions from a profile, per-rule pass/warn/fail, run history and per-stage off/warn/block policy (ingest, refresh, train, batch score, schedule); block holds a refreshed version, refuses a train (422 `data_validation_blocked`) or fails a scoring run; alerts through webhooks `data_validation.failed/.warning` and email; scheduled kind `data_validation`. Dataset versions gain `parent_id`, `source_kind` and an immutability guard (migration f3d7b1a9c5e2) plus a diff by key. Lineage graph (source, version, run, model version, deployment, predictions) and impact analysis built from existing foreign keys and `Lineage` edges. Evaluation caps: 10 suites, 50 runs a day (402/429). Routes tagged `data-validation`, `data-versions`, `lineage-graph`; Python client `data_quality`; four MCP read tools; UI tabs Checks and Versions and an Impact card in Lineage (en+es); docs en+es. No new dependencies. Files: `services/api/pycaret_server/dataval/`, `api/dataval.py`.

## featstore (feat/studio-v2-featstore @ 732b7d6f)

- `ADDED` — **Feature store (WAVE11-FEATSTORE).** Feature views over existing data sources (entity keys, optional event-time column, typed features, description, owner, tags, lookback; definition changes make a new version, older versions stay readable), point-in-time training sets (`merge_asof` backward per key, exact time counts, lookback as tolerance, static views joined by key; saved as a `csv_upload` dataset usable by experiments and the pipeline builder), materialization to an online store in the app database (`feature_online_rows`, newest row per entity, replaced in one transaction, cap checked first) by hand or on a schedule (`ScheduledJob` kind `feature_materialize`, managed only through the feature-store API), freshness (`fresh` / `stale` / `never` / `off`), per-feature statistics and drift against the first refresh (reuses `drift_monitor._score_features`, PSI >= 0.2), lineage (training sets, datasets, experiments, pipeline specs, runs, models, deployments; hidden projects filtered), and deployment feature lookups: REST predict, batch files and scheduled predictions fill missing features from the online store by entity key (caller values win; response `feature_lookup`). Router `api/feature_store.py` (tag `feature-store`), package `pycaret_server/featstore/`, migration `a9f4c2e6b8d1` (five tables, after `f1a3c5e7b9d2`). Roles as projects (workspace viewers read, editors write, project views scoped to project members, outsiders 404); demo read-only; API-key scopes (`online` and training-set preview accept `read`); rate limits `featstore-build` and `featstore-online`. Evaluation caps `PlanLimits.max_feature_views` (10) and `max_online_feature_rows` (100,000), shown on Usage & limits (402 `feature_view_limit_reached`, `online_feature_rows_limit_reached`). Client `client.feature_store` (create / get / find / list / update view, materialize, stats, lineage, online features, training sets, lookups); MCP read tools `list_feature_views`, `get_feature_view`, `get_online_features`. Web: Feature store page (catalogue search, detail with features, stats and drift, freshness and schedule, versions, used by, online try-out, new view and training-set dialogs), Feature lookups card on deployments, "build from the feature store" in the new-pipeline dialog, en+es strings, errors and help. Docs `guides/data/feature-store` en+es. No new dependency. Tests: `services/api/tests/test_feature_store.py`, `packages/sdk-python/tests/test_feature_store.py`, MCP `test_feature_store_read_tools`, web `pages/FeatureStore.test.tsx` (written, not yet run: tests run on the integrated branch).

## genaiops (feat/studio-v2-genaiops @ 6127d563)

- `ADDED` — **GenAI ops: prompt registry (Wave 11).** Prompts per workspace (text template or chat messages with `{{ variables }}`, optional model settings), immutable versions with commit messages, aliases (`production`, `staging`...; moving one is a rollout or rollback), line diff between versions (plus variables and model settings changed), server-side render, load by name for code (`GET /workspaces/{ws}/genai/prompts/by-name/{name}?alias=|version=&app=`) and lineage (evaluation runs, apps, LLM endpoints that used a version). Routes in `services/api/pycaret_server/api/genai_prompts.py`, logic in `genai/prompts.py`; OpenAPI tag `genai`. Own implementation, no new dependency.
- `ADDED` — **GenAI ops: LLM tracing.** OTLP/HTTP trace receiver at `POST /api/v1/tracking/otlp/v1/traces` (JSON and protobuf, gzip; own wire decoder in `genai/otlp.py`), API keys with scope `track`, workspace from the key binding or `X-Workspace-Id`. Spans map GenAI semantic-convention, OpenInference and `mymlflow.*` attributes to kinds (llm, retrieval, tool, chain, agent, embedding), tokens, cost (endpoint prices), input/output; `mymlflow.prompt` (`name@3` / `name:alias`) links a span to a prompt version; credential-like attributes are dropped. Caps answer as OTLP partial success. Explorer routes (filters, search, tree + timeline, per-day stats) in `api/genai_traces.py`.
- `ADDED` — **The platform's own AI calls are traced.** AI advisor consultations (`LLMRouter.consult`) and "Ask your documents" (retrieval span + answer) write `source=platform` traces without the question, passages or answer text; LLM endpoint gateway calls that carry a W3C `traceparent` are added to the caller's trace as an `llm` span with model, tokens, cost and latency only (`llm_endpoints/gateway.py::parse_traceparent`, `core.py::_trace_call`). Switch: `PYCARET_GENAI_TRACE_PLATFORM`.
- `ADDED` — **Evaluation on traces.** Human feedback per trace or span (thumbs, label, comment, corrected answer), LLM judges on selected traces through an LLM endpoint (rubric, budget, advisory verdicts stored as feedback; worker thread `genai/judge_jobs.py`), JSONL/CSV export with feedback, and LLM evaluation test sets built from traces (expected = corrected answer, trace output or empty). LLM evaluation candidates accept `prompt` (`name`, `name@3`, `name:production`) instead of `system_prompt` and record the run in the prompt's lineage.
- `ADDED` — **Trace caps and retention.** Evaluation accounts: `max_traces_per_day` 1000 and `max_trace_retention_days` 14 (new `PlanLimits` fields; "LLM traces today" usage item with `period="day"`); self-hosted: `PYCARET_GENAI_TRACE_RETENTION_DAYS` (30), no daily cap. Expired traces are purged by the scheduler job `system:genai-maintenance` (every 15 min), which also fails judge runs left behind by a restart. Kill switch `PYCARET_GENAI_ENABLED`; size caps `PYCARET_GENAI_MAX_*`.
- `ADDED` — **Web app: Prompts and Traces tabs on the Models page**, MCP read tools `list_prompts`, `get_prompt`, `list_traces`, `get_trace`, client `client.prompts`, `client.traces`, `client.tracer(...)` (span context manager, decorator, `traceparent()`), docs `api/prompts` and `api/llm-tracing` (en + es).
- `TESTS` — **GenAI ops** (`services/api/tests/test_genai_prompts.py`, `test_genai_traces.py`, `packages/sdk-python/tests/test_genai.py`, MCP `test_tools.py`): versions, aliases, diff, render, caps, roles, demo block, kill switch, eval candidates by prompt reference, OTLP JSON and hand-encoded protobuf + gzip, auth and workspace rules, daily and span caps as partial success, feedback, export, test sets, judge runs against the fake upstream, platform and gateway traces, purge, and migration `a4d9e2c7f1b8` reversibility.
- `INTERNAL` — **Migration `a4d9e2c7f1b8` (GenAI ops, after `f1a3c5e7b9d2`):** tables `genai_prompts`, `genai_prompt_versions`, `genai_prompt_aliases`, `genai_prompt_links`, `genai_traces`, `genai_spans`, `genai_feedback`, `genai_judge_jobs`; reversible on SQLite and Postgres.
- `ADDED` — **(phase 2, partial) Masking rules on trace ingest** (email, phone, payment card with Luhn, IBAN, SSN/DNI/NIE, IPv4, own regex; per app), **per-workspace trace retention** within the license limit, and **per-app project visibility** of traces (`genai/masking.py`, `genai/service.py`). Routes and online evaluation pending.

## dltrain (feat/studio-v2-dltrain @ 636da8d5)

- ADDED: Code-first training jobs on workspace compute agents: upload a folder or use a git repository, pick a versioned environment (pip, conda or container image), hyperparameters, inputs and plain env vars (secrets through connections). Logs stream live, metrics go through the SDK, and the output package is registered as a registry version.
- ADDED: Distributed training with torchrun across several agents (gang placement, master address, node retry), and bring-your-own container (agents with `MLFLOW_AGENT_DOCKER=1`).
- ADDED: Environments registry (versioned, deduplicated by spec hash, archivable) and an agent environment cache.
- ADDED: Model packages (`mymlflow-package/1`): sklearn, xgboost, lightgbm, catboost, pytorch, tensorflow/keras, transformers, onnx and python_function. Import of models trained elsewhere. Serving and batch scoring on agents through an outbound-only relay; the ONNX flavor becomes a server-served model.
- ADDED: Package serving runs in the package's own environment (built once and cached on the agent); `environment_id` on import and serve.
- ADDED: `DELETE /api/v1/model-packages/{id}`, refused while served, deployed or in production, and audited.
- ADDED: Evaluation caps for concurrent training jobs and monthly GPU hours; package and ONNX server-model bytes count in storage.
- BUILD: CUDA compute-agent image (`Dockerfile.agent-cuda`) and a Helm `gpuAgents` node-pool option.
- TESTS: dltrain API tests, a live-server end-to-end test with the real agent loop, and per-framework import tests (frameworks skipped when not installed).
- DEPS: none.

## tracksrv (feat/studio-v2-tracksrv @ aa6838bc)

##### Experiment tracking at parity (tracksrv, 2026-12-09)

- `ADDED` — **Tracking data model (migration `c4e8a2f6d1b3`, after `f1a3c5e7b9d2`).** Nested runs (`tracking_runs.parent_run_id`), run notes, soft delete of runs and experiments, latest value per metric (`tracking_metric_latest`, back-filled) for search and ordering, dataset inputs, logged models and their files, registry aliases and key/value tags, reports with versions, import jobs. Registry versions gain `deployable`, `source`, `logged_model_id`.
- `ADDED` — **Native tracking API** (`api/tracking_v2.py`, tag `tracking`): experiments list/rename/tag/delete/restore; run rename/notes/parent, delete/restore, tag removal; `POST /tracking/runs/search` with a filter language (`metrics.auc > 0.8 AND params.model = 'xgb'`, `tags.*`, `attributes.*`, `datasets.*`), order by and page tokens (`tracking/search.py`); dataset inputs linked to dataset versions (lineage edge); artifact browsing by folder, previews (image, CSV, JSON, text, sandboxed HTML, confusion matrix), inline raster images with a sandbox CSP, presigned links on S3-compatible stores; logged models (create, streamed file upload, finalize, register). Compare takes 2 to 20 runs and lists confusion matrices and `system/*` metrics.
- `ADDED` — **Wire compatibility with clients that speak the MLflow REST protocol** (`tracking_compat*.py`): experiment and run search/lifecycle, paged metric history and bulk intervals, batch logging, dataset inputs, the proxied artifact service under `/api/2.0/mlflow-artifacts/`, logged models, and the model registry (registered models, versions, stages, aliases, tags, search, download URI). Implemented from the public REST reference behaviour only; tests replay hand-written fixtures; the `mlflow` package is not a dependency, not even for tests. MLflow is a trademark of its owner and is named descriptively.
- `ADDED` — **Reports** (`api/tracking_reports.py`, `tracking/reports.py`, tag `tracking-reports`): markdown, chart, table, params diff, scatter and parallel-coordinates blocks over selected runs, every save a version, export to self-contained HTML (inline SVG) and PDF (own PDF writer).
- `ADDED` — **Import** (`api/tracking_import.py`, `tracking/importer.py`, tag `tracking-import`): experiments, runs (nesting, notes, inputs, metric history), artifacts and registry metadata from a server speaking the MLflow REST protocol through our own client (SSRF guard via `security/egress.py`, token never stored), and W&B CSV/JSON exports.
- `ADDED` — **Python SDK tracking** (`packages/sdk-python/mlflow_es/tracking/`): client and fluent API (nested runs, params, metrics, tags, notes, artifacts, inputs, `log_model` with flavor, signature and input example, register), system metrics sampler (CPU, RAM, GPU via `nvidia-smi`; optional `psutil` extra), autologging hooks for scikit-learn, XGBoost, LightGBM, CatBoost, Lightning, Keras and the Hugging Face Trainer.
- `ADDED` — **Web**: project tracking runs table (filter box, column chooser, group by, nested rows, bulk delete/restore), run page notes/inputs/models tabs and artifact browser with previews, chart smoothing / log scale / step-time axis, compare 2 to 20 runs (params diff, overlaid charts, parallel coordinates, scatter, confusion matrices side by side, system metrics), Reports list and editor, import dialog. en + es.
- `ADDED` — **MCP read tools**: `tracking_list_experiments`, `tracking_search_runs`, `tracking_get_run`, `tracking_metric_history`, `tracking_compare_runs`, `tracking_list_reports`.
- `ADDED` — **Evaluation caps** `max_tracking_runs` (2 000) and `max_tracking_bytes` (1 GB) in `PlanLimits`, shown on the usage page as `tracking_runs` and `tracking_storage`; logged-model bytes count toward storage and purge.
- `SECURITY` — **Registry versions made from code are never deployable.** The server never loads files logged from code: such versions store a sentinel path (`tracking-model:<id>` / `tracking-run:<id>/<path>`), deploy-from-version answers 409 `registry_version_not_deployable`, challengers and batch predictions ignore them, and the model page hides Deploy.
- `DOCS` — Site pages (en + es): track experiments from your code, clients that speak the MLflow REST protocol, import runs, reports.
- `DEPS` — `psutil>=5.9` (BSD-3-Clause) as the optional `system` extra of the Python SDK only. No other new dependency.

- `CHANGED` — Protocol `experiments/create` on a taken name answers RESOURCE_ALREADY_EXISTS (HTTP 400); clients look the name up with `experiments/get-by-name` first.

## hpo (feat/studio-v2-hpo @ 16b8ba4d)

- `ADDED`, `DEPS` — Hyperparameter optimization studies. New engine package `pycaret.core.hpo` (stateless ask/tell, resumable, shareable by several workers): random, grid, Bayesian TPE and NSGA-II (optuna, MIT) and CMA-ES (`cmaes>=0.11`, MIT, in the `tuning` extra); median, percentile, ASHA, Hyperband, threshold early stopping for CV folds and warm-start iterations; spaces with float / int / choice / bool, log scale and conditional parameters; constraints on fit time, prediction time and model size; up to three goals with Pareto front; history, parallel coordinates data, fANOVA importance. Tables `hpo_studies`, `hpo_trials` (migration `a7d3b1c9e5f2`). REST under `/projects/{id}/optimization-studies`, `/optimization-studies/{id}`, `/optimization-trials/{id}/report|tell`. Model studies run as a `hpo_study` job or on a compute agent (`hpo_worker` jobs); external studies and custom training jobs use ask/report/tell or a registered launcher (`pycaret.core.hpo.interface`). New action `hpo_fit` trains the best configuration. Algorithms-step tuning gains `method: "hpo"`. Caps `PlanLimits.max_hpo_trials_per_study` 50, `max_hpo_parallelism` 2, `max_hpo_active_studies` 2, `max_hpo_studies` 20; ceilings 500 trials / 6 h / 16 workers. SDK `client.optimization`, MCP `list_optimization_studies` / `get_optimization_study`, web Optimization pages en+es, `hpo_*` errors en+es.
- ADR (2026-12-09, hyperparameter studies): optuna is the search backend (MIT, already optional); CMA-ES uses `cmaes` directly with deterministic replay because optuna's CMA-ES keeps state in trial attributes; pruners are pure python because optuna's Hyperband is storage-coupled; NSGA-II restores generation attributes on a rebuilt study; studies are a pure function of spec + stored trials so they resume and parallelise through the database.

---

## serving (feat/studio-v2-serving @ c2b9f855)

### ADDED
- **Dedicated serving runtime** (`pycaret-server serving-runtime`): manifest, DB or pool sources; bearer token from the environment; `/healthz`, `/readyz`, Prometheus `/metrics`, dynamic batching, LRU multi-model store.
- Per-deployment routing (in-process default, dedicated runtime with optional fallback), coded `serving_runtime_unavailable` / `serving_runtime_timeout`.
- p95 / error-rate SLOs per window with `deployment.slo_breached` / `slo_recovered` webhooks.
- Canary and blue/green rollouts that build on challengers, with automatic rollback on the guard; async predictions; stream consumers; load tests. Evaluation caps for runtimes, replicas, consumers, pending async requests and load-test size.
### INTERNAL
- Migration `b8d2f4a6c1e3`. At INT21b rollouts start and advance only through the independent-validation gate.

_Drafted at INT21b from the branch report._

## monitor2 (feat/studio-v2-monitor2 @ e80dd11b)

---
### Session 2026-12-09 — Monitoring v2 + explainability + Responsible AI (docs, client methods, MCP tools)
Baseline: branch `feat/studio-v2-monitor2`.
Environment: no changes.
### ADDED
- `ADDED` — **Monitoring v2 + explainability for every model + Responsible AI.** Routes (tags `model-monitoring`, `explanations`, `responsible-ai`): `GET/PUT /deployments/{id}/model-monitor`, `POST .../model-monitor/run[?rebuild_baseline=true]`, `GET .../model-monitor/windows`, `GET .../model-monitor/alerts`, `POST /monitor-alerts/{id}/acknowledge`, `POST .../model-monitor/validate-formula`, `POST .../ground-truth` (up to 5,000 per call), `GET .../ground-truth/summary`, `GET .../explanations`, `POST .../explain`; `GET /runs/{run}/trials/{trial}/rai` with `/explain`, `/pdp`, `/importance`, `/error-analysis`, `/counterfactuals`, `/scorecard.json`, `/scorecard.pdf?lang=en|es`; what-if `/explain` and `/counterfactuals` on trials and deployments. Predict accepts `explain`, `explain_class` and `prediction_ids` and returns per-row `explanation`, `explanation_info` or `explanation_error`. Tables created by migration `b8d4f2a6c1e9`. Settings: `max_explained_rows_per_day` (evaluation accounts: 2,000), `explain_max_rows` (10), `explain_max_evals` (60,000), `explain_max_seconds` (8), `ground_truth_max_per_call` (5,000) and the explain / rai / monitor-run rate limits. Limits: 20 rules, 10 custom metrics, 3 segments, 3 channels per rule. Webhook event `monitor.alert`; scheduler kind `model_monitor`. Code in `services/api/pycaret_server/{monitor2,xai,rai}/`.
- `ADDED` — **Client methods.** `Deployments`: `model_monitor`, `update_model_monitor`, `run_model_monitor`, `monitor_windows`, `monitor_alerts`, `acknowledge_monitor_alert`, `validate_monitor_formula`, `send_ground_truth` (chunks of 5,000), `ground_truth_summary`, `explanations`, `explain`; `predict` takes `explain`, `explain_class`, `prediction_ids`. `Runs`: `rai_overview`, `rai_explain`, `rai_pdp`, `rai_importance`, `rai_error_analysis`, `rai_counterfactuals`, `rai_scorecard`, `rai_scorecard_pdf`. File: `packages/sdk-python/mlflow_es/resources.py`.
- `ADDED` — **MCP read tools:** `get_model_monitor`, `list_monitor_windows`, `list_monitor_alerts`, `list_prediction_explanations`, `get_rai_overview`, `get_rai_scorecard` (scope `read`). File: `packages/mcp-server/mlflow_es_mcp/server.py`.
### DOCS
- `DOCS` — **New guides (en + es):** `guides/deployments/model-monitoring` and `guides/models/responsible-ai`, registered in `apps/site/lib/docs/nav.ts`; the MCP tool tables list the six new tools.
### TESTS
- `TESTS` — **Client and MCP tests written** (`packages/sdk-python/tests/test_resources.py`, `packages/mcp-server/tests/test_tools.py`); not run in this session (static checks only).

## pipedag (feat/studio-v2-pipedag @ f2defb7e)

- ADDED: DAG pipelines (`/orchestration`): versioned definitions as UI/YAML/SDK, steps for data load, validation, prepare, train, evaluate gate vs champion, register, approval, deploy, batch predict, notify, condition; fan-out/in, retry, timeout, step cache; runs with per-step status/logs, rerun from a failed step, cancel, lineage.
- ADDED: pipeline triggers: schedule, new data, drift alert, webhook, git push (GitHub/GitLab/Gitea) with de-bounce.
- ADDED: exports to Airflow DAG, Prefect flow, Kubeflow-compatible YAML, GitHub Actions and GitLab CI; `airflow-provider-mymlflow` and `prefect-mymlflow` packages; `mlflow-es` pipelines client and CLI; MCP DAG read tools.
- ADDED: scheduler leader lock (lease + tick claim) so several API replicas do not double-run schedules; migration `f7d2a4c6e8b1`.
- CHANGED: evaluation caps for pipelines, steps, runs per day, triggers.
- TESTS: `tests/test_pipedag.py`.

## notebooks (feat/studio-v2-notebooks @ ca47edba)

### ADDED
- **Hosted notebooks.** One Jupyter (or code-server) server per user and workspace on the workspace's compute agents (never on the API host in production), sizes small..xlarge and gpu-small, idle shutdown, persistent home, hours metered per workspace-month.
- Kernels are pre-authenticated with a short-lived workspace key that is revoked on stop; proxy with HMAC tickets, separate notebook origin, WebSocket relay with Origin check.
- Immutable versions with diff and restore, git push/pull, parameterised runs in a throwaway papermill container, schedule kind `notebook_run`, CLI device sign-in, SDK `client.notebooks`, JupyterLite with a read-only key. Evaluation caps: 1 server, 40 h/month, 30 runs/month, 2 CPU, 4 GB, 50 versions.
### INTERNAL
- Migration `n1b3d5f7a9c2` (non-hex id, kept). The tunnel broker is in-process (multi-replica needs Redis or sticky routing).

_Drafted at INT21b from the branch report._

## Drafts for INT20/INT21a branches without notes

### backtest

#### ADDED
- **Check a model on new data (backtest).** Score a trial or a deployment on newer labelled data with the same metrics as the leaderboard, original vs new, and a verdict (worse only beyond max(5% relative, the noise for that many rows); unclear below the minimum rows).
- Business view at the deployment rule or saved decision (acted, right, caught, missed, money when costs are set), drift of the inputs, time series scored only after the run's last date.
- Retrain with the new data (combined with the original training data by default, or new rows only) after a preview; it starts a normal run and never promotes by itself. MCP `check_model_on_new_data`, `get_new_data_check`. Docs: Monitoring > Check on new data (en+es).
#### CHANGED (INT21b)
- PR-AUC is about the class the engine scored it on (the run's positive class, else the rarer class) and the default class acted on follows the evaluation defaults (`default_positive`), so backtest values compare with the training values.

### crmsync

#### ADDED
- **Send a scored list to a CRM or store** (`POST /deployments/{id}/crm-push`): HubSpot contacts, Shopify and WooCommerce customers. Same order as scheduled lists: opt-out list first, the action rule (yes/no), the stable control group (written as `control`, no score), then the write. Fields `mymlflow_score` and `mymlflow_decision`.
- Preview by default (counts, ten sample rows, warnings); a real push needs `confirm_write` equal to the previewed count, runs as a background job in batches with retries, and joins the monitoring (real outcomes by id). People who opt out later have their fields emptied on the next push.
#### ADDED (INT21b)
- Optional `reasons_field` (UI: "Also write the reasons of a 'no'"): when the deployment has reason codes on, each "no" gets its main reasons (`CODE: text | ...`), everyone else gets the field emptied.
#### INTERNAL
- Migration `f7d3b9a5c1e8` (`crm_push_runs`).

### klaviyo

#### ADDED
- **Klaviyo connector** (source and CRM push destination): profiles with consent and suppression, Placed Order events as orders, email opens / clicks / unsubscribes, any metric's events. Push writes profile properties; clearing unsets them. Profiles suppressed in Klaviyo are skipped (counted as "Unsubscribed in the destination"), not copied into the workspace opt-out list.
- **Holded connector** (source): contacts, orders (invoices and sales receipts, net of VAT; drafts and cancelled do not count as sales), order lines, refunds (credit notes netted against their invoice).
- Connection form, Send to CRM tab and docs (Connections > Klaviyo and Holded) in en+es.

### valreport

#### ADDED
- **Validation and monitoring reports.** A deterministic report of a trial or of the model a deployment serves, computed from the stored model file (fixed seeds and bins, no LLM): AUC / Gini, KS, PR-AUC lift, calibration by bands (Hosmer-Lemeshow and per band), observed vs expected, rank-ordering, PSI / CSI with limits, weakest segment, out-of-time sample from a labelled data source.
- Traffic-light thresholds, editable texts, draft then final (immutable, with a content SHA-256); JSON export with the integrity hash and a PDF; scheduled monitoring reports per deployment with notifications. Web Validation tab, MCP read tools, docs (en+es).
#### INTERNAL
- Migration `b7d2e4f6a813`; computation runs on the background job queue. Included in evidence packs at INT21b (`validation/reports/`).

### validator

#### ADDED
- **Independent model validation.** Optional per workspace (and per project): validators are granted by owners/admins (a capability, not a role; an external viewer can be one). Request, findings (high/medium/low, due date, owner), builder responses, re-checks, decision approve / approve with conditions / reject with rationale. High open findings block approval; the validator cannot be the builder, the requester or the promoter.
- The gate covers creating deployments, rollbacks, challenger promotion and split traffic, retrain promotion (parked as a challenger with an automatic request) and registry production moves. Emergency override by an owner with a written reason (audited, webhook, email, red banner until validated).
- Append-only, SHA-256 chained history. Docs: Model validation > Independent validation (en+es).
#### CHANGED (INT21b)
- Each validation event is also anchored in the workspace audit-log hash chain (the chain evidence packs verify); `chain_ok` checks both.
- The same gate now covers every promotion path merged at INT21: promoted trials and hpo best-params fits, fine-tunes, training-job packages and imported models (staged, not made current, while validation is required), serving rollouts (start, resume, advance) and the pipeline `deploy` step (parks the model as a challenger with a validation request).
#### INTERNAL
- Migration `a7d3e9c1b5f4`.

## INT21b seams (integration work)

### CHANGED
- Pipelines: the `python` step and `train` with mode `custom` run as training jobs (your code on your agents, with tracking run, logs, caps and audit); new optional params `project_id`, `environment_id`, `register_name`. The `validate` step with a `suite_id` runs the data-validation suite on the step's data source.
- Hyperparameter studies: external studies can launch each trial as a training job (launcher kind `training_job`); the code logs the objective on its tracking run, every step goes to the pruner, and the concurrent-job cap means "wait", not "fail".
- Fine-tuning: training runs as a training job on the chosen GPU agent; progress and the result come back through the job's log lines (`@@FT`).
- Evidence packs: five more parts (validation reports, independent validation, fairness of decisions, reason codes, backtests).
- Every evaluation cap is readable in the limits API.
- Wording: "evaluation caps" replaces "plan quota" in the MCP server instructions and docs strings.
### INTERNAL
- `pycaret_server/seams.py` installs the integration defaults once (never over an explicit `set_*`); dltrain exposes log/finish listener hooks.

## WAVE14 deploytargets (branch feat/studio-v2-deploytargets)

- `ADDED` **Deploy targets.** Connect Kubernetes (plain or KServe), AWS SageMaker, Azure ML, Google Vertex AI or Google Cloud Run; the platform applies a customer-built deployment-kit image, syncs status, moves traffic between at most two live revisions (canary / blue-green), and rolls back to a stored spec. Credentials are Fernet-sealed; server ambient credentials are off by default. Webhooks `deploy_target.deployed|failed|rolled_back`.
- `ADDED` **Gates.** Every deploy, revision, traffic increase and rollback calls `validation.require_validated` (emergency override supported); approvals (`target_model_not_approved`) apply when workspace approvals are on, rollbacks exempt.
- `ADDED` **Autoscaling and GPU pools.** Platform-applied autoscale settings per kind (capability matrix refused with `target_autoscale_unsupported`), GPU pools with used/free accounting, vLLM engine for deploy targets and serving runtimes (manifests, node selector, gateway provider via `GET /serving-runtimes/{id}/llm`, apply-to-target).
- `ADDED` **External deployments by model reference** (`model_ref`, platforms azure-ml and gcp-vertex) without a platform trial.
- `ADDED` **Edge export** `GET /runs/{run}/trials/{trial}/edge-export[/preview]`: dynamic int8 ONNX quantization, parity check (`edge_quantization_mismatch`), optional ORT format.
- `ADDED` **Caps** (evaluation) `max_deploy_targets` 1, `max_target_deployments` 2, `max_target_replicas` 2, `max_gpu_pool_gpus` 2. Settings `PYCARET_DEPLOY_TARGET_AMBIENT_CREDENTIALS`, `_RUN_INLINE`, `_SYNC_SECONDS`, `_SYNC_BATCH`, `PYCARET_DEPLOY_VLLM_IMAGE`.
- `DEPS` optional extras deploy-k8s, deploy-aws, deploy-azure, deploy-gcp (see report for licenses).
- `INTERNAL` Migration `b715b3d3e5b2` (down `n1b3d5f7a9c2`). Tick step `deploy_targets`.
- `DOCS` five pages en+es (deploy-targets, autoscaling-and-gpu-pools, llms-with-vllm, edge-export, self-hosting/deploy-targets); 52 error codes and 24 help entries en+es.
- `TESTS` `test_deploy_targets_api.py` (+ `_fake_target.py`), SDK and MCP tests, vitest for DeployTargets, EdgeExportCard, MonitorTab model-ref, ServingRuntimes.
## INT21c (integration work, branch feat/studio-v2-int21)

Merged here. The full release-note text of each branch is in its `task-<name>-report.md`:
- **genaiops follow-ups** (`1eff7893`): online evaluation panel and trace settings (web), MCP and SDK read access to online evaluation, docs en+es, an "Online evaluations today" usage item, a lock badge on restricted traces and an online marker on verdicts.
- **hpo follow-ups** (`2108a4b4`): editable search ranges, a compute-agent choice and "train the best when finished" (Tune dialog, Optimization form, Algorithms step), with docs en+es.
- **scale** (`461a44e7`): data at scale (partitioned Parquet, DuckDB recipes, Dask/Ray/Spark backends, scale sweep job); `scale` extra in the API image.
- **integrations** (`ad62f1ca`): S3/GCS/Azure buckets, Databricks (its own kind, next to Spark), Hugging Face, W&B and Comet import/export; caps for cloud connections and import bytes.
- **automlplus** (`4093e5e6`): resampling (oversample/SMOTE-style/undersample) inside CV folds, AutoML modes and caps (per run, and per workspace per day), AutoML forecast and AutoDoc routes.
- **repro** (`2c793ce6`): run fingerprints, reproduce, environment export, plus costs (prices, usage, budgets, idle, CSV); migration `f7d2b4a6c8e1`.

Seams:
- `ADDED` **Runs created through the tracking API record their provenance.** `POST /tracking/runs` and the MLflow-compatible `runs/create` accept a `repro` payload (record_run_repro). The SDK `start_run` sends it for top-level runs; turn it off with `log_repro=False` or `MLFLOW_ES_LOG_REPRO=0`.
- `ADDED` **Reproductions resolve the dataset version from data validation** (content hash, newest first, "held" versions last).
- `ADDED` **Notebook sessions and notebook servers check the cost budgets before they start** (`402 cost_budget_blocks_new_jobs`). Idle notebook servers are stopped by the scheduler job `system:notebook-idle-stop`, which runs every 15 minutes when `PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS` > 0.
- `ADDED` **HPO trials can run on a scale backend** (launcher `scale_backend`). Only functions listed in `PYCARET_HPO_SCALE_FUNCTIONS` may run; new codes `hpo_scale_function_not_allowed` and `hpo_scale_backend_unknown`.
- `ADDED` **Pipeline step `notebook`** runs a saved notebook through the notebooks job API, with parameters, version and agent. New code `pipeline_notebooks_unavailable`; orchestration docs en+es.
- `CHANGED` **AutoML "add as challenger" passes an owner's `emergency_override` to the validation gate.** Registration (`promote_trial`) and split challengers (`add_challenger`) were already gated.
- `CHANGED` **Serving runtimes of active dedicated deployments start when the server starts** (`process` launcher). The others still start on demand.
- `CHANGED` **Rollouts work with workspace approvals on, once the challenger is approved.** Before this they were refused, with `rollout_needs_approval_off`, which is now removed.
- `ADDED` **Every evaluation cap is readable.** `PlanLimitsRead` gains the scale and integration caps. The web `PlanLimits` type gains those, the AutoML caps and 7 older fields. A new "Cloud connections" usage meter is added, with help for it and for the two AutoML meters, en+es.
- `FIXED` **The `finetune_jobs` usage item can be built again.** Its key was missing from the `UsageItem` literal.
- `BUILD` **`uv.lock` regenerated** (integrations extras, confluent-kafka, moto). Licenses are in `deps-int21.md`.
- `TESTS` **`services/api/tests/test_int21c_seams.py`**, plus updates to `test_serving_api.py`, `test_tracking_fluent.py`, `test_tracking_client.py`, `Layout.test.tsx` (375px More sheet) and the migration chain tests.

## trackcompat (WAVE14: tracking protocol conformance and tracking extras)

### ADDED
- **Multipart artifact uploads** for clients that speak the MLflow REST protocol (`/api/2.0/mlflow-artifacts/mpu/{create,complete,abort}`): part addresses are signed by the server, parts are staged and joined through the same single-file path, so size caps and quotas are identical.
- **Metric alerts**: rules on a run metric (greater than, at least, less than, at most; N points in a row; scoped to a workspace, project or experiment) open one event per breach, notify email, Slack or webhook once, and resolve when the metric is back inside the limit. Logging never fails because of an alert. Migration `5dded72bcf6d`.
- **Dashboards**: saved per project, live panels (metric lines, scatter, bars, runs table, parallel coordinates, run files, text) over runs picked by id or by experiment, filter and order. Only runs the reader may see are shown. UI under Reports > Dashboards and alerts (en+es).
- **Tables and media in the run artifacts UI**: server-side search, filter, sort and paging for CSV, TSV, JSON lines and `{columns, data}` tables (with image thumbnails for media cells); audio playback beside images and HTML.
- **MLflow-format models are servable**: our own reader of the `MLmodel` file (no `mlflow` package) imports scikit-learn, XGBoost, LightGBM, CatBoost and ONNX models (also through a `python_function` entry) as model packages, from an uploaded zip/tar or from a run's files (`POST /tracking/runs/{id}/model-package`, button in the artifacts view). Custom Python models are refused with a clear code. `mlflow` requirement lines are dropped.
- Conformance harness (`handoff/testrig/conformance/`): a black-box script that drives the official 2.x and 3.x clients against our server inside a throwaway Docker image; never part of the product.
- SDK: dashboards, alert rules and events, `query_table`, `package_model`. MCP: `tracking_list_dashboards`, `tracking_list_alert_events` (read-only).
### DOCS
- New guide "Dashboards, alerts, tables and media" (en+es); protocol page updated for multipart uploads.
### INTERNAL
- Settings: `tracking_max_dashboards_per_project`, `tracking_max_dashboard_panels`, `tracking_max_alert_rules_per_workspace`, `tracking_max_table_preview_rows`, `tracking_max_table_preview_bytes`. No new dependencies.
- **NaN and infinite metric values are accepted** (stored; NaN as NULL, shown as `NaN` / `Infinity` / `-Infinity` text in the API; left out of charts and aggregates, with a note on line panels). The same migration `5dded72bcf6d` makes the metric value columns nullable.
- The runs importer now packages MLflow-format models whose files came along, so imported registry versions are servable (best effort; `servable` count in the job).

## dlauto (WAVE14, model breadth)

* ADDED custom model metrics (safe expression, or Python on an agent) usable in AutoML leaderboards, tuning/HPO and monitors.
* ADDED neural networks in AutoML (hidden when the deep extras are absent) and `Dockerfile.gpu-neural`.
* ADDED bring-your-own estimators (agent-trained), fine-tuned image classification/detection on agents with checked licences.
* ADDED bias mitigation (reweighing, threshold optimizer), own implementation, new `mitigated` trial kind.
* ADDED SDK (`model_metrics`, `custom_estimators`, `neural_networks`, `vision_finetuning`, `bias_mitigation`), MCP read tools, UI en+es, docs en+es.
* BUILD migration `d4a7c2e9b1f6` (down `n1b3d5f7a9c2`).

## govern2 (WAVE14)

- ADDED: aliases (`@champion`) in the web app, REST and SDK (`client.governance.aliases/set_alias/delete_alias`); every move is a registry event.
- ADDED: registry events as webhooks (`registry.version_created`, `version_imported`, `stage_changed`, `alias_moved`, `alias_removed`, `approval_requested`, `approval_decided`) from every route that writes the registry.
- ADDED: GitHub commit status for registry events through the Git integration (`registry-ci-links`; `PYCARET_GITHUB_API_URL`).
- ADDED: copy a model version between workspaces, and signed Ed25519 bundles between installations (export, inspect, import, trusted keys, "only validated at the source"); imports land in staging and open a validation request (`PYCARET_TRANSFER_MAX_BYTES`).
- ADDED: column-level lineage of model versions and recipes, column impact, cross-workspace lineage edges, OpenLineage JSON export and emit (own emitter).
- ADDED: catalog sync connectors for Unity Catalog and Microsoft Purview (REST, optional, one-way).
- ADDED: audit streams to syslog (RFC 5424), HTTP JSON / Splunk HEC and S3 Object Lock (`PYCARET_AUDIT_SINK_INTERVAL_SECONDS`, `_BATCH`, `_LAG_SECONDS`).
- ADDED: comments on registered models and deployments (`comments.project_id` is now nullable, `workspace_id` added).
- ADDED: SDK `client.governance`; MCP read tools `list_model_aliases`, `list_model_transfers`, `get_column_lineage`, `get_column_impact`, `get_cross_workspace_lineage`, `get_openlineage_events`, `list_registry_ci_links`, `list_catalog_connections`, `list_audit_sinks`, `list_model_comments`, `list_deployment_comments`.
- ADDED: evaluation caps `max_audit_sinks` 2, `max_catalog_connections` 2, `max_model_transfers_per_day` 10.
- DOCS: four guides en+es under guides/models (aliases-and-transfers, registry-events-and-ci, lineage-and-catalogs, audit-streams) and the MCP tool table.
- INTERNAL: migration `e7a1c3b5d9f4` (down `n1b3d5f7a9c2`).

## INT22 (integration work, branch feat/studio-v2-int22)

Merged (full text of each branch in its `task-<name>-report.md`): platform (RBAC matrix, 2FA/passkeys, SAML/SCIM, Helm, Terraform), k8sexec, devx, trackcompat, dlauto, featstore2, ragops, govern2, sitecontent, enterprise, ent-contract, ent-errors, ent-dryrun, ent-estimate, ent-rundiff, llmbase, leaderlock. Details and resolutions: `task-int22-report.md`.

Seams:
- `CHANGED` **Helm: one `gpu` block.** Platform's `gpuWorker` and dltrain's `gpuAgents` become `gpu.worker` (pool for the `gpu` queue) and `gpu.agents` (CUDA compute agents) with shared `gpu.nodeSelector` / `tolerations` / `affinity` / `runtimeClassName`. Terraform modules, chart tests and docs (en+es) follow. `BREAKING` for anyone who set `gpuWorker` / `gpuAgents` (never released).
- `CHANGED` **One scheduler leader mechanism**: `pycaret_server.leader` (Redis lease, else DB lease with epoch). pipedag's `scheduler_lock` is a facade over it; every APScheduler job is gated. `PYCARET_SCHEDULER_ENABLED=false` still pauses the scheduler in API pods; the scheduled-jobs reconcile job runs on every replica.
- `CHANGED` **Central RBAC covers every merged route** (tag rules + overrides for scoring/read-style POSTs). The annotator wall now runs inside `authz.prepare_request`, and labeling project access goes through `authz.enforce_membership` (custom roles and the 2FA policy apply).
- `CHANGED` **Artifact signatures**: streamed uploads (`put_file`) of serialized files are signed too; scale batch scoring and scale agent tasks verify model bytes before they leave the server; agents refuse a model package without a checksum.
- `CHANGED` **Image registry retention** also keeps digests referenced by tracking runs created in the protection window.
- `FIXED` **Usage page**: featstore2's three usage items were missing from the `UsageItem` literal (pydantic error on `/billing/usage`).
- `INTERNAL` Duplicate OpenAPI tag `integrations` merged into one entry; llmbase's empty merge migration dropped (linear chain).

## W1 entity-graph (branch feat/w1-entity-graph)
- `ADDED` **Entity registry** (`pycaret_server.entities.registry`): one row per kind (source, data version, feature view, training set, metric, project, experiment, recipe, run, trial, training job, optimization study, fine-tuning job, notebook, model, model version, model package, deployment, workflow and its runs, prompt and versions, LLM endpoint, LLM and RAG evaluation sets, RAG index, run board, run report, dashboard, saved query, scheduled report, pivot, agent and versions) with model, name columns, workspace/project scope, page URL and read permission. Kinds of packages not in the build (dashboard, query, report, pivot, agent) resolve lazily and are skipped when absent.
- `ADDED` **`entities.link(db, src, dst, relation, ...)`**: the one idempotent way other packages record a lineage edge (also `unlink`, `links_of`, `workspace_of`); coded errors; `strict=False` for best-effort callers.
- `ADDED` **Lineage for every kind**: edges derived from foreign keys and JSON references (data source to experiment, recipe, feature view, metric, workflow steps, model package, tuning, fine-tuning, RAG evaluation, queries, dashboards, reports, agents' deployment tools); every node gets its real name, group and page URL; stale references are marked; names in projects the caller cannot read are masked. `impact()` adds counts of dashboards, reports, agents, queries, notebooks, workflows, features.
- `ADDED` **Global search** `GET /workspaces/{ws}/search`: Postgres FTS + `pg_trgm` (extension, no Python dependency), `LIKE` on SQLite, authorization applied in the query (role permission per kind, private projects), per-user rate limit (`PYCARET_RATE_LIMIT_SEARCH`, `_WINDOW_SECONDS`).
- `ADDED` `GET /workspaces/{ws}/entities/kinds`, `/entities/{kind}/{id}`, `/entities/{kind}/{id}/lineage` (upstream, downstream, impact, stored links); `POST|DELETE /workspaces/{ws}/lineage/links` for links added by hand (audited).
- `ADDED` Cap (evaluation) `max_manual_links` 500 with usage row `manual_links` and `PlanLimitsRead` field.
- `ADDED` Web: lineage explorer (replaces the models > lineage graph; deep link `?node=kind:id`), `LineageSidePanel` / `LineageToggle` (mounted on model and workflow detail), `EntityPicker`, command palette entity groups and recents.
- `INTERNAL` Migration `b5fb209db1e8` (down `b3d5f7a9c1e2`): composite lineage indexes; on Postgres `pg_trgm` and trigram indexes (skipped when the role cannot create the extension). Tag `entity-graph` classified in `authz.TAG_RULES` (reads `workspace.read`, writes `analysis.write`).
- `DOCS` `guides/data/lineage-and-search` en+es; 6 error codes and 15 help entries en+es.
- `TESTS` `test_entity_graph.py`, `entityRecents.test.ts`, `lineageLayout.test.ts`, `CommandPalette.entities.test.tsx`; `automation.i18n.test.tsx` lineage case rewritten (the old graph it asserted was replaced).

## W1 nav-personas (branch feat/w1-nav-personas)
- `CHANGED` **Sidebar in seven groups**: Home, Data, Analyze, Build, AI, Ship, Automate (+ Settings). Group headings open/close and are remembered; the group of the current page is always open; collapsed rail shows one icon per group. Nothing removed: every former item is still in the nav.
- `ADDED` **Persona presets** (data engineer, data scientist, data analyst, ML engineer, AI/agent engineer; multi-select, first = primary): order and open the groups, pick the role home and the phone tabs. Never hide anything or change permissions. Asked on the first Home visit; editable in Account (`#persona`).
- `ADDED` **Role home** at `/workspaces/:wsId` per persona (`pages/home/{De,Ds,Da,Mle,Ae}Home.tsx`): tiles, problems-first lists, quick actions, "Needs your attention", "Continue where you left off" with pins, projects strip, "View as" for several presets. Projects list moved to `/workspaces/:wsId/projects` (old `?new=project` links forwarded).
- `ADDED` `GET|PUT|DELETE /auth/me/ui-state[/{key}]` (tag `ui-state`): allow-listed keys `ui.persona`, `ui.recents`, `ui.pins`, `ui.navGroups`, strict schemas, 16 KB cap; account routes (exempt in the RBAC matrix).
- `CHANGED` **AI area**: LLM gateway, Prompts, Traces and Fine-tuning left the Models tabs (`/llm-endpoints`, `/prompts`, `/traces`, `/finetune`); old `?tab=` URLs redirect.
- `CHANGED` **Settings keeps administration only** (grouped sub-nav). Knowledge, Metrics, Costs, Schedules, Templates and custom metrics/estimators are workspace pages; `/settings/<old>` (+ `#model-breadth`, `#scheduled-reports`, `/settings/semantic`) redirect.
- `ADDED` **Placeholder routes and nav items** for Inbox, Requests, Transformations, SQL, Explore, Dashboards, Semantic models, Subscriptions, Agents (`nav/areas.ts`): in-flight branches only swap the element.
- `FIXED` Dashboards collision / orphan route (U§4, DS-13): trackcompat boards are "Run charts" at `/workspaces/:wsId/runs/charts`, registered in the nav registry; BI owns `/dashboards`.
- `CHANGED` Renames en+es: Recipes, Workflows, Endpoints, Models, Statistical tests, Ask a question, Workers & compute, Run charts.
- `CHANGED` Mobile: Home + the primary persona's three groups; More sheet grouped like the sidebar.
- `INTERNAL` Migration `a916cc235fe8` (down `b3d5f7a9c1e2`): `user_ui_states`. Seams: `InboxBell` / `InboxPanel` mount via `import.meta.glob` when inbox-activity adds them. New i18n namespace `home`.
- `DOCS` `getting-started/menu-and-home` en+es; `getting-started/tour` updated; 8 help entries and 3 error codes en+es.
- `TESTS` `test_ui_state.py`; `nav/personas.test.ts`, `pages/home/WorkspaceHome.test.tsx`, `pages/AreaPlaceholder.test.tsx`; nav tests rewritten deliberately for the grouped IA (`Layout*.test.tsx`, `stableNav`, `resolve`, `CommandPalette`, `WorkspaceSettings`, `App.routing`).

## WAVE1 api-only-ui: surface finished backends (`feat/w1-api-only-ui`)

- `ADDED` **Run diff in the UI.** `Changes` tab on the run page and a "what changed" section in the pipeline results `Runs` tab: metric movement, dataset / features / hyperparameters / settings / seed, the heuristic order stated on screen, swap base and other (`GET /runs/{a}/diff/{b}`).
- `ADDED` **Pre-launch estimates.** Time and cost range card on the new-experiment page (`POST /runs/estimate`, priced with `costs/prices`); ceiling of GPU/CPU-hours and cost on the training job form (nodes x GPUs x time limit).
- `ADDED` **Deployment Test tab:** payload contract table, dry-run predict (`?dry_run=true`, nothing recorded), ignored columns, header mapping, and a plain message for `artifact_integrity_failed`.
- `ADDED` **Trace in prediction logs:** `trace_id`, `model_version_id`, `input_hash` in `GET /deployments/{id}/prediction-logs` and a Trace column in the recent-predictions card.
- `ADDED` **Models step toggles:** neural networks, custom metrics and own estimators on classification / regression pipelines (stored as `neural`, `custom_metrics`, `custom_estimators` on `model_selection`); needs-agent note.
- `ADDED` **Settings > Metrics:** own-estimator register / check / archive, metric expression preview.
- `FIXED` **Bias mitigation panel** read a response shape the server never sent (`disparity`, full `items`) and crashed once a model had an earlier mitigation. Rebuilt: column picker from the server candidates, cut points for number columns, positive class, goal, per-group before/after table, history opened by id, warnings in en+es.
- `ADDED` **Vision fine-tune wizard** (4 steps) replacing the bare form: model cards with licences and the weights-terms confirmation, archive upload, ranges from the server, GPU / agent / register / time limit, progress, metrics, cancel.
- `ADDED` **Data contract check** card on the dataset profile page (`POST /data-contracts/check`): editable contract, seed from the profile, violations in the UI language.
- `ADDED` **Node filter on training job logs** (per-node chips; the log already carried the node).
- `DOCS` `modeling/compare-runs`, `modeling/extra-models-and-metrics`, `training/vision-fine-tuning`, `monitoring/dry-run-and-contract`, `monitoring/data-contract-check` en+es; about 60 help entries and about 150 UI strings en+es.
- `INTERNAL` No migration (id `a1a9698c40de` reserved, unused). One backend line set: three audit fields on the prediction-logs response.
- `TESTS` vitest for RunDiffPanel, estimate cards, DryRunPanel, MitigationPanel, AlgorithmBreadthOptions, VisionFinetuneWizard, ContractCheckCard, NodeLogFilter, PredictionLogsCard trace; pytest `test_prediction_logs_trace.py`.

## analyst-dash: dashboard builder (feat/studio-v2-analyst-dash)

Migration c4e6a8b0d2f1 (down a8c2e4f6b1d3). See task-analyst-dash-report.md. API 59 tests and web 79 tests passed in Docker.

- ADDED Dashboards: versioned documents of kpi/table/bar/line/pie/text panels over approved metrics, saved query plans or (via seam) saved SQL queries; global date and category filters; read-only snapshot links; Reports > Dashboards pages en+es; docs en+es; evaluation cap 10 dashboards per workspace.

## w1 de-transforms (2026-12-13)

- ADDED: SQL models: SELECT statements that read each other (`[[model:]]`, `[[data:]]`, `[[table:]]`, `[[var:]]`), DAG with cycle check, view / table / incremental results kept as dataset versions, versions of the SQL, tests that gate the output, generated docs, run history, preview. Local DuckDB (SQLite fallback) or pushed down to one SQL connection.
- ADDED: incremental sync of database sources (cursor column, merge on key, per-source mode, `refresh?full=true`).
- ADDED: backfill by hour/day/week/month partitions with concurrency cap and retries, for model selections and DAG pipelines.
- ADDED: stored data contracts per dataset with row bounds, volume change and freshness SLA; checked after refresh and model runs, on a schedule and on demand; one alert per breach and one on recovery (webhooks `data_contract.breached|recovered`, email, activity seam); freshness badge on datasets.
- ADDED: pipeline steps `sql_model`, `sync_source`, `export`, `wait_for`, `for_each` (module `pipedag/steps_data.py`); webhook `transform.run_failed`.
- ADDED: web page SQL models (editor, DAG, runs, contracts, docs), contract and sync cards on the dataset page, backfill dialog on pipelines.
- ADDED: evaluation caps `max_transform_models` 10, `max_transform_runs_per_day` 50, `max_backfill_partitions` 31, `max_data_contracts` 10 (Usage rows added).
- DOCS: api/sql-models, api/data-contracts, api/incremental-sync en+es.
- INTERNAL: migration `9407b9c5d9e8` (down `b3d5f7a9c1e2`); settings `PYCARET_TRANSFORMS_ENABLED`, `PYCARET_TRANSFORM_*`.

## agentcore (branch feat/studio-v2-agentcore)

- `ADDED` **AI agents (agent runtime, first slice).** `pycaret_server/agent_runtime/`: versioned immutable agent specs (instructions, tools, limits, approval rules, deny patterns, optional output schema), a tool registry with JSON schemas and risk classes (`read` / `write` / `destructive`), a deterministic policy before every call, and a durable step loop (one committed row per step, lease + compare-and-set claim, step / tool-call / write-call / token / wall-clock caps, deterministic idempotency key per call, a write never repeated after a crash: `agent_tool_outcome_unknown`). The model only returns one JSON decision per step through the workspace LLM provider (`LLMRouter`); tools call the platform's REST routes in-process as the run's initiator (5-minute token), so authorization is the REST authorization.
- `ADDED` **Human approval of agent actions.** Write calls wait for an approver unless the spec says `auto`; destructive calls always wait (or are refused). Approvers = model approvers (admins + designated), never on their own run unless nobody else could; idempotent decisions; a rejection is shown to the model. Webhook event `agent.approval_requested`.
- `ADDED` **Routes** `/workspaces/{ws}/agents` (+ versions, runs), `/agent-runs` (+ steps with `after_seq`, trace, cancel), `/agent-approvals` (+ decision), `/agent-catalog`; OpenAPI tag `agent-runtime`; RBAC map `agent_runtime/permissions.py`; demo accounts read only.
- `ADDED` **`GET /deployments/{slug}/tool-manifest`**: a deployed model as one JSON-schema tool (input schema from its columns, output schema, risk, how to invoke); `read` or `predict` key. Agents use it as `deployment:<slug>` tools.
- `ADDED` **Agent runs are traces.** `agent` root span, `llm` and `tool` child spans; finished runs are written to GenAI traces (source `agent`, session = run id) when LLM tracing is on; `tracing.register_trace_sink` seam.
- `ADDED` **Models > Agents tab** (list, create, run with a task, steps, cancel, approval inbox) with (?) help tips, en+es; docs page `api/ai-agents` en+es.
- `ADDED` **Evaluation caps** `max_agents` 5, `max_agent_runs_per_day` 50, `max_agent_steps` 12 (`PlanLimits`, `PlanLimitsRead`, web type); plan-limit keys `ai_agents`, `agent_runs_per_day`.
- `ADDED` **Settings** `PYCARET_AGENTRT_WORKERS` (2), `PYCARET_AGENTRT_TOOL_OUTPUT_CHARS` (8000), `PYCARET_AGENTRT_MAX_STEPS` (50), `PYCARET_AGENTRT_MAX_TIMEOUT_SECONDS` (1800).
- `ADDED` **Migration `d3a7c1e5b9f2`** (down `a8c2e4f6b1d3`): `agentrt_agents`, `agentrt_versions`, `agentrt_runs`, `agentrt_steps`, `agentrt_approvals`. Worker job kind `agent_run`.
- `ADDED` 32 coded errors `agent_*` with en+es strings (14 stored-only codes registered in `tests/_error_codes.py` EXTRA; `AgentError` added to the scanned helpers).
- `TESTS` `services/api/tests/test_agent_runtime.py`, `apps/web/src/components/agentrt/AgentsPanel.test.tsx`.

## agents-ship (wave 1, branch feat/w1-agents-ship)

Builds on agentcore (merged into the branch). Migration `0d0593f1f307` (merges the int22 head `b3d5f7a9c1e2` and agentcore `d3a7c1e5b9f2`).

### ADDED
- **Agents page** (`/workspaces/{ws}/agents`, `/agents/{id}`): builder (form and JSON: model backend workspace provider or LLM endpoint alias, instructions with a prompt-registry picker, tools by family with risk classes and per-tool approval, limits, memory, RAG, guardrails, per-run budget, run-as), versions with diff, playground with a step trace, runs, approvals, triggers, publishing, memory, evaluations, identity and budget. en+es, help tips.
- **Typed tool families**: `rag:<pipeline>`, `ask_data:<data source>` (governed question: metrics and row security), `saved_query:<id>` (analyst saved queries when installed), `agent:<name>` (multi-agent call, depth cap `PYCARET_AGENTRT_MAX_DEPTH`), plus `remember` / `recall`. `GET /agent-catalog` lists what the workspace has for each family.
- **Model backend through the gateway**: `model: {backend: "endpoint", alias}` runs decisions through an LLM endpoint alias (budget, rate limits, guardrails, usage rows).
- **Triggers**: schedule (scheduler job kind `agent_trigger`), inbound webhook (`POST /api/v1/agent-hooks/{id}`, secret shown once), platform event (rides on `webhooks.fire_event` until the activity bus), and a pipeline `agent` step (`pipedag/steps.py`).
- **Publishing**: alias pinned to a version; OpenAI-compatible `POST /llm/v1/agents/{alias}/chat/completions` (and `model="agent:<alias>"` on the gateway), workspace route `POST /workspaces/{ws}/agent-chat/{alias}`, hosted chat page `/a/<token>` and embeddable iframe (anonymous: every non-read tool waits for an approver; origins, daily cap, IP rate limit), MCP tools `list_published_agents` / `ask_agent`. New API key scope `agent`.
- **Regression gate**: moving an alias needs a passing evaluation of the new version on the gate task set, at or above the threshold, and no lower than the current version (`409 agent_gate_failed`).
- **Memory**: conversation threads (last messages in the prompt, 200 kept) and long-term memory per agent with retention and a lexical (BM25) recall; no vector dependency.
- **Evaluations**: task sets (expected answer, LLM-eval checks, judge rubric, required / forbidden tools, max steps); one run per task; writes simulated, never executed; score and pass/fail.
- **Agent identity** (optional; default stays "as the initiator"): service user + role + workspace-bound key with chosen scopes, admins only; not counted as a seat.
- **Budgets and costs**: per-run `budget.max_cost_usd`, monthly budget per agent (`agent_budget_exceeded`), `GET /workspaces/{ws}/agent-costs` and an AI agents section on the Costs page.
- **Webhook events** `agent.run_finished`, `agent.approval_requested`, `agent.published`; activity events through the `inbox-activity` seam.
- **Evaluation caps**: `max_agent_triggers` 5, `max_agent_publications` 3, `max_agent_memory_items` 500, `max_agent_eval_cases` 20; usage rows for AI agents, runs today, triggers, publications and memory items.
- SDK `client.agents`; docs `api/agent-publishing`, `api/agent-operations` (en+es).

### CHANGED
- `authz`: tag rules for `agent-runtime` / `agent-hooks` / `agent-gateway`; decisions `approval.decide`, publishing `deployment.manage`, triggers `schedule.manage`, identity `apikey.manage`, agent chat `llm.use`.
- `test_leader_lock.test_migration_chain` checks the single head with Alembic's script graph (tuple `down_revision` merges).

### TESTS
- `services/api/tests/test_agents_ship.py`, `packages/sdk-python/tests/test_agents.py`, `packages/mcp-server/tests/test_agent_tools.py`, web vitest for the Agents page, public chat, costs and usage.

## w1-inbox-activity (persona wave 1)

- ADDED: in-app notifications. Bell (`InboxBell`) and Inbox page (`/workspaces/{ws}/inbox`) with read/unread, kind filter, per-kind switches for the bell and for email, and email digest (never, one per event, one a day) through the existing mailer (`notifications.send_inbox_email`).
- ADDED: activity feed per workspace, project and entity (`ActivityTimeline`), filtered to the projects the caller can read. Events come from every webhook event through ONE hook in `webhooks.fire_event`, plus comment mentions (`api/comments.py`).
- ADDED: `pycaret_server.activity.emit(...)`, a stable never-raising signature for other packages (try-import seam documented in the module).
- ADDED: one approvals list `GET /workspaces/{ws}/approvals-inbox` (model go-live, challenger promotion, pipeline approval step, independent validation, registry promotion, ownership transfer, LLM suggestions, agent tool calls through a seam, plus `register_provider` for later packages). Decisions go through each kind's own route. (`GET /workspaces/{ws}/approvals` was already the registry workflow, so the new route has its own name.)
- ADDED: follow / unfollow any entity (owners follow by default; levels all, failures, mute), `WatchButton`.
- ADDED: routes from the inbox to chat and paging (`/workspaces/{ws}/inbox-routes`), and the action destination kinds `teams` (incoming webhook / Workflows adaptive card) and `pagerduty` (Events API v2, dedup key per item). Plain HTTPS through the egress guard, no SDK.
- ADDED: evaluation caps `max_activity_retention_days` 30, `max_activity_events` 20000, `max_inbox_routes` 3, `max_watches` 500 (PlanLimits, PlanLimitsRead, three Usage rows); scheduler jobs for retention and daily digests.
- ADDED: errors (en+es), HelpTips (`help/inbox`), namespace `inbox` en+es, OpenAPI tags `inbox`, `activity`, `approvals-inbox`, RBAC rules (`/me/*` exempt, routes need `connection.manage`).
- DOCS: guide "Inbox, approvals and activity" (en+es).
- BUILD: migration `b25549feb311` (down `b3d5f7a9c1e2`): `activity_events`, `inbox_items`, `activity_watches`, `inbox_preferences`, `inbox_routes`.
- INTERNAL: no new dependencies. Shell edits: one `<Route>` in `App.tsx`, one route entry and one `start` sub-item in `nav/routes.ts`; the bell is NOT mounted (nav-personas mounts `<InboxBell/>`).

## bi-semantic (branch `feat/studio-v2-bi-semantic`)
- `ADDED` **Semantic models**: tables over data sources, relationships (many-to-one, one-to-one, one active path per pair, cycle and ambiguity checks), measures (aggregate, governed metric, formula) and hierarchies, from one strict JSON spec. No filter-context language.
- `ADDED` **Time helpers** in formulas: `prev_period`, `yoy`, `ytd`, `qtd`, `mtd`, `rolling`, `rolling_avg`, `growth`, `yoy_growth` (also on governed metrics and distinct counts). Whole-period date filters apply after the calculation.
- `ADDED` **Fan-out and duplicate-key guards**: a grouping that would repeat a measure's numbers is refused (`semantic_fanout_refused`), as is a repeated key on the one side (`semantic_key_not_unique`). Measures of different tables never multiply each other.
- `ADDED` Routes under `/api/v1/workspaces/{id}/semantic-models` (list, create, validate, read, PUT new version, archive, `query`, `import-metrics`) and `GET /api/v1/semantic-models/schema`; tag `semantic-models`; migration `d5b7c9e1a3f0` (down_revision `a8c2e4f6b1d3`, integrator re-chains).
- `ADDED` Evaluation caps `max_semantic_models` (5) and `max_semantic_join_rows` (5,000,000) in `PlanLimits` / `PlanLimitsRead`, a "Semantic models" usage meter; settings `PYCARET_SEMANTIC_TIME_LIMIT_SECONDS`, `PYCARET_SEMANTIC_MAX_JOIN_ROWS`.
- `ADDED` Web: Settings > Semantic models (editor + preview), help tips, en+es; docs `guides/data/semantic-models` en+es; 21 new error codes en+es.

## analyst-sql (ANALYST): SQL editor (`feat/studio-v2-analyst-sql`)
- ADDED: read-only SQL editor and visual query builder over connections and uploaded files, schema explorer, typed bound parameters, saved queries with versions, CSV download; routes under `/workspaces/{id}/queries`; `run_saved_query()` seam for dashboards and reports.
- ADDED: migration `e7b3d9f1a5c8` (saved queries), caps `max_saved_queries` / `max_query_rows` on evaluation accounts, demo accounts cannot save.
- DOCS: guide "SQL editor" (en+es).


## Wave ANALYST: pivot tables and exploration (`feat/studio-v2-analyst-pivot`)
- `ADDED` **Explore data** page (Data > Explore): pivot tables with date buckets, top N with Other, totals and subtotals, percent of row/column/total; segment comparison, cohorts and funnels; ratios and approved metrics as measures; CSV export; saved explorations. Routes under `/workspaces/{ws}/datasets/{id}/pivot` and `/workspaces/{ws}/pivots`; new tag `pivot`, codes `pivot_*` en+es.
- `ADDED` **Evaluation caps** `max_pivot_cells` (20 000), `max_saved_pivots` (50), `max_pivot_rows` (200 000); env `PYCARET_PIVOT_MAX_CELLS_CEILING`. Migration `c4e6a8b0d2f5` (down `a8c2e4f6b1d3`).
- `DOCS` Pivot tables and exploration (en+es). `TESTS` `test_pivot_engine.py`, `test_pivot_api.py`, vitest for Explore.

## agentcore (branch feat/studio-v2-agentcore)

- `ADDED` **AI agents (agent runtime, first slice).** `pycaret_server/agent_runtime/`: versioned immutable agent specs (instructions, tools, limits, approval rules, deny patterns, optional output schema), a tool registry with JSON schemas and risk classes (`read` / `write` / `destructive`), a deterministic policy before every call, and a durable step loop (one committed row per step, lease + compare-and-set claim, step / tool-call / write-call / token / wall-clock caps, deterministic idempotency key per call, a write never repeated after a crash: `agent_tool_outcome_unknown`). The model only returns one JSON decision per step through the workspace LLM provider (`LLMRouter`); tools call the platform's REST routes in-process as the run's initiator (5-minute token), so authorization is the REST authorization.
- `ADDED` **Human approval of agent actions.** Write calls wait for an approver unless the spec says `auto`; destructive calls always wait (or are refused). Approvers = model approvers (admins + designated), never on their own run unless nobody else could; idempotent decisions; a rejection is shown to the model. Webhook event `agent.approval_requested`.
- `ADDED` **Routes** `/workspaces/{ws}/agents` (+ versions, runs), `/agent-runs` (+ steps with `after_seq`, trace, cancel), `/agent-approvals` (+ decision), `/agent-catalog`; OpenAPI tag `agent-runtime`; RBAC map `agent_runtime/permissions.py`; demo accounts read only.
- `ADDED` **`GET /deployments/{slug}/tool-manifest`**: a deployed model as one JSON-schema tool (input schema from its columns, output schema, risk, how to invoke); `read` or `predict` key. Agents use it as `deployment:<slug>` tools.
- `ADDED` **Agent runs are traces.** `agent` root span, `llm` and `tool` child spans; finished runs are written to GenAI traces (source `agent`, session = run id) when LLM tracing is on; `tracing.register_trace_sink` seam.
- `ADDED` **Models > Agents tab** (list, create, run with a task, steps, cancel, approval inbox) with (?) help tips, en+es; docs page `api/ai-agents` en+es.
- `ADDED` **Evaluation caps** `max_agents` 5, `max_agent_runs_per_day` 50, `max_agent_steps` 12 (`PlanLimits`, `PlanLimitsRead`, web type); plan-limit keys `ai_agents`, `agent_runs_per_day`.
- `ADDED` **Settings** `PYCARET_AGENTRT_WORKERS` (2), `PYCARET_AGENTRT_TOOL_OUTPUT_CHARS` (8000), `PYCARET_AGENTRT_MAX_STEPS` (50), `PYCARET_AGENTRT_MAX_TIMEOUT_SECONDS` (1800).
- `ADDED` **Migration `d3a7c1e5b9f2`** (down `a8c2e4f6b1d3`): `agentrt_agents`, `agentrt_versions`, `agentrt_runs`, `agentrt_steps`, `agentrt_approvals`. Worker job kind `agent_run`.
- `ADDED` 32 coded errors `agent_*` with en+es strings (14 stored-only codes registered in `tests/_error_codes.py` EXTRA; `AgentError` added to the scanned helpers).
- `TESTS` `services/api/tests/test_agent_runtime.py`, `apps/web/src/components/agentrt/AgentsPanel.test.tsx`.

## requests-materialize (WAVE 1, personas): DA to DS requests and query / pivot to dataset (`feat/w1-requests-materialize`)

- ADDED: requests to data science. A question with its context (saved query, pivot, dashboard, dataset or free question), target metric, priority, due date and assignee; status flow `open` -> `accepted` -> `in_progress` -> `delivered` (also `declined` with a reason, `cancelled` by the requester, reopen). Routes `/workspaces/{ws}/requests` (list, ask, read, edit, accept, start, decline, deliver, cancel, reopen, assign, links, comments, brief) and `POST /llm/workspaces/{ws}/requests/{id}/brief-draft`.
- ADDED: accepting a request opens a draft project (assignee owns it, requester reads it), materialises the question's query or pivot as a dataset and writes a brief (template, or an advisory draft from the workspace's own LLM that a person edits and saves). A failing dataset never blocks the acceptance. Deliver needs a verified link (run, experiment, registered model, deployment, dashboard, project, dataset, query, pivot) or a note.
- ADDED: materialise a saved query or pivot as an immutable versioned dataset (`POST /queries/saved/{id}/materialize`, `POST /pivots/{id}/materialize`, `/materializations`): once or hourly / daily / weekly (scheduled-job kind `materialize`), unchanged data writes no version, a breaking column change on a scheduled run is held, versions linked to their parent (reuses `dataval.versions`). Pivot results are flattened to a table.
- ADDED: lineage through the `entities.link` seam (try-import, falls back to `lineage` rows): `query|pivot --materialized_as--> dataset_version`, `data_source --derived_into--> dataset_version`, `query|pivot|dashboard|data_source --asked_in--> data_request`, `data_request --answered_by--> item`, `data_request --opened_as--> project`. Registers the `data_request` kind in the entity registry when it exists.
- ADDED: inbox events through the `activity.emit` try-import seam (`request.created|accepted|started|declined|delivered|cancelled|reopened|assigned|commented`, `materialization.failed`); no-op until inbox-activity is on the branch.
- ADDED: row security respected. Materialisation runs as the recipe's owner (an editor-level role is never row-restricted; a read-only role cannot own one; the run stops with a coded error if the owner loses write access, another member can take it over). The new dataset gets copies of the source dataset's row-security policies, and nothing is written if the result lacks a policy's column.
- ADDED: SDK `client.requests` (create, list, get, comment, accept, start, decline, assign, link, unlink, deliver, save_brief, draft_brief, cancel, reopen) and `client.queries` (list, get, run, frame, materialize, materialize_pivot, materializations, run_materialization, schedule, versions, delete_materialization).
- ADDED: web Requests page (`/workspaces/:ws/requests`, nav entry under Data), "Ask data science" buttons on the Ask panel, the SQL editor (saved query) and Explore (saved pivot or dataset), "Keep as dataset" on saved queries and saved pivots; en+es strings, "(?)" help tips on every field.
- ADDED: evaluation caps `max_open_requests` 20, `max_materializations` 10, `max_materialize_rows` 50000 (PlanLimits, PlanLimitsRead, Usage rows `open_requests` / `materializations`, usage page labels and help).
- CHANGED: `queries.run_saved_query` / `execute` accept `request=None` (no rate limit for scheduled runs); `UsageItem` key union now also lists `saved_queries` (it was missing on the web side).
- CHANGED: RBAC: tags `requests` (analysis.write) and `materialize` (data.write); overrides: triage routes `experiment.write`, comments `comment.write`, brief draft `llm.use`, materialisation schedule `schedule.manage`. Demo accounts cannot materialise.
- DOCS: guide "Requests to data science" (en+es).
- INTERNAL: migration `e56a92c1cb12` merges the four heads present after the analyst-sql, analyst-pivot and bi-rls merges (`b3d5f7a9c1e2`, `c4e6a8b0d2f5`, `c4e8a2d6f0b7`, `e7b3d9f1a5c8`) and creates `data_requests`, `data_request_events`, `materializations`. Tables live in `pycaret_server/requests/models.py`.

## w2 catalog (2026-12-14, branch feat/w2-catalog)

Migration `7141635a6d88` (down `18ee2bef8677`, the head of int22 when merged). Own tables in `catalog/models.py`.

- ADDED: trusted-data catalog on top of the existing datasets, data contracts, validation suites and entity graph: owner and steward, tags, description (stored in `data_sources.description`), certification (`certified` / `deprecated` with a note and a replacement) with a gate (description plus owner or steward; only an admin, the owner or the steward may certify), column notes, glossary terms.
- ADDED: column index (`catalog_columns`, one row per column of the newest active version, written in the same transaction as the dataset version, rebuilt lazily for older datasets) and two entity kinds, `catalog_column` and `glossary_term`; the command palette and `GET /workspaces/{id}/search` now find columns and terms. Closes DE-17 and DA-26.
- ADDED: catalog search `GET /workspaces/{id}/catalog/search` (entity-graph search regrouped by dataset, with what matched) and list `GET /workspaces/{id}/catalog` with facets (certification, sensitivity, freshness, tag, owner, steward, glossary term) and counts.
- ADDED: sensitivity classes (`public`, `internal`, `confidential`, `pii`, `phi`, `financial`, `credential`) with rule suggestions (English and Spanish names, stored sample values, Luhn-checked card numbers) and an optional advisory LLM suggestion (column names and types only); nothing is applied until accepted.
- ADDED: trust score 0-100 explained part by part (freshness and contract from `contracts`, descriptions, ownership, validation suites from `dataval`), usage (views per person per day, consumers from the entity graph), lineage panel (the existing `LineageSidePanel`).
- ADDED: glossary terms linked to columns, datasets and metrics as ordinary entity-graph edges (`glossary_term --defines-->`), so they appear in lineage too.
- ADDED: Purview sync publishes dataset descriptions, a one-line summary and labels (tags, certification, sensitivity) for datasets with catalog notes. Unity Catalog carries models only, so it gets no dataset tags.
- ADDED: web page Data catalog (`/workspaces/{ws}/catalog`, datasets and glossary tabs), catalog card on the dataset page, certification badge in the datasets list; en+es, "(?)" tips, coded errors en+es.
- ADDED: evaluation caps `max_glossary_terms` 100 and `max_catalog_llm_per_day` 20 with usage rows.
- DOCS: api/data-catalog en+es.
- TESTS: `services/api/tests/test_catalog.py`, `apps/web/src/components/catalog/catalog.test.tsx`, `catalog.i18n.test.ts`.
## rag-connectors (WAVE 2, personas): document sources, retrieval upgrades, cheaper gateway (`feat/w2-rag-connectors`)

- ADDED: RAG document sources (`ragops/sources.py`, tag `rag-sources`): object-storage prefixes (S3, GCS, Azure Blob through the existing `object_backends` and a workspace connection), web crawl (robots.txt incl. crawl-delay, 5xx = stay out, noindex / nofollow, same-host only, page and depth caps, egress guard public-only), sitemaps (lastmod change tokens, DOCTYPE refused) and a generic REST connector (bearer / header / basic from a workspace secret, link or cursor paging, dotted paths, plain or HTML text). Google Drive, SharePoint (Graph), Confluence and Notion have no permissively licensed client worth shipping, so they are REST presets returned by `GET /workspaces/{ws}/ragops/source-kinds` (documented limits: Drive / SharePoint libraries return metadata, export files to a bucket).
- ADDED: incremental sync. Per-document change token + content hash (`ragops_source_items`), unchanged documents are not fetched or re-cut, changed ones are replaced and only changed passages are embedded (vector reuse by text hash, also on pipeline rebuild), removals only after a complete listing, per-item failures isolated, history in `ragops_source_runs`. Sync runs on a worker thread (`POST /ragops/sources/{id}/sync` returns 202) and on a 5-minute scheduler tick (`system:rag-sources`, a few sources per tick, stale runs repaired).
- ADDED: HTML documents (sandboxed parse child, stdlib only), chunking strategies `recursive` and `semantic`, document metadata and `filters` on query / ask, reranking (`lexical`, `mmr`, `endpoint` through the gateway, optional `cross_encoder` with lexical fallback), advisory query rewriting (`POST /ragops/pipelines/{id}/rewrite-query`).
- ADDED: knowledge base mirrors into the default `knowledge` pipeline (on upload / delete, `POST /workspaces/{ws}/ragops/knowledge-pipeline` backfill, migration creates the empty pipeline for workspaces with knowledge documents). The Knowledge page keeps answering with its own retrieval (not yet switched over).
- ADDED: gateway answer cache per endpoint (`llm_endpoints/optimizer.py`, tag `llm-optimizer`): exact and semantic (hashed word vectors, same instructions and options required), opt-in, scope endpoint or user, TTL, entry caps, never for streams / tools / hot temperature / requests with PII, hash-only keys; headers `x-mlflow-cache`. Cheap-first routing with escalation on error / empty / refusal (cheap attempt billed to the call), `x-mlflow-routed`. Cost dashboard `GET /workspaces/{ws}/llm/costs` and a Costs view in the LLMs tab; `llm_usage` gains `cache_hit`, `routed`, `saved_micro`.
- ADDED: web: Sources tab with dialog, preview, sync, history; rerank / filters / query suggestion in Try it; rerank policy in the pipeline dialog; Cache and Routing cards in the endpoint detail; Costs view; Knowledge page note; en+es, (?) help tips on every field.
- ADDED: evaluation caps `max_rag_sources` 5, `max_rag_source_items` 100, `max_gateway_cache_entries` 500 (PlanLimits, PlanLimitsRead, web type, Usage rows `rag_sources` / `gateway_cache_entries`); settings `PYCARET_RAG_SOURCE_*`, `PYCARET_GATEWAY_CACHE_*`.
- ADDED: 22 coded errors `ragops_source_*` / `llm_cache_*` / `llm_route_*` en+es; RBAC tags `rag-sources` (experiment.write) and `llm-optimizer` (llm.manage); docs pages `api/rag-sources`, `api/gateway-cache-routing` en+es.
- CHANGED: the `knowledge` pipeline counts against the pipeline cap. Existing configs get `retrieval.rerank` defaults on the next save.
- INTERNAL: migration `c56ac0cde771` (down `e56a92c1cb12`): tables in `ragops/sources_models.py` and `llm_endpoints/optimizer_models.py`; no new dependencies (cross-encoder is an optional Apache-2.0 extra loaded lazily, not added to pyproject).
- TESTS: `test_ragops_sources.py`, `test_llm_optimizer.py`, `OptimizerPanel.test.tsx`, `SourcesCard.test.tsx`.

## genai-compat (WAVE 2, personas): code-first agent engineers (`feat/w2-genai-compat`)

- ADDED: MLflow-protocol traces. `/api/3.0/mlflow/traces` (start, get, search, tags, assessments, delete-traces) and the legacy `/api/2.0/mlflow/traces` (start, end, info, search, tags, delete). Filter language: `trace.name|status|timestamp_ms|execution_time_ms`, `tags.*`, `metadata.*`, `span.name|type`, `feedback.*`, `expectation.*`; order, paging, max 5000 rows scanned per search.
- ADDED: trace data as `traces.json` through the artifact service (`<exp>/traces/<trace id>/artifacts/traces.json`): uploads become ordinary GenAI spans (masking, cost, retention, daily cap, judges, explorer); downloads are rebuilt from the stored spans.
- ADDED: prompt registry through the registered-model routes (prompt tag `mlflow.prompt.is_prompt`): create, get, update, delete, search, versions (text and chat, model config tag), aliases, tags, version search; same rows as the GenAI prompt registry. Differences: lowercase names, identical text returns the latest version, no rename, no stages.
- ADDED: OTLP at the usual paths: `POST /v1/traces` (JSON or protobuf, gzip; header `x-mlflow-experiment-id` places traces in an experiment), `/v1/metrics` and `/v1/logs` accepted and dropped.
- CHANGED: span ingest reads MLflow span attributes (`mlflow.spanType|spanInputs|spanOutputs|llm.model|chat.tokenUsage`), OpenLLMetry `traceloop.*`, `gen_ai.conversation.id`, `gen_ai.tool.call.*`, `gen_ai.operation.name` `invoke_workflow|retrieval`.
- ADDED: SDK `mlflow_es.instrument`: `LangChainCallback` (LangGraph / LangChain), `AgentsTraceProcessor` (OpenAI Agents SDK), `LlamaIndexCallback`, `otlp_env`; no framework dependency, never raises into user code.
- ADDED: red team: `GET /ragops/red-team/attacks`, `POST /workspaces/{ws}/ragops/red-team-runs` (run kind `redteam`): 21 attacks in 4 categories, deterministic detectors, per-attack report, pass/fail gate (`fail_threshold`), custom attacks, budget; SDK `client.agent_eval.red_team`.
- ADDED: tables `genai_compat_traces`, `genai_compat_assessments`, `genai_compat_tags`; migration `6e7e7e2b9ea5` (down `e56a92c1cb12`). No new settings, no new dependencies (the `mlflow` client exists only in the throwaway conformance image).
- CHANGED: key scopes, RBAC (tag `genai-compat`, `traces/search` is a read), upload gate and demo restrictions cover `/api/3.0/mlflow/` and `/v1/`.
- DOCS: `api/mlflow-protocol`, `api/llm-tracing` (framework handlers), `api/agent-evaluation` (red team), en+es. Coded errors `genai_compat_*`, `genai_trace_daily_cap`, `ragops_redteam_invalid` en+es.
- TESTS: `services/api/tests/test_genai_compat.py`, `test_redteam.py`, SDK `test_genai.py` / `test_ragops.py` additions, conformance checks `genai.traces_manage|prompts_manage|otlp` (harness fixes: macOS tar copy, mounted script).
## ops-fleet (wave 2, branch feat/w2-ops-fleet)

Migration `033c7586aaf7` (down `e56a92c1cb12`): `fleet_actions`, `fleet_runbooks`, `fleet_runtime_autoscale`.

### ADDED
- **Fleet tab** on Deployments (`GET /workspaces/{ws}/fleet`): every endpoint with health, p95 and SLO target, 30-day error budget with 1 h / 6 h burn rate (one grouped SQL query for the whole fleet), drift, open alerts, cost, owner, runtime and replicas. Sort, filter, page; summary tiles.
- **Batch actions with approval** (`POST /workspaces/{ws}/fleet/actions`): roll back, scale, pause, resume over many deployments / runtimes; `dry_run` plan; rollback, pause and any batch over one target wait for another approver (shown in the approvals inbox as `fleet_action`); each target runs alone; audit rows. Rollback calls the deployment rollback function (validation gate included).
- **Platform autoscaler** (`ops_fleet/autoscale.py`, serving tick step): scale to zero after idle, wake on request, request-rate and latency targets for runtimes on a compute pool. Operator opt-in `PYCARET_FLEET_AUTOSCALER_ENABLED`, per-runtime switch; a controlled runtime is deployed without HPA / KEDA objects. CPU targets stay with the cluster HPA.
- **K8s pod logs REST** (`GET /workspaces/{ws}/fleet/pods`, `.../pods/{pod}/logs`) for runtimes, pool nodes and notebook servers on a pool, admin only, restricted to pods carrying the workspace label, secrets masked; UI under Settings, Serving runtimes, "Scaling and logs".
- **On-call runbooks** (`/workspaces/{ws}/runbooks`): match `slo_breach`, `monitor:<metric>`, `monitor:*`, `*`; they ride in the `deployment.slo_breached` and `monitor.alert` webhook payloads (`runbooks`) and show in the fleet row.
- **"On breach run workflow X"**: pipedag trigger kinds `monitor_alert` (optionally one rule) and `slo_breach`, fired through the existing `fire()` (debounce, daily run quota); per-endpoint card in the fleet row; the pipelines Triggers panel offers the new kinds.
- **Text and embedding drift view** (`GET /deployments/{id}/embedding-drift`): series from the monitor windows, watch / alarm guides; shown in the fleet row and on the Health tab.
- Cost per endpoint (30 days) comes from the existing `cost_usage` rows.
- **Evaluation caps**: `max_fleet_actions_per_day` 20, `max_fleet_action_targets` 10, `max_runbooks` 25, `max_breach_workflows` 5, `max_autoscale_policies` 3 (PlanLimits, PlanLimitsRead, four Usage rows).
- DOCS: guides/deployments/fleet-operations en+es. Help tips (21) and `errors.json` codes en+es.

### CHANGED
- `serving_ops/manifests.kubernetes(..., controller=)` and `compute/manifests.serving_runtime(..., controller=)`; serving pods now carry the workspace / pool labels; `KubeClient.pod_log` takes `container` and `previous`; `MemoryKube.logs` for tests.
- `serving_runtime` payload carries `compute_pool_id`; the gateway tells the autoscaler when a request finds no pod.
- Pipedag trigger kinds `monitor_alert`, `slo_breach` (column stays 16 chars).

### TESTS
- `services/api/tests/test_ops_fleet.py`, `apps/web/src/components/fleet/fleet.test.tsx`, `TriggersPanel.test.tsx` (new kinds).
## WAVE1 pred-to-data: predictions and model health as data (`feat/w1-pred-to-data`)

Base: int22 plus analyst-dash, analyst-sql, analyst-reports and bi-rls merged into the branch (trackcompat `Dashboards` page renamed `RunBoards`, route `/runboards`; nav-personas names it "Run charts", the integrator picks one). Migration `18ee2bef8677` merges the five open heads (`b3d5f7a9c1e2`, `c4e6a8b0d2f1`, `c4e8a2d6f0b7`, `d5f7a9c1e3b5`, `e7b3d9f1a5c8`) and adds the tables below.

- `ADDED` **Prediction sink** (`pred_sink/`): a deployment publishes its batch, scheduled and sampled online predictions into an append-only table (`pred_sink_rows`, partitioned by `day`) with id, prediction, score, decision, reason codes, model version, `trace_id` and chosen input columns. The table is also a managed data source `predictions_<endpoint>` (CSV in the object store, rewritten on every sync, bounded by `PYCARET_PRED_SINK_SNAPSHOT_ROWS`), so the SQL editor, dashboards, reports and Ask-your-data read it. Row security works on it like on any data source (`attr_<column>` copies make slicing and policies possible).
- `ADDED` **Model health as data:** daily `model_health_<endpoint>` data source (requests, rows, errors, error rate, p50/p95 latency, drift score and status, serving cost, outcomes, positive-outcome rate), `GET /deployments/{id}/health`, dashboard panels with `kpi_source` (live numbers, `dashboards/query_seam.py`) and the report source `deployment_kpi` (`analyst_reports/sources.py`), alertable except `drift_status`. Dashboard template "Model in production" (`POST /deployments/{id}/prediction-sink/dashboard`, en/es).
- `ADDED` **`write_frame(conn, table, frame, mode="append"|"merge", keys=None)`** (`datasources/write_frame.py`, also `driver.write_frame(...)`) for Postgres, Redshift, MySQL, SQL Server, Snowflake and BigQuery: create-if-missing, insert, merge on keys through a temporary or expiring staging table, validated identifiers, chunked single transaction, never drop / truncate / alter. `de-transforms` codes against this signature.
- `ADDED` **Write-back destinations** (`PredSinkDestination`): a customer table per sink, append or merge on keys (default `prediction_id`), pushed after each run/sync, status and coded errors kept on the destination. Explicit opt-in per connection (`PUT /workspaces/{id}/connections/{cid}/write-back`, admin, optional allowed schema).
- `ADDED` Lineage: deployment -> data source (`published_to`), -> connection (`writes_to`), -> dashboard (`monitored_by`) through `entities.link` (try-import) else direct `Lineage` rows.
- `ADDED` Caps (`PlanLimits` + `PlanLimitsRead` + Usage rows `pred_sinks`, `pred_sink_rows_today`): `max_pred_sinks` 5, `max_pred_sink_rows_per_day` 100000, `max_pred_sink_retention_days` 90, `max_pred_sink_destinations` 3 on evaluation; absent = unlimited. Settings `PYCARET_PRED_SINK_SYNC_MINUTES`, `_SNAPSHOT_ROWS`, `_RETENTION_DAYS`, `_PUSH_ROWS_MAX`.
- `CHANGED` Seam fixes after the merges: dashboards and report sources call `ask_data._prepare/_schema` with the bi-rls viewer; report runs apply `secure_frame` as the schedule owner; the SQL editor's upload path applies `secure_frame`.
- `INTERNAL` Hooks: `batch_predictions._monitor_batch` and `pred_schedules.runner._monitor_run` call `pred_sink.hooks.after_scored` (never fails the run); online rows are pulled (`pred_sink.jobs.run_sync`, every 15 min and on "Sync now") so the serving path is untouched.
- `DOCS` `predictions-as-data` en+es. `TESTS` `test_write_frame.py`, `test_pred_sink.py`, web vitest (see report).

## WAVE3 collab-notebooks: live co-editing of notebooks (`feat/w3-collab-notebooks`)

Base: `feat/studio-v2-int22` (e96d35a25). Decision: `decisions-2026-12-13.md` #2 (live co-editing approved; MIT/BSD/Apache CRDT; WebSocket service behind a setting, off by default on the 4-core VPS).

- `ADDED` **Co-editing relay** (`collab/`, `api/notebook_collab.py`): one WebSocket room per notebook (`/api/v1/notebooks/{id}/collab/ws`), authenticated by a 60 s ticket (`POST .../collab/ticket`, reusing the HMAC tickets of the notebook proxy) sent in the first frame, never in the URL. The server orders, stores and forwards CRDT updates as opaque bytes (no CRDT library on the server), so edits from any number of people merge without conflicts and without server-side merge code. Off unless `PYCARET_COLLAB_ENABLED=true`; `/auth/config` reports it as `collab_enabled`.
- `ADDED` **Persistence and reconnect:** append-only log `collab_updates` (+ `collab_docs`: epoch, next seq, snapshot seq, size). Clients reconnect with `since` and get only the missing updates; offline edits are kept and sent whole afterwards (Yjs ignores what the server has). Client-driven compaction (the server hints; a client that applied everything up to `upto` sends its full state; the log prefix becomes one snapshot row) keeps late joins cheap.
- `ADDED` **Presence:** who is here (colour is server-assigned from the user id, name from the account, never from the client), active cell, cursor offsets, typing. Presence is ephemeral and rate limited.
- `ADDED` **Permissions:** project role, lowered by `perm-coherence` resource access when that package is installed (`try` import of `perms.service.level_of`; it can only lower, never raise). Viewers follow along but their updates are refused (`collab_read_only`); access is re-checked every 30 s and a revoked user is disconnected (`collab_access_revoked`); a downgrade applies live.
- `ADDED` **Browser notebooks (JupyterLite):** the page stays the editor. A bridge adapter (`notebook-bridge/collab.js`, new requests `cells-read|apply|watch|mark`, events `cells-changed|cursor`) exposes the open notebook's cells; `collab/bridgeSync.ts` mirrors them with the shared Yjs document. Remote operations carry the text they expect, so a cell the person just typed in is never overwritten; the page's own changes are rebased onto text that arrived meanwhile. Cells others are in get a coloured tag with their name.
- `ADDED` **Shared cells view** `/workspaces/:ws/projects/:p/notebooks/:id/live` (button "Co-edit live" in the notebook list) for any notebook, including server notebooks: shared cell text with caret preservation, add / move / retype / delete cells, per-cell presence tags.
- `ADDED` **Cell comments:** threads with replies, resolve / reopen, edit (author), delete (author or workspace admin), `@mentions` (inbox notice through `activity.emit`), quote of the cell's first line; comments follow the cell id. Room notified so open windows refresh.
- `ADDED` **Snapshots and versions:** `POST .../collab/snapshot` records a notebook version with source `collab` (deduplicated by hash); the oldest editor autosaves after a quiet spell; `POST .../collab/restore` restores a version, resets the log (epoch + 1) and sends every window back to start from it. Both audited.
- `ADDED` Caps (PlanLimits, PlanLimitsRead, Usage rows): `max_collab_editors` 3, `max_collab_docs` 5, `max_collab_comments` 200, `max_collab_doc_bytes` 2 MB; extra editors join read only (`you.capped`); coded 402 / 413 errors, no upgrade wording. Install-level knobs: `collab_max_peers_per_room`, `collab_max_rooms`, `collab_max_frame_bytes`, `collab_max_doc_bytes`, `collab_compact_after`, `collab_recheck_seconds`, `collab_autosave_seconds`.
- `ADDED` 18 coded errors (en + es; 6 are socket-only, listed in `tests/_error_codes.EXTRA`), tag `notebook-collab` registered in OpenAPI and the RBAC matrix, 10 "(?)" help entries (`workspace.collab*`), en + es UI strings (`workspaces:notebooks.collab`), docs guide "Edit a notebook together, live" (en + es).
- `DEPS` `yjs` ^13.6 (MIT) with its dependencies `lib0` (MIT) and `isomorphic.js` (MIT), in `apps/web` only; nothing added to Python. Needs an ADR entry (owner decision on `docs/revamp/DECISIONS.md`).
- `BUILD` nginx: WebSocket upgrade for `/api/v1/notebooks/*/collab/ws`; `Dockerfile.notebooks` copies `collab.js` next to the other bridge modules.
- `INTERNAL` Migration `0400a4b39118` (down `c56ac0cde771`, the single head of int22 at merge time); new tables in `collab/models.py`, not in `db/models.py`. Rooms live in one process: run one API worker when it is on.
- `TESTS` `test_collab_notebooks.py` (relay, ordering, presence, caps, reconnect, compaction, reset, snapshots, comments, access, classification, migration); web vitest `collab/*.test.ts`, `components/collab/collab.test.tsx`, `notebooks/collabBridge.test.ts`.

## w1-connectors (2026-12-13)

- ADDED: connector catalogue (`GET /connectors/catalog`), gallery grouped by Files / Databases / AWS / Azure / Google / NoSQL / Warehouses / APIs with search, text badges, spec-driven forms with "(?)" help (en+es) and a schema browser (`GET .../connections/{id}/describe`).
- ADDED: sources MariaDB, SQLite, DuckDB, ClickHouse, Trino, Presto, generic ODBC; MongoDB, Cassandra, Elasticsearch, OpenSearch, Redis; RDS / Aurora, Athena, DynamoDB, Azure SQL, Synapse, Azure PostgreSQL / MySQL, Cosmos DB, Data Lake Gen2, Cloud SQL, Spanner, Firestore, Bigtable, Google Sheets.
- ADDED: file formats ODS, Avro, ORC, XML, legacy .xls, .gz / .zip; delimiter, encoding, decimal, header row, sheet, zip member and record path (`inspect-file`, `upload-file`); SQLite / DuckDB database files (`connections/upload-database`).
- ADDED: incremental sync option (`incremental_key`), plan caps `max_connections` and `max_connector_import_rows` with a Usage row, ten new coded connection errors, `client.connectors` in the SDK, docs en+es.
- CHANGED: `sql_guard` knows nine more dialects and kind aliases; existing SQL drivers narrow to new rows when an incremental key is set; BigQuery accepts `location`; Redshift accepts IAM sign-in.
- DEPS: optional extras only (pymongo, cassandra-driver, clickhouse-connect, trino, presto-python-client, pyathena, azure-cosmos, cloud-sql-python-connector, google-cloud-spanner / firestore / bigtable, fastavro, xlrd ...), all MIT / BSD / Apache-2.0; SFTP and native Db2 are licence gaps.
- TESTS: unit and real-container tests written; web tests pending (see the report).
## WAVE2 api-ui-rest: a screen for every backend route that had none (`feat/w2-api-ui-rest`)

Base a889e593e (INT22b). No migration (`cb99a24d08f8` unused) and no new route: every screen reads or writes an existing route. One additive field (`compute_pool_id` in the serving runtime payload).

- `ADDED` **DE-8:** a `python` pipeline step takes `output_dataset` (`file` of its job's tracking run, `.csv` or `.parquet`; `name`; `data_source_id` of an existing derived dataset). The file becomes the next version of a `derived` data source (`pipedag/dataset_output.py`): unchanged content adds no version, a blocking validation suite holds it aside, snapshots are pruned, lineage `run --produced--> dataset_version`. Step output carries `dataset {data_source_id, dataset_id, version, rows, status}`; the run view links to it. Coded errors `pipeline_output_*` (en+es). Step form group with help tips.
- `ADDED` **Run estimate card** in the Train stage of the pipeline studio (`RunEstimateCard`, same card as New experiment).
- `ADDED` **Data at scale:** column profile, push-down builder with SQL preview (and the same selection used by Prepare), training-sample drawing, "Run at scale" for data-prep recipes with progress and "Register as a data source", register the output of a partitioned batch.
- `ADDED` **Backtest limits** panel (minimum rows per kind of model, margin, maximum rows). The pre-flight route already had a screen.
- `ADDED` **Fine-tune:** serve a finished job through the gateway (`/finetune/jobs/{id}/deploy`), evaluate base against tuned with an LLM check (`/evaluate`, hosted jobs), hub-model license lookup (`/foundation-models/lookup`).
- `ADDED` **Trial pages:** compute-agent artifacts card with the verified ONNX download; stored explainability card (permutation importance, overfit signal); fairness "Summary for reports" with JSON download; deployment fairness-check history.
- `ADDED` **Small screens:** audit-log chain check (Audit log page), emergency overrides list (Model validation settings), "How row security applies to me" (Security page), agent tool definition card (deployment overview), "Download as Python script" (notebook row menu), "Revoke key" for external deployments, "Run on a compute pool" for serving runtimes, data quality overview (top of Datasets).
- `CHANGED` `GET /serving-runtimes` items now include `compute_pool_id`.
- `DOCS` en+es sections in orchestration, data-quality, large-data, fine-tuning, fairness-at-the-decision, responsible-ai, security overview, row security, serving runtimes, ai-agents, notebooks, external models, independent validation.
- `TESTS` see the report for the Docker labels.
## w2 bi-depth (analyst parity extras, 2026-12-14)

- ADDED dashboards: kinds scatter, area, stacked bar/area, combo, heatmap, funnel, gauge, map (bundled world/US geometry, Natural Earth), retention; per-dashboard calculated fields; conditional formatting; themes; templates (3 built-in, saved, cap 10); cross-filter, drill-through rows, drill to dashboard; stale-data badge; mobile order/hide; comments and annotations (`comments.anchor`); PNG/PDF export by a bounded child process (cap 50/day).
- ADDED panel sources: semantic model request, saved pivot, inline pivot spec (funnel / cohort retention).
- ADDED semantic: ask in words (advisory), data source lists its models, SDK `client.semantic`, MCP `list/describe/query/ask_semantic_model`; web: role and measure-filter editor, chart preview, Explore chart view, pivot rename/update/copy.
- ADDED `google_sheets` source (link, API key, service account); freshness limit per source with once-per-outage alert; failed refresh reaches the inbox.
- DEPS none. MIGRATION 08e28c20ab25 (dashboard_templates, comments.anchor).
## onboarding-personas (wave 2, branch feat/w2-onboarding-personas)

Migration `86b86dbb1d6b` (down `18ee2bef8677`): `onboarding_states`.

### ADDED
- Guided start per persona (DE, DS, DA, MLE, AE): steps tick from COUNT queries on real workspace data; skipped steps, tours seen, card dismissed and the last sample pack are stored per person, workspace and persona. Routes `GET` and `PATCH /workspaces/{ws}/onboarding/{persona}`, `POST .../sample-pack` (tag `onboarding`; reads and own choices open to members, sample pack `data.write`).
- Idempotent sample packs: DE source plus check suite, DS and MLE sample project with baseline pipeline, DA source plus saved pivot, AE prompt. A refused item is reported as failed and the rest go ahead.
- Web: guided-start card on every persona home (tips, lesson links into apps/learn, "Not for me", sample pack), page tours on 10 pages, "What to do next" on 9 empty states (`EmptyState.extra`), namespace `onboarding` and `help/onboarding.json` en+es.
- DOCS: guides/guided-start en+es. Error codes `onboarding_*` en+es.

### TESTS
- `services/api/tests/test_onboarding_personas.py` (green in Docker, label w2-onb-py-1: 103 passed with error-codes, authz routes, quickstart, migration chain); vitest for card, tours, empty-next, persona config.
## ui-review (wave 3, branch feat/w3-ui-review)

No migration, no API change (web only).

- `ErrorBanner` (`components/ui/ErrorBanner.tsx`): the one way to show a failed request, inline or card variant. Localised sentence plus a "how to fix" line for 400, 403, 404, 413, 422 and 5xx (`errors:fix.*`, en+es). `RetryErrorCard` delegates to it.
- `FormSection` (`components/ui/FormSection.tsx`): titled field group with a "(?)" beside the title and an `advancedId` option that tucks it behind "Advanced options".
- `useConfirmAction` (`components/useConfirmAction.tsx`): `ask({ kind: delete | remove | revoke | archive | stop, name, onConfirm })` over the app `ConfirmDialog`; strings in `common:confirm.*` en+es.
- UI glossary: `apps/web/src/i18n/glossary.ts` (canonical nouns and verbs, en+es) pinned by `glossary.test.ts`; `handoff/ledger/ui-glossary.md`; review in `handoff/ledger/ui-review-findings.md`.
- Help entries `terms.recipe` and `terms.run`, wired to the Recipes and Runs page headers.

### CHANGED
- About 200 hand-built error lines now render through `ErrorBanner` (105 files).
- All 15 `window.confirm` calls and 34 one-click destructive buttons (revoke, remove, delete, archive, stop) ask in the in-app dialog first.
- Terminology en+es to the glossary: Recipes, Endpoints, Models, Statistical tests, Workflows, "Registered webhooks" (was Subscriptions), Retry (was Try again) in page titles, subtitles, empty states, scopes, meters and tips.
- Empty states with next step: Secrets, Connections (open the create dialog), Webhooks, Schedules, API keys, Machines.
- NotebookServers start form: worker, access, idle time and SSH keys behind "Advanced options".

### FIXED
- Run charts board lost unsaved panel edits on navigation; it now asks before leaving (`useLeaveGuard`).
- AdminIntegrations said SSO was "Coming in V2"; it now links to Settings > SSO & provisioning (OIDC, SAML and SCIM ship).

- `components/ui/uiReview.test.tsx`, `i18n/glossary.test.ts`; existing tests updated for the renamed strings (deploy, models, studio, workspaces, settings, automation, productionPages, preflight, text, ProjectRuns).
## WAVE3 pwa-mobile: installable app and mobile-first screens (`feat/w3-pwa-mobile`)

Base: `feat/studio-v2-int22` at e96d35a25. Web + infra only: no API change, no migration (the reserved id `fda9f44753ee` is unused), no new dependency (the service worker is a plain file, the build stamp is a 15-line inline Vite plugin).

- `ADDED` **Installable PWA** (`apps/web`): complete manifest (id, standalone, scope, start_url `/?source=pwa`, theme/background `#0f1e45`, icons 192/512 `any` + 192/512 `maskable` made from the brand tile, shortcuts Home / Inbox / Monitoring / Approvals through `/go/...`), iOS meta tags and `viewport-fit=cover`.
- `ADDED` **Service worker** (`public/sw.js`): caches the app shell and static files only (offline page, icons, manifest, hashed `/assets/*`). Never touches `/api`, `/ws`, `/llm`, `/mcp`, `/s`, `/f`, `/p`, `/a`, `/healthz`, `/.well-known`, non-GET, Range or Authorization requests, and never stores `no-store` / `private` responses. Caches are versioned by build id (`SW_VERSION` env or build time); activation deletes older `mymlflow-*` caches. A new worker waits until the person taps Reload.
- `ADDED` Prompts: "New version available - Reload / Later" (checks for updates every 30 min and on tab focus) and an install prompt (Chromium event, or the "Share > Add to Home Screen" hint on iPhone Safari); signed-in people only, never inside the installed app, "Not now" snoozes 30 days. en+es.
- `ADDED` Offline page `offline.html` (en+es, follows the saved language, retry button, reloads on reconnect). Navigations that fail go there; no user data is ever cached.
- `ADDED` `/go/inbox` deep link (used by the Inbox shortcut).
- `CHANGED` nginx (`infra/docker/nginx.ui.conf`): `sw.js` is `no-cache, no-store, must-revalidate` + `Service-Worker-Allowed: /`; `site.webmanifest`, `offline.html`, `offline.js`, `theme-init.js` are `no-cache` with the right MIME types.
- `ADDED` **`ResponsiveTable`** (`components/ui`): real table from `md`, one card per row below (title line, label/value pairs, 44px action buttons). Used by alert rules and the orchestration runs list; run lists (project and workspace) use a new `RunCard` below `md`.
- `ADDED` **`DesktopHint`** ("Better on desktop", dismissible per session, phones only) on the pipeline studio, SQL editor, semantic model editor and notebook editor. The editors stay usable.
- `CHANGED` **Dialogs are full-screen below `sm`** (100dvh, safe-area padding, 44px close button, wrapping footer) and centered cards from `sm` up.
- `CHANGED` Touch: on coarse pointers `.btn` / `.nav-link` / `.input` are at least 44px and form text is 16px (no iOS zoom on focus); the top bar buttons are 44px under `md`; the "Move" button in the experiment form was hover-only and is now visible on touch; header and content respect the safe areas in the installed app.
- `TESTS` vitest: `ResponsiveTable`, `pwaStore`, `PwaPrompts`, `sw.js` (sandboxed: network-only paths, offline fallback, cache cleanup, skip-waiting only on message), manifest (icons exist, shortcuts resolve to known `/go` sections, offline page en+es).
- `INTERNAL` `handoff/testrig/pw-widths.mjs`: Playwright audit at 360/390/768/1024/1440 (screenshots, horizontal overflow, small touch targets, PWA basics). Not run here (needs a live stack): pending in prod / the next smoke run.
## W3 science-tools (feat/w3-science-tools)
- `ADDED` Science area: ~70 typed, bilingual tools in 9 areas (statistics incl. GLM, mixed models, power, Bayesian; symbolic math with LaTeX/MathML; ODE/BVP/PDE/optimisation/LP solvers; units + uncertainty propagation (GUM and Monte Carlo); design of experiments; molecules (RDKit optional, formula/stoichiometry without it); spectra and signals; curve fitting; instrument files (JCAMP-DX, mzML, delimited, plate, XY)). Backend `pycaret_server/science/`, routes in `api/science.py` (tag `science`), page `/workspaces/:wsId/science`, SDK `client.science.*`.
- `ADDED` Safety: every run is a child process (`science/child.py`: scrubbed env, empty cwd, address-space/CPU/time limits, no network, capped output, concurrency slot); formulas go through `science/expr.py` (own tokenizer + parser, function whitelist, size/depth/power caps), never eval/exec/sympify.
- `ADDED` Results: stored history (`science_runs`), "save to tracking" (params, metrics, `result.json`, `result.tex`), reports (`science_reports`) exported as Markdown / LaTeX / self-contained HTML with MathML; LaTeX-subset to MathML converter (`science/latex.py`).
- `ADDED` Sweeps (`science_sweeps`, `science_sweep_points`): grid / Latin hypercube / Sobol / random, run locally in bounded children or leased by compute agents through `/agent/science/*` (agents advertise `frameworks.science_v1`; lease + heartbeat + cancel; results are numbers only).
- `ADDED` Migration `fcb25f86b2c5` (down `18ee2bef8677`): four tables. Extra `science` (scipy, statsmodels, sympy, rdkit, pint; all BSD) in `services/api/pyproject.toml`; `uv.lock` regenerated with uv 0.11.7 (adds rdkit, pint, flexcache, flexparser).
- `ADDED` Caps (`PlanLimits` + `PlanLimitsRead`): `max_science_sweep_points` 200, `max_saved_science_reports` 20, `max_science_seconds` 20 on evaluation; absent = unlimited. Settings `PYCARET_SCIENCE_*` (seconds, memory, concurrency, rows, input/output bytes, history, sweep ceiling and parallelism, lease).
- `ADDED` RBAC: tag `science` -> `analysis.write` (reads `workspace.read`); agent routes use the agent token. Error codes `science_*` (17) with en+es strings; tool errors carry `detail` / `detail_es`.
- `CHANGED` Compute agent client advertises `science_v1` and claims science points before scale partitions (additive; older servers answer 404 and the agent continues).
- `DOCS` `guides/science/*` (overview, 9 areas, reports-sweeps) en+es. `TESTS` `test_science_{core,api,stats,cas,numeric,units,doe,fitting,chem,signal,labio}.py`, SDK `test_science.py`, web vitest (see report).
## WAVE2 perm-coherence: one permission model across features (`feat/w2-perm-coherence`)

- `ADDED` **Resource-level access** (`perms/`) for dashboards, saved queries, pivots, semantic models, agents, workflows, notebooks and datasets: owner / editors / viewers, people or groups (native access groups and SCIM groups), `workspace` or `restricted` visibility. No access row = the old behaviour. Tables `perm_groups`, `perm_group_members`, `resource_acls`, `resource_grants`, `perm_settings` (migration `2cdeb324ffd5`, off `18ee2bef8677`).
- `ADDED` Central enforcement in `authz.prepare_request` (`perms/central.py`): any route whose path names one of these resources is checked (404 when hidden, 403 `resource_role_insufficient` when viewer-only). Grants never exceed the workspace role; a private project is a wall; nothing crosses workspaces.
- `ADDED` Routes: `/workspaces/{ws}/access-groups` (+members), `/workspaces/{ws}/resources/{kind}/{id}/access` (+visibility, grants, owner) incl. the who-has-access report, `/workspaces/{ws}/access-settings` (admin default visibility of new items).
- `CHANGED` Lists, entity search/resolve, lineage and the lineage graph hide or mask restricted items; embed tokens need editor on the dashboard/dataset and stop when the creator loses access; dashboards/semantic models/pivots refuse sources the author cannot see. Saved queries and pivots honour editor grants.
- `CHANGED` Sharing shares results: viewers run under their own row security (bi-rls viewer, never the sharer); only someone who can read the data can share, link or embed (`share_requires_source_access`).
- `ADDED` Audit events `resource.access.{grant,revoke,visibility,owner}`, `access_group.*`, `access_settings.update`. Caps `max_access_groups` 5 / `max_resource_grants` 100 (PlanLimits, PlanLimitsRead, Usage rows).
- `ADDED` Web: Access panel (button on the eight kinds), access-groups card and default-visibility setting in Roles & permissions, en+es, help tips. `DOCS` `security/resource-access` en+es. `TESTS` `test_perm_coherence.py`, `test_perm_sharing.py`, `AccessPanel.test.tsx`.
