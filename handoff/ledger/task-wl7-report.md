# Task WL7 report (lessons: time series and interpretability)

Branch feat/studio-v2-wl7, worktree .worktrees/sv2-wl7. Pages: 7 of 7 complete.

Lessons (apps/learn/content/lessons/en): time-series/components, stationarity, forecasting-models, backtesting; interpretability/feature-importance, shap, partial-dependence. ~930-1090 words each, 3-question quizzes, status complete.
New diagrams (apps/learn/components/diagrams): SeriesDecomposition, DifferencingEffect, ForecastBaselines, BacktestWindows, ImportanceCompare, ShapWaterfall, PartialDependence.

Checks: node_modules absent, so `npm run catalogs` and builds were NOT run. Self-check script verified frontmatter (3 quiz items, 4 options, prerequisites in curriculum.json, docs slugs exist in apps/site/content/docs/en, diagram files exist, H2 order). KaTeX and TSX were not compiled: controller should run build/typecheck/catalogs.

Code-vs-spec discrepancies:
1. Time-series plots (forecast, decomposition, acf, pacf, residual_diagnostics) are in the plots registry and the Forecast tab calls /runs/:id/plots/:kind, but services/api/pycaret_server/api/plots.py `_compute_run_plot` has no time_series branch (falls to HTTP 501 "not wired"). Lessons describe the Forecast tab as designed; verify in the live app and fix the API or the try-it text.
2. SHAP is not exposed in the app: engine has plots.feature.shap_summary (soft dep) but it is not in the plot registry. Partial dependence/ICE: engine functions exist, also not in registry or UI. Lessons say so and show notebook snippets using pipeline.joblib from the export bundle (not verified that `pipe[:-1]` slicing works on the exported pipeline).
3. No differencing step and no ADF/KPSS in the app; differencing happens inside arima/auto_arima. Target transforms are limited to 4 scalers, Power Transformer, Log Transform (log1p).
4. Time-series plots in TrialDetail appear under group "Curves"; explainability group is empty for time series.
5. Feature importance plot labels fall back to feature_N if preprocessing changes column count; permutation importance uses n_repeats=5 in the app.
6. tryIt steps in stubs ("Runs > time series run > model candidate > Plots") were replaced with Forecast tab paths.
7. Lesson bodies do not link to docs (docs links render from frontmatter); the Leaderboard "MASE column" in backtesting try-it is assumed from the default sort metric, not checked in the UI.
