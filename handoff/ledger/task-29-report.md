# Task 29 report — Time series and anomaly detection in the Studio

Status: DONE_WITH_CONCERNS (see Concerns)
Branch `feat/studio-v2-t29` (worktree `.worktrees/sv2-t29`), base 3da21ae8.

## Commits

- 7f0c8304 feat(engine): time-series Studio steps for the target series and exogenous columns
- f69067e4 feat(api): time-series and anomaly pipelines in the Studio
- a74ac01e feat(web): time-series and anomaly pipelines in the Studio
- 39932ad4 docs(revamp): release note (one `ADDED` line in the Studio v2 block)

## What changed

Engine
- `pycaret/steps/time_series.py`: `time_series_scopes(step)` (subset of
  exogenous/target), `split_time_series_steps`, `compile_time_series_spec`.
  Target-series steps: standard/minmax/robust/maxabs scaler, power
  transformer, log transform (all invertible). Exogenous: every step except
  `target_encoding`, `feature_selection` (need the target as a label) and
  text steps. A step must act on the target alone or on exogenous columns only.
- `TimeSeriesExperiment(exogenous_preprocessing=, target_preprocessing=)`;
  `_build_ts_preprocess_pipeline` wraps them in sktime `TabularToSeriesAdaptor`
  (exogenous pandas in/out before the forecaster; target inside the
  `TransformedTargetForecaster`, so forecasts are inverted). No change when
  both are None.
- `StepCard.time_series_scopes` (catalogue field); `log_transform` gained
  `inverse_transform`.

API
- TS rejections lifted in pipeline specs (create, clone, execute) and
  templates. TS specs need a target; steps checked against the rules on
  create/update/clone/validate/execute (422 with the step id).
- `model_selection.forecast = {fh 1..500, fold 2..10, fold_strategy
  expanding|sliding}` validated (422; also 422 on non-TS tasks), dropped from
  plan params, applied as run setup params via new
  `dispatch_run(setup_overrides=)` (recorded on the run snapshot). Defaults
  fh 12 / 3 folds / expanding. Execute returns 422 when the spec's dataset
  row count is below `(fold+1)*fh+1`.
- Worker: `prepare_time_series_frame` makes a CSV's single clean date column
  the sorted time index (PeriodIndex when the frequency is regular, else a
  RangeIndex in time order); a column referenced by a Studio step stays a
  column. `_build_experiment` compiles TS steps into the two preprocessors,
  passes `target`, and sets `n_jobs=1` for TS (parallel trials broke sktime's
  process pool: "executor ... has been shutdown" and empty metrics).
  `_extract_params` descends nested pipelines, so TS trials record the
  forecaster's params. Follow-on actions (`_experiment_setup`) honour the
  snapshot's setup params. LLM assistant keeps refusing TS (message reworded).
- Baseline: unchanged rule (classification/regression only) — asserted for TS
  and anomaly runs. Ensembles: the existing options endpoint returns
  `supported=false` + reason; asserted.

Web
- New pipeline dialog offers "Time series forecasting" (needs a target, with a
  hint about the date index).
- Studio for TS: catalogue filtered by `time_series_scopes`, target column
  pickable, note explaining target vs exogenous steps, recommendations filtered
  to exogenous-valid steps, LLM assistant hidden.
- Algorithms step: `ForecastSettings` card (horizon, CV folds, fold strategy),
  each with an `InfoTooltip` (what / range / effect), row-count hint, Train
  disabled when the dataset is known to be too short. `selectionFromEntries`
  takes an optional `forecast`. Tuning controls untouched (T30).
- Results: anomaly runs show "Anomaly score distribution" (existing
  `/runs/{id}/trials/{tid}/plots/score_distribution`, real scores) with a
  detector picker instead of a "best model" card; TS runs show
  "horizon N · K <strategy> folds" and rank by MASE by default; `MASE`,
  `RMSSE`, `SMAPE` added to the lower-is-better fallback list.

## Tests run

- Engine: `packages/engine/tests/test_steps_time_series.py` (7 passed);
  `test_session45_ts_native_setup_full_drain.py`, `test_describe_steps.py`,
  `test_steps_scaling.py` (22 passed).
- API (one file at a time): new `test_pipeline_specs_time_series_anomaly.py`
  (17 passed, incl. end-to-end TS run with steps + forecast settings and an
  anomaly run whose score plot renders); `test_pipeline_specs_api.py` (9),
  `test_pipeline_management.py` (11), `test_pipeline_specs_models.py` (40 passed,
  1 failed — pre-existing, see Concerns), `test_baseline_trial.py` (15 passed).
  Web neighbours: `AlgorithmsStep.test.tsx` + `RecommendationsPanel.test.tsx` (35 passed).
- Web: `npx tsc --noEmit -p .` clean; eslint clean on touched files; vitest
  `AlgorithmsStep.forecast.test.tsx` (5), `RunResults.tasks.test.tsx` (2),
  `PipelineStudio.test.tsx` (29), `PipelineStudioList.test.tsx` (12).

## Concerns

- `test_pipeline_specs_models.py::test_tuning_with_no_search_space_is_not_recorded_as_tuned`
  fails with `MultipleResultsFound`: it selects the run's trials with `.one()` but T20 adds a baseline
  trial to every classification compare run. Not touched by this task
  (pre-existing since the T20 merge); fix is to exclude `is_baseline` in the query.
- Engine: some sktime forecasters (e.g. `polytrend`) always fail CV because
  `TimeSeriesExperiment.create_model` requests prediction intervals
  (`alpha=0.05`); the trial still succeeds but has no metrics. Pre-existing,
  not changed here. The RMSE scorer also logs a sklearn `squared=` warning.
- A Studio step that references the date column (e.g. dropping it) keeps it as
  a column, so the series then has no time index (integer index, no
  seasonality detection). Documented in the code; the dialog hint tells users
  the date column becomes the index.
- Anomaly chart is computed on request by the existing trial-plot endpoint
  (reloads the CSV and the pickle); inline-data runs cannot render it (404,
  shown as the chart's error state).
- Trial-detail TS plots (`forecast` etc.) are still not wired in
  `_compute_run_plot` (pre-existing 501).

## Fix round 1 (base 39932ad4)

Merge: `feat/studio-v2` (d145113a) merged as 079c5d1c. Conflicts resolved
keeping both sides: StepCard (T33 `requires_extra`/`available` + T29
`time_series_scopes`), web `StepCard` type, `model_selection` (T30 optuna
keys + forecast settings), `pipeline_specs` (T27 `require_spec_role` /
`_live_spec(..., "editor")` + TS checks; execute no longer rejects TS),
release notes. No new routes; the touched routes use T27's helpers like
their neighbours. T30's version of the tuning test kept.

Must-fix 1 — time ordering never fails silently
- `runs/time_series.py`: `prepare_time_series_frame` always resolves one date
  column and sorts by it; `TimeSeriesDataError` (plain English) when there is
  no date column, several date-like columns, a step using the date column,
  empty/unreadable dates, or duplicate timestamps. No fallback path left.
- Optional explicit date column: `model_selection.forecast.date_column`
  (validated; must not be the target; steps may not use it; checked on
  create/update/clone/execute). It reaches the worker as the reserved setup
  key `_date_column` (popped by `_build_experiment`) and skips auto-detection.
- Execute (compile time): loads the run's frame (inline rows, the CSV data
  source, or a sklearn dataset; same rules as dispatch) and runs the same
  preparation, so each case is a 422 before any job is queued; the row-count
  check now uses the loaded frame (covers inline data and data-source
  overrides). Run time: the worker raises the same error, so the trial fails
  with that message.
- UI: "Date column" select (Automatic default) with a "?" tooltip in forecast
  settings; an explicit date column is removed from step column pickers;
  the canvas note mentions it.
- Note: this applies to every time-series run (also non-Studio), which now
  needs a date column.

Must-fix 2 — anomaly score plot bounded and cached
- `anomaly_plot_max_rows` setting (default 20,000, env
  `PYCARET_ANOMALY_PLOT_MAX_ROWS`, min 100): anomaly plots score a fixed-seed
  sample beyond it; the envelope reports `rows_scored` / `rows_total` and the
  card says when it is a sample.
- Cache: `artifact_dir/plot-cache/<trial_id>/<kind>-<sha16>-<cap>.json`
  (atomic write, best effort), served without loading the pickle or data.

Minors
- Root cause of the "fitted without feature names" warning: the engine's
  anomaly plot scored raw rows with the bare detector, skipping the fitted
  preprocessing (Studio steps included). Fixed in `plots/anomaly.py`
  (45926969) with a test comparing to `decision_scores_`.
- Anomaly card shows the API's error detail (e.g. inline-data runs) and an
  explanation when no detector has a saved model.
- `forecast_setup_params` documents that only an integer horizon is supported.

Commits: 079c5d1c (merge), 45926969 (engine), 35bf9c10 (web), 2ed5f3c7 (api).

Tests: engine `test_steps_time_series.py` 8 passed; API
`test_pipeline_specs_time_series_anomaly.py` 24 passed (new: shuffled rows
sorted, every no-fallback case, worker-time duplicate failure, four execute
422s, explicit date-column rules, plot cap + cache served without recompute);
web tsc + eslint clean, vitest `AlgorithmsStep.forecast` + `RunResults.tasks`
(9), `PipelineStudio` (29), `AlgorithmsStep` (24).
Neighbour API files after the merge: `test_plots_endpoints.py` 10,
`test_pipeline_specs_api.py` 12, `test_pipeline_management.py` 11,
`test_pipeline_specs_models.py` 41 (all passed; T30 fixed the tuning test).

Controller ruling on the no-date concern (02cad5c9):
- No date-like column and no explicit `date_column`: allowed again. The rows
  keep their file order (RangeIndex); `prepare_time_series_frame` sets
  `attrs["time_index"] = "row_order"`, execute records
  `setup_params._time_index` on the run snapshot (`"date_column"` otherwise),
  and both the Algorithms step (forecast settings) and the results page show
  "No date column: rows are treated as already in time order."
- Several candidates without a choice: still 422, naming them; the picker
  lists date-like columns first ("(looks like dates)") and warns until one is
  picked (client-side mirror of the server rule in `likelyDateColumns`).
- Explicit or single date column: always sorted by; NaT, duplicates and steps
  using it remain errors (422 at execute, failed trial at run time).
- Tests: API file 24 passed (new: no-date run succeeds with `row_order`
  recorded; ambiguous 422 lists `('month', 'shipped')`); web vitest
  `AlgorithmsStep.forecast` + `RunResults.tasks` + `ForecastSettings.helpers`
  (13), `PipelineStudio` (29); tsc and eslint clean.
- The earlier note that every time-series run needs a date column no longer
  applies.

Status after fix round 1: DONE.
