# Review: feat/studio-v2-gts (01fb6142..cc888027 on 79d112cd)

Ran: engine `test_ts_point_metrics_without_intervals.py` + `test_anomaly_plot_feature_names.py` = 7 passed (237s); API `test_pipeline_specs_time_series_anomaly.py` = 29 passed (159 warnings, not inspected individually).

### Spec Compliance
- ✅ Spec compliant.
- Verified: alpha=0.05 as point forecast was a real bug. `get_predictions_with_intervals` docs `alpha` as "the quantile to use for the point predictions"; with alpha set and no `capability:pred_int` it raises ValueError (so every fold failed). `alpha=None` is the function's own default and what predict_model already uses (time_series.py:550). Intervals are still computed in CV: `coverage=0.9` is still passed, and predict_model still returns lower/upper when the forecaster supports them. No other caller in services/api passes alpha to the TS experiment (grep: only unrelated stats alphas).
- ⚠️ Not verified: the 159 warnings in the API run (could include the feature-names warning on a path the tests do not cover).

### Strengths
- Root cause found and explained; tests are red-before (polytrend metrics, manual `predict()` CV equality for naive, RMSE on sklearn 1.7).
- `test_point_metrics_score_the_point_forecast_not_a_quantile` recomputes CV MAE independently with NaiveForecaster: a real behaviour test, not a smoke test.
- Inline-row path reads only `run.snapshot["data_inline"]` of the run already authorised by the route; `load_run_frame` still requires the run's workspace and path 1 (data_source_id) stays workspace-scoped. No cross-tenant read possible: inline rows come from the run's own snapshot only.
- Date-column rejection is consistent across create/update/clone/validate/execute and reuses `_save_date_column`; workspace check on the Dataset is kept.
- Anomaly test asserts scores equal `decision_scores_` and records warnings instead of `-W error` (correct, since the scorer swallows exceptions).

### Issues
#### Critical
None.
#### Important
None.
#### Minor
1. time_series.py:~1013 (tune_model): still uses `_build_ts_metric_registry()` not `_metrics_for(...)`. `optimize="coverage"` on a forecaster without intervals scores NaN coverage (no clear error); and with alpha=None on a non-interval forecaster the lower/upper are NaN so the search is meaningless. Consistent with create_model for all point metrics (optimisation target now matches CV target, good), but add a ConfigurationError when the optimize container is interval-only and the forecaster lacks `capability:pred_int`. The report acknowledges this as unhandled.
2. pipeline_specs.py validate (~l.575): returns only the first offending step; collecting all offenders would be friendlier. Also `check_steps_avoid_date_column([step], ...)` one-by-one is fine but loops needlessly; minor.
3. plots.py path 3: `except ValueError: pass` silently falls to 404 whose message says rows "were not kept", which is inaccurate when rows exist but fail to parse. Low likelihood.
4. plots.py: 404 branch still keyed on `snap.get("data_inline_rows")` (count) while the loader uses `data_inline`; fine today, but a docstring/comment noting the coupling would help.
5. `_metrics_for` uses `get_tag("capability:pred_int", False)` while `get_predictions_with_intervals` uses `get_tag("capability:pred_int")`; harmless, but unify.
6. Behaviour change (metric values shift for interval-capable forecasters) is documented in release notes; no test pins the old vs new values for an API-level run (acceptable).
7. Tests are marked slow and take ~4 and ~6 minutes; the engine file's only fast test is the RMSE one.

### Assessment
**Task quality:** Approved with minors
**Reasoning:** The alpha=0.05 point-quantile bug is real, the fix is correct and well tested, intervals are still produced where the UI needs them, and the inline-row path is tenant-safe. Remaining items are minor edge cases (tune_model with coverage on non-interval models).
