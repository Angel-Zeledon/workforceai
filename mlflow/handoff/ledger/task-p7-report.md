# P7 report — pipeline specs / tuning minors

Worktree `.worktrees/sv2-p7`, branch `feat/studio-v2-p7`, base 9530a970. orchestrator.py untouched.

## Items

1. **T29 Minor 1 — unique temp file for anomaly-plot cache writes.** `api/plots.py`: new `_write_plot_cache(cache, envelope)` writes `<cache>.<uuid4>.tmp` then `replace`s; on `OSError` it removes its temp (suppressed) and stays best-effort. Test `test_plots_endpoints.py::test_plot_cache_writes_use_a_unique_temp_file` (distinct temp per write, same dir, no leftovers, failed write leaves nothing).
2. **T29 Minor 2 — steps using an auto-detected date column rejected at save.** `runs/time_series.py` `date_column_from_schema(schema_json, target)`: builds a frame from the dataset's stored `sample_rows`, classifies columns from stored dtypes (datetime / object-str-string / numeric), reuses `datetime_like_columns`; returns the column only when exactly one candidate (none = row order; several = execute asks to choose). `api/pipeline_specs.py` `_save_date_column(...)`: explicit choice wins, else auto from the linked dataset (same workspace only). Used on create, update (spec's dataset) and clone/create-from-template (`create_spec_family`). Execute unchanged (full-data check remains the authority). Tests: `test_auto_detected_date_column_rules_are_checked_on_save` (create 422, update 422, two-date dataset allowed, clone onto single-date dataset 422) and `test_date_column_from_schema` (unit).
3. **T17 — web tuning limits fetched from the API.** `tuning_limits.tuning_limits()` dict; `GET /describe/models/{id}` adds `tuning_limits` next to `tuning_methods`. Web: `TuningLimits`/`TuningLimit` types, `ModelCard.tuning_limits?`; `AlgorithmTuning` lost all mirrored constants, takes `limits` prop (from `AlgorithmCard` card query); until loaded the row is inert (radios disabled, no inputs/tooltip) without stripping the saved tuning. No new copy (no i18n changes). API test `test_describe_model_sends_the_tuning_limits`; web tests: limits drive defaults/max/clamp/tooltip, inert while loading; fixtures in `AlgorithmsStep.test` and `algorithms.i18n.test` carry `tuning_limits`.
4. **T17 — engine `max_grid_size` default single source.** `pycaret.core.supervised.DEFAULT_MAX_GRID_SIZE = 500` used by both `tune_model` and `_tune_model_supervised_native`; server `MAX_GRID_COMBINATIONS = DEFAULT_MAX_GRID_SIZE`. Engine test `test_max_grid_size_default_has_one_source`.

Release notes: one `CHANGED` (tuning limits) and two `FIXED` lines appended under Session 2026-11-11.

## Verification

- Engine `test_task17_tune_search.py`: 5 passed.
- API `test_task30_optuna_tuning.py` 12 passed; `test_pipeline_specs_api.py` 12 passed; `test_pipeline_specs_time_series_anomaly.py` + `test_plots_endpoints.py` 37 passed.

Commits: 469c3c7e (tuning limits single source, web from API), 6cff0331 (plot cache temp), c0c8861c (auto date column on save), 6d3f9677 (release notes).
- Web: `npm run typecheck` clean; eslint clean on touched files; vitest `AlgorithmTuning.test` + `AlgorithmsStep.test` (30) and `AlgorithmTuning.test` + `algorithms.i18n.test` (15) pass.
- Ruff check + format clean on all touched Python.

## Concerns

- Save-time detection uses the stored sample (<= 20 rows). A column whose sample looks like dates but whose full data does not would be refused at save although the worker would not treat it as the date column (false positive, unlikely); the fix is to set the date column explicitly. A sample that misses a candidate only defers the error to execute, as before.
- The fresh worktree venv lacked sktime; ran the documented `uv sync ... --no-extra deep ...` before the time-series tests.
- Release-notes appends sit at the end of the Changed/Fixed lists, where parallel packages also append: expect trivial merge conflicts.
