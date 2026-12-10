# Task GTS report: T29 gaps (time series + anomaly)

Status: DONE
Branch `feat/studio-v2-gts` (worktree `.worktrees/sv2-gts`), base 79d112cd. Not pushed or merged.

## Commits

- 01fb6142 fix(engine): time-series CV scores the point forecast; no-interval forecasters get metrics
- 13dec921 fix(engine): anomaly plots score pyod detectors with an array (no feature-names warning)
- 286d24d5 fix(api): plots for inline-data runs; validate/execute refuse steps on the date column
- cc888027 docs(revamp): release notes for the T29 follow-ups (GTS)

## Already on the base (checked, not redone)

- Re-review minor 1, unique temp cache name: 6cff0331 (P7). `_write_plot_cache` writes `<cache>.<uuid>.tmp`.
- Re-review minor 2, auto-detected date-column steps refused at create/update/clone: c0c8861c (P7). Uses `date_column_from_schema`.

## 1. Date column used by a step: reject, do not preserve

Decision: **reject** (422), extending what P7 started. Why:
- The date column is the series' time index, so it cannot also be a feature. Every step on it is a drop, impute, scale or encode. A dropped index means nothing. An exogenous date feature would also need future values over the horizon, and the Studio never supplies those. Keeping it as both index and column would let it into the exogenous set (X), and a string or datetime X breaks exogenous forecasters.
- Rejection stops before any job runs, with a clear message. Preserving it would have to work silently in the worker for every step type.

Where it is now enforced:
- create, update, clone: explicit date column, or the only date-like column of the linked dataset (P7).
- **New:** `POST /pipeline-specs/{id}/validate` returns `valid=false` with the step id and the "uses the date column" message.
- **New:** execute checks the auto-detected column from the dataset schema, not only an explicit choice. This covers data it cannot read inline, such as a non-CSV upload. Its frame-based check (`prepare_time_series_frame`) is unchanged.
- worker: `prepare_time_series_frame` raises, so the trial fails with the message. Unchanged.

## 2. CV metrics without prediction intervals

Root cause, worse than reported: `TimeSeriesExperiment.create_model` and `tune_model` passed `alpha=0.05`. In `get_predictions_with_intervals` that is the quantile used as the *point* forecast.
- Forecasters without `capability:pred_int` (polytrend) raised on every fold, so the whole set was `None`.
- Interval-capable forecasters were scored on the 5% quantile. Naive on airline gave MAE 198, MAPE 0.49.
- Legacy PyCaret's default was `point_alpha=None`.

Fix:
- `alpha=None`: point metrics now score `predict()`.
- New `_metrics_for(forecaster)` drops interval-only metrics (score funcs that take `lower`/`upper`, i.e. COVERAGE) when the forecaster has no intervals. Applied to CV and to `predict_model` holdout metrics.
- The RMSE container used `mean_squared_error(squared=False)`, which raises on sklearn 1.7.2. Holdout RMSE failed with a logged traceback, which was the "squared=" noise. It now uses `root_mean_squared_error`.
- Behaviour change: metric values for interval-capable forecasters change, because they were biased before. Noted in the release notes.

## 3. Anomaly chart for inline-data runs

- `dispatch_run` already keeps the inline rows on the run snapshot (`snapshot["data_inline"]`; follow-on actions and drift already use them). The plot code wrongly said only the row count was stored.
- `_load_dataset_frame` gains a third path that loads those rows. Run and trial plots now render for inline runs, scoring exactly the training rows. Nothing is fabricated and no new storage or migration is needed.
- The 404 now only appears when an old snapshot lacks the rows, with an accurate message.

## 4. Feature-names warning

Reproduced in the engine:
- an engine-built pipeline with a Studio step;
- a bare pyod detector;
- a single-step pipeline.

pyod fits its inner sklearn model on NumPy, so scoring with a DataFrame warns. `_scores_and_labels` now passes an array when the detector has no `feature_names_in_`. The tests record warnings instead of using `-W error`, because the scorer swallows exceptions. They also assert that scores equal `decision_scores_`.

## Tests (targeted, at most 2 files at a time)

- Engine:
  - new `test_ts_point_metrics_without_intervals.py` (4). Red before the fix: polytrend had no metrics, naive MAE did not match a manual `predict()` CV, RMSE raised.
  - new `test_anomaly_plot_feature_names.py` (3, red before).
  - TS neighbours: session40+41 (18), session42+43 (19), session44 + `test_steps_time_series.py` (15), `test_steps_time_series.py` + `test_session49_to_52_plots_remaining.py` (32). All passed.
- API: `test_pipeline_specs_time_series_anomaly.py` 29 passed. It includes 3 new tests:
  - validate refusal, plus an update that sets an explicit date column a step uses;
  - an end-to-end polytrend run whose trial has finite MASE/MAE/RMSE/MAPE and no COVERAGE;
  - an end-to-end inline-data anomaly run whose score plot is 200 and scores equal the detector's `decision_scores_`.
  - The polytrend API test was written after the engine fix; the engine test is its red counterpart.
- Neighbours: `test_plots_endpoints.py` + `test_pipeline_specs_api.py`, 23 passed.
- Ruff check and format clean on every touched file. `containers/` is excluded by the repo config.
- No web change. No migration.

## Notes

- Trial-detail TS plots (`forecast` etc.) are still 501 in `_compute_run_plot`. This predates T29 and is out of scope.
- `tune_model` with `optimize="coverage"` on a forecaster without intervals is not special-cased. Edge case, unchanged.
