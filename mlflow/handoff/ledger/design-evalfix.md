# design-evalfix — business-relevant evaluation (H1, H5)

Branch `feat/studio-v2-evalfix` (from INT19 bb5097d5). Owner: BIZFIX-EVAL.
Out of scope: action threshold/output plumbing and monitoring (BIZFIX-ACTMON, H4/H6).

## H1 — out-of-time validation

- **What.** Data with a date column was split at random, so the score was measured on rows mixed in time with training rows. Too optimistic for "predict next month".
- **RunConfig.** `setup_params.fold_strategy = "time_holdout"` + `setup_params.time_column`. Same JSON from notebook, API, UI, SDK (`FOLD_STRATEGIES`), MCP (`start_training_run(fold_strategy=..., time_column=...)`). `train_size` keeps its meaning (older share).
- **Engine (stateless).** `time_split.py` sorts by the parsed date, cuts at `train_size` (ties stay on one side), CV is KFold inside the older rows (no shuffle across time). Classification and regression only. Codes `cv_time_holdout_*`, `cv_time_column_*`. A date column feeds the model only as year / month / day / day-of-week parts (studio path: `AutoFeaturePrep`; default supervised, clustering and anomaly paths: same transformer), never as a raw value.
- **Server.** `runs/holdout.py` recomputes the same cut for impact, plots, facts, cohorts, gains and retraining. Every holdout reader reports `holdout_period {column, test_from, test_to}`.
- **Preflight.** If date-like columns exist and the split is random: warning `cv_dates_random_split` with the fix `set_time_holdout`. If the time holdout is on: note `cv_time_holdout_period`. The fix `clear_time_holdout` goes back.
- **Default.** A new classification / regression pipeline created without a validation block on a dataset with a date column (schema kind `datetime`) stores `{fold_strategy: time_holdout, time_column}`. Existing pipelines keep their split and get the preflight suggestion.
- **UI.** Validation settings: a strategy "Test on the most recent dates", a date column select, a callout suggesting it when the data has dates, a HelpTip `terms.out_of_time`, and "Use a random split instead" under the time note.

## H5 — business-relevant model selection

- **Ranking.** Classification default metric AUC (engine `compare_models`, `catalogue`, server `ranking`, results page). Falls back to Accuracy when AUC is missing or all NaN. Regression is unchanged.
- **Class acted on.** `ClassificationExperiment(positive_class=...)` (RunConfig `setup_params`) names it. Impact, gains and the decision default to the saved decision's class, else the run's `positive_class`, else the rarer of two uneven classes (<40%), else the second sorted label. No new picker: the impact calculator's class select stays the place to change it.
- **Rare class.** Two classes with one under 10% of the training rows: the engine adds `PR-AUC` (average precision of the rare class, `pycaret.core.imbalance`), ranks by it and tunes on it. Otherwise tuning uses AUC for two classes and Accuracy for more. The server ranks by PR-AUC when trials report it (unless the user chose a metric). Retrain same-row scoring and snapshots support it. The results page explains it, and the tune dialog defaults to automatic.
- **Retraining on the same rows.** `runs/same_holdout.py`: both saved pipelines are scored with one formula on the retrain run's own holdout (the newest rows for a time holdout), capped at 20,000 rows. If they can't be compared (metric not recomputable, model breaks on new columns, no probabilities), the decision is "kept" with reason `retrain_not_comparable`. The stored score is never compared against a fresh one again.
- **Margin.** Default 1% relative (`DEFAULT_MARGIN`, `DEFAULT_MARGIN_TYPE`) when no margin is given. An explicit 0 keeps meaning "any improvement". An empty field in the web form asks for the default.
- **Challengers.** Delta only over requests both models answered; `verdict` = `better` / `worse` / `no_clear_difference` (within 1% of the champion) / `not_enough_data`. Promotion stays manual.
- **Calibration.** `POST /runs/{run}/trials/{trial}/calibrate {method: sigmoid|isotonic, fold?}`, editor access, same quota and queue as tune/ensemble. Adds a trial of kind `calibrated` (`<model>_calibrated`). Errors `calibrate_needs_classification`, `calibrate_method_invalid`.
- **Gains/lift.** `GET /runs/{run}/trials/{trial}/gains[?positive_class=]`, viewer access, aggregates only. Holdout sorted by score, cut in tenths (≥5 rows per group): rows, positives, rate, mean score, cumulative captured, lift, plus Brier and the calibration gap. The trial's Curves tab opens with a "Who to act on first" card in words. If the gap is over 5 points, it suggests calibrating. Error `gains_classification_only`.

## Data model

No new table, no migration. Trial `kind` gains the value `calibrated` (labelled in shared snapshots and the model report).

## Limits

- Same-holdout scoring reads at most 20,000 holdout rows (fixed-seed sample above).
- Gains reads at most 50,000 (the impact calculator's sampler).

## Open questions

See `task-evalfix-report.md`.
