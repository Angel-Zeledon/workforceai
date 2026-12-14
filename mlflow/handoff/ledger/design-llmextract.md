# Design: zero-shot labeling and field extraction (llmextract)

Branch feat/studio-v2-llmextract (from INT18 3882a865). Package `pycaret_server/llm_extract/`, API `api/llm_extract.py`, web panel in the data profile ("Label & extract" tab).

## What
On a text column of a data source the user (a) classifies each row into labels they type (optional few examples) or (b) extracts fields they define (name, type text/number/date/enum, optional description). No training. Flow: **preview** on <=20 rows (token cost estimate + results, and accuracy when a true label column is chosen) -> **approve** (budget cap + privacy confirmation) -> **batch job** (row cap, one job per workspace at a time, daily workspace token cap, cancellable, resumable) -> **new dataset version** with added columns + confidence + "could not determine" flag.

## Routing and safety (AGENTS.md "LLM advisory feature")
- Every call goes through `LLMRouter.consult` with `redact=True` (prompt and answer are not stored in `llm_consultations`; type `text_extraction`), the workspace's own provider key, egress guard unchanged. No provider SDK import.
- The model never acts: its JSON goes through `validate_batch` (strict, ids server-assigned, labels must be in the allowed set, numbers/dates coerced or nulled, enum exact, text plain (links removed, control chars removed, capped, spreadsheet-formula prefix neutralised)). Nothing is executed or eval'd. The only effect is writing the user-approved output version, done by our code.
- Cell text is untrusted: sent as JSON data (`items:[{id,text}]`), cleaned with `clean_text` and capped (1000 chars), system prompt carries `UNTRUSTED_INPUT_RULE` plus a task-specific rule; the instructions (labels, fields) come only from the validated request, never from cells. An injected cell can at worst get a wrong label/null for its own row (ids and schema are enforced server-side).
- Privacy: preview/start show the provider name and "rows are sent to your AI provider". `confirm_privacy` required to start. Respect `LLMProviderSetting.config.allow_data_sharing == false` (refuse, coded `extract_sharing_disabled`). Option `mask_pii` (default on): emails, phone-like and long digit runs replaced by `[email]`/`[number]` before sending.
- Authz: schema/list/get need workspace membership (data-source access rules of ask-data, SQL role for DB sources). Writes live under `/llm/` (demo accounts blocked by prefix), need `_require_llm_caller` (no viewer/service account, per-user llm limit). Jobs visible to the creator and workspace admins; others get 404.

## Limits (settings, `extract_*`)
rows per job 5000; preview 20 rows (batches of 10 rows per call); text cap 1000 chars per cell; max labels 40; fields 12; examples 10; source file 50 MB; 1 active job per workspace (409 `extract_job_busy`); 2 worker threads per process; daily workspace token cap 2,000,000 (estimated tokens = chars/4 of prompt + answer; the provider reports no usage through the router); preview rate limit per user (10 / 5 min) and per workspace/day; budget_tokens (user) >= 1000, job pauses (`stop_reason=budget`) when the next batch would exceed it. Source changes (content hash) between preview and run -> 409 `extract_source_changed`.

## Data model (migration `llm_extract_jobs`, down_revision e4b7a2c9d1f6)
`llm_extract_jobs`: id, created/updated, workspace_id, data_source_id, user_id, job_id (queue row), mode classify|extract, text_column, spec JSON (labels/fields/examples/options, validated), status previewed|queued|running|paused|succeeded|failed|cancelled, stop_reason, source_hash, total_rows, done_rows, undetermined_rows, tokens_used, budget_tokens, preview JSON (rows with 120-char snippet, estimate, accuracy), results JSON (checkpoint `{row_index: {...}}`, written after every batch -> resume), error_code, output_dataset_id (+version), started_at, finished_at. Reversible.

## API (tag `llm-extract`)
- GET  /data-sources/{id}/extract/options -> columns (text candidates), limits, llm_available, provider, sharing_allowed
- POST /llm/data-sources/{id}/extract/preview -> job (status previewed) with preview rows, estimate, accuracy
- POST /llm/extract-jobs/{id}/start {budget_tokens, confirm_privacy, output_prefix?}
- POST /llm/extract-jobs/{id}/cancel | /resume {budget_tokens?}
- GET  /extract-jobs/{id}, GET /data-sources/{id}/extract/jobs, DELETE /extract-jobs/{id} (not while queued/running)
MCP: neighbours (ask-data, copilot) expose none -> no MCP tool.

## Output
Original cells copied verbatim (read as strings), added columns `<prefix>label|<field>`, `<prefix>confidence` (0..1), `<prefix>undetermined` (true/false). New `Dataset` version (trigger `llm_extract`), activated like a refresh (upload kinds `_activate`; others newest active snapshot). Documented caveat: refreshing a database/link source later reads the source again and starts without the added columns.

## UI
New tab on the data profile: step 1 pick text column + mode, labels / fields editors (HelpTips), options (mask PII, true label column), privacy note naming the provider; step 2 preview table + estimate + accuracy; step 3 approve (budget) -> progress bar, cancel/resume, link to the new version. en+es locales, errors en+es.

## Open questions
Real token usage is not exposed by the router (estimates only). Cost in money not shown (no price table for arbitrary models).
