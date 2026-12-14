# design-forecastfix (BIZFIX H7: forecasting as businesses record sales)

Branch feat/studio-v2-forecastfix (from INT19 bb5097d5). Three parts, one commit each (+ web/docs).

## (b) Gap fill rule — `forecast.gap_fill`
- Values `zero` | `interpolate`. Omitted = default from the target column name
  (`default_gap_fill`): flow words (sales, units, qty, orders, revenue, ventas, unidades, cantidad,
  pedidos, importe, ingresos, demanda, ...) -> `zero`; anything else (stock, level, price,
  temperature, balance, ...) -> `interpolate` (the old behaviour, so stored pipelines keep meaning).
- `zero`: dates missing from the regular calendar and empty cells of the series become 0. The
  calendar may then be much sparser (up to 90 % holes, instead of 25 %) because a slow SKU sells
  on few days. `interpolate`: unchanged.
- Notes carry the rule: `preflight_dates_filled_zero`, `preflight_series_gaps_zero` (new) vs the old
  interpolate notes. Preflight warning `data_gap_fill_default` tells which default was chosen
  with a fix `set_gap_fill`.
- Intermittent demand: share of zero periods >= 30 % -> preflight warning
  `data_intermittent_demand` (`zero_share`), with fix `add_model croston` when Croston is not
  selected. Croston is in the engine catalogue already. No auto-added trial (keeps run shape).

## (c) Calendar + exogenous honesty — `forecast.calendar`
- Engine `pycaret.time_series.calendar` (pure Python, no new dependency: the `holidays` package is
  NOT in uv.lock, so no ADR): national holidays for CR, MX, CO, CL, PE, AR, ES, US with Easter
  (computus), nth-weekday rules, Colombia's Ley Emiliani (moved to Monday), Mexico's Monday
  holidays, Argentina/Chile movable holidays, US observed days; retail events Hot Sale (MX, last
  Monday of May + 8 days), Buen Fin (MX, Thursday before the third Monday of November to that
  Monday), Black Friday, Cyber Monday. `calendar_features(index, country, events)` -> columns
  `cal_holiday`, `cal_bridge` (working day between a holiday and the weekend), `cal_event`.
  Weekly/monthly series get counts of such days per period.
- Setting `{country: "MX", events: true}`; prepare_time_series_frame adds the columns from the
  date index (needs a date column; error `ts_calendar_needs_dates` otherwise).
- Engine trait `uses_exogenous` (from the sktime tag `capability:exogenous`). Preflight warning
  `data_models_ignore_exogenous` lists selected algorithms that ignore the extra columns
  (fix `remove_model`).
- Template "Daily store sales" v2: algorithms that consume X (`arima`, `lr_cds_dt`,
  `ridge_cds_dt`, `lightgbm_cds_dt`), calendar off because the sample already carries holiday flags.
  Generator flags now come from the real ES / MX calendars (Easter and movable days included).

## (a) Many series — `forecast.series_column`
- One column (SKU, store) splits the data into series; each is prepared alone (its own gap fill,
  so a SKU's missing days are zeros) on the shared calendar, then the same algorithm is trained on
  every series (same settings). Stateless: the engine is called once per series; nothing global.
- Cap: `PlanLimits.max_forecast_series` (free/evaluation default 20) when billing is on, else
  `Settings.forecast_max_series` (`PYCARET_FORECAST_MAX_SERIES`, default 500) for licensed
  installs. Over the cap: the largest series by total are kept and a note says how many were left
  out and what the cap is (`preflight_series_capped`). Cap stamped on setup at execute
  (`_series_cap`) so the worker needs no user context.
- Trial result: metrics = mean over series (ranking unchanged); `params._series` =
  `{column, total, used, cap, skipped, rows: [{series, points, zero_share, metrics}]}`;
  artifact = `PanelForecaster` (dict of fitted per-series pipelines + each holdout X);
  `predict(fh)` returns the aggregated (summed) forecast so the Forecast tab / report show the
  total series; `predict_by_series(fh)` gives per series. Plots/report rebuild the aggregate series
  (sum per date) through `prepare_time_series_frame(series_column=...)`.
- Tuning and explainability are skipped for panel trials (note `trial_series_not_tuned`).
- Web: series column picker, gap-fill picker and calendar picker in Forecast settings; a
  per-series table on the trial page.

## Contract
- RunConfig / `model_selection.forecast` only gains optional keys; old pipelines unchanged.
- No migration (JSON columns).
