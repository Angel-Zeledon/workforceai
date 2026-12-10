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
