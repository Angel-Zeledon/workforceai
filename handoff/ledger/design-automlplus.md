# Design note — AUTOMLPLUS (wave 13): AutoML parity with DataRobot / H2O DAI / Dataiku / Databricks / Vertex / Autopilot

Branch `feat/studio-v2-automlplus` (worktree `.worktrees/sv2-automlplus`, from int20 `dc771df7`).
Own implementation from the behaviour described in public docs (research `competitors-a.md` /
`competitors-b.md`). No code, text or UI copied from any product; no new runtime dependency
(SMOTE-style oversampling is written in-house on top of scikit-learn instead of adding
imbalanced-learn, so `uv.lock` and the dependency ADR stay untouched).

## What already exists (verified in code, not rebuilt)

| Area | Exists | Evidence |
|---|---|---|
| Leaderboard, sort by any metric, training time, model size | yes | `RunResults.tsx` (`__time`, `__size` sort keys), `Trial.duration_ms/size_bytes` |
| Ranking rule (configured metric, PR-AUC on rare class) | yes | `runs/ranking.py` |
| Train vs holdout for the primary metric (overfit) | yes, not shown as columns | `runs/explain.py` `overfit` in `Trial.explain` |
| Ensembles, calibration, cost-optimal threshold (binary) | yes | `api/ensembles.py`, `api/runs.py` calibrate, `api/decision.py`, `DecisionPanel` |
| Per-algorithm tuning (random/grid/optuna) in the Algorithms step | yes | `orchestrator._execute_trial_job` tuning block |
| Plan `compare` decomposed into one trial per model, parallel workers | yes | `runs/dispatch.py` |
| Run-level / trial-level wall-clock caps (account limits) | yes | `runs/time_limit.py`, `billing/account_limits.py` |
| AutoFE search, ~35 steps incl. date parts, cyclical, ratios/differences/products (interactions), group stats, missing flags, text stats/tfidf/svd/embeddings, smoothed out-of-fold target encoding, frequency/binary encoding, SelectFromModel | yes | `engine/steps/autofe*.py`, `encoding.py`, `dimensionality.py` |
| Time series: multi-series by id (panel), exogenous columns used with future values (= known-in-advance covariates), expanding-window CV folds, calendar/holiday columns | yes | `runs/panel.py`, `runs/time_series.py`, `plots.py` forecast |
| Model report PDF (plain language), compliance model card JSON/PDF, white label | yes | `model_report/*`, `compliance/card*.py` |
| Export: inference script / notebook that *loads* the pickle; joblib, ONNX, MLflow, bundle, kit | yes | `exports/*` |
| Champion / challenger (shadow, split, paused) on a deployment, compare, promote | yes | `challengers.py`, `api/challengers.py` |
| Two-model trial compare page | yes | `TrialCompare.tsx` |

Parallel branches not duplicated: hpo (sweeps), monitor2 (per-row SHAP, error analysis, RAI
scorecard), valreport (validation report), featstore, dataval, reasoncodes.

## What this branch adds

### 1. AutoML run modes, budgets, early stopping, search log
`plan_params.automl = {mode, max_minutes?, max_models?, early_stopping?}` (also saved on the
pipeline's `model_selection.automl`; `run_plan_from_selection` passes it through).

| mode | candidates | stages |
|---|---|---|
| `quick` | a short list of fast, strong algorithms per task (catalogue-checked), 3 folds | 1 |
| `autopilot` | the task's default list | stage 1 screens every candidate on a stratified sample (32 %, at least 1,000 rows; full data when smaller); stage 2 retrains the best 4 on all rows with a random search (10 draws) |
| `comprehensive` | every algorithm in the catalogue available on this server (xgboost/lightgbm/catboost when installed) | stage 1 on all rows; stage 2 tunes the best 5 (optuna when installed, else random, 25 draws). Time series: one stage, every model |
| `manual` | the user's own list (current behaviour) | 1 |

Budgets: `max_models` (1-100) cuts the candidate list in priority order; `max_minutes` (1-1440)
is a wall-clock budget from the run's start — a queued trial that would start after it is
skipped. Early stopping `{patience 2-20, min_delta >= 0}`: a queued trial is skipped once the
last `patience` finished trials of its stage did not beat the stage's best score by
`min_delta`. Skipped trials end `cancelled` with `params._automl.decision` =
`skipped_budget` / `skipped_models` / `skipped_early_stop`; stage-1 trials get `advanced` /
`eliminated`. Stage 2 is spawned by `reconcile_run_status` when stage 1 is all terminal (the
run stays `running`); stage-2 trial ids are deterministic (uuid5) so two finishing workers
cannot spawn twice. The quota check at dispatch counts stage 2 too. Screening (sampled) rows
rank after full-data rows so the best model is always trained on all rows.

`GET /runs/{id}/automl/log`: settings, per stage what was tried (model, sample %, status,
score, time) and why each stopped. Bilingual reason codes, rendered by the web.

### 2. Blueprint
`GET /runs/{id}/trials/{tid}/blueprint`: the fitted pipeline introspected into a graph —
nodes `{id, kind (input|impute|encode|scale|features|select|resample|transform|model|output),
label, cls, module, params, columns}` and edges; `Pipeline` → chain, `ColumnTransformer` /
`FeatureUnion` → parallel branches with their columns; parameters JSON-safe and clipped.
UI: a vertical step graph (lucide icons per kind, click a node for its parameters) on Trial
detail and from a leaderboard row.

### 3. Leaderboard upgrades
`GET /runs/{id}/automl/insights?metric=`: per trial CV score, holdout score (same metric,
from `explain.overfit` when it matches), training time, prediction latency (ms per row and
per 1,000 rows, measured once after training on up to 1,000 holdout rows and stored in
`Trial.explain.latency`), model size, stage/sample, Pareto flags for
accuracy-vs-latency and accuracy-vs-training-time, and up to three recommendations with
reason codes: `most_accurate`, `fast_accurate` (on the frontier, within 1 % of the best
score, fastest), `deployment` (full data, no overfit flag, no metric warnings, within 2 % of
the best; ties go to lower latency, then smaller size). Metric choice: any metric the trials
report. UI: recommendation cards, extra columns, an efficient-frontier scatter (Plotly,
frontier highlighted), metric picker.

### 4. AutoDoc (extends model report, not a parallel system)
`GET /runs/{id}/trials/{tid}/autodoc?format=html|docx|pdf&lang=` builds one format-agnostic
document (blocks) from `model_report.facts.gather` + blueprint + hyperparameters + search
log + validation settings + explainability + limitations, rendered to HTML (own template),
DOCX (own minimal WordprocessingML writer, stdlib zipfile) and PDF (existing
`model_report.pdfdoc.Document`). Per-workspace template in `Workspace.config.autodoc`:
title, intro, footer/confidentiality text, ordered enabled sections; `GET/PUT
/workspaces/{id}/autodoc-template` (admin to write). Rate-limited like the model report.

### 5. Training notebook (glass-box)
`GET /runs/{id}/trials/{tid}/export/training_notebook`: a Jupyter notebook that rebuilds the
winning pipeline from scratch with pandas + scikit-learn (+ the estimator's own open-source
package): load CSV, same split (seed, stratify, test size), plain sklearn preprocessing
mapped from the blueprint, the estimator with its fitted hyperparameters, same CV folds,
metrics, holdout score, save with joblib. Steps without a plain-library equivalent are
written as small self-contained transformer classes in the notebook. No pycaret import.

### 6. Feature engineering (engine steps, leakage-safe because fitted per CV fold)
New catalogue steps: `target_encoding_plus` (variants: m-estimate, weight of evidence for
two classes, one column per class for multi-class; training rows encoded out of fold),
`lag_features` (lags and rolling mean/std of numeric columns ordered by a date column,
optionally within a group/series id; remembers each group's tail for new rows),
`stability_selection` (bootstrap half-samples, L1 / tree selector, keeps features chosen in
at least `threshold` of the rounds). Interactions, date/time and text features exist.

### 7. Time series parity
`POST /runs/{id}/trials/{tid}/forecast/backtest {windows 2-6, coverage}`: rolling-origin
backtest (expanding window) of the trial's model: per window MAE / MAPE / interval coverage,
plus the final forecast with prediction intervals (engine `predict_interval` when the
forecaster supports it, else empirical intervals from backtest residuals). Multi-series runs
add a hierarchy note: the sum of the series forecasts against the total, with the coherence
gap. Multi-series, covariates and calendar features already exist.

### 8. Imbalanced data
`plan_params.imbalance = {method: none|class_weight|oversample|smote|undersample, ratio}`
(classification only). `class_weight` sets the estimator's own balancing parameter when it has
one (`class_weight`, CatBoost `auto_class_weights`, XGBoost `scale_pos_weight` for two
classes) and notes the models without one. Resampling wraps the estimator in the engine's
`ResampledClassifier`, which resamples only the rows it is fitted on — i.e. only the training
part of each CV fold. Tuning is skipped for resampled trials (noted). Threshold tuning: the
existing cost/decision panel; the UI links to it.

### 9. Comparison and challenger quick deploy
`POST /runs/{id}/trials/{tid}/challenger {deployment_id, mode, split_percent?, name?}`:
promotes the trial when it is not promoted yet (existing promote) and adds it as a
challenger (existing challenger rules: schema, approvals, limits). `GET /runs/{id}/automl/compare?trial_ids=`
(2-6 trials) returns metrics side by side with differences to the first.

## Surfaces
REST tag `automl` (registered in `openapi.py`); SDK `client.automl.*`; MCP read tools
`get_automl_insights`, `get_model_blueprint`, `get_automl_search_log`; UI en+es (namespace
`automl`, setup strings in `experiments`), HelpTips <= 320 chars; error codes en+es.

## Limits
Backtest <= 6 windows, 20 s timeout, rate-limited; AutoDoc rate-limited (model-report
bucket), <= 2 MB PDF; blueprint params clipped (40 per node, 200 chars); latency measured on
<= 1,000 rows with a 5 s cap; compare <= 6 trials; automl `max_models` <= 100,
`max_minutes` <= 1440. Stage 2 counted against the trial quota at dispatch.

## Open questions for the owner
- Autopilot sample size (32 %) and stage-2 size (4) are fixed constants; expose them?
- Should evaluation accounts be limited to Quick/Autopilot (Comprehensive can queue 30+ trials)?
  Today the normal trial quota applies.
