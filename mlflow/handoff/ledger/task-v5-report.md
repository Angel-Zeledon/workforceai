# Task V5: engine test shard 1 of 2

- Worktree: `.worktrees/sv2-v5`, branch `feat/studio-v2-v5`, base `38ee22fa`
- Install: `uv sync --inexact --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`
- Run: `uv run pytest <file> -q -p no:cacheprovider`, at most 2 files at a time
- Date: 2026-11-13

## Totals

| | Count |
|---|---|
| Tests run | 305 |
| Passed (counting reruns) | 304 |
| Failed (still failing alone) | 1 (missing optional dependency, not an integration problem) |
| Flaky (failed under load, passed alone) | 8 (all in one file) |
| Fix commits | none |

## Per-file results

| File | Result | Time |
|---|---|---|
| test_core_architecture.py | 19 passed, **1 failed** (missing optional dependency, see below) | 112s |
| test_datasets.py | 1 passed | 201s |
| test_describe_steps.py | 4 passed | 125s |
| test_fold_int_override.py | 22 passed | 359s |
| test_param_help.py | 20 passed | 200s |
| test_recommender.py | 34 passed | 39s |
| test_session23_predict.py | 12 passed | 495s |
| test_session25_tune.py | 9 passed | 1229s |
| test_session27_combine.py | 13 passed | 936s |
| test_session29_property_drain.py | 4 passed | 236s |
| test_session31_secondary_verbs.py | 8 passed | 474s |
| test_session33_config.py | 10 passed | 246s |
| test_session35_native_setup.py | 10 passed | 363s |
| test_session37_native_setup_phase3.py | 8 passed | 194s |
| test_session39_native_setup_phase5.py | 9 passed | 480s |
| test_session41_ts_predict_model_drain.py | 8 passed | 601s |
| test_session43_ts_tune_model_drain.py | 2 passed, 8 failed under load; **10 passed alone** (flaky) | 143s / 154s |
| test_session45_ts_native_setup_full_drain.py | 9 passed | 87s |
| test_session47_plots_clf_reg.py | 18 passed | 45s |
| test_session49_to_52_plots_remaining.py | 24 passed | 131s |
| test_session54_plot_model_dispatcher.py | 15 passed | 113s |
| test_steps_dimensionality.py | 4 passed | 7s |
| test_steps_outliers.py | 2 passed | 7s |
| test_steps_scaling.py | 9 passed | 7s |
| test_steps_structural_imputation.py | 5 passed | 6s |
| test_steps_time_series.py | 8 passed | 51s |
| test_task30_optuna_tune.py | 9 passed | 35s |

Times are pytest wall-clock on a shared, heavily loaded machine.

## Flaky tests (load)

All eight are in `test_session43_ts_tune_model_drain.py`:
`test_tune_model_drain_lock`, `test_tune_model_returns_grid_keys`, `test_tune_model_grid_search`,
`test_tune_model_random_search_default`, `test_tune_model_custom_grid`, `test_tune_model_metrics_appear_in_pull`,
`test_tune_model_return_tuner`, `test_create_tune_predict_end_to_end_drained`.

- Symptom: `joblib.externals.loky.process_executor.TerminatedWorkerError`, along with repeated
  "resource_tracker: process died unexpectedly". The OS killed the loky worker processes.
- Context: the machine was critically low on memory then. Claude Code killed the background run for the
  same reason shortly after.
- Rerun alone: 10 passed, exit code 0. The failures came from memory pressure, not from the code.

## Fixes

None. No failure was caused by the integration.

## Unfixed

### `test_core_architecture.py::test_list_models_classification_is_populated`

- Error: `AssertionError: xgboost missing from list_models(classification)`. It still fails when run alone.
- Root cause: a missing optional dependency.
  - The test expects the `xgboost`, `lightgbm` and `catboost` ids in the classification catalogue.
  - None of those libraries is installed: `import xgboost` fails in the worktree venv.
  - They are in no extra of `packages/engine/pyproject.toml`, which calls them user-installed soft deps.
  - They are not in `uv.lock`, so `--all-extras` cannot install them.
- Not an integration problem.
  - The assertion dates from the original "Sessions 1-4" commit (`ebb78af3`), and no Studio v2 branch touched it.
  - CI uses the same sync command (`.github/workflows/test.yml`) and would fail the same way, unless the boosters are installed some other way.
  - The workflow comment itself says "xgboost / lightgbm / catboost are in no extra".
- Nothing was installed, as instructed.
- Options for the owner (product call, not taken here):
  - (a) Add an extra, such as `boosting`, with the three libraries, and include it in `full`/CI.
  - (b) Make the assertion conditional on each library being importable, keeping `lr`/`rf` unconditional.

Option (b) changes what the test guarantees, so it was not applied under the "never weaken tests" rule.
