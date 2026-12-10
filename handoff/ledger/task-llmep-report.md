# Task LLMEP v1 report: "LLM endpoints"

Branch `feat/studio-v2-llmep` (worktree `sv2-llmep`), parent head `337b8d56`. Nothing pushed.
Commits: `f51bce6c` (API, tests, migration, nginx), `e7e61298` (web, i18n, docs).

## What was built

Namespace `pycaret_server/llm_endpoints/` (all new files):

| File | Role |
| --- | --- |
| `models.py` | `llm_providers`, `llm_endpoints`, `llm_prices`, `llm_usage` (money in integer micro-USD) |
| `providers.py` | presets (OpenAI, Anthropic, Gemini, DeepSeek, Ollama, LM Studio, vLLM, llama.cpp, LiteLLM, RunPod, custom), base-URL validation via `check_llm_base_url` |
| `upstream.py` | **async** egress-guarded httpx client (pinned IP at connect, no redirects, no env proxies), OpenAI passthrough and Anthropic translation (messages, tools, tool_choice, JSON mode, images, streaming), probe for Test connection |
| `core.py` | authorize, alias resolution, price lookup, atomic budget reserve/settle (one conditional UPDATE), usage row, in-process concurrency caps |
| `gateway.py` | `/llm/v1/chat/completions` (SSE + plain), `/embeddings`, `/models` |
| `manage.py` | `/api/v1` providers CRUD + test, endpoints CRUD, usage series + table, price table, config/presets |
| migration `a7c3e5b9d214` | additive, parent `f2a6d8c4b1e9`, single head (test_migration passes) |

Small edits elsewhere: `config.py` (kill switch + caps), `auth/scopes.py` (new `llm` scope, three route overrides; `write` does not imply `llm`), `errors.py` (OpenAI-style `error` object next to `detail/code/params` on `/llm/v1`), `app.py` (mounting), `infra/docker/nginx.ui.conf` (`/llm/v1/`: no buffering, 700 s, 2 MB), `vite.config.ts` (`/llm` dev proxy).

## Behaviour that matters

- Kill switch `PYCARET_LLM_ENDPOINTS_ENABLED` (default false): 404 `llm_endpoints_disabled` everywhere.
- Auth: key with scope `llm` (workspace-bound key uses its workspace, mismatching `X-Workspace-Id` is 403) or session + `X-Workspace-Id` (playground). Viewers cannot call; `service_account` only with a key. Demo accounts refused by the existing `POST /llm/` prefix rule. Free plan allowed with caps (2 endpoints, 5 USD, 1024 tokens, 20/min, budget and rate mandatory), only when billing is on.
- Budget: worst case (estimated input + capped output at the worse of primary/fallback price) is reserved before the call; refused at 100 % with 402 `llm_budget_exceeded`; settled to real cost after; month rollover resets counters; a model without a price cannot have a budget (local kinds cost 0).
- The request DB session is closed before any provider call or stream; settle/usage use short fresh sessions in worker threads.
- Fallback only before the first byte (first parsed chunk for streams). A provider 400 is not retried. Mid-stream failure ends with an SSE error event plus `[DONE]`.
- Client disconnect cancels the generator: the provider connection is closed, the reservation released, a `cancelled` row written (all in a shielded scope).
- Upstream error bodies are never forwarded, except the message of public hosted kinds on 4xx. No prompt, response or key is logged or stored (`/llm/v1` is outside the audit middleware).
- Headers: `x-request-id` always, `x-mlflow-cost-usd` on non-stream; streams carry `usage.cost_usd` in the usage chunk (with `stream_options.include_usage`).

## Tests (services/api/tests/test_llm_endpoints.py, 56 tests, fake upstream via `httpx.MockTransport`)

Streaming (plain, usage hidden/shown, estimated, Anthropic), fallback (before first byte yes, after no), budget (hard stop, rollover, 8-thread reservation race, two concurrent HTTP calls), rate limit, concurrency cap, key scope and binding, tenant isolation, timeouts (504), oversized (413), SSRF (private IPs, metadata even with private allowed, DNS rebinding and IP pinning on the async transport, mixed public/private records, redirects not followed, blocked address at connect), disconnect/cancellation, DB session closed before upstream, sealed keys, no secrets in logs/rows, free-plan caps, local preset blocked on hosted and allowed when self-hosted, price table.

Results: first full run 53 passed, 3 failed (two test-design bugs, one wrong expected rounding), fixed; the three rerun green. `test_error_codes` (fixed one `**params` raise site the scanner cannot see), `test_migration_text_revisions` green; `test_public_api` got an `llm` key in `KEY_SCOPES` (not re-run in full: the file takes very long on this loaded machine, see below). ruff check + format clean on touched Python.

## Web

Models > tab **LLMs** (`components/llm/*`, `api/llmEndpoints.ts`, namespace `llm` en+es, 5 HelpTips, errors catalogue en+es, `llm` scope in the API-keys screen): provider list with preset cards (incl. Ollama / LM Studio / vLLM / LiteLLM with copy-paste start commands and the hosted-app tunnel explanation), Test connection with fix hints per failure reason, endpoint list with budget bar, create/edit dialog, detail page (30-day usage chart via the existing Plotly wrapper with table alternative, totals, recent calls table, streaming playground, curl / Python / JS snippets with the OpenAI-compatible note), price table. Viewers read only, providers/prices admin only.

## Not done / follow-ups

- No dedicated vitest file for the LLMs tab (covered only by the existing i18n/catalogue and ui tests); typecheck/lint/vitest were run through `vpsci.sh` (result in the final message).
- Concurrency caps are per process (fine for one API container; use Redis if the API is scaled out). Request body is buffered by `RequestHygieneMiddleware` before the 1 MB check (nginx caps at 2 MB in front).
- Usage rows are not pruned (add retention with the scheduler).
- Per-endpoint rate limit uses the shared limiter (Redis when configured). No allowed-alias list per key yet (key is workspace-bound only).
- Playground token refresh is not handled (a 401 shows the error).
- Docs: `apps/site/content/docs/{en,es}/api/llm-endpoints.mdx`, added to the REST API nav section.
- Deploy: set `PYCARET_LLM_ENDPOINTS_ENABLED=true` and `PYCARET_SECRETS_KEY`; Caddy/ingress must forward `/llm/` like `/api/` (nginx.ui.conf already does); run the migration.

## Verification status at hand-off

- Commit `9658686a` fixes the one failing `test_error_codes` case (explicit `spent_usd` / `budget_usd` at the raise site). Its re-run (and a subset of test_llm_endpoints) was still running at hand-off: the machine was at 100 % CPU and each API test took 1-2 minutes.
- Web CI (`vpsci.sh ... llmep2 "src/i18n src/pages/ApiKeysScreen.test.tsx src/components/ui"`) was still running. A first attempt failed only because two runs with the same label overlapped (my mistake). tsc / eslint / vitest of the new web files are therefore NOT yet confirmed: run `vpsci.sh <wt> llmep "src/i18n src/pages src/components/llm"` before merging.
- `test_public_api.py` was not re-run in full.

## Security fix round (2026-11-24, branch feat/studio-v2-llmep)

The interrupted commit bf421b82 left upstream.py unimportable (CRLF, a NUL byte in a regex, a raw newline inside a bytes literal); repaired first (8441d39b). Then:

1. Audit: `/llm/v1` skipped; `/llm-providers` routes in `_SECRET_ROUTES`. Tests: no audit rows / no prompt text; provider key not in payload.
2. Streams: byte cap, line cap (`_sse_events`), per-iteration wall-clock `asyncio.timeout` in `_stream_body`, plus a watchdog timer. Tests: keep-alive-only, Anthropic ping-only, endless line, total bytes.
3. DNS: dedicated CapacityLimiter + hard timeout + abandon_on_cancel (`resolve_checked`). Test with a hung lookup.
4. Demo: all provider/endpoint/price/probe routes restricted (+ test over every route).
5. Settle/release: `Settlement` (once, errors logged, release always), shape validation (400), generic exceptions settle, `StreamLease` (generator finally + response background + watchdog), sweeper `core.sweep_stale_reservations` (scheduler job every 5 min). Tests for each.
6. Concurrency: total/user/workspace/key caps, Redis-shared (Lua, expiring slots) with memory fallback; non-stream cap default 2 MB. Tested with a fake Redis (real Redis not exercised).
7. Usage: SQL GROUP BY + SQL percentiles; retention (`llm_ep_usage_retention_days`, 90) purge job; offset bounded.
8. FKs: provider FKs NO ACTION, usage user/key FKs SET NULL, migration edited in place (single head, test). SQLite FK-on delete test.
9. Error text only for official hosts (control chars stripped).
Should-fix: probe reasons collapse to `unreachable`, ports 443/80 and no query/fragment, per-IP and per-workspace probe limits, verified email; RecursionError -> 400; field allowlists (chat, embeddings); price delete refused while a budget needs it (+ runtime 422); rate limiter in thread; SafeJSONResponse (NaN); token clamp; FKs on usage ids; docs note that writers spend admin keys. Not changed: body read after auth (nginx buffers requests; documented).
Web: `snippets` moved to snippets.ts (the react-refresh lint warning), `LlmPanel.test.tsx` (4 tests), `unreachable` hint en/es, `llm_price_in_use` error en/es.
