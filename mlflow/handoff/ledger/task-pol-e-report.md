# POL-E report — PKG-E Deployments & monitoring

Branch feat/studio-v2-pole (worktree sv2-pole). Commits: 4550d18e (API reason codes), 2f425fac (web polish), 96ee3786 (merge of feat/studio-v2, auto-merged, no conflicts).

| ID | Status |
|---|---|
| E1 | done (single/error states in DeploymentVersionsCard, tested) |
| E2 | done (title + retry card + back link, polling stops on error) |
| E3 | done (reason_code/reason_params in retraining.py, mapped to monitoring:retrain.reasons.*) |
| E4 | done (message_code/message_params, monitoring:alerts.reasons.*) |
| E5 | done (canWrite on alerts, retraining, drift reports; tested) |
| E6 | done (per-kind destination, validation, reset, Dialog delete) |
| E7 | done (schema gating, example label, active check, localized JSON error) |
| E8 | done (Dialog rollback) |
| E9 | done (model/version column, search, poll only on Endpoints tab; search test added) |
| E10 | done |
| E11 | done (paginate, dark hover) |
| E12 | done (useModelNames) |
| E13 | done (usePlotlyTheme) |

Native confirm(): none left in DeploymentVersionsCard / MonitoringBody.

Verification (one file at a time): vitest DeploymentVersionsCard, PredictTester, DriftReportsCard, DriftAlertsPanel, RetrainingPanel, deploy.i18n, monitoring.i18n, productionPages (7), tabs, DriftBody all pass; tsc clean (before and after merge); eslint clean on touched files; ruff clean; API test_drift_alerts_retraining run after merge (see final message).
Leftovers: full vitest suite not run (memory); no post-merge re-run of web tests beyond tsc.
