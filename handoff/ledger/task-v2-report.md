# Task V2: API test shard 2 on the integrated branch

- Worktree: `.worktrees/sv2-v2`, branch `feat/studio-v2-v2`, base `38ee22fa`
- Command: `PYCARET_TEST_TIMEOUT_FACTOR=3 uv run --package pycaret-server pytest <file> -q -p no:cacheprovider`, 2 files at a time
- Environment: `uv sync --inexact --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`
- The machine was heavily loaded (test_account alone took about 10 minutes). The background runner was reaped for low memory after the last pair finished; every file had already written its result, so nothing needed a rerun for that reason.

## Results

First-run totals: 291 passed, 2 failed. After the fix and the rerun, all 293 pass: 0 real failures, 1 flaky test.

| File | First run | Final |
|---|---|---|
| test_account.py | 20 passed | pass |
| test_billing.py | 38 passed | pass |
| test_data_sources_uploads_api.py | 6 passed | pass |
| test_datasource_driver_mssql.py | 10 passed | pass |
| test_datasource_driver_redshift.py | 6 passed | pass |
| test_drift_alerts_retraining.py | 37 passed | pass |
| test_explain.py | 9 passed | pass |
| test_llm.py | 9 passed | pass |
| test_pipeline_management.py | 11 passed | pass |
| test_pipeline_specs_models.py | 40 passed, 1 failed | pass (flaky, passed alone) |
| test_profile_signals.py | 38 passed | pass |
| test_quickstart_sample.py | 13 passed | pass |
| test_runs.py | 6 passed | pass |
| test_session22.py | 8 passed, 1 failed | pass after fix (9 passed) |
| test_session26.py | 13 passed | pass |
| test_session33_phase9_schedules.py | 2 passed | pass |
| test_task30_optuna_tuning.py | 12 passed | pass |
| test_upload_object_store.py | 13 passed | pass |

## Flaky (load)

- `test_pipeline_specs_models.py::test_execute_runs_tune_after_create_with_manual_params_fixed`: the `dt` trial failed with `PermissionError: [WinError 5] Acceso denegado`. The log also shows a joblib/loky `resource_tracker: process died unexpectedly` warning, which points to Windows file or process contention under load. It passed when rerun alone. No change made.

## Fixes

- `81c426ec` test(api): trials-ranking test accounts for the baseline trial
  - Failure: `test_session22.py::test_trials_persisted_for_compare_run` raised `TypeError: '<' not supported between 'NoneType' and 'int'`. It fails the same way when run alone.
  - Root cause: a stale test expectation. Commit `8d2f36ac` (baseline dummy trial in every supervised compare run) adds a trial that is deliberately unranked (`rank=None`, `is_baseline=True`, never best). `GET /runs/{id}/trials` lists it last (`nulls_last`). The test sorted every rank, including the None. This is on the shared studio-v2 base and was not caused by the merge.
  - Fix: the test checks rank order only on non-baseline trials. It also asserts the baseline invariants: exactly one baseline, rank None, not best, listed last. Nothing was weakened; the test now checks more than before.

## Unfixed / for others

- None in this shard. No failures needed an orchestrator change, and none came from a missing optional dependency.
- Noise only: SHAP `InvalidModelError` warnings for AdaBoost and multiclass GradientBoosting in the session22 explain path. These are logged warnings, not failures.
