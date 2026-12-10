# Design: "Check a model on new data" (backtest) — WAVE8-BACKTEST

Branch `feat/studio-v2-backtest` (from int20 cf90b373). No migration (a backtest is a `jobs` row of kind `backtest`, like `autofe`).

## Problem
A model is ranked on its holdout, then goes live. The owner of a SME has no way to answer "is it still good?": the
existing "Test with your own data" (HoldoutPanel / `POST /deployments/{id}/evaluations`) is synchronous, deployment-only,
has no original numbers next to the new ones except a loose dict, no verdict with a stated threshold, no business view,
no drift and no way to act on the answer. Time series cannot be checked at all.

## How real businesses do it
Back-testing / "champion health check": take the data that arrived after training (labelled with what really happened),
score it with the frozen model, compare with the numbers it was approved on, read one verdict, look at what the rule
would have earned, and retrain when the model fell behind. We do exactly that and nothing else.

## What we build
**Job.** `kind="backtest"`, `correlation_id=workspace_id`, payload carries request, progress, result, error (same shape as
autofe; worker handler registered in `worker.py`; in-process pool fallback; one active per workspace -> 409
`backtest_already_running`). Rate limited. Demo accounts blocked.

**Input.** A *model* (a trial: `POST /runs/{run}/trials/{trial}/backtests`, or a deployment: `POST /deployments/{ref}/backtests`)
and a *new labelled data source* (`data_source_id`, already uploaded the normal way; the web panel can upload a file first).
Optional `target` (default: the model's own), `positive_class`, `date_column` (forecasts), `min_rows`.

**Result (all computed from the new file only; never trains).**
- `metrics[]`: the metrics the model was ranked on, recomputed on the file, side by side with the original holdout value
  (`Trial.metrics`; deployment: its current trial). Classification: Accuracy, AUC, PR-AUC (of the positive class), F1,
  Recall, Prec. Regression: R2, MAE, RMSE, MAPE. Forecast: MASE, MAE, RMSE, MAPE, SMAPE.
- `verdict`: primary metric = `retraining.pick_primary_metric` (the same metric retraining/ranking use). Status
  `better | as_good | worse | unclear`. Boundary = original -/+ max(5% relative, 1.96 x standard error of the metric on N rows)
  (reported: `threshold`, `margin_pct`, `noise`). "worse" says "consider retraining". `unclear` when the metric cannot be
  compared or the file is below the minimum rows.
- `business` (classification only): at the deployment's active decision rule (else the trial's saved decision): positive
  class, threshold, rows acted on, how many were right (precision), real positives caught/missed, the same figures at
  save time (`TrialDecision.summary`), and money on these rows when the decision has values (net now vs expected).
  No rule/decision -> `{available:false, reason:"no_decision_rule"}`.
- `drift`: inputs of the file vs the training data, reusing `drift_monitor._score_features` + the per-run minimum rule
  (`run_rows_needed`); not stored as a DriftReport (a backtest is not live traffic, must not raise alerts).
- Time series: the file has the date column and the actuals; rows after the model's cutoff are forecast with an absolute
  horizon and scored (MASE uses the training series). Rows at or before the cutoff are ignored and counted.
- Small files: `min_rows` = 30 classification/regression (200 would be better; 30 is the floor to say anything), 3 forecast
  points. Below -> result is still computed but `data.small=true`, verdict `unclear`, warning with `needed`. Zero labelled
  rows -> refused.

**Coded errors (en+es):** `backtest_target_missing`, `backtest_target_empty`, `backtest_missing_columns` (lists them),
`backtest_no_model_file`, `backtest_file_unreadable`, `backtest_not_supported_for_task`, `backtest_scoring_failed`,
`backtest_ts_*` (date column missing / no rows after the cutoff / irregular dates / needs future columns),
`backtest_already_running`, `backtest_not_found`, `backtest_not_finished`, `backtest_retrain_*`. Extra columns are not an
error: they are ignored and listed as a warning.

**Retrain.** `POST /backtests/{id}/retrain` `{confirm}`: `confirm=false` returns what would happen (recipe, rows, target);
`confirm=true` dispatches the model's pipeline spec on the new data source through the existing
`POST /pipeline-specs/{id}/execute` code path. It trains a *new run*; nothing is promoted automatically (existing
promotion/retrain-decision rules apply). The editor confirms in a dialog.

**Surfaces.** REST (tag `backtests`, summaries), MCP tools `check_model_on_new_data` (write) and `get_new_data_check`
(read), web: a "New data" tab on the trial page and a card on the deployment Test tab, one shared `BacktestPanel`
(source picker or upload, progress, result card, retrain button with confirm). en+es, HelpTips, docs en+es, release notes.

## What we don't build
- No scheduled backtests, no alert on a bad verdict (monitoring already has outcomes + drift; owner can ask later).
- No automatic promotion or automatic retrain. No LLM in the loop.
- No new table, no new dependency. No storing of the scored rows (only aggregates).
- Retrain trains on the new file only (the recipe's own data is not appended): history stays in the original dataset;
  to train on old + new, refresh the dataset. Open question for the owner.
- Panel (many-series) forecasts: scored on the total, as the run was.

## Revision (controller decisions)
- Retrain default is combined: the model's original training data plus the new rows (same columns, exact duplicates of new rows dropped, forecasts get only periods after the last training date, sorted). Option new_only. Row counts of both shown before confirming. Combined table is saved as a new dataset of the workspace on confirm only.
- Synchronous pre-flight (POST .../backtests/preflight): rows, missing/extra columns, target present, small-file warning, with the same coded errors as the job; shown in the UI when the data is picked.
