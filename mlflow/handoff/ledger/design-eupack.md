# design-eupack: EU compliance pack (documentation support, not legal advice)

Branch feat/studio-v2-eupack. Market research row 12; "lo minimo que falta" items 3 (data location, subprocessors, DPA), 4 (ignored here: status/SLA is another task), 6 (offline models proof).

## What exists today (read before designing)

- Prediction logging: EXISTS. Every call to `/deployments/{slug}/predict` (and the alias route, batch, external ingestion) writes a `prediction_logs` row: request_id, n_rows, latency, status, error, up to 50 input rows (`request_sample`), up to 50 outputs (`response_sample`), user_id, created_at. `GET /deployments/{id}/prediction-logs` pages it (any member). Bytes per day are capped by plan (`max_log_bytes_per_day`). MISSING: a per-deployment switch, retention (rows are kept forever), PII masking, any export. Drift monitoring reads `request_sample`.
- PDF machinery: `model_report/pdfdoc.py` (hand-written PDF, Helvetica/WinAnsi, no dependency, max 6 pages) + `model_report/facts.py` (dataset facts, metrics, explain, fairness per trial). Reused as is.
- Fairness is stored on `trials.fairness`, explainability on `trials.explain`, drift in `drift_reports`/`drift_alerts`/`ScheduledJob(kind=drift_monitor)`, approvals in `approval_workflows`, promotion in `registered_model_versions.promoted_by/promoted_at`.
- Demo accounts are blocked per route through `demo.RESTRICTED_ROUTES`.
- Hosting facts in the repo: none about the datacenter or country. Subprocessors: the repo shows an SMTP provider (OPERATIONS.md example uses Hostinger), optional ONVO/Stripe billing, optional Google login, optional LLM providers chosen by the customer. Nothing is hard-wired as a vendor list, so the site gets PLACEHOLDERS for the owner.
- Offline models (verified in code): the exported `predict.py` imports only joblib/pandas and reads local files; the kit `app.py` makes one kind of outbound call, the optional monitoring POST, which stays off unless `MLFLOW_MONITOR_URL` and `MLFLOW_MONITOR_KEY` are set. Dependencies must be installed once (pip), after that no internet is needed. The statement is worded that way and nothing stronger.

## Data model (one migration, reversible, SQLite + Postgres)

Table `deployment_compliance` (one row per deployment, created lazily on first PUT):
- `deployment_id` unique FK CASCADE, `workspace_id` FK CASCADE.
- Model card fields filled by the user: `intended_use`, `out_of_scope`, `limitations`, `human_oversight`, `contact` (Text, each capped 4000; contact 300).
- Risk self-assessment: `risk_answers` JSON (`{question_id: yes|no|unsure}`), `risk_category` (prohibited|high|limited|minimal|null), `risk_version` (questionnaire version), `risk_assessed_at`, `risk_assessed_by` (FK users SET NULL).
- Record keeping: `rk_inputs` bool default true (today's behaviour), `rk_outputs` bool default true, `rk_retention_days` int null (null = keep, same as today), `rk_masked_columns` JSON list (max 50 names), plus created_at/updated_at.
No row = today's behaviour exactly (inputs and outputs logged, kept forever, no masking).

## API (all under /api/v1, tag `compliance`)

| Route | Role | Notes |
|---|---|---|
| GET `/deployments/{id}/compliance` | any member | editable fields + risk result + record-keeping settings + plan caps |
| PUT `/deployments/{id}/compliance` | workspace writer (editor+) | intended use, limitations, out of scope, oversight, contact; not demo-blocked (plain text, no external effect) |
| GET `/compliance/risk-questionnaire?lang=` | any signed-in | questions, options, version, EUR-Lex links |
| PUT `/deployments/{id}/compliance/risk` | writer | answers -> category + obligations + notes (stored with who/when) |
| GET `/deployments/{id}/model-card?lang=` | any member | JSON card, rate limited |
| GET `/deployments/{id}/model-card.pdf?lang=` | any member | PDF, same builder data, rate limited, 2 MB cap |
| PUT `/deployments/{id}/record-keeping` | workspace ADMIN | inputs/outputs on-off, retention days (<= plan cap), masked columns. Demo blocked (it is a schedule-like setting, like drift-settings) |
| GET `/deployments/{id}/records/export?format=csv|jsonl&since&until&limit` | workspace ADMIN | streamed, capped at `PYCARET_RECORD_EXPORT_MAX_ROWS` (default 100000 rows, hard max), `X-Export-Truncated` header, applies masking again on the way out, rate limited |

Roles: view = any member (including viewers); edit documentation = writer; change what is stored about people and export records = admin. Demo accounts: GET works; the record-keeping PUT and the export are blocked (`demo.RESTRICTED_ROUTES`), the documentation PUTs are allowed (no external effect, rows deleted with the demo account).
Plan gating (neighbour pattern, `PlanLimits`): new `max_record_retention_days` (free 30, pro 365, team 1095, self-hosted none beyond `PYCARET_RECORD_RETENTION_MAX_DAYS`, default 3650). Everything else (card, checklist) is on every plan. 402 `record_retention_over_plan` when asked for more.
Error codes (en+es in `errors.json`): `compliance_text_too_long`, `compliance_unknown_question`, `compliance_bad_answer`, `record_retention_invalid`, `record_retention_over_plan`, `record_masked_columns_invalid`, `record_export_bad_range`, `record_export_format_invalid` (reuse of existing `deployment_not_found`, `deployment_status...`).

## Logging changes (the part that touches the predict path)

`compliance/records.py`: `settings_for(db, deployment)` (tiny cached read), `mask_rows(rows, masked)` (replaces masked column values by `"***"`, case-insensitive match), `logged_inputs(db, d, rows)` used by `_log_sample` (returns None when `rk_inputs` false; masking happens BEFORE the byte budget claim and the insert, so the clear value is never stored), `logged_outputs(...)`. Same helper in external ingestion and challenger shadow logs (grep showed PredictionLog is written in deployments, external_deployments).
Retention: scheduler system job `schedule_record_retention` (daily, idempotent) deletes `prediction_logs` older than the deployment's `rk_retention_days`, in batches of 5000, only for deployments with a setting.
Side effect to tell users (HelpTip + copy): with inputs off, drift monitoring has nothing to read; a masked column is constant in the drift window so it can never alert.

## Model card (documentation, not a certificate)

Built from stored data only (no model loading, no LLM): deployment + registered version + trial + run snapshot. Sections: identity; intended use and limitations (user text); training (who, when, run/trial ids, pipeline steps, validation folds/strategy/train size); data (source name, kind, rows, features, target, date range, class balance, data warnings; profile reuse of `model_report.facts._dataset_facts`, sampled at 50k rows); performance (metrics + baseline); explainability (top features by stored importance); fairness (stored analysis summary, or "not run"); monitoring (drift schedule on/off, last drift status, open alerts, predictions served, since); approvals (promoted by/at, executed approvals with approver names); risk self-assessment result; record keeping. Every missing part is listed in `missing` and said so in the PDF (like the existing report). Users are shown by display name only (no emails) in the card. Footer: "documentation support, not legal advice". JSON has `schema_version: 1`.

## UI (apps/web)

New deployment tab "Compliance" (`DeploymentDetail`, `?tab=compliance`) with three cards: Model card (preview of the sections, buttons PDF en/es + JSON, edit form for the five text fields, viewers see read-only), AI risk self-assessment (stepper questionnaire, result with category chip, obligations list, EUR-Lex links, banner "self-assessment, not legal advice"), Record keeping (admin form; non-admins see current settings; export button with format select). HelpTip on: model card, risk category, high-risk, retention, masking, record keeping, PII. Texts in `deploy.json` (+ `help/deploy.json`), en+es. Reuse Card, Tabs, HelpTip, StatusChip, errorMessage.

## Site (apps/site, en+es docs)

New docs page `security/trust` (en and es): data location (placeholder block marked for the owner), subprocessors table (placeholder rows), security measures (only what the existing security overview and code show, linking it), DPA template download (`public/docs/dpa-template-en.md`? see open question) marked "template, review with counsel", offline models statement (verified), self-assessment pointer. Added to docs nav. Site build is not covered by vpsci; I cannot build it locally (no npm install), so the page is checked by reading the nav/frontmatter conventions only.
DPA template: a short GDPR Art. 28 processor agreement skeleton served as a static file `/docs/downloads/dpa-template.docx`? No dependency to build docx, so it is `.md` text (also readable in any editor) in en and es. Clear banner at the top.

## Limits and abuse

Card/PDF: 20 per 10 min per user (`rate_limit_model_card`). Export: 5 per 10 min per user, 100k rows max, one query streamed in chunks of 1000 with `yield_per`, own short-lived session (the request session is closed before streaming). Text fields capped; masked columns <= 50 names of <= 128 chars; questionnaire answers must be known ids.

## Open questions for the owner

1. Where is the service physically hosted (provider, country, region)? The site page has a placeholder. Hostinger VPS region is not in the repo.
2. Subprocessor list: which vendors do we actually use in production (hosting, email SMTP, ONVO/Stripe, Google login, backups location)? Placeholders only.
3. Contact for privacy/DPA (the site uses sales@mlflow.es for security reports today). Is there a dpo@/privacy@ mailbox?
4. DPA template text is a generic Art. 28 skeleton written by us; counsel must review before it is offered. Do you want it downloadable before that review (it is marked as template)?
5. EU AI Act application dates for high-risk obligations moved (the Digital Omnibus proposal). The app avoids dates and links to EUR-Lex; confirm you want it that way.
6. Default for new deployments stays "log inputs and outputs, keep forever" (today's behaviour, no surprise). Do you want the hosted default changed to a retention (for example 180 days) for new deployments?
7. Retention caps per plan (30/365/1095 days) are placeholders like the other plan limits.
8. Masking replaces values with `***` (irreversible). Hashing instead (keeps drift on categories) is possible; we chose the simpler and safer option.
9. Questionnaire wording is ours, based on Regulation (EU) 2024/1689 articles 5, 6, 50 and Annex III; counsel should check the lists before we market it as an "AI Act checklist".
