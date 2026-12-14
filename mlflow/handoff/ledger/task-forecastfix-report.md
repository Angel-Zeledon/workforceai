# task-forecastfix report (BIZFIX H7: forecasting as businesses record sales)

Branch `feat/studio-v2-forecastfix` (worktree `.worktrees/sv2-forecastfix`, from INT19 bb5097d5).
Design note: `design-forecastfix.md`. Not pushed.

**Status: submitted forecastfix-py3 and forecastfix-ci3 (ALL), awaiting controller.** Run 3 fixes the py2 / ci2 failures (commit 55b8c772). py1, ci1, py2 and ci2 are superseded.
Nothing was run locally with pytest, tsc, vitest or npm. Light local checks only:
- ruff check/format on the touched files; four files were already not format-clean at HEAD and were left as they were.
- The error-code and note scanners run as plain scripts: no missing or orphan strings, placeholders OK.
- The non-client functions of `test_forecast_business.py` were called from a plain script: 26/26 pass.

## Commits
| Commit | Content |
|---|---|
| 383c1e92 | engine: `pycaret/utils/calendars.py` + `uses_exogenous` trait + `test_calendars.py` |
| bc65f025 | api: gap rule, calendar, series column, panel training, preflight, codes en+es, plan cap, `test_forecast_business.py` |
| 796a71c6 | template "Daily store sales" v2 |
| d2de2c00 | web: forecast settings pickers, preflight fixes, per-series table, cap on Usage & plan, vitest |
| e3b5ce87 | docs en/es `tasks/time-series.mdx` + release-notes entry |
| 2e60d222 | controller decisions: an unset rule stays "estimated", the zero rule is recorded only at creation, a preflight suggestion for older pipelines, docs wording; also restores the monthly template (see below) |

## Controller decisions applied (2e60d222)
- **(4)** The 20-series cap for evaluation accounts is kept.
- **(5) Saved pipelines are not changed silently.**
  - An unset `gap_fill` now always means interpolate, in `prepare_time_series_frame`, the panel loader and the preflight.
  - The zero default is recorded only when a pipeline is created, by `with_new_pipeline_gap_fill`. It is called from `create_pipeline_spec` and from `create_spec_family`, which covers studio templates and use cases but skips clones (`forked_from`). Updates never refill it.
  - It is only recorded for targets named like sales; other names stay unset, which means estimated.
  - Both forecasting use-case templates now say `gap_fill: zero` explicitly. Their samples have no missing dates, so their results are unchanged.
  - Older pipelines named like sales that have missing days get the preflight warning `data_gaps_look_like_sales` ("this looks like sales: missing days probably mean zero"), with a one-click `set_gap_fill zero` fix. Strings are in English and Spanish.
  - The web picker's empty option is now "Not chosen (estimated)". The name-based default was removed from the web, because the server records it at creation.
- **Docs:** the page is called "Usage & limits" / "Uso y límites". Retail-event dates are described as typical patterns, and the docs say that regional holidays and holidays decreed for a single year are not included. The same wording is in the in-app help.
- **ast.parse:** every changed Python file parses. ruff is clean. The note and error-code scanners show no gaps.
- **Plain-script run of `test_forecast_business.py`:** 29 of 29 pass. The client-based tests were not run locally.
- **Fix of my own mistake:** commit 796a71c6 also changed the monthly "sales-forecast" template's algorithms, because the replacement matched both templates. 2e60d222 restores naive / snaive / ets / theta there; only "Daily store sales" (v2) moves to ARIMA and the regression forecasters.

## Finding → change → commit → tests

### (a) Many series at once (SKU or store column)
- **Setting:** `forecast.series_column`, carried as the `_series_column` setup key.
- **Preparation:** `runs/panel.py` `prepare_panel` gives each series its own gap fill on one shared calendar.
  - Series shorter than the horizon and folds need are left out and listed.
  - Every unusable case raises a coded error.
- **Training:** the trial job trains the same algorithm on every series (the engine is called once per series, so it stays stateless).
  - Trial metrics are the mean over the series, so the ranking works as before.
  - `params._series` keeps each series' points, total, zero share and metrics, plus how many were capped, too short or failed.
  - The artifact is a `PanelForecaster`. Its `predict` returns the sum over the series, so the plots, report and impact show the total series.
  - Tuning is skipped for these runs.
- **Cap:** `Settings.forecast_max_series` (`PYCARET_FORECAST_MAX_SERIES`, default 500) for licensed installs.
  - When billing is on, `PlanLimits.max_forecast_series` lowers it; the evaluation ("free") plan is 20.
  - The cap is stamped on the setup at execute and preflight, so the worker needs no user context.
  - When over the cap, the largest series are kept and the note `preflight_series_capped` says how many were left out.
  - The cap is shown on Usage & plan (`PlanLimitsRead.max_forecast_series`).
- **Web:** a series-column picker, and a per-series table on the trial page (`SeriesResultsSection`).
- **Commits:** bc65f025, d2de2c00.
- **Tests:**
  - `test_forecast_business.py`: split, cap, zero fill, totals, too-short series, coded errors, merging repeated dates, `fit_panel` / `PanelForecaster`, and a slow end-to-end run with 3 SKUs.
  - `SeriesResultsSection.test.tsx`.
  - `preflight.test.tsx`.

### (b) A missing day means zero for sales
- **Setting:** `forecast.gap_fill`, either `zero` or `interpolate`.
- **Default from the column name** (`default_gap_fill`). Superseded by 2e60d222: an unset rule is now estimated; the name-based zero is recorded only at creation (see above).
  - Flow words (sales, units, qty, orders, revenue, ventas, unidades, ...) → zero.
  - Level words (stock, price, balance, ...) and any other name → interpolate. That is the old behaviour, so stored pipelines with neutral names such as `y` keep their meaning.
- **The user can change it:** a "Missing days" picker whose "Automatic" option shows the rule it picked. The preflight fix `set_gap_fill` changes it too.
- **Zero rule details:** it allows up to 90 % missing dates (so a slow SKU still works). Empty cells become 0, with the notes `preflight_dates_filled_zero` and `preflight_series_gaps_zero`.
- **Intermittent demand:** when 30 % or more of the periods are zero:
  - Single series: `data_intermittent_demand`, with an "Add Croston" fix.
  - Several series: `data_intermittent_series`.
  - `data_target_zeros_mape` is replaced by the intermittent warning when the series is intermittent.
- **Commits:** bc65f025, d2de2c00.
- **Tests:**
  - `test_forecast_business.py`: name defaults, zero vs interpolate on both kinds of data, empty cells, the Croston fix.
  - `ForecastSettings.helpers.test.ts`.

### (c) The "with holidays" case must use exogenous-capable models, plus country calendars
- **Calendar:**
  - The `holidays` package is not in uv.lock, so I wrote a pure-Python calendar instead. No new dependency, so no ADR or uv lock change.
  - Countries: CR, MX, CO (Emiliani moves to Monday), CL, PE, AR (movable holidays), ES, US (observed days), all including Easter.
  - Retail events: Black Friday, Cyber Monday, Hot Sale (MX, AR), Buen Fin.
  - Output columns: `cal_holiday`, `cal_bridge`, `cal_event`; daily flags, or counts per period for weekly and monthly series.
- **Setting:** `forecast.calendar` = `{country, events}`. It is optional and needs a date column (`ts_calendar_needs_dates`).
- **Engine trait:** `uses_exogenous`, read from sktime's `capability:exogenous` tag.
  - Preflight `data_models_ignore_exogenous` names the chosen algorithms that ignore the extra columns, with a `remove_model` fix.
  - Checked locally: arima, auto_arima, lr_cds_dt and ridge_cds_dt read the extra columns; naive, snaive, ets, theta, croston and exp_smooth ignore them.
- **Template "Daily store sales" v2:** algorithms changed from naive / snaive / ets / theta to arima / lr_cds_dt / ridge_cds_dt. The text en/es explains why.
- **Commits:** 383c1e92, bc65f025, 796a71c6, d2de2c00.
- **Tests:**
  - `test_calendars.py`: Easter, CO / MX / AR / US rules, events, bridge days, daily and monthly features, traits.
  - `test_forecast_business.py`: calendar columns, no-date error, preflight blind-model warning.
  - The template tests in `test_use_case_cases.py` / `test_use_case_templates.py`.

### Cross-cutting
- **RunConfig:** `model_selection.forecast` only gains optional keys. Old pipelines are unchanged, and the setup snapshot only gains keys when they are set.
- **Coded errors (en+es):**
  - `forecast_gap_fill_invalid`, `forecast_calendar_invalid`, `forecast_series_column_invalid`
  - `ts_calendar_needs_dates`
  - `ts_series_column_missing`, `ts_series_column_is_target`, `ts_step_uses_series_column`, `ts_series_needs_dates`, `ts_series_date_duplicates`, `ts_series_all_too_short`
- **New notes and warnings (en+es).** `panel` was added to `NOTE_FILES` in `test_preflight.py`.
- **Docs:** a new en/es section "Sales data: many series, missing days and holidays", and a release-notes entry.

## Run 2 results and fixes (55b8c772)
- **py2: 1 failure of mine.** `test_create_records_the_rule_but_updates_and_clones_do_not` got a KeyError on `model_selection`. The test's `_create` helper names a spec after `id(selection)`, so passing the same dict twice gave a 409 name clash. The second create now gets its own dict and checks for 201.
- **py2: `test_account_limits.py::test_prediction_log_bytes_per_day` failed with `'str' object has no attribute 'id'`.** I believe this failure was already there before my changes and is not caused by them:
  - The test passes a workspace id string to `deployments._log_sample(db, d: Deployment, ...)`, which expects a deployment.
  - This branch changes neither `deployments.py`, `billing/` nor that test.
  - It is resubmitted in py3 for the record only. The fix belongs to whoever owns the record-keeping / log-limit change.
- **py2: every other file passed.** That covers engine calendars, time-series steps, the time-series pipeline tests (slow ones included), run preflight, preflight, use-case templates, use-case cases (slow ones included, so the template v2 score range held), time-series plots, error codes, public API and the pipeline-spec model tests.
- **ci2:** tsc 0 and vitest all passed. ESLint failed on one warning, `react-refresh/only-export-components` in `SeriesResultsSection.tsx`. `seriesMetricColumns` moved to `SeriesResultsSection.helpers.ts`.
- **ast.parse and ruff** are clean on the changed test file.
- **py3 scope:** only `test_forecast_business.py` and `test_account_limits.py` are rerun; the rest passed in py2 on the same code.

## Submitted
- `forecastfix-py3` and `forecastfix-ci3 ALL` (latest).
- `forecastfix-py2`: the same files as py1 plus `test_pipeline_specs_models.py`. py1 / ci1 are superseded.
- `forecastfix-ci2 ALL`.
- Earlier `forecastfix-py1`: test_calendars, test_steps_time_series, test_forecast_business, test_pipeline_specs_time_series_anomaly, test_run_preflight, test_preflight, test_use_case_templates, test_use_case_cases, test_time_series_plots, test_error_codes, test_public_api, test_account_limits.
- `forecastfix-ci1 ALL`: web typecheck, lint, vitest and build.

## Open questions and risks
1. **The template's expected MASE range (0.4–1.6) is a guess.** The slow full-sample test (`test_documented_score_range_holds_on_the_full_sample`) will confirm it or not; adjust `expected` once a real run is seen. ARIMA on about two years of daily data may also be slow in the sample-run test.
2. **Template generator not changed.** The sample's holiday flags still come from its fixed-date lists. I did not regenerate the CSV because it is checked byte-for-byte. The template leaves the calendar off, because the sample already has flag columns.
3. **Some calendar dates are approximations:**
   - Retail events follow each campaign's usual pattern; the organisers set the real dates each year (MX Hot Sale: last Monday of May, 9 days; Buen Fin: Friday before the 3rd Monday of November through that Monday; AR Hot Sale: 2nd Monday of May, 3 days).
   - The CL June solstice holiday is approximate.
   - Regional holidays are not included.
   - One-off decrees (extra bridge days announced each year in AR / CL) are not included.
4. **Evaluation cap of 20 series:** confirmed by the controller.
5. **Sales default:** resolved per the controller. Saved pipelines keep estimating; new ones start with zero. Old clients that rewrite `model_selection.forecast` without `gap_fill` drop the recorded rule; the preflight suggestion then offers it again.
6. **Many-series runs skip tuning and explanations.** The Forecast tab shows the total series; per-series forecast plots are not built (the data is in `predict_by_series`).
7. **No inflation adjustment** of sales values (for example ARS) is done.
