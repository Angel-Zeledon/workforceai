# WAVE11-GENAIOPS report

Branch `feat/studio-v2-genaiops` (worktree `sv2-genaiops`), based on int20 `dc771df7`. Design: `design-genaiops.md`.

**Status.** Phase 1 (code, tests, docs, web UI) is committed in `738631f3`. Phase 2 is partial and committed as WIP on top of it (see "Phase 2" below). The controller said "haz las pruebas al final", so:
- no VPS run was submitted (`genaiops-py1` / `genaiops-ci1` were not submitted);
- no pytest, vitest, tsc or npm was run.

**Static checks that were run:**
- `ast.parse` on every changed `.py` file;
- pyflakes and `ruff check` on the changed Python files. The only findings left are the repo's usual fixture-import pattern (F401/F811 with `noqa`) and issues that were already there before this branch;
- `ruff format` on the files new to this branch. Pre-existing files keep their original formatting, so only my own lines changed;
- `json.load` of every changed JSON file, locales included;
- no control bytes below 0x20 other than TAB and LF in any changed file, and no CRLF;
- an offline cross-check of every `genai_*` code raised against the en and es `errors.json`: none missing, no orphans, and the placeholders only use params the raise site sends.

**Licensing.** This is our own implementation, written from the public behaviour descriptions. It adds no new dependency, Python or npm. No MLflow / Weave / Opik code, docs text or UI was copied, and the `mlflow` package is not used. The OTLP wire format is decoded by hand (`genai/otlp.py`) from the public `.proto` field layout.

## What was built

### 1. Prompt registry
- **Prompts per workspace:** a text template or chat messages (system, user, assistant, tool) with `{{ variables }}`, plus optional `model_settings` (JSON, at most 4 KB).
- **Immutable versions** with a commit message and content hash. Saving the same content as the latest version is refused (`genai_prompt_unchanged`).
- **Aliases:** up to 20 per prompt, lowercase, `latest` reserved. `PUT` creates or moves an alias, which is how you roll out or roll back.
- **Diff between two versions:** a line diff (equal, add or remove), the variables added and removed, and model settings changed (key, before, after).
- **Render:** fills the variables on the server and stores nothing. Missing variables are listed in `missing`.
- **Load by name for code:** `GET /workspaces/{ws}/genai/prompts/by-name/{name}?alias=|version=&app=`.
- **Lineage** (`genai_prompt_links`), which records where a version is used:
  - LLM evaluation runs: a candidate can now give `prompt: "name" | "name@3" | "name:production"` instead of `system_prompt`;
  - apps: from the `app=` parameter on load, or from the `service.name` of traces whose spans reference the version;
  - LLM gateway endpoints seen in those traces.
- **Client:** `client.prompts.load(ws, name, alias=..., app=...)` returns a `PromptVersion` with `.render(**vars)`, `.uri` and `.variables`.
- **Code:** routes in `api/genai_prompts.py`, logic in `genai/prompts.py`.

### 2. Tracing
- **OTLP/HTTP receiver** at `POST /api/v1/tracking/otlp/v1/traces`:
  - accepts JSON and protobuf, optionally gzip or deflate;
  - authenticates with API keys that have scope `track` (sent as `X-API-Key` or `Authorization: Bearer pck_...`);
  - takes the workspace from the key binding or the `X-Workspace-Id` header. A bound key with a different header gets 403;
  - refuses bodies over the byte cap (413) and requests with too many spans;
  - answers with an `ExportTraceServiceResponse` that reports partial success. Spans refused by a cap therefore do not make the exporter retry.
- **Attribute mapping** (`genai/ingest.py`):
  - GenAI semantic conventions (`gen_ai.*`, including the older prompt and completion events);
  - OpenInference (`openinference.span.kind`, `llm.*`, `input.value`, `output.value`);
  - `mymlflow.*`. Of these, `mymlflow.prompt = "name@3"` or `"name:alias"` links the span to a prompt version (an alias is resolved when the span is stored); `session.id`, `user.id` and `mymlflow.tag.*` are also read.
  - Span kinds are llm, retrieval, tool, chain, agent, embedding and other.
  - Cost is taken from an explicit attribute, otherwise from the workspace's LLM price overrides, otherwise from the built-in price table.
  - Keys that look like credentials are dropped. Payloads, attributes and events are capped.
- **Batches:**
  - spans of one trace can arrive in several batches, and the trace totals are recomputed each time;
  - spans an exporter re-sends are ignored.
- **Trace explorer API** (`api/genai_traces.py`):
  - list with filters: text search (name, input, output, trace id, session, user), status, source, service, span kind, prompt and version, feedback (up, down, any, none, judged), session, date range, minimum duration, and paging;
  - trace detail with the span tree (parent ids) and a timeline (`offset_ms` and `duration_ms`), the linked prompt per span, and feedback;
  - per-day stats: traces, errors, p50 and p95 latency, tokens, cost, thumbs;
  - config: caps, retention, traces today, OTLP path.
- **Client tracer:** `client.tracer(ws, service=...)` provides a `span()` context manager, a `@trace` decorator (sync and async, captures arguments and return value), `set_usage` and `traceparent()`. Spans are sent as OTLP JSON when the outermost span ends, and a failed export never raises.
- **The platform's own AI calls are traced:**
  - **AI advisor consultations** (`LLMRouter.consult` → `_trace_consult` → `tracer.record_llm_call`): model, tokens (the OpenAI and Anthropic providers now expose `last_usage`), latency and error. The prompt and advice text are kept only when the consultation itself is not redacted.
  - **"Ask your documents"** (`api/knowledge.py`): a `chain` trace with a "Retrieve passages" retrieval span (document names, pages, scores) and the answer status. It keeps no question, passage or answer text.
  - **Gateway calls with a W3C `traceparent` header** (`llm_endpoints/gateway.py::parse_traceparent`, `core.py::_trace_call`) are added to the caller's trace as an `llm` span: endpoint, model, tokens, cost, latency, fallback and request id, with no text. When the app's own spans for that trace arrive later, the trace's `source` changes from `gateway` to `otlp`.
  - Switch: `PYCARET_GENAI_TRACE_PLATFORM`.

### 3. Evaluation on traces
- **Human feedback** on a trace or span: a thumb (+1 or -1; a person's new thumb replaces their old one), a label, a comment and/or the corrected answer. The trace keeps thumbs counters. Feedback can be deleted by its author or a workspace admin.
- **LLM judge runs** (`genai/judge_jobs.py`):
  - run on up to 50 selected traces, one active run per workspace, rate limited;
  - use the same judge prompt and verdict parser as LLM evaluation (`llm_eval.judge`) and call through `llm_endpoints.internal.chat_once`, so endpoint budgets, caps and usage rows apply;
  - stop at their own budget (default 1 USD, max 20 USD);
  - use a person's corrected answer as the expected answer;
  - store each verdict as `source="judge"` feedback, and `trace.judge_score` is the mean of the latest verdict per judge. Verdicts are advisory and change nothing else;
  - can be cancelled. Runs left behind by a restart are failed by the maintenance job.
- **Export** as JSONL or CSV, using the explorer's filters (up to 5000 rows, rate limited). Each row has input, output, expected (from feedback), labels, comments, thumbs and judge score, so it can be used directly as an eval dataset.
- **Traces to an LLM evaluation test set:** a new set or an existing one. The expected answer is the corrected answer from feedback, the trace's output, or empty. The llm_eval caps on sets, rows and characters apply.

### 4. AI gateway lite
The gateway already exists (`llm_endpoints`: providers, fallback, budgets, rate limits, usage), so I only extended it:
- the `traceparent` join described above;
- prompt lineage for endpoints.

No second gateway was written.

### Caps, retention, maintenance
- **Evaluation account:** `max_traces_per_day` 1000 and `max_trace_retention_days` 14 (new `PlanLimits` fields, with defaults in `DEFAULT_PLAN_LIMITS["evaluation"]`). There is a new usage item, "LLM traces today" (`key="traces"`, `period="day"`).
- **Self-hosted:** retention is 30 days (`PYCARET_GENAI_TRACE_RETENTION_DAYS`) and there is no daily cap.
- **What the daily cap counts:** it refuses *new* traces. Spans of a trace that is already stored still land.
- **Scheduler job `system:genai-maintenance`** (every 15 minutes): purges expired traces (deleting spans and feedback explicitly) and fails judge runs that were left stale.
- **Kill switch** `PYCARET_GENAI_ENABLED`, plus `PYCARET_GENAI_MAX_*` caps on bytes, spans per request, spans per trace, payload characters, attributes, events, prompts, versions, template characters and export rows. Rate limits apply to ingest, judge starts and exports.

### Surfaces
- **OpenAPI:** tag `genai`, registered in `openapi.py`, with a summary on every route. `POST .../render` is a read-scope POST (`auth/scopes.py`).
- **Errors:** every new raised code has en and es strings in `errors.json`. Values that are only stored (`genai_judge_*` error codes, verdict labels) are translated in the UI namespace instead.
- **Migration `a4d9e2c7f1b8`** (down revision `f1a3c5e7b9d2`, single head): 8 tables, reversible, plain types that work on SQLite and Postgres.
- **MCP read tools:** `list_prompts`, `get_prompt`, `list_traces` and `get_trace` (scope `read`; inputs and outputs cut to 2000 characters). They are documented in `docs/{en,es}/mcp/server.mdx`.
- **Client** (`packages/sdk-python/mlflow_es/genai.py`): `client.prompts`, `client.traces`, `client.tracer()`.
- **Docs** (en + es): `apps/site/content/docs/{en,es}/api/prompts.mdx` and `api/llm-tracing.mdx`, added to `nav.ts`.
- **Web UI:** see the next section.
- **Release notes:** appended to `docs/revamp/release_notes_pycaret4.md` (Added, Tests, Internal).

## Web UI
The Models page (`pages/RegisteredModels.tsx`) gets two new tabs, **Prompts** and **Traces**. Components are in `components/genai/`, the API client is `api/genai.ts`, and the strings are in a new i18n namespace `genai` (en + es). There are 15 new "?" HelpTips in `help/workspace.json`, all at most 320 characters.

- **Prompts tab:**
  - list and search;
  - a create / new version dialog (text or chat, detected variables, model settings validated as JSON);
  - a detail view with versions, aliases (production / staging quick buttons), a coloured diff, "Try it" (render), "Where it is used" (lineage) and a "Use in code" curl.
- **Traces tab:**
  - a strip with today vs the cap, retention and 7 days of stats;
  - a "Send traces" panel with the OTLP endpoint and the standard `OTEL_EXPORTER_OTLP_*` variables;
  - filters, a paged table and row selection;
  - writer-only bulk actions: score with a judge (polls progress, lists recent runs, cancel) and add to a test set;
  - export as JSONL or CSV.
- **Trace detail:** a span tree combined with a timeline, step details (model, tokens, cost, input/output, attributes, events, linked prompt), feedback (thumbs, label, comment, expected answer) with judge verdicts, and delete.
- **Usage page:** a "Traces today" row (`period: 'day'`, `Activity` icon). The `types.ts` `UsageItem` / `PlanLimits` types are updated.
- **Roles:** viewers read and export. Writers act. A feedback entry can be deleted by its author or a workspace admin.
- **Rules followed:** no SDK / Python / pycaret wording, no plan gating, no emojis, lucide icons.

## Tests (written, not run)
- `services/api/tests/test_genai_prompts.py`:
  - versions, unchanged refusal, aliases (create, move, reserved, missing version, delete), load by alias, version or latest, with app lineage;
  - diff, render, chat prompts, validation, name rules and duplicates;
  - roles (viewer, outsider), demo block, kill switch, prompt and version caps;
  - an eval candidate given by prompt reference (lineage `eval_run`; prompt plus system prompt refused; unknown prompt gives 404);
  - migration reversibility and single head; `parse_ref`.
- `services/api/tests/test_genai_traces.py`:
  - OTLP JSON (tree, kinds, tokens, cost, prompt link, app lineage, credential attribute dropped, all filters, stats, config);
  - batches and retries; protobuf (hand-encoded) with gzip;
  - auth and workspace rules (read key refused, Bearer form, unbound key with and without header, mismatch, 415, 400, 413 bytes, 413 spans);
  - daily cap and span cap as partial success;
  - feedback rules, export JSONL and CSV, test set (new and append), deleting feedback and trace;
  - a judge run against the fake upstream (scores, verdict rows, budget refusal, too many traces);
  - platform traces (nesting, redaction) and the platform switch-off;
  - a gateway `traceparent` span (no text; later app spans join the trace; no header means no trace);
  - retention purge.
- `packages/sdk-python/tests/test_genai.py`: load, render, alias, create validation, the tracer payload (nesting, `traceparent`, resource, attributes), errors and failed exports, async decorator, traces resource.
- `packages/mcp-server/tests/test_tools.py`: the catalogue includes the 4 new read-only tools, plus a GET mapping test.
- - `apps/web/src/components/genai/Genai.test.tsx` (it mocks API modules with `vi.mock`, like the existing tests):
  - the prompt list, with viewers read-only;
  - the exact create body;
  - model settings JSON validated on the client;
  - diff line colours;
  - the trace filter query string;
  - trace rows, filters and selection;
  - span tree order.

## Phase 2 (controller: online evaluation, settings, masking) - WIP, stopped on the wrap-up order

The controller ordered a wrap-up while this was in progress. Everything is committed as WIP on top of `738631f3` (see the git log). Only static checks were run: `ast.parse`, `ruff check` on the changed source files (clean), `json.load`, and no CRLF or control bytes. Nothing was executed except one ad-hoc sanity check of the masking regexes (below).

### DONE (backend; written, not tested)
- **Release notes:** `docs/revamp/release_notes_pycaret4.md` is restored to the base (`dc771df7`). Its text is in "Release-note text" below.
- **Migration `a4d9e2c7f1b8` (edited in place, not integrated yet):**
  - new column `genai_traces.project_id` (FK projects, SET NULL, indexed);
  - new column `genai_feedback.online_rule_id`;
  - new tables `genai_online_rules`, `genai_online_alerts`, `genai_workspace_settings`, `genai_app_projects`, `genai_mask_rules`;
  - the downgrade is complete. The test expects 13 genai tables now.
  - Matching models are in `genai/models.py`.
- **Config:**
  - `genai_trace_max_retention_days` (365);
  - `genai_online_enabled`, `genai_online_settle_seconds` (60), `genai_online_max_per_tick` (20), `genai_online_interval_seconds` (120);
  - `genai_max_online_rules` (20), `genai_max_mask_rules` (50).
- **Masking engine, `genai/masking.py`:**
  - detectors: email, phone (8-15 digits; dates, IPs and plain numbers are excluded), card (13-19 digits plus the Luhn check), IBAN (mod-97), id_number (US SSN, Spanish DNI and NIE with the check letter), IPv4, and the workspace's own regex;
  - own regex limits: at most 300 characters, rejected if it nests quantifiers, uses backreferences or matches the empty string. The error is `genai_mask_rule_invalid` with `reason` set to one of `pattern_required`, `pattern_too_long`, `pattern_too_complex`, `pattern_syntax`, `pattern_matches_empty` or `detector`;
  - detectors run in a fixed order, and a rule can be limited to one app;
  - a one-off sanity run over sample text masked every positive and kept dates, a decimal, a plain id and a Luhn-failing number readable.
- **Masking on ingest, `genai/ingest.py`:**
  - the workspace's enabled rules run on span input and output, error messages, string attribute values and event attributes, for every source (OTLP, client, platform, gateway);
  - attributes that only name things (app, model, prompt, kinds, endpoint) are left alone;
  - each masked span gets `mymlflow.masked` set to the number of matches.
- **Per-workspace retention, `genai/service.py`:**
  - `retention_days` is the workspace's own setting or the server default, clamped to `max_retention_days`, which is the server max lowered by the license's `max_trace_retention_days`;
  - the purge now deletes by `created_at` older than each workspace's current retention, so lowering the setting removes older traces at the next run and raising it keeps them;
  - the API `expires_at` is computed from the current setting;
  - the purge test was updated to match.
- **Per-project trace visibility:**
  - `trace_scope`, `scoped`, `can_see` and `require_visible` limit traces of an app mapped to a project to workspace admins and that project's members, meaning people explicitly added to the project;
  - traces are stamped with `project_id` at ingest from `genai_app_projects`;
  - it is enforced on list, stats, export, get, delete, feedback, test sets from traces and judge runs, so the MCP tools are covered through the API. A restricted trace answers 404;
  - the list has a new `project_id` filter.
- **Docs:** the `api/llm-tracing.mdx` pages (en and es) describe online evaluation, workspace settings and masking, written by the docs agent from my contract.
  - The docs are ahead of the code: the routes below do not exist yet.
  - The docs say "people who can read that project"; the code means "explicit project members". Fix one or the other.
- **Web:**
  - `api/genai.ts`: types and client calls for every phase-2 route;
  - `helpers.ts`: request-body builders;
  - `TraceSettingsPanel.tsx.wip`: retention, app-to-project mapping, the masking rules list and form, and the test box. It was renamed to `.wip` so typecheck, lint and vitest skip it, because its i18n keys and HelpTip ids do not exist yet.

### NOT DONE
- **Routes, planned in a new `api/genai_settings.py`:**
  - `GET` and `PUT /workspaces/{ws}/genai/settings`, `PUT .../genai/app-projects`, `GET .../genai/services`;
  - masking-rule CRUD plus `POST .../genai/masking-rules/test`;
  - online-rule CRUD and `GET /genai/online-rules/{id}/series`;
  - `GET .../genai/online-alerts` and `POST /genai/online-alerts/{id}/resolve`;
  - their OpenAPI summaries and `test_workspace_bound_keys` and `test_public_api` coverage.
- **Online evaluation worker, `genai/online.py`:**
  - deterministic sampling per rule and trace (a hash of rule id and trace id against `sample_rate`);
  - the settle delay and a `cursor_at` cursor;
  - per-tick and daily budget caps, with `last_error` set to `genai_online_budget_reached` or `genai_online_judge_failed`;
  - the verdict as judge feedback with `online_rule_id`, reusing `judge_jobs.trace_io` and `_record` plus `refresh_judge_score`;
  - alert open and auto-resolve on the mean of the latest N verdicts in 24 h, firing `genai.alert`, which needs adding to `VALID_EVENT_TYPES`;
  - the scheduler job.
  - The tables and config exist; none of this code does.
- **Error codes:** `genai_mask_rule_invalid` (raised by `masking.compile_pattern`) is now in `errors.json` en and es. These 9 are not, because nothing raises them yet: `genai_retention_invalid`, `genai_project_not_found`, `genai_too_many_mask_rules`, `genai_mask_rule_not_found`, `genai_online_rule_invalid`, `genai_too_many_online_rules`, `genai_online_rule_name_taken`, `genai_online_rule_not_found`, `genai_online_alert_not_found`.
- **Web:**
  - finish and mount `TraceSettingsPanel` with its i18n and HelpTips;
  - an online-evaluation view with the rules form, the series chart (PlotlyFigure) and the alerts list;
  - the lock badge on restricted traces and an "online" marker on verdicts;
  - `genai.alert` in the webhook event list (`pages/Webhooks.tsx`, which does not list `llm.alert` either);
  - web tests.
- **Backend tests:** masking (detectors, per-app scope, the test endpoint, ingest masking), retention setting and clamp, visibility (a member outside the project gets 404 on list, get and export; an admin sees everything), and online rules (sampling, budget, alerts).
- **Skipped as instructed:** OTLP metrics and gRPC.
- **Still open from phase 1:** prompts as managed system prompts for the platform's own features.

## Release-note text (for whoever owns `docs/revamp/`; moved out of the archive per CLAUDE.md)

- `ADDED` — **GenAI ops: prompt registry (Wave 11).** Prompts per workspace (text template or chat messages with `{{ variables }}`, optional model settings), immutable versions with commit messages, aliases (`production`, `staging`...; moving one is a rollout or rollback), line diff between versions (plus variables and model settings changed), server-side render, load by name for code (`GET /workspaces/{ws}/genai/prompts/by-name/{name}?alias=|version=&app=`) and lineage (evaluation runs, apps, LLM endpoints that used a version). Routes in `services/api/pycaret_server/api/genai_prompts.py`, logic in `genai/prompts.py`; OpenAPI tag `genai`. Own implementation, no new dependency.
- `ADDED` — **GenAI ops: LLM tracing.** OTLP/HTTP trace receiver at `POST /api/v1/tracking/otlp/v1/traces` (JSON and protobuf, gzip; own wire decoder in `genai/otlp.py`), API keys with scope `track`, workspace from the key binding or `X-Workspace-Id`. Spans map GenAI semantic-convention, OpenInference and `mymlflow.*` attributes to kinds (llm, retrieval, tool, chain, agent, embedding), tokens, cost (endpoint prices), input/output; `mymlflow.prompt` (`name@3` / `name:alias`) links a span to a prompt version; credential-like attributes are dropped. Caps answer as OTLP partial success. Explorer routes (filters, search, tree + timeline, per-day stats) in `api/genai_traces.py`.
- `ADDED` — **The platform's own AI calls are traced.** AI advisor consultations (`LLMRouter.consult`) and "Ask your documents" (retrieval span + answer) write `source=platform` traces without the question, passages or answer text; LLM endpoint gateway calls that carry a W3C `traceparent` are added to the caller's trace as an `llm` span with model, tokens, cost and latency only (`llm_endpoints/gateway.py::parse_traceparent`, `core.py::_trace_call`). Switch: `PYCARET_GENAI_TRACE_PLATFORM`.
- `ADDED` — **Evaluation on traces.** Human feedback per trace or span (thumbs, label, comment, corrected answer), LLM judges on selected traces through an LLM endpoint (rubric, budget, advisory verdicts stored as feedback; worker thread `genai/judge_jobs.py`), JSONL/CSV export with feedback, and LLM evaluation test sets built from traces (expected = corrected answer, trace output or empty). LLM evaluation candidates accept `prompt` (`name`, `name@3`, `name:production`) instead of `system_prompt` and record the run in the prompt's lineage.
- `ADDED` — **Trace caps and retention.** Evaluation accounts: `max_traces_per_day` 1000 and `max_trace_retention_days` 14 (new `PlanLimits` fields; "LLM traces today" usage item with `period="day"`); self-hosted: `PYCARET_GENAI_TRACE_RETENTION_DAYS` (30), no daily cap. Expired traces are purged by the scheduler job `system:genai-maintenance` (every 15 min), which also fails judge runs left behind by a restart. Kill switch `PYCARET_GENAI_ENABLED`; size caps `PYCARET_GENAI_MAX_*`.
- `ADDED` — **Web app: Prompts and Traces tabs on the Models page**, MCP read tools `list_prompts`, `get_prompt`, `list_traces`, `get_trace`, client `client.prompts`, `client.traces`, `client.tracer(...)` (span context manager, decorator, `traceparent()`), docs `api/prompts` and `api/llm-tracing` (en + es).
- `TESTS` — **GenAI ops** (`services/api/tests/test_genai_prompts.py`, `test_genai_traces.py`, `packages/sdk-python/tests/test_genai.py`, MCP `test_tools.py`): versions, aliases, diff, render, caps, roles, demo block, kill switch, eval candidates by prompt reference, OTLP JSON and hand-encoded protobuf + gzip, auth and workspace rules, daily and span caps as partial success, feedback, export, test sets, judge runs against the fake upstream, platform and gateway traces, purge, and migration `a4d9e2c7f1b8` reversibility.
- `INTERNAL` — **Migration `a4d9e2c7f1b8` (GenAI ops, after `f1a3c5e7b9d2`):** tables `genai_prompts`, `genai_prompt_versions`, `genai_prompt_aliases`, `genai_prompt_links`, `genai_traces`, `genai_spans`, `genai_feedback`, `genai_judge_jobs`; reversible on SQLite and Postgres.
- `ADDED` — **(phase 2, partial) Masking rules on trace ingest** (email, phone, payment card with Luhn, IBAN, SSN/DNI/NIE, IPv4, own regex; per app), **per-workspace trace retention** within the license limit, and **per-app project visibility** of traces (`genai/masking.py`, `genai/service.py`). Routes and online evaluation pending.

## Owner decisions to confirm
1. **"Ask your documents" traces keep no text.** They keep no question, passage or answer, because any member may ask and every member reads traces; only steps, timings, document names, scores and the outcome are kept. AI advisor traces keep the text only when the consultation itself is not redacted, which is the same rule as the consultation history.
2. **Gateway spans are metadata only** (model, tokens, cost, latency). Prompts and answers that pass through the gateway are never written to traces.
3. **Traces sent by apps are not redacted.** Every workspace member, viewers included, can read their inputs and outputs, which is the same visibility as other workspace data.
4. **Viewers cannot give feedback.** Feedback, judges, test sets and deletes need a workspace writer, and demo accounts are read-only.
5. **The daily cap refuses new traces only.** Spans that extend a trace already stored are accepted, so a trace is never cut in half at midnight.
6. **Loading a prompt by name with `app=` records lineage.** This is a small write, and it also happens when the caller is a viewer or uses a read key.

## Session 2026-12-09 (Mac)

Branch `feat/studio-v2-genaiops`, worktree `.worktrees/sv2-genaiops`, on top of `5edb06110`. Static checks only (ast.parse with warnings as errors, ruff F/E9, json.load of every changed JSON, no control bytes, no conflict markers, one alembic head). Nothing was executed: no pytest, no vitest, no tsc.

### Built (phase 2 is now complete)
- **Online evaluation worker `genai/online.py`**
  - Two judge kinds. `llm`: an LLM endpoint grades the answer through `llm_endpoints.internal.chat_once` (endpoint budget, rate limit, usage rows apply) with the existing strict-JSON judge. `heuristic`: no model call, no cost. Checks: `answer_present`, `no_error`, `latency_under_ms`, `cost_under_usd`, `contains`, `not_contains`, `matches` (the `matches` regex reuses the masking compile limits).
  - Deterministic sampling per rule and trace (sha256 against `sample_rate`). Settle delay, a `cursor_at` cursor claimed atomically (compare-and-set), so two processes never score the same trace. Only traces created after the rule are scored.
  - Caps: `genai_online_max_per_tick` per rule per run, the rule's daily USD budget (resets 00:00 UTC), and the evaluation account's `max_online_evals_per_day` (200, model-judged verdicts only) plus `max_online_rules` (3). A reached cap or budget pauses the rule until the next day and sets `last_error` (`genai_online_budget_reached` / `genai_online_cap_reached`); traces arriving while paused are skipped, not queued. Three failed judge calls stop a run (`genai_online_judge_failed`).
  - Verdicts are `genai_feedback` rows (`source=judge`, `online_rule_id`), with `refresh_judge_score`.
  - Alerts: mean of the latest `alert_min_samples` verdicts in 24 h under `alert_below` opens one alert per rule and fires webhook `genai.alert` (added to `VALID_EVENT_TYPES`); it auto-resolves when the mean recovers; it can also be resolved by hand.
  - Scheduler job `system:genai-online` (every `genai_online_interval_seconds`), registered in `app.py`; the app is passed with `online.set_app(app)`.
- **Routes, `api/genai_settings.py`** (tag `genai`, summaries, docstrings)
  - `GET/PUT /workspaces/{ws}/genai/settings`, `PUT .../genai/app-projects` (re-stamps stored traces), `GET .../genai/services`.
  - Masking-rule CRUD and `POST .../masking-rules/test` (stored rules or a draft; any member may test).
  - Online-rule CRUD, `GET /genai/online-rules/{id}/series`, `GET .../online-alerts`, `POST /genai/online-alerts/{id}/resolve`.
  - Management is workspace-admin only (`genai_admin_required`); everyone reads; demo accounts are blocked; resolving an alert needs a workspace writer.
- **Error codes en+es:** the 9 pending codes plus `genai_admin_required` and the stored `last_error` texts (`genai_online_budget_reached`, `genai_online_cap_reached`, `genai_online_judge_failed`, `genai_online_rule_stopped`).
- **Web**
  - `TraceSettingsPanel.tsx` is un-wipped and mounted.
  - New `OnlineEvalPanel.tsx`: rules with last-24 h stats, spend, open alert and `last_error`; add/edit dialog for both judge kinds; series chart (PlotlyFigure); alerts list with resolve; delete confirm.
  - `TracesPanel` has three sections (Traces / Online evaluation / Settings) in `?view=`.
  - Help tips (<= 320 chars, en+es): `genaiAppProject`, `genaiMaskDetector`, `genaiMasking`, `genaiOnline`, `genaiSampleRate`, `genaiOnlineBudget`, `genaiOnlineAlert`, `genaiHeuristic`, `genaiPassScore`.
  - i18n `genai.json` en+es (plurals only `_one`/`_other`). `genai.alert` added to the webhook event list.
  - Vitest: `OnlineEval.test.tsx`.
- **SDK / MCP (read only):** `client.traces.online_rules/online_series/online_alerts`; MCP tool `get_online_evaluation`. Docs en+es: `api/llm-tracing` (rule kinds, caps, roles, wording fixed to "members of that project") and `mcp/server`.
- **Tests (written, not run):** `services/api/tests/test_genai_settings.py` (retention, purge on lowering, project visibility 404 vs admin/member, masking CRUD/validation/test box/ingest masking, sampling, heuristics, rule validation/caps/roles, tick behaviour, series, alerts open/auto-resolve/manual, settle delay, per-tick cap, kill switch, LLM judge with the fake upstream and budget pause, evaluation cap, OpenAPI tag, migration up/down); MCP and SDK tests.

### Migration
- New `669f2c9722ec`, `down_revision = a4d9e2c7f1b8`. Adds `genai_online_rules.kind` (server default `llm`), `heuristic`, `heuristic_param`. Reversible (batch alter). The uniqueness of the id was checked with `git grep` over `refs/heads/feat/studio-v2-*`: not found. `a4d9e2c7f1b8` is unchanged, with `down_revision f1a3c5e7b9d2`; the integrator re-chains it.

### New env vars / limits
- `PYCARET_GENAI_ONLINE_INTERVAL_SECONDS` (already in config, now used). No other new env var.
- Plan limits: `max_online_evals_per_day` (evaluation 200) and `max_online_rules` (evaluation 3), also in the billing limits read model and `types.ts`.
- New dependencies: none.

### Not done / seams
- No usage-page item for online evaluations (only the plan limit fields); no lock badge on restricted traces and no "online" marker on verdicts in the trace detail UI.
- `docs/revamp/` was not touched; release-note text is in `release-notes-int21.md`.
- Nothing was run, so expect fixes after the campaign. Most likely spots: DOM labels in `OnlineEval.test.tsx`, `mymlflow.masked` count in `test_masking_applies_when_traces_are_stored`, and `fire_event_async` in the alert tests.
- The scheduler needs `online.set_app(app)` for LLM rules (done in the lifespan); heuristic rules run without it.

### Decisions for the owner
1. Online rules are admin-managed (they spend budget and send trace text to a model); writers can only resolve alerts.
2. A paused or over-cap rule skips traces instead of building a backlog.
3. The evaluation cap counts model-judged verdicts only; rule-based checks are free and uncapped.

### Follow-up 2026-12-09 (Mac): the three not-done items
- **Usage page:** new usage item `online_evals` ("Online evaluations today", model-judged verdicts today vs `max_online_evals_per_day`, period day) in `api/billing.py`, `types.ts`, `UsagePlan.tsx` (label, icon, help `workspace.quotaOnlineEvals`), en+es. Pytest assertion added in `test_evaluation_limits.py`.
- **Lock badge:** `RestrictedBadge` ("Project only", tooltip explains who sees it) on rows of the trace list and in the trace detail header, from `project_id`.
- **Online marker:** verdicts written by an online rule show an "Online" pill in the trace detail (`online_rule_id`).
- **Vitest:** two tests in `Genai.test.tsx` (lock in detail and list; "Online" pill only on the online verdict).
- **Owner rule (Docker only):** after this order nothing ran on the host. Before it, in the main task, I ran on the host `python3` ast/json checks and `uvx ruff` (static, read-only, no servers or tests); none of it was run since. These edits were made with the file tools only, so they have no static check yet. Run `ast.parse`, `json.load` and the suites in the Docker campaign.

## Branch tests (Docker) 2026-12-09

Branch runs cancelled (genaiops-py1, genaiops-py2, genaiops-ci1 never started, queued behind other jobs); covered by campaign c1. No fixes made.
