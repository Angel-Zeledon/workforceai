# Task 19 report: explainability and overfit signal

Branch feat/studio-v2-t19, commit a6df71c2 (plus none else).

## What changed (services/api)
- `pycaret_server/runs/explain.py` (new): `compute_explainability` (sklearn permutation_importance on the FULL fitted pipeline over the raw holdout frame, n_repeats=5, seeded, holdout and train each capped at 5000 rows with deterministic sampling), `overfit_signal` (higher-is-better: train-holdout > 0.10; error metrics: holdout > 1.2 x train), optional `shap` summary for tree models (lazy import, silently skipped if absent or on failure), `explain_from_experiment` adapter (encodes classification labels with the experiment's label encoder).
- Primary metric: Accuracy (classification) / R2 (regression), matching the engine defaults. The error-metric branch exists and is unit-tested but no current task uses it as primary.
- `runs/orchestrator.py`: `execute_trial_job` stores `trial.explain = _safe_explain(...)`; failures there never fail the trial (stored as None). Unsupervised/time-series tasks are skipped. dispatch.py and pipeline_specs.py untouched.
- `db/models.py`: `Trial.explain` JSON column; migration `b9c0d1e2f3a4` (down_revision a8b9c0d1e2f3, single head, batch_alter_table, dialect-neutral).
- `api/trials.py`: `GET /trials/{id}/explain` returns `{importance:[{column,mean,std}], shap?:[{feature,mean_abs}], overfit:{metric,train,holdout,flagged}}`; 404 when not computed (older trials) or unknown id.
- Note: shap rows are keyed by transformed feature names (post-pipeline), unlike importance which is on original columns.

## Tests
- `tests/test_explain.py`: signal column ranks first (with one-hot categorical, reported on 4 raw columns); deep tree flagged vs logistic regression not flagged; determinism; threshold rules; shap optional (skipped if not installed) and absent for non-tree. 6 passed.
- `tests/test_explain_api.py`: real iris lr trial through the orchestrator, endpoint shape, 404s. 2 passed.
- ruff check + format clean on touched files.
- Full server suite NOT run (per controller ruling: machine saturated; runs once at the end on the integrated branch). test_runs.py focused run: see reply line.
- One early API-test run errored at fixture setup (SQLite create-table OperationalError) during heavy machine contention / the pytest mass-kill; reruns pass.

## shap dependency
Not added to any extra. `shap` is purely optional (feature auto-activates if the user installs it). No ADR needed.

## Release-notes entry (to append under `## Session 2026-11-11 — Studio v2`)
- ADDED: Per-trial explainability. Each succeeded classification/regression trial now stores permutation feature importance (on original input columns, 5 repeats, seeded, holdout capped at 5000 rows), optional SHAP summary for tree models when `shap` is installed, and an overfitting signal (primary metric train vs holdout; flagged when train-holdout > 0.10, or holdout > 1.2x train for error metrics). Exposed at `GET /api/v1/trials/{id}/explain`. New nullable `trials.explain` JSON column (migration b9c0d1e2f3a4).
- TESTS: test_explain.py, test_explain_api.py.

## Fix round 1

Changes:
1. Status persisted: `_safe_explain` now always returns a dict: `{"status":"ok",...}`, `{"status":"failed","error":"Type: msg"}` or `{"status":"skipped","reason":...}`. Failures also emit an engine `WARNING` event through `exp.logger` (stage=explain). `GET /trials/{id}/explain` returns 200 with that body for ok/failed/skipped, 404 only when no record (pre-migration or unknown id).
2. Ordering: the trial is committed as succeeded first (and the Run reconciled); explainability is computed afterwards and stored in a second commit (rollback + log if that commit fails, trial untouched). Elapsed seconds logged at info (`explainability computed in %.2fs`) and in the failure warning.
3. Regression: unit test (signal ranks first, deep tree flagged on R2, linear not) and API end-to-end test on sklearn diabetes (10 columns, metric R2).
4. Primary metric: `resolve_metric` maps a configured `optimize`/`sort` (Accuracy, AUC, Recall, Prec., F1, R2, MAE, MSE, RMSE, MAPE, case-insensitive aliases) to sklearn scoring and direction; neg_* scorers are sign-flipped so error metrics read as positive errors and use the 1.2x rule. Fallback Accuracy/R2. Source: `run.snapshot["plan_params"]` then the trial's plan_params (`_configured_metric`). Finding: `create` runs have no primary-metric setting (plan_params go straight to `create_model`, and `optimize` there raises a TypeError from the estimator), so only compare runs can carry one; per-trial plan_params in dispatch.py are not stripped of sort/optimize, which I did not touch (out of my file scope). Override tested at unit level (`resolve_metric`, RMSE direction/flag) and `_configured_metric`; no end-to-end compare-run test.
5. SHAP: feature axis chosen explicitly (list form: per-class (samples, features), averaged; array form: 2-D axis 1, 3-D `(samples, features, classes)` axis 1); length mismatch returns None. Block marked via sibling key `"shap_names": "transformed"` (shap is a list, so the marker is a sibling field).
6. Tests: importance ordering asserted in API test; outsider (non-superuser, no membership) gets 403 on /explain; failed/skipped 200; no-record 404.

Test-infrastructure note: test_explain.py loads `runs/explain.py` standalone via importlib. Importing `pycaret_server.runs` from a test without the DB fixture froze a default engine and made every later API-fixture test in the same session error with "table users already exists" (reproduced for test_runs.py too). API tests that import the orchestrator take the `client` fixture.

Command: `uv run --package pycaret-server pytest services/api/tests/test_explain.py services/api/tests/test_explain_api.py services/api/tests/test_runs.py -q -p no:cacheprovider`
Output: `22 passed, 187 warnings in 192.58s`
Ruff (check + format) clean on touched files. Full suite not run (controller ruling).
