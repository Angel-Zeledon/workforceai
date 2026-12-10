# Design: LLM evaluation and monitoring (branch feat/studio-v2-llmeval, from INT18 3882a865)

Package `pycaret_server/llm_eval/`, API tag `llm-eval`, web `components/llmeval/`. Built on top of the LLM endpoints gateway (llmep): every model call (candidate and judge) goes through `llm_endpoints.internal.chat_once`, so budgets, concurrency caps, egress guard and usage rows apply. No new outbound path, no new dependency.

## 1. Evaluation
Data model (additive migration, one head on top of `e4b7a2c9d1f6`):
- `llm_eval_sets` (workspace, name unique per workspace, description, row count).
- `llm_eval_rows` (set, position, `input` text, `expected` text null).
- `llm_eval_runs` (set, workspace, status queued|running|succeeded|partial|failed|cancelled, `config` JSON = checks + judge, `budget_micro` cap, totals).
- `llm_eval_candidates` (run, label, endpoint alias, `system_prompt` = prompt version, status, rows_done, `summary` JSON).
- `llm_eval_results` (candidate, row, answer text capped 8k, pass/score per check, judge score/reason, latency, tokens, cost, error code).

Candidates differ by endpoint alias and/or system prompt, so "model A vs model B" and "prompt v1 vs prompt v2" are the same thing: up to 4 candidates per run, all scored on the same rows.

Scoring (`scoring.py`, pure): checks list, each `{type, ...}`: `exact`, `contains`, `regex`, `json_valid`, `json_schema`, `numeric` (abs and/or relative tolerance). Checks needing an expected answer are skipped (not failed) on rows without one. Row passed = every applicable check passed (null when none applied). Regexes: length cap, nested-quantifier and backreference refusal, subject capped (no ReDoS). JSON schema: own small validator (type, enum, required, properties, items, min/max, additionalProperties) because no jsonschema dependency.
LLM-as-judge (`judge.py`): optional, `{endpoint, rubric, pass_score}`. Prompt carries rubric, input, expected and the answer inside tags, told to treat them as data, after `redact_text` (keys, bearer tokens, URL credentials, emails, long digit runs). The judge must answer strict JSON `{"score": 0..1, "reason": "<=300 chars"}`; anything else is `judge_invalid` for that row (never guessed). The judge is advisory: it is reported next to, never inside, the deterministic pass rate. It cannot cause a side effect.

Run (`runner.py`): worker thread pool (2), per-candidate concurrency 2 (the gateway's per-user cap), retry on 429, stop on budget (endpoint monthly budget `llm_budget_exceeded` or the run cap `llm_eval_budget_reached`) -> `partial`. `reap_stale` repairs runs of a restarted server (called by the existing maintenance job).

Caps (settings `llm_eval_*`): rows per set (200, free 50), sets per workspace (50), input/expected chars (8000/2000), candidates per run (4), runs per workspace per rolling day (30, free 5), active runs per workspace (1), run budget cap USD (default 2, max 20, free max 2), max output tokens per call (512, max 2000), start rate limit per user per minute. Demo accounts: all writes blocked (`demo.RESTRICTED_ROUTES`) and a coded error in the service. Auth: viewer+ read (sets, results, monitoring); workspace writer creates sets and starts/cancels runs (the run is the writer's gateway usage); admin changes monitor settings and reads samples.

API (`/api/v1`): config; sets CRUD; `PUT sets/{id}/rows` (json rows or csv text, replaces); `POST sets/{id}/runs`; list/get/delete/cancel runs; `GET runs/{id}/results` (per candidate, paged, only_failed); `GET runs/{id}/compare` (rows side by side).

## 2. Monitoring
- `llm_usage` gets nullable booleans `empty`, `refusal`, `schema_failed` (null = not inspected: streams, embeddings) and `source` (`api` | `internal`; eval and llm-vs calls are `internal` and excluded from monitoring so tests never skew live traffic). Computed in `monitor.inspect` from the non-stream answer in `_run_plain`, passed through `Settlement` -> `finalize`. Refusal is a cheap en+es phrase heuristic (also `content_filter`, `message.refusal`), documented as an estimate.
- `llm_monitor_settings` per endpoint: `json_schema` (optional, enables schema-failure rate), `sample_rate` (0 = OFF, default; max 0.2), `sample_retention_days` (default 7, max 30), alert thresholds (error %, p95 ms, refusal %, empty %, schema-fail %, `min_calls`).
- `llm_call_samples`: only when sampling is on; prompt and answer pass `redact_text`, capped 4k chars, `expires_at` = created + retention, per-endpoint cap 500, purged by maintenance; admin can read and wipe.
- Aggregates `GET /llm-endpoints/{id}/monitor?days=`: daily calls, errors, p50/p95 (newest 20k ok rows, 60 s cache, rate limited like usage), tokens, cost, empty / refusal / schema-fail rates (over inspected calls).
- Alerts: `llm_alerts` (one per endpoint, kind, UTC day), evaluated by the maintenance job at most every 10 min over the last 24 h with `min_calls`; creating an alert fires the existing webhook event `llm.alert` (added to VALID_EVENT_TYPES) through `webhooks.fire_event_async`. Acknowledge via API. No email (drift email switches stay drift-only).

## UI
LLM panel gets a view switch Endpoints | Evaluation. Evaluation: sets list, set editor (table + paste CSV), run dialog (candidates, checks, judge, budget cap), run page (summary table, bar chart pass rate/latency/cost by candidate via PlotlyFigure, side-by-side rows). Endpoint detail gets a "Quality" section: daily chart (latency p50/p95, quality rates), settings (sampling off by default, thresholds, schema), alerts, samples (admin). HelpTips for set, check, judge, rubric, p95, refusal rate, sampling, retention. en + es.

## Open questions
- Judge persisted as LLMConsultation (AGENTS.md advisory rule)? Not done: the judge reads the endpoints gateway, writes only eval rows.
- Stream calls are not inspected (rates cover non-stream calls; the chart says so).
- Email alerts not included; webhook only.
