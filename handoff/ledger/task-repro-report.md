# task-repro report (WAVE13-REPRO) - wrapped up early on controller order, NO tests run

Branch feat/studio-v2-repro (from int20 dc771df7). Migration f7d2b4a6c8e1 (down f1a3c5e7b9d2). No new dependencies.

## DONE (untested, static checks only: ast.parse, JSON load)
- Backend Part A: models, migration, repro/{fingerprint,determinism,compare,lock,service}.py, api/repro.py (GET/POST /runs/{id}/repro, GET environment (requirements/conda/json), POST reproduce, GET reproductions), hooks at dispatch, trial start, agent claim; agent hello now sends python/packages/image_digest.
- Backend Part B: costs/{pricing,usage,budgets,idle,report}.py, api/costs.py (prices, summary, CSV, idle, budgets CRUD, alerts, run cost, deployment cost), scheduler job every 15 min, budget block (402 cost_budget_blocks_new_jobs) in dispatch, usage recorded at trial finish (server and agent), LLM tokens in summary/CSV/budgets.
- OpenAPI tags, error strings en+es (19 codes), web: Costs settings section (summary, prices, budgets, idle, CSV), RunReproCard in run Training tab, DeploymentCostCard in deployment Versions tab, i18n en+es.
- Design: design-repro.md. Pure unit tests: services/api/tests/test_repro_costs_pure.py.

## NOT DONE
- HTTP/integration tests (dispatch records, reproduce flow, budgets block, cost endpoints, scopes), vitest tests for Costs / RunReproCard, migration vs models check.
- SDK methods (packages/sdk-python) and MCP read tools; docs en+es; HelpTips.
- Notebook idle-stop / budget block for notebooks; email notification of alerts (webhook event only); evaluation-limit cap.
- Not verified: app imports, ruff, tsc. Possible issues: `Run.workspace` lookups, i18n typed keys (dynamic t keys cast), CRLF mix.

## Integration notes
dataval: replace resolve_dataset_version. tracksrv: code runs POST /runs/{id}/repro. Re-chain migration at integration. Deployment cost card sits in Versions tab (move to overview if wanted).


## Session 2026-12-09 (Mac)

Branch feat/studio-v2-repro in .worktrees/sv2-repro (base 098fc095, now 10 small commits after it). Static checks only (ast.parse with warnings as errors, JSON load, no control bytes, no conflict markers, one alembic head `f7d2b4a6c8e1`). Nothing was run: no pytest, vitest, tsc or ruff.

### Built this session
- **Integration tests** `services/api/tests/test_repro_costs_api.py` (about 40 tests): dispatch records the run fingerprint (agent-dispatched runs, nothing trains), same data gives the same hash, record immutability (ORM guard), agent claim records the agent's environment, role visibility, client-logged provenance (write once, validation codes), environment download in 3 formats, reproduce flow (reproduced, diverged with explanations, failed repeat, refusals, data-changed 409 and `allow_data_change`), evaluation caps, prices CRUD and validation, run cost and summary and CSV, member visibility, idle report, budgets CRUD + alerts once per level, budget block 402 `cost_budget_blocks_new_jobs` (workspace, project and user scope, reproduce blocked too), notebook hook, scopes (pure `required_scopes` + real API keys read / track / write), OpenAPI tags.
- **Migration vs models** `test_repro_costs_migration.py`: runs the revision's `upgrade()` on SQLite and compares tables, columns, nullability, unique constraints and indexes with `Base.metadata`; downgrade drops all 7 tables; single head and chain.
- **Pure test** for the dataset-version resolver seam added to `test_repro_costs_pure.py`.
- **Evaluation caps** (`costs/limits.py`, `PlanLimits.max_reproductions_per_day` = 10 and `max_cost_budgets` = 5 on the `evaluation` plan, also in `PlanLimitsRead`): codes `reproduction_daily_limit`, `cost_budget_limit` (402, en+es in errors.json). Licensed installs: no cap.
- **Notebook idle-stop / budget gate hook** `costs/notebook_hook.py`: `check_notebook_start(db, ws, user)` (402 when a blocking budget is used up), `stop_idle_sessions(db, hours=None)` driven by the 15-minute cost job and the new setting `cost_notebook_idle_stop_hours` (env `PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS`, default 0 = off), `set_session_stopper(fn)` to replace how a session is stopped. Default stopper = notebook manager stop + row `stopped`, same as `reap_idle_sessions`. `api/notebooks.py` was NOT edited.
- **Scopes**: `POST /runs/{run_id}/repro` accepts the `track` scope (ROUTE_SCOPE_OVERRIDES); the rest follows the method rule (GET read, mutations write).
- **SDK** `packages/sdk-python/mlflow_es/reproducibility.py`: `client.repro` (get, log, log_current with git + pip freeze + data hash capture, environment, reproduce, reproductions, reproduction, wait) and `client.costs` (summary, export_csv, run, deployment, idle, prices, set_price, delete_price, budgets, create_budget, update_budget, delete_budget, alerts). Tests `tests/test_reproducibility.py`, README section.
- **MCP** read tools `get_run_reproducibility`, `get_run_cost`, `get_deployment_cost`, `get_cost_summary` (scope read), README table, test catalogue updated, new tool test.
- **Docs en+es**: `apps/site/content/docs/{en,es}/guides/runs/reproducibility.mdx` and `guides/settings/costs.mdx` (es stamped with `i18n.mjs stamp`), nav entries.
- **HelpTips** (<= 320 chars, en+es): `runs.reproducibility`, `runs.reproduce`, `runs.dataHash`, `runs.envLock`, `workspace.costPrices`, `workspace.costBudgets`, `workspace.costBlock`, `workspace.costIdle`; wired into RunReproCard and Costs.
- **Vitest**: `api/costs.test.ts` (helpers), `pages/Costs.test.tsx`, `components/RunReproCard.test.tsx`, `components/DeploymentCostCard.test.tsx`.

### Not done / known risks
- Email notification of budget alerts (webhook events `cost.budget.warn|exceeded` only).
- The notebook start gate is not called from `api/notebooks.py` (other branch). The idle stop works on its own through the cost job.
- Nothing executed, so first test run may need small fixes. Things to watch: the integration tests assume agent dispatch with `PYCARET` billing off and `hello` accepting `python`/`packages`; the budget tests mutate `plans._workspace_limits` via monkeypatch; vitest label queries ("Default Per CPU-hour", "Name") depend on current en strings; app imports, ruff and tsc were never run.
- Evaluation caps are not shown on the Usage page UI (API returns them).
- Reproducing a run that used a GPU or a time budget can legitimately diverge; this is reported, not prevented.

### New deps / env vars / migrations
- New dependencies: none.
- New env var: `PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS` (float hours, default 0 = off).
- New PlanLimits keys (evaluation plan): `max_reproductions_per_day: 10`, `max_cost_budgets: 5` (overridable via `PYCARET_PLAN_LIMITS`).
- Migration: `f7d2b4a6c8e1`, down_revision `f1a3c5e7b9d2` (unchanged this session; re-chain at integration). No new migration this session.

### Seams for the integrator
- **dataval**: call `pycaret_server.repro.service.register_dataset_version_resolver(fn)` once at import with `fn(db, data_source_id, data_hash) -> {"dataset_id": ..., "data_version": ...}` (or `{}`). First non-empty answer wins; fallback is the existing `datasets.content_hash` lookup, then the run's own computed sha256 (`data_hash_source="computed"`; `"dataset_version"` when a resolver or the fallback matched). `GET /runs/{id}/repro` already returns `dataset_id` and `data_version`.
- **tracksrv (code runs)**: the tracking layer should call `POST /runs/{id}/repro` (or `service.record_client(...)` in process) when a code run is created; body is `ReproLogBody` (git_commit, git_dirty, git_repo, data_hash, packages, python_version, seeds...). Scope `track` is enough. SDK: `client.repro.log_current(run_id, data_path=...)`. Runs with `source == "code"` are refused by `/reproduce` (409 `repro_code_run_not_reproducible`) by design.
- **notebooks**: call `costs.notebook_hook.check_notebook_start(db, workspace_id, user_id)` before starting a session; to stop sessions through the notebooks manager's own path call `set_session_stopper(fn)` at import. Usage of notebook sessions is priced from `NotebookSession.started_at/stopped_at/last_active_at` by `accrue_always_on`.
- **dltrain / custom jobs**: call `repro.service.record_trial_start` and `costs.usage.record_trial_usage` at trial start / finish, as the orchestrator does.
- **serving autoscaling**: deployment size comes from the `deployment` price (`default_cpu_cores`, `default_mem_gb`).

### Decisions for the owner
- Caps chosen: 10 reproductions per workspace per UTC day, 5 budgets per workspace on evaluation accounts. Change in `DEFAULT_PLAN_LIMITS["evaluation"]`.
- A budget with "pause new runs" also blocks reproductions (they are runs). Running work is never stopped.
- Prices start at zero: nothing is "billed"; costs are the customer's own estimate. The product stays licensed, not metered.

### Follow-up 2026-12-09 (coordinator request): budget alert emails + caps on the Usage page
- **Email for budget alerts** `costs/notify.py`: `evaluate_budgets` calls `notify_budget_alert` only when it creates an alert row, so each level (warn, exceeded) is mailed once per budget and month (the unique alert row is the de-dup; a second evaluation sends nothing). Sent through `mailer.send_async` / `notification_message` (same sender as drift and run emails); `not_configured` without SMTP, never raises. Recipients: active workspace owners/admins/project admins, plus the person of a user-scoped budget, only if their new switch `cost_alert` is on (default on). Message is bilingual (English then Spanish, subject carries both) because accounts have no language field: owner decision if you prefer per-user language later.
- **Notification switch** `cost_alert` (`notification_preferences`, added inside the same unreleased migration `f7d2b4a6c8e1` with a server default; PUT accepts it as optional so old clients keep the stored value); Account settings > Notifications shows "Budget alert" (en+es).
- **Usage page**: usage items `reproductions` (per UTC day) and `cost_budgets` with meters, icons, HelpTips (`workspace.quotaReproductions`, `quotaBudgets`), en+es labels and "counts again every day" note; `PlanLimits` TS type extended; counters in `costs/limits.py`.
- **Tests**: `test_cost_alert_email.py` (recipients, switch, bilingual text, one mail per level and month, SMTP failure, user scope), counters and UsageItem keys in `test_repro_costs_api.py`, migration test checks the new column; vitest in `UsagePlan.test.tsx` and `AccountSettings.test.tsx`.
- `api/notebooks.py` wiring stays with the integrator (seam unchanged).
- **Docker rule**: from this point nothing runs on the host. The only check run was an ast.parse / JSON / control-byte pass inside `python:3.13-slim`; earlier in the session, before the rule arrived, host `python3` was used for the same static checks and a few scripted edits. Nothing was executed in Docker beyond that: pytest, vitest, tsc and ruff are still pending for the final campaign.

## Branch tests (Docker) 2026-12-09
Branch runs cancelled; covered by campaign c1. No fixes made. repro-py2 (sdk reproducibility + mcp tests) finished: 46 passed. repro-py1 and repro-ci1 were cancelled before completion.
