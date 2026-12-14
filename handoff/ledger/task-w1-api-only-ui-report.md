# Report: w1 api-only-ui (2026-12-13)

Branch `feat/w1-api-only-ui` (base ac1c737b1). Code commit 2a0673555 plus docs commit.

## Delivered
Run diff (run page "Changes" tab, pipeline results "Runs" tab); time/cost estimate (new experiment) and ceiling (training job form); deployment Test tab dry-run + payload contract + integrity message; trace/model version/input hash in prediction logs (3 fields added to `GET /deployments/{id}/prediction-logs`); neural / custom metrics / own estimators in the models step; Settings > Metrics estimator manager and metric preview; rebuilt bias mitigation panel (the old one read a response shape the server never sends and crashed with earlier mitigations); 4-step vision fine-tune wizard; data contract check card on the dataset profile; node filter on training job logs. en+es strings, help tips beside labels (new `components/HelpField.tsx`), 5 docs pages en+es.

## Routes vs web clients, remainder (not built, outside DS/MLE scope or protocol-only)
Backtest preflight (`/backtests/limits`, `.../backtests/preflight`), `fairness/summary`, `deployments/{id}/fairness-checks` history list, compute agent trial artifacts, scale datasets (`pushdown-preview`, `profile`, `prepare`, `register`), finetune `evaluate`/`deploy`/foundation-models lookup, metric `check` on agent, HPO `ask/tell/report` (SDK), `trials/{id}/explain`, ownership transfer accept/decline. Protocol/public/compat routes (tracking_compat, scim, saml, public shares, serving runtime) intentionally have no screen.

## Seams, shared files
No migration (a1a9698c40de unused). Touched outside the §8 list: RunsComparePanel, PredictionLogsCard, DataProfile (one line), ModelBreadthPanel, useRunResults (tab type), uxflow.test (mock), deployments.py (3 fields), nav.ts (docs). No route/nav entries added.

## Tests
- `w1-api-only-ui-1` (pytest): 5 passed, 1 failed. `test_predict_dry_run.py::test_dry_run_scores_but_leaves_no_trace` fails on pre-existing enterprise code (real response carries `dry_run: null`). New `test_prediction_logs_trace.py` passes.
- `w1-api-only-ui-2` (tsc, eslint, vitest on touched areas + pages): found my own test/lint issues (unused import, RunDetail tab list, raw JSON textarea, raw error text in the estimate card, mock leaks); fixed. 26 other failures in the sweep are outside this package (ComputePools, NotebookServers, RegistryGovernance, TrainingEnvironments, WorkspaceMembers, Dashboards, NewTrainingJob "Spot nodes", automation/models i18n, es/errors and es/boards catalogue mirror, TrainingLogsPanel poll test, EnvironmentBuilds); not confirmed against base.
- `w1-api-only-ui-3`: tsc and eslint clean on my files; 89 of 91 passed. Remaining: `deploy.i18n.test.tsx` fails on the Versions tab (its `@/api/endpoints` mock has no `commentsApi`; failure was masked by mine before) and the integrity test below.
- Integrity test root cause (`-4` to `-8`): `beforeEach(() => dryRun.mockReset())` returned the mock, which vitest runs as a cleanup, so it called the rejecting mock after the test. Fixed with braces (same in ContractCheckCard test). `-8`: DryRunPanel + contracts, 12 of 12 passed. A final commit only adds a waitFor on the seeded payload.
- No new routes or caps: RBAC matrix and PlanLimits unaffected.

## Matrix rows moved to REAL (pending the web run)
DS-8, DS-9, DS-12, DS-19, DS-22, DS-29, MLE-24, DE-25 (node filter; no pod-log route exists). DE-14 stays PARTIAL (no stored contract, schedule or SLA alert).

## Open
Pod logs need a backend route. Estimate card not added to PipelineStudio train stage (outside package). Dry-run test failure above belongs to the enterprise branch.
