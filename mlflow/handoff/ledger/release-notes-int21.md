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

- `ADDED` — **Adverse-action reason codes for decision deployments.** Per-deployment reason code table (en+es, workspace-editable, deterministic suggested defaults, protected inputs never returned), top-N reasons for adverse rows from Shapley / one-at-a-time / points-below-best contributions against a holdout baseline, shown in the predict response, batch files and scheduled lists, plus a holdout stability check, a printable en+es notice, `/deployments/{id}/reason-codes` REST routes (tag `reason-codes`), an MCP `get_reason_codes` read tool, a Deployment overview card, migration `a7c3e9b1d5f2` and a Model validation docs section. Code: `services/api/pycaret_server/reasoncodes/`, `api/reason_codes.py`, `apps/web/src/components/deploy/ReasonCodesCard.tsx`.


## evidence (feat/studio-v2-evidence @ 5a86b02a)

- `ADDED` — **Evidence pack for auditors (wave 10, EVIDENCE).** `POST /deployments/{id}/evidence-packs` starts a background job (`jobs` kind `evidence_pack`, table `evidence_packs`) that bundles identity (artifact SHA-256, training data version and hash, hyperparameters, features, code versions), model card, fairness, holdout evaluations, approvals, decision rules, deployment history, drift, monitoring and the period's audit entries into a ZIP with `manifest.json` (SHA-256 per file) and `manifest.sig.json` (Ed25519, key derived from `PYCARET_EVIDENCE_SIGNING_KEY`, else the secrets key). Pluggable providers in `pycaret_server/evidence/` (`@evidence_provider`, list in `PROVIDER_MODULES`). `POST /evidence/verify`, `python -m pycaret_server.evidence.verify`, `GET /evidence/public-key`; UI tab Evidence + page `/evidence/verify`; MCP `list_evidence_packs`; docs section Model validation. Owners, admins and validators only; generate, download and verify are audited.
- `ADDED`, `SECURITY` — **Tamper-evident audit log.** New `audit_logs` rows carry `chain_scope`, `chain_actor`, `chain_seq`, `prev_hash`, `entry_hash` (SHA-256 chain per workspace, set in a `before_flush` hook; Postgres advisory lock, SQLite `BEGIN IMMEDIATE`); `GET /workspaces/{id}/audit-chain/verify`. Migration `e7c3a9b1d5f2` (after `f1a3c5e7b9d2`), no backfill: the chain starts at the first row written after the upgrade.



## repro (feat/studio-v2-repro)

- `ADDED` — **Reproducibility.** Every run gets an immutable record at dispatch (data sha256 and dataset version when known, pipeline spec hash, git commit, environment lock from the worker or compute agent, seeds, hardware, determinism warnings): `GET /runs/{id}/repro`, `POST /runs/{id}/repro` (runs of your own code, scope `track`), `GET /runs/{id}/environment?format=requirements|conda|json`, `POST /runs/{id}/reproduce` (re-run with the same inputs and compare metrics, refuses changed data unless allowed), `GET /runs/{id}/reproductions`, `GET /reproductions/{id}`. Tables `repro_environments`, `repro_records`, `run_reproductions`. Web: Reproducibility card in the run Training tab.
- `ADDED` — **Cost management.** Customer-set unit prices per compute target, usage measured from trials, notebooks and deployments, LLM gateway spend alongside, summary by project/user/day, CSV, idle report, monthly budgets with warn/exceeded alerts (webhook events `cost.budget.warn|exceeded`) and an optional block of new runs (402 `cost_budget_blocks_new_jobs`). Tables `cost_prices`, `cost_usage`, `cost_budgets`, `cost_budget_alerts`; migration `f7d2b4a6c8e1` (after `f1a3c5e7b9d2`; re-chain at integration). Web: Settings > Costs, serving cost card on deployments.
- `ADDED` — Evaluation caps `max_reproductions_per_day` (10) and `max_cost_budgets` (5); setting `PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS` and the notebook idle-stop / start-gate hook; SDK `client.repro` and `client.costs`; MCP read tools `get_run_reproducibility`, `get_run_cost`, `get_deployment_cost`, `get_cost_summary`; dataset version resolver seam for dataval.
- `DOCS` — Guides "Reproduce a run" and "Costs and budgets" (en, es); 8 help texts; 2 new coded errors.
- `TESTS` — `test_repro_costs_api.py`, `test_repro_costs_migration.py`, `test_repro_costs_pure.py`, SDK `test_reproducibility.py`, MCP tool test, vitest `Costs.test.tsx`, `RunReproCard.test.tsx`, `DeploymentCostCard.test.tsx`, `api/costs.test.ts`.

## genaiops phase 2 (2026-12-09, Mac)
- `ADDED` Online evaluation: rules that score a sampled share of new LLM traces in the background with an LLM judge (through the LLM endpoint, daily budget) or a rule-based check (answer present, no error, latency, cost, contains, not contains, matches). Verdicts are advisory feedback; alerts open under a threshold, notify webhooks `genai.alert` and resolve by themselves. Evaluation account: 3 rules, 200 model-judged verdicts per day.
- `ADDED` Workspace trace settings in the web app and API: retention, limiting an app's traces to a project (admins and project members), masking rules with a test box. Sections Traces / Online evaluation / Settings on the Traces tab.
- `ADDED` MCP tool `get_online_evaluation`, SDK `client.traces.online_*`, docs en+es.
- `INTERNAL` Migration `669f2c9722ec` (after `a4d9e2c7f1b8`): `genai_online_rules.kind`, `heuristic`, `heuristic_param`.


## scale (feat/studio-v2-scale)

- `ADDED` — **Data at scale.** A data source can be stored as partitioned Parquet (`scale_datasets`, `scale_tasks`) and processed out of core: streamed extraction with push-down of columns, filters and totals, out-of-core statistics, seeded stratified / time-aware samples, DuckDB data-prep recipes, a Spark Connect / Databricks source and batch target. Runs on a large source train on a sample and record it in the snapshot; a trial can be refit on all rows (`full_data` trial); a deployment can score a large dataset in resumable partitions.
- `ADDED` — Routes (tag `data-scale`): `/workspaces/{id}/scale/limits`, `/data-sources/{id}/scale[/materialize|/pushdown-preview]`, `/scale-datasets/{id}[/profile|/sample-preview|/prepare|/register]`, `/runs/{id}/scale`, `/runs/{id}/trials/{tid}/full-fit`, `/deployments/{ref}/batch/partitioned`, `/batch-jobs/{id}/partitions|resume`. Evaluation caps: `max_scale_rows` (2,000,000), `max_scale_batch_rows` (1,000,000).
- `ADDED` — UI: Large data card (data profile), run training-data banner with "Refit on all rows", partitioned batch card, engines and caps in Usage & limits; 7 help texts. SDK `client.scale`; MCP read tool `describe_large_data`. Guide "Large data" (en, es).
- `DEPS` — Optional extras `scale` (duckdb, MIT), `scale-distributed` (dask[distributed], BSD-3), `scale-ray` (ray, Apache-2.0), `spark` (pyspark[connect], Apache-2.0); `uv.lock` updated.
- `INTERNAL` — `ScaleError` is rendered by an app-wide handler; the migration revision is `9c358a07e5db` (after `f1a3c5e7b9d2`); worker handlers `scale_materialize`, `scale_prepare`, `scale_batch_partition`; ~55 new coded errors with en and es strings.
- `TESTS` — `test_scale_core.py`, `test_scale_api.py`, SDK `test_scale_resource_maps_routes_and_bodies`, MCP `test_describe_large_data...`, vitest `scale.test.tsx`. Written, not run.

## automlplus (branch feat/studio-v2-automlplus)

- `ADDED` — AutoML modes Quick / Autopilot / Comprehensive / Manual with model and minute budgets, early stopping, and a two-stage search (Autopilot screens on a sample, retrains the best on all rows). Autopilot's sample share and the top-N retrained are server settings: `MLFLOW_AUTOML_AUTOPILOT_SAMPLE` (0.32), `..._AUTOPILOT_TOP` (4), `..._COMPREHENSIVE_TOP` (5), `..._MIN_SAMPLE_ROWS` (1000).
- `ADDED` — Routes (tag `automl`): `GET /automl/limits`, `/runs/{id}/automl/insights|log|compare`, `/runs/{id}/trials/{tid}/blueprint`, `POST /runs/{id}/trials/{tid}/challenger`, `POST /runs/{id}/trials/{tid}/forecast/backtest`. Evaluation caps `max_automl_models` (30) and `max_automl_minutes` (30): a run that asks for more is cut and the search log says so.
- `ADDED` — UI: Algorithm search card (mode, budgets, early stop, rare-class balancing), leaderboard recommendations + frontier chart + search log + compare, blueprint view, add-as-challenger. en + es, 13 help texts. SDK `client.automl`; MCP read tools `get_automl_insights`, `get_model_blueprint`, `get_automl_search_log`. Guide "AutoML modes and the model leaderboard" (en, es).
- `ADDED` — Engine steps `target_encoding_plus`, `lag_features`, `stability_selection`; `ResampledClassifier` (oversample / SMOTE-style / undersample inside each CV fold, no new dependency).
- `TESTS` — `test_automl_routes.py`, `test_automl_forecast.py`, SDK `test_automl_reads_and_challenger`, vitest under `components/automl/`. Written, not run.

### scale (follow-up)
- ADDED: compute agents can score partitions of large batches (`/agent/scale/*`), with leases, heartbeats and a periodic sweeper that requeues expired partitions.
- ADDED: Spark / Databricks connection kind in Add data (en+es).
- ADDED: training samples of very large datasets are drawn in a background job.
- CHANGED: dedupe in data-preparation recipes is deterministic; as-of joins accept a tolerance and a nearest direction; partitioned batches support a control group.
- BUILD: the API image ships the `scale` extra (DuckDB).

## platform (branch feat/studio-v2-platform)

- `ADDED` — Workspace permission matrix enforced centrally on every route (`authz.py`): 24 permissions in 5 tiers, built-in roles owner, admin, project_admin, ml_engineer, member, data_scientist, analyst (new), annotator (new), viewer, service_account. Roles that existed before keep exactly what they could do (member = ml_engineer = data_scientist = full editor). Custom roles (narrow a built-in base role, max 50 per workspace) and identity-provider group -> role mappings (max 200) with optional group role sync. Routes (tags `workspace-roles`, `workspace-security`): `/workspaces/{id}/permissions|my-permissions|roles|group-mappings|security-policy`.
- `ADDED` — Two-factor authentication: authenticator apps (RFC 6238, own code), security keys / passkeys as a second factor (WebAuthn, own verifier), 10 single-use recovery codes, the second sign-in step for password and Google sign-in, an installation admin reset (`POST /admin/users/{id}/mfa/reset`), a workspace "require two-factor" policy and the installation-wide `PYCARET_MFA_REQUIRED`. Tag `mfa`.
- `ADDED` — SAML 2.0 single sign-on per workspace (tag `saml`): SP metadata, HTTP-Redirect AuthnRequest, ACS with signature verification (own Exclusive C14N + `cryptography`, SHA-1 refused), encrypted assertions, audience / recipient / destination / InResponseTo checks, clock skew (`PYCARET_SAML_CLOCK_SKEW_SECONDS`, 120), a DB replay cache, IdP metadata import, enforce SSO with owner break-glass. Email-domain discovery routes to OIDC or SAML.
- `ADDED` — SCIM 2.0 provisioning (tag `scim`, `/api/v1/scim/v2`): Users and Groups with Okta and Microsoft Entra ID PATCH dialects, `eq` filters, paging; workspace SCIM tokens (shown once, max 20 active). Caps: 600 requests/min per token (`PYCARET_RATE_LIMIT_SCIM_PER_MINUTE`), page 200, 10 000 provisioned accounts per workspace.
- `ADDED` — UI (en + es): sign-in two-factor step (also after Google), Account security (QR enrolment with an own QR encoder, recovery codes, security keys), workspace Roles / group mappings / security policy, SAML and SCIM settings. SDK `workspaces.my_permissions|permissions|roles|security_policy`, `auth.mfa_status`; MCP read tool `my_permissions`. Docs (en, es): security/two-factor, roles-and-permissions, sso-saml, scim.
- `BUILD` — Helm chart 0.2.0: migration Job hook, HPA, PDB, NetworkPolicy, scheduler Deployment, `gpuWorker` pool, ExternalSecret / existingSecret. Terraform modules `aws-eks` and `single-vm`. Multi-replica fixes (Redis pub/sub bridge, cache TTL/LRU, `PYCARET_SCHEDULER_ENABLED`, scheduler reconcile job).
- `INTERNAL` — Migration `3ee22fe321d9` (after `f1a3c5e7b9d2`; renamed from the colliding `a7c3e9b1d5f2`). No new dependencies.
- `TESTS` — `test_authz_routes.py` (route walk: every route classified, per-role behaviour), `test_mfa.py`, `test_saml.py`, `test_saml_xml.py`, `test_scim.py`, helm/terraform/multi-replica tests, SDK and MCP tests, vitest for the new screens. Written, not run.

## automlplus, part 2 (2026-12-09)
- ADDED: AutoDoc, technical model documentation as HTML, PDF and DOCX from stored data, with a workspace template (sections, title, header/footer, logo); route, UI, SDK, MCP read tool, docs en+es. DOCX written with the standard library (no new dependency).
- ADDED: `training_notebook` export format: a notebook that retrains the chosen model with the engine API.
- ADDED: ONNX reasons for `target_encoding_plus`, `lag_features`, `stability_selection` (non-exportable, coded `onnx_step_unsupported`).
- CHANGED: evaluation AutoML caps are 30 models and 60 minutes per run, plus 5 runs and 120 minutes per day per workspace, shared by its members (coded errors, Usage page).
- CHANGED: Autopilot does not sample below 10,000 rows (`MLFLOW_AUTOML_FULL_DATA_BELOW_ROWS`); classification sampling is stratified and keeps at least 50 rows per class, rare classes whole (`MLFLOW_AUTOML_MIN_ROWS_PER_CLASS`).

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

## devx (feat/studio-v2-devx, WAVE14)

- `ADDED` — **`mymlflow` code-first CLI.** `run` / `submit` package the working folder (deterministic zip, `.mymlflowignore` or `.gitignore`, secrets files left out) or a git ref (`--git-ref`, `git archive`), pick an environment (existing by name or inline pip/conda/image) and compute, submit a dltrain job, stream logs (exit code 0/1/2, Ctrl-C detaches) and print the tracking run, model package and image digest. Also `logs`, `jobs`, `runs list|get`, `artifacts list|get`, `models list|versions|packages`, `envs`, `init`. Own project format `mymlflow.yaml` (parameters with `{name}` substitution, entry points, environment, compute, inputs) and MLproject-style files, read by an own YAML-subset parser (`_miniyaml.py`; the SDK keeps httpx as its only dependency). Docs `training/cli` and `training/project-file` (en, es).
- `ADDED` — **Image digest per training run.** Agents with `MLFLOW_AGENT_BUILD_IMAGES=1` (and `MLFLOW_AGENT_DOCKER=1`) build pip/conda environments into `mymlflow-env:<hash>` images; every job running in an image records its sha256 digest on the job, the tracking run tags and the new `training_environment_builds` table; `GET /training-environments/{id}/builds`; UI, MCP `list_environment_builds`, SDK and docs.
- `ADDED` — **VS Code and SSH on notebook servers.** `ssh_public_keys` at start, `GET /notebook-servers/{id}/connect`, one-minute `ssh-ticket`, WebSocket relay through the agent tunnel to a non-root sshd (`INSTALL_SSHD=1` image arg); Connect panel and "Open in VS Code (browser)" in the UI; CLI `servers start --ssh`, `ssh`, `ssh-config`, `ssh-proxy`, `code` (own RFC 6455 client, stdlib only).
- `ADDED` — **Autologging** for statsmodels, raw PyTorch loops (torch optimizer-step hook plus backward capture), Spark ML, and feature importance for XGBoost/LightGBM/CatBoost; docs `training/autologging` (en, es).
- `BUILD` — migration `c4e8a1d6b3f7` (after `n1b3d5f7a9c2`): `training_jobs.image_*`, `training_environment_builds`, `notebook_servers.ssh_enabled`.
- `ADDED` — **Optional image registry per workspace.** `GET/PUT/DELETE /workspaces/{id}/training-registry` (admins write; the password is an encrypted workspace secret and is never returned). Agents that build images log in with `--password-stdin` into a temporary Docker config, push `<registry>/mymlflow-env:<hash>` and record the registry digest; other agents pull by digest, verify it and skip the build. `MLFLOW_AGENT_PUSH_IMAGES=0` turns it off per agent. UI in Settings > Environments, SDK `training_registry`, MCP `get_training_registry`, docs en+es.
- `CHANGED` — **SSH keep-alive is capped.** An open SSH session keeps a notebook server alive for at most the idle timeout plus `PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS` (12) after it opened; the idle reaper and the cost controls follow the same rule. The conda base image is pinned to `condaforge/miniforge3:24.9.2-0` (`MLFLOW_AGENT_CONDA_BASE_IMAGE`).
- `CHANGED` — **Uploads leave out `.env*` and private keys** unless `--include-secrets-files` is given (it warns). Raw PyTorch loops log a model through `log_model(..., package=...)`.
- `TESTS` — `test_devx.py`, `test_autolog_devx.py`, `test_notebooks_devx.py`, `test_training_images.py`, `test_dltrain_images.py`, `test_agent_env_image.py`, `test_notebook_ssh.py`, vitest additions.
- `ADDED` — **devx follow-ups.** Optional per-workspace image registry (`/workspaces/{ws}/training-registry`, credential stored as an encrypted secret): agents push built images, record the registry digest, other agents pull by digest. Retention keeps the last N pushed digests per environment (`PYCARET_TRAINING_REGISTRY_KEEP_DIGESTS`, default 10) and deletes older ones best effort, never a digest used by a job or run in the last 30 days. `--include-secrets-files` (warns) for `.env` files and keys, which are left out by default. `tracking.log_model(..., package={...})` stores a raw PyTorch model in the model package format.
- `CHANGED` — Open SSH sessions keep a notebook server alive at most `PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS` (12) past the idle timeout. The conda build base image is pinned to `condaforge/miniforge3:24.9.2-0`.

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

## featstore2 (WAVE14): feature platform and data quality (`feat/studio-v2-featstore2`)

Migration `c9e4a7b2d6f1` (down `n1b3d5f7a9c2`).

- `ADDED` **Redis online store** next to the table store, chosen per feature view (`online_store`). One HASH per view generation; refresh writes a new generation and swaps the pointer, so readers never see a half-filled store. In-process read cache (`PYCARET_FEATURE_CACHE_SECONDS`, `PYCARET_FEATURE_CACHE_MAX_ENTRIES`). Address from `PYCARET_FEATURE_REDIS_URL`, else the platform Redis. `GET /feature-store/backends`, `GET /feature-views/{id}/online-benchmark` (p50/p95/p99).
- `ADDED` **Streaming feature ingestion** (`feature_stream_ingests`): Redis Streams, Kafka and platform streams reuse the serving stream supervisor (leases generalized to a model parameter). Partial updates, out-of-order rows skipped, optional validation suite (row-level rules, failing rows quarantined).
- `ADDED` **On-demand transforms**: named sets of formulas over request fields and looked-up features, applied at prediction time and in batch. Uses the data-prep expression language (own parser, no code execution; `PYCARET_FEATURE_TRANSFORM_MAX_ROWS`).
- `ADDED` **Warehouse point-in-time joins**: one SQL statement per training set for postgres, redshift, mysql, sqlserver, oracle, snowflake and bigquery, run through sql_guard. `engine` auto/local/warehouse; `POST .../training-sets/sql` shows the statement.
- `ADDED` **Row quarantine**, **expression and aggregate rules** and **import of Great Expectations and pandera suites** (own parser, no packages, unsupported items listed as skipped).
- `ADDED` **Text and embedding drift** in monitor2: five metrics (`text_length_psi`, `text_token_js`, `text_oov_rate`, `embedding_centroid_distance`, `embedding_mmd`), settings `text_columns` and `embedding_columns`.
- `ADDED` Evaluation caps: 2 feature streams, 20 transform sets, 20,000 quarantined rows. New codes with en+es strings.
- `CHANGED` `save_training_set` CSV saving moved to `frame_store.save_frame_as_source`.

## k8sexec (WAVE14): managed compute on Kubernetes (`feat/studio-v2-k8sexec`)

Migration `k3c5e7a9b1d4` (down `n1b3d5f7a9c2`): tables `compute_clusters`, `compute_pools`, `compute_pool_nodes`, `project_compute_quotas`; columns `compute_agents.pool_id`, `serving_runtimes.compute_pool_id`.

- `ADDED` **Compute pools on a Kubernetes cluster** (Workspace settings > Compute > Managed compute; tag `managed-compute`). A cluster is connected with a kubeconfig (token or client certificate; exec/auth-provider plugins and file paths refused; stored encrypted, never returned) or, when `PYCARET_K8S_ALLOW_IN_CLUSTER=1`, the server's own service account. **Check** reads the version and asks SelfSubjectAccessReview for each permission. Own small REST client over httpx (no new dependency).
- `ADDED` **Pool nodes are compute agents the platform launches** as a Secret + Job (hardened pod: non-root, read-only root, no service-account token). They run training jobs (also torchrun gangs), AutoML / tuning trials and packages through the existing agent protocol. GPUs per node with a configurable resource name, node selector, tolerations, priority class.
- `ADDED` **Scaler** (`system:compute-pool-scaler`, leader only, every `PYCARET_K8S_SCALER_INTERVAL_SECONDS`): binds waiting work by project priority, fair share and age; a multi-node gang starts only when all nodes fit; reuses idle nodes; scales idle nodes down to `min_nodes` (0 = scale to zero); fails work waiting longer than the pool's `max_queue_seconds` (`compute_pool_queue_timeout`). The queue view says why work waits.
- `ADDED` **Spot / preemptible nodes** (GKE, EKS, AKS presets or a generic `mymlflow.io/spot` taint) and the **checkpoint-resume contract**: `MLFLOW_CHECKPOINT_DIR`, `MLFLOW_RESUME=1`, `MLFLOW_RESUME_FROM`, `MLFLOW_ATTEMPT`, `MLFLOW_PREEMPTED`. Rank 0 uploads the folder (`PUT/GET /agent/work/{id}/checkpoint`, quarantine prefix, deleted on success). A preempted node (pod condition / reason, or the agent's `finish` with `reason: preempted` after SIGTERM) resumes the job without using a retry, up to `PYCARET_K8S_MAX_PREEMPTIONS` (`training_node_preempted`).
- `ADDED` **Training jobs take `compute: {pool_id, spot: never|prefer|require, checkpoint}`**; AutoML runs and pipeline executions take `compute_pool_id`; notebook servers run on a pool with `PYCARET_NOTEBOOK_SERVER_RUNTIME=kubernetes` (production validator accepts it); serving runtimes run on a pool with `PUT /workspaces/{ws}/compute/serving/{runtime}`.
- `ADDED` **Project compute quotas** (`PUT /projects/{id}/compute-quota`): priority, CPUs / GB / GPUs / jobs at once on pools, and per-trial CPU / memory / trials at once that **also apply to AutoML and HPO trials on this server's own workers** (threadpoolctl + `n_jobs` clamp, RSS watchdog with `trial_memory_limit`, project slots with `trial_slot_timeout`). Installation defaults `PYCARET_TRIAL_CPU_LIMIT`, `PYCARET_TRIAL_MEMORY_GB`, `PYCARET_TRIAL_SLOT_WAIT_SECONDS`. `GET /workspaces/{ws}/compute/usage` shows quotas and usage per project.
- `ADDED` Agent: `MLFLOW_AGENT_IDLE_EXIT_SECONDS` (exit when idle), `MLFLOW_AGENT_POOL_NODE` (a stop is reported as preemption; cluster-local `http://` API addresses accepted).
- `ADDED` Evaluation caps: 1 cluster, 2 pools, 2 pool nodes at once, 1 GPU per node; usage meters "Compute pools" and "Pool nodes running". New coded errors with en+es strings.
- `ADDED` Seam for scale: `compute.execution.PoolExecutionBackend` has the shape of `scale.backends.ExecutionBackend` (`check`/`describe` work; `map` raises `compute_backend_not_wired` until a `scale_task` agent kind exists) and `submit_tasks()` queues pool jobs.
- `ADDED` SDK `client.compute` (+ `training_jobs.create(compute=...)`); MCP read tools `list_compute_pools`, `get_compute_usage`; docs `docs/compute-agents/managed-compute(.es).md`; Helm `compute-executor-rbac.yaml` (off unless `computeExecutor.enabled`).

## byomodel: import models trained elsewhere (`feat/studio-v2-byomodel`)

Migration `7894a089fea5` (down `f7d2b4a6c8e1`): table `model_uploads`.

- `ADDED` **Import model** (Models > Import model; tag `model-uploads`): upload `.onnx`, scikit-learn `.pkl` / `.pickle` / `.joblib` / `.sav` (estimators, pipelines, the sklearn wrappers of XGBoost / LightGBM / CatBoost), XGBoost `.json` / `.ubj`, LightGBM `.txt`, CatBoost `.cbm`. Optional sample data (CSV / JSON), task, columns and classes. The check reports framework, model type, task, input columns, classes, predictions (and probabilities) on the sample, file vs installed library versions and warnings; then **Register** makes a `RegisteredModelVersion` (`source = "upload"`, `kv_tags` format / framework / task / served_format) plus its server-written Pipeline, and **Deploy** goes through the normal deployment flow (endpoint, test panel, prediction logs, monitoring, drift with the sample as first reference, rollback).
- `ADDED` **Pickle sandbox** (`model_upload/child.py`): the API process never unpickles or parses an upload. Pickle and booster files are loaded only in a throw-away / per-model child process: scrubbed environment, own session, verified rlimits (address space, CPU, file size, open files, no core), network namespace when allowed else an audit hook; the irremovable audit hook refuses program starts, sockets, native libraries outside the Python install, writes outside the scratch dir, reads outside the Python install / system libraries, and every pickle global not on the allowlist (also nested loads inside joblib). The API process is made non-dumpable before the first child. Killed on timeout and restarted on next call. Serving keeps one child per model (LRU, `PYCARET_MODEL_UPLOAD_MAX_WORKERS`). Originals live under the `byo-quarantine/` object prefix, refused by every server loader; the serving child re-checks the stored SHA-256.
- `ADDED` **ONNX first**: scikit-learn models are also converted with skl2onnx inside the sandbox; when the converted model answers the same on the sample and passes the existing ONNX checks, the ONNX model serves (original kept). `.onnx` uploads reuse the existing ONNX checks / sandbox.
- `ADDED` Permission `models.upload_executable` for pickle files: workspace admins, plus roles in `PYCARET_MODEL_UPLOAD_EXECUTABLE_ROLES`; `PYCARET_MODEL_UPLOAD_PICKLE=sandbox|off` (off also stops serving imported pickles). ONNX and booster files: members who can write. Demo accounts cannot import.
- `ADDED` Settings `PYCARET_MODEL_UPLOAD_MAX_BYTES` (200 MB), `_MAX_SAMPLE_BYTES`, `_MAX_PER_DAY` (50), `_MEMORY_MB`, `_INSPECT_TIMEOUT_SECONDS`, `_PREDICT_TIMEOUT_SECONDS`, `_MAX_PREDICT_ROWS`, `_EXTRA_MODULES`. Evaluation caps `max_model_upload_bytes` (200 MB) and `max_model_uploads_per_day` (5) in PlanLimits / PlanLimitsRead; usage meter "Models imported today". New coded errors `model_upload_*` with en+es strings.
- `ADDED` SDK `client.models.upload(workspace_id, path, name=..., sample=...)` and `client.models.uploads(...)`; MCP read-only tool `list_uploaded_models`; docs `guides/models/import-models` (en+es: how-to, format table, security note, operator settings).
- `CHANGED` Deploy from a registry version, the pipeline deploy path, `_serialise_pipeline`, input-schema / test panel and the drift training reference also resolve models imported from a file; `registry` version JSON carries `kv_tags`; `agents.trust.is_quarantined` also covers `byo-quarantine/`.
- `INTERNAL` Seam for artifact signing (`artifact_integrity`, enterprise branch): `model_upload.service.store_original` and `model_upload.wrapper.UploadedModel._fetch` are marked where uploaded artifacts must be signed / verified after integration. Route classification for the central RBAC map in `model_upload/permissions.py`.

## ANALYST: scheduled reports and threshold alerts (`feat/studio-v2-analyst-reports`)
- `ADDED` **Scheduled reports and threshold alerts.** A governed metric or a saved Ask-your-data question is sent on a timetable (daily, weekly, monthly, every N minutes) as an HTML email with a CSV attached, in English or Spanish, and/or as a signed webhook event (`report.delivered`, `report.alert`, `report.failed`). Alert mode fires once per breach (gt, gte, lt, lte, rises/falls by percent) with a cooldown. Preview, send now, pause/resume and run history. Tag `analyst-reports`; tables `report_schedules`, `report_runs` (migration `d5f7a9c1e3b5`). A `ReportSource` interface lets dashboards and saved queries plug in later.
- `ADDED` **Caps** `max_report_schedules`, `max_report_recipients`, `min_report_interval_seconds`, `max_report_runs_per_day` (evaluation mode, `PlanLimitsRead`) and `PYCARET_REPORT_*` settings.
- `CHANGED` **UI placement.** The page sits in Settings > Automation (`#scheduled-reports`, redirect `/scheduled-reports`), not in the main nav, to avoid confusion with the existing Reports item.
- `DOCS` `monitoring/scheduled-reports` en+es; 33 help entries en+es.
- `TESTS` `test_analyst_reports.py` (47 incl. test_error_codes, passed in Docker), `ScheduledReports.test.tsx` and `scheduledReports.helpers.test.ts` (web: 18 files, 229 tests passed).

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

## ANALYST: viewer row security and embedding (`feat/studio-v2-bi-rls`)
- `ADDED` **Row security.** Rules map roles, users, groups or embeds to a mandatory row filter (`column eq|in values`) on a data source; values come from a member attribute, the viewer's role or id, or a fixed list. Enforced INSIDE the Ask-your-data executor (`Prepared.needs_security`, `executor.restrict`): filters, groups, counts, column facts and the LLM prompt only see allowed rows. Fails closed (`rls_no_policy`, `rls_attribute_missing`, `rls_column_missing`). Values are never interpolated (pandas `isin`; SQL path uses bound parameters).
- `ADDED` Seam for other BI branches: `pycaret_server.bi_security` (`viewer_for`, `viewer_view_as`, `viewer_from_embed`, `secure_frame`, `secure_sql`, `resolve`, `guard_raw_access`, `verify`, `embed_headers`).
- `ADDED` Routes (tag `bi-security`): `/workspaces/{ws}/rls/policies`, `/rls/policies/{id}`, `/workspaces/{ws}/rls/attributes[/{user}]`, `/workspaces/{ws}/rls/me`, `/workspaces/{ws}/rls/preview` ("view as"), `view_as=` on `/ask/schema|run`, `/workspaces/{ws}/embed-tokens`, public `/api/v1/public/embed/{token}/check|ask/schema|ask/run`.
- `ADDED` **Signed embed tokens** (`v1.<claims>.<HMAC-SHA256>`, key derived from `jwt_secret`): expiry, allowed parent origins (CSP `frame-ancestors`, Origin / Referer check), revocation, dies with its creator, attributes only from the signed claims.
- `CHANGED` Raw-read paths (`_require_profile_access`: profile, data doctor, validation, notebooks) refuse enforced viewers on a protected data source (`rls_raw_access_denied`).
- `ADDED` Caps (evaluation) `max_rls_policies` 10, `max_embed_tokens` 25; usage rows; settings `PYCARET_RLS_MAX_*`, `PYCARET_EMBED_MAX_TTL_SECONDS`, `PYCARET_EMBED_MAX_ORIGINS`.
- `INTERNAL` Migration `c4e8a2d6f0b7` (down `a8c2e4f6b1d3`): `rls_policies`, `member_attributes`, `embed_tokens`.
- `DOCS` `security/row-security`, `security/embedding` en+es; 15 error codes and 16 help entries en+es; Settings > Security cards.
- `TESTS` `test_bi_rls.py`, `RowSecurityCard.test.tsx`.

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
## ui-review (wave 3, branch feat/w3-ui-review)

No migration, no API change (web only).

### ADDED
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

### TESTS
- `components/ui/uiReview.test.tsx`, `i18n/glossary.test.ts`; existing tests updated for the renamed strings (deploy, models, studio, workspaces, settings, automation, productionPages, preflight, text, ProjectRuns).
