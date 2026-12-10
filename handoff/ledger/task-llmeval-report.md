# Task LLMEVAL report: submitted, awaiting controller

Branch feat/studio-v2-llmeval, worktree sv2-llmeval, HEAD 94cc2fb5 (from INT18 3882a865). Design: design-llmeval.md.

## VPS runs
- llme-py1 (pytest, committed HEAD): test_llm_eval_scoring.py, test_llm_eval.py, test_llm_endpoints.py, test_llm_vs_gateway.py, test_error_codes.py, test_public_api.py. Submitted OK.
- llme-ci1 (vpsci ALL): submission output was lost (background timeout of my shell), so it may or may not exist. I submitted llme-ci2 (same ALL, same commit) to be safe. Controller: use llme-ci2, cancel llme-ci1 if it is queued.
- Nothing was run locally. No test result is known yet: expect first-run failures to fix (code was never executed).

## Built
Backend (`services/api/pycaret_server/llm_eval/`, `api/llm_eval.py`, tag `llm-eval`): test sets/rows (JSON or CSV), runs with up to 4 candidates (endpoint + system prompt = prompt version), checks (exact, contains, regex with ReDoS guard, json_valid, json_schema own validator, numeric tolerance), optional strict-JSON advisory judge (inputs redacted via new `redaction.redact_text`), per-row results with latency/tokens/cost, run USD cap, side-by-side compare. Runs go through `internal.chat_once` (gateway path) with `source=internal`.
Monitoring: llm_usage gets `source`, `empty`, `refusal`, `schema_failed`; flags computed in `_run_plain` (non-stream chat only); daily aggregates endpoint with p50/p95, rates; settings (schema, alert thresholds, sampling OFF by default, max rate 0.2, retention max 30d, 500 samples/endpoint, redacted, purged by maintenance); alerts evaluated every >=10 min by the existing maintenance job, one per endpoint/kind/day, fires new webhook event `llm.alert`.
Migration f6c2a9d4e8b1 (on e4b7a2c9d1f6), reversible, batch_alter for llm_usage.
Caps/authz: settings `llm_eval_*`, `llm_monitor_*`; free plan lower rows/runs/budget; 1 active run per workspace; runs/day; start rate limit; viewer reads, writer runs, admin changes monitoring and reads samples; demo blocked (routes in demo.RESTRICTED_ROUTES + coded error).
Errors: 18 new codes with en+es strings.
Web: `api/llmEval.ts`, `components/llmeval/*` (view switch Endpoints | Evaluation in LLM panel via `?view=eval`, set editor, run dialog, run view with Plotly chart + side-by-side, EndpointQuality section in endpoint detail with charts, alerts, settings, samples), en+es `llm.json`, 13 HelpTips (help/workspace.json), vitest file LlmEval.test.tsx.
Docs: apps/site docs en+es `api/llm-evaluation`, nav entry, `llm.alert` row in webhooks docs.

## Not done / not verified
- Nothing executed. Possible issues: eslint raw-literal rule on `{' - '}` JSX punctuation, typed i18n keys, alembic model/migration parity test, test_public_api scope table for new routes.
- Streams and embeddings are not inspected (rates cover non-stream chat); stated in UI and docs.
- No email alerts (webhook only). Judge not stored as LLMConsultation (AGENTS.md advisory rule): it only writes eval rows.
- Existing `endpoint_usage` (llmep) still counts internal eval/vs calls; only the new monitor excludes them.
- No tests of cancel-while-running or stale reaping.

## Decisions for the owner
- Eval/LLM-vs calls are tagged `internal` and excluded from live monitoring (llm-vs previously default; now also internal).
- Run spending cap defaults 2 USD, max 20 (2 on free); unpriced models cost 0 so the cap does not bite there (endpoint budget still does).
- Stored eval answers (capped 8000 chars) are user test data kept until the run is deleted.

## Update
llme-py1 green. llme-ci2: tsc OK, vitest 231 files / 2120 tests passed; only failure was one eslint warning (react-refresh/only-export-components, buildChecks exported from RunDialog.tsx). Fixed by moving buildChecks to checks.ts (commit above). Resubmitted as llme-ci3 (vpsci ALL), submitted, awaiting controller.
