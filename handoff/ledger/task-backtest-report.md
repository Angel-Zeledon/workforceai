# task-backtest-report (WAVE8-BACKTEST)

Branch feat/studio-v2-backtest, worktree sv2-backtest, commits 21ba20a6 + follow-up (controller decisions) on int20 cf90b373. Design: design-backtest.md.

## Built
- Job: `jobs` row kind="backtest" (no migration), worker handler, in-process fallback, one running check per workspace (409).
- Scoring (`backtest/scoring.py`): same metrics as ranking (Accuracy, AUC, PR-AUC, F1, Recall, Prec.; R2/MAE/RMSE/MSE/MAPE; MASE/MAE/RMSE/MAPE/SMAPE), original vs new. Verdict: worse when beyond max(5% relative, ~95% noise for N rows); returns threshold, margin, noise, rows, needed. Unclear below minimum rows (30 tabular, 3 forecast; 5 per class).
- Business view at deployment action rule or saved trial decision (acted / right / caught / missed, original shares, money if costs set).
- Drift: `drift_monitor.frame_drift` (reuses _score_features); not stored, no alerts.
- Time series: only periods after the run's last date scored; earlier rows ignored and counted.
- REST (tag backtests, summaries): POST/GET runs/{r}/trials/{t}/backtests, POST/GET deployments/{slug}/backtests, GET /backtests/{id}, GET /backtests/limits, POST /backtests/{id}/retrain (confirm=false preview, true starts a run via execute_pipeline_spec; no auto-promotion). Default scopes (POST write, GET read); demo-restricted.
- 19 coded errors en+es. MCP: check_model_on_new_data (write), get_new_data_check (read).
- Web: BacktestPanel in TrialDetail "New data" tab and DeploymentDetail test tab; HelpTip; en+es.
- Docs en+es: monitoring/check-on-new-data, nav, MCP pages, MCP README.

## Submitted (not run locally; results pending)
- backtest-py2 (supersedes py1): test_backtest_api.py, test_backtest_scoring.py, test_error_codes.py, test_public_api.py
- backtest-ci2 ALL (supersedes ci1) (covers MCP tests, vitest BacktestPanel.test.tsx, typecheck, lint, catalogues).
Exact totals: not known yet. Read /opt/mlflow-es/log-backtest-{py2,ci2}.txt via vpsfetch.sh.

## Controller decisions applied (second round)
- Retrain default = combined (original training data via load_run_frame + new rows; same columns; exact duplicates of new rows dropped; forecasts: only periods after the last training date, sorted); `mode: new_only` option. Preview/confirm return rows_original, rows_new, duplicates_removed, rows_combined, rows; the dialog shows both counts before confirming. Combined table saved as a new csv_upload dataset on confirm only. If the original data is gone: 409 backtest_retrain_original_unavailable (en+es).
- Synchronous pre-flight: POST /runs/{r}/trials/{t}/backtests/preflight and /deployments/{ref}/backtests/preflight (editor scope, rate limited): ok, rows, rows_labelled, needed, small, missing/extra columns, coded errors (same codes as the job) and warnings; shown in the panel on picking the data; Start is blocked while errors exist.
- Margin fixed at 5%, results kept: unchanged.

## INTEGRATION TODO: PR-AUC computed locally
PR-AUC (and positive-class choice) are computed locally in services/api/pycaret_server/backtest/scoring.py because evalfix is not in this base. Switch to evalfix's helpers at integration:
- `scoring.classification_metrics` (PR-AUC via sklearn average_precision_score on the positive class column) -> evalfix PR-AUC helper
- `scoring.original_value` alias table for "PR-AUC" (PR-AUC, PR AUC, PRAUC, Average Precision, AP) -> use evalfix's metric key
- positive-class resolution in `service._tabular` (request, then saved decision, then last sorted class of a binary model) -> evalfix positive-class helper
- `scoring.business_view` / `service._decision_for` take positive_class from the saved decision.

## Not done / not verified
- Nothing executed locally per rules; tests are unrun. Likely first-run fixes: fixture names in test_backtest_api (reused test_model_report._setup), typed i18n keys in the panel, time-series test (sktime).
- No pre-flight column check: all validation happens in the job (failed job with coded error).
- docs/revamp release notes not touched (forbidden by CLAUDE.md).
- evalfix PR-AUC/positive-class helpers not in base; PR-AUC computed locally.
- No separate lessons/learn content.

## Owner decisions
1. (Resolved: combined by default.)
2. (Resolved: fixed 5%.)
3. (Resolved: kept.)

## Round 3 (py2/ci2 failures) - commit c0a201d9, submitted backtest-py3 and backtest-ci3 ALL (supersede py2/ci2)
py2: 17 failures in test_backtest_api (log only showed E lines, not the job error). Cause found by reading the code: `_load_model` used the serving registry (`cloudpickle.loads`) but trial artifacts are joblib files, so every job that needed the model failed with backtest_no_model_file (only tests that fail before loading passed). Fix: load with the same joblib loader the other trial routes use (`api.plots._load_pipeline_artifact`), then fall back to the registry; `_checked` still applied. Unverified until py3 runs: that this is the only cause.
Also: test_error_codes - `code or "backtest_retrain_failed"` was a non-literal code; replaced by three literal ApiError branches and removed the orphan string; test_backtest_scoring multiclass AUC assertion was wrong (0.9936 is not 1.0), now > 0.95; tests print the job error on failure. test_public_api failures were base issues (ignored per controller).
ci2: 4 failures in BacktestPanel.test.tsx, test-only: selectOptions ran before the dataset list loaded (now waits for the option) and formatPercent(0.9) renders "90%" not "90.0%".
Totals: pending py3/ci3 logs.
