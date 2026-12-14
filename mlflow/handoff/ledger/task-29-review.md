# Task 29 review: time series and anomaly in the Studio (3da21ae8..39932ad4)

Re-ran `test_pipeline_specs_time_series_anomaly.py`: 17 passed (about 100 s). Rest read from the diff.

## Spec Compliance
- TS rejection lifted in create / clone / execute / templates. A TS spec needs a target. Steps are checked on create, update, validate and execute (422 with the step id).
- Allowlist (`steps/time_series.py`) is sound. Target steps are limited to six value-only invertible transforms (scalers, power, log), each with `inverse_transform`. The `columns == [target]` rule blocks mixed steps. Exogenous steps exclude `target_encoding`, `feature_selection` and text. I checked every registered step: all remaining ones are column-wise (no row removal, resampling or shuffling; outlier_treatment only clips), so none can reorder rows or look ahead. The transformers run inside sktime `TabularToSeriesAdaptor` in a `ForecastingPipeline`, so they refit per CV window with no leakage. The target is never dropped, imputed or encoded. OK.
- Anomaly compile works (end-to-end test passes, score plot renders).
- Algorithms step: horizon, folds and strategy each have an InfoTooltip (what, range, effect). Server validation (fh 1..500, fold 2..10, strategy enum, bool rejected) is also 422 on non-TS tasks. The `forecast` key is stripped from plan params.
- Score distribution comes from the real endpoint, with no fabricated numbers.
- Baseline and ensembles stay off for TS and anomaly (asserted in tests). The other tasks are untouched.
- Deviation: the brief and review ask for fh as a positive int or a list. Only an int is accepted. Acceptable, but it should be documented.

## Strengths
- Clean split of target and exogenous steps with clear error messages.
- `setup_overrides` is recorded on the run snapshot and honoured by follow-on actions.
- Min-rows check, `(fold+1)*fh+1`, is mirrored on the server (422 on execute) and in the UI (Train disabled).
- Good catch on `n_jobs=1` for TS trials.
- Web: lucide icons, dark variants, English copy, `flex-wrap` layout, hidden LLM assistant and filtered recommendations for TS.
- Strong end-to-end tests, including a TS run with steps and forecast settings.

## Issues

### Critical
None.

### Important
1. `services/api/pycaret_server/runs/time_series.py` (`prepare_time_series_frame`): the time ordering is guaranteed only in the happy path. In four cases the frame is returned unsorted, or with the date as a string exogenous column:
   - the date column is referenced by a Studio step (`keep`);
   - the timestamp column has NaT or duplicates;
   - there are 0 or more than 1 date candidates;
   - the date column is not detected.
   Rows then go to the forecaster in file order. A shuffled CSV is silently trained and CV'd out of time order, and a string date in X breaks exogenous forecasters. This is the reported "date column used by a step" concern, and it is worse than "no seasonality detection".
   Fix: when the date column is referenced by a step, still sort by it and index by it. Either reject such steps at compile/validate time, because the date becomes the index and cannot be an exogenous column, or add a message in `check_time_series_steps` when dataset dtypes show a datetime column in `step.columns`. When a single date column is detected with NaT or duplicates, return a 422 or a trial error rather than falling back silently. This is a must-fix because it breaks the "no shuffling in CV" guarantee.
2. `services/api/pycaret_server/api/plots.py` (`render_trial_plot` / `_compute_run_plot`, anomaly branch): each request does `joblib.load` of the pickle, a full CSV re-read and a full-dataset scoring. There is no row cap, caching or concurrency bound. The UI refetches on each detector change (60 s staleTime). The route is trial-scoped via `_trial_access` (consistent with neighbours), so access control is fine. Cost is unbounded for big datasets. Fix: cap rows (sample, say 50k, for the histogram) or cache the figure per trial id.
3. `services/api/pycaret_server/api/plots.py`: inline-data runs return 404 with a generic message, and the anomaly card shows this as an error state. Acceptable (documented) but misleading for a first-class task. Fix: have the card show the specific explanation, or persist inline rows.

### Minor
- The test run logged "X has feature names, but IsolationForest was fitted without feature names". The plot path may feed a raw frame different from the training frame. Check that custom steps are not re-applied incorrectly.
- `model_selection.py`: the fh upper bound (500) is independent of data length unless the dataset row count is recorded. With inline data or a data_source override the check is skipped and the failure comes from the worker. Fine, but note it.
- `ForecastSettings.tsx` tooltip says holdout and each fold take fh points. Correct.
- The pre-existing test failure `test_tuning_with_no_search_space_is_not_recorded_as_tuned` is from T20 (`.one()` vs baseline trial). Not caused by T29, but it should be fixed by someone.
- `AnomalyScoreCard` returns null when there is no ready trial, so a failed anomaly run shows no chart and no message. Minor UX gap.

## Assessment
Needs fixes

## Must-fix list
1. Make time ordering robust. Sort by the detected date column even when a step references it, or reject such steps at compile/validate. Error out, rather than fall back silently, when the date is NaT or duplicated, so CV never runs on unsorted data.
2. Bound the anomaly plot computation: row cap or sampling, and ideally per-trial caching.
