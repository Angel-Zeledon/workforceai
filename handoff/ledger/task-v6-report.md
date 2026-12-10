# Task V6 report: engine test shard 2 of 2

- Worktree: `.worktrees/sv2-v6`, branch `feat/studio-v2-v6`, base `38ee22fa`
- Dependencies: `uv sync --inexact --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`
- Command: `uv run pytest <file> -q -p no:cacheprovider`, at most 2 files at a time
- Run date: 2026-11-13. The machine was under heavy shared load. The batch runner was later reaped for low memory, but only after every shard file had already written its result.

## Totals

| | Count |
|---|---|
| Files | 27 |
| Tests passed (first pass) | 300 |
| Tests failed (first pass) | 2 |
| Tests skipped | 11 |
| Flaky (failed under load, passed alone) | 1 |
| Real failures left | 1 (missing optional dependency, not an integration issue) |
| Fixes committed | 0 |

## Per-file results

| File | Result | Time |
|---|---|---|
| test_catalogue.py | 9 passed | 185s |
| test_custom_preprocessing_hook.py | 7 passed | 155s |
| test_deep_estimators.py | 74 passed, 8 skipped | 209s |
| test_e2e_oop.py | 5 passed, **1 failed** (xgboost not installed) | 454s |
| test_models.py | 5 passed | 1131s |
| test_pipeline_compiler.py | 11 passed | 36s |
| test_session22_persistence.py | 7 passed | 55s |
| test_session24_create_model.py | 10 passed | 516s |
| test_session26_compare.py | 10 passed | 461s |
| test_session28_unsupervised.py | 11 passed | 169s |
| test_session30_internal_state_drain.py | 5 passed | 257s |
| test_session32_metric_registry.py | 11 passed | 342s |
| test_session34_metric_warnings.py | 4 passed | 122s |
| test_session36_native_setup_phase2.py | 10 passed | 191s |
| test_session38_native_setup_phase4.py | 9 passed | 194s |
| test_session40_ts_create_model_drain.py | 10 passed | 705s |
| test_session42_ts_compare_models_drain.py | 8 passed, 1 failed (flaky: passed alone) | 1147s |
| test_session44_ts_finalize_model_drain.py | 7 passed | 320s |
| test_session46_phase6_legacy_deletion.py | 8 passed | 11s |
| test_session48_plots_feature.py | 10 passed | 51s |
| test_session53_revive_legacy_verbs.py | 11 passed, 1 skipped | 159s |
| test_steps_datetime.py | 2 passed | 12s |
| test_steps_encoding.py | 6 passed | 9s |
| test_steps_registry.py | 2 passed | 9s |
| test_steps_sentence_embeddings.py | 35 passed, 2 skipped | 10s |
| test_steps_text.py | 8 passed | 9s |
| test_task17_tune_search.py | 5 passed | 34s |

## Skips (expected; all are opt-in or optional extras)

- `test_deep_estimators.py` (8): real deep-learning training is opt-in (`PYCARET_RUN_DEEP_TESTS=1`), and the deep extras are not installed on purpose.
- `test_steps_sentence_embeddings.py` (2): these need the `text` extra and `PYCARET_RUN_TEXT_MODEL_TESTS=1` (the test downloads a model).
- `test_session53_revive_legacy_verbs.py` (1): one branch of a shap-present / shap-absent `skipif` pair.

## Flaky tests

- `test_session42_ts_compare_models_drain.py::test_compare_models_leaderboard_appears_in_pull`
  - Under load, `pull()` returned a leaderboard with only the `Model` column, so `MASE` was missing.
  - Rerun alone, it passed (1 passed in 196s).
  - The failure happened while the machine was critically low on memory.
  - Side note, no change made: `TimeSeriesExperiment.compare_models` (`packages/engine/pycaret/tasks/time_series.py`, around line 806) silently keeps a row with no metrics when a candidate's `create_model` returns metrics without a `Mean` row. That is why resource trouble shows up as a metric-less leaderboard rather than as an error. It could be worth a follow-up, but it is not an integration regression.

## Fixes

None. No failure was caused by the integration.

## Left unfixed

- `test_e2e_oop.py::test_api_introspection_surface` fails at `assert any(m.id == "xgboost" for m in cls_models)`. The test also asserts `lightgbm` for regression.
  - Root cause: neither `xgboost` nor `lightgbm` is declared in any pyproject extra or in `uv.lock`.
    - `packages/engine/pyproject.toml` lists them as soft dependencies the user installs separately.
    - They left the lock in `ee72d54d` ("aggressive dep cut").
    - The assertion dates from `cf43a742`, before Studio v2.
  - So the test fails in any environment synced from the lock, whatever this branch contains.
  - Per instructions, I did not install them and did not weaken the test.
  - Possible follow-ups (owner's call):
    - add a `boosting` extra (xgboost, lightgbm) to the engine;
    - or have the test `importorskip` those two assertions.
- Harness note: another agent's API-test results (datasource drivers, explain_api, email_reset and others) were also written into the shared scratchpad log folder `v6logs`. They are not part of this shard and are left out of this report.
