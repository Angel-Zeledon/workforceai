# Studio combination bug-bash report

Branch `feat/studio-v2-bugbash` (worktree `.worktrees/sv2-bugbash`), based on `feat/studio-v2` @ 05d8a866.
Harness: `services/api/tests/bugbash/` (opt-in, not collected by default; `BUGBASH=1 pytest services/api/tests/bugbash` runs an 8-combo smoke, `python services/api/tests/bugbash/run_bugbash.py` runs the full sweep, `analyze.py` clusters failures and writes fixtures, `replay.py fixtures/<f>.json` replays one).

## What was driven

Each combo goes through the production code path, not a copy of it: the spec gate of `create_pipeline_spec`/`execute_pipeline_spec` (`validate_model_selection`, `check_validation_columns`, `check_time_series_steps`, forecast/validation setup params, TS data check), then `run_plan_from_selection` -> real `dispatch_run` (Run, Trials incl. baseline, Jobs) -> real `execute_trial_job` (-> `_fit_experiment_from_payload`, `execute_plan`, `tune_model`, artifact save, metrics) -> for ensembles `resolve_ensemble`/`create_ensemble_trial`/`execute_ensemble_job` -> artifact load + `pipe.predict` like `serving.predict_frame` on three probes (fresh rows, unseen categories, one NaN per numeric column) -> optional `_fit_experiment_from_payload` + `create_model` + `finalize_model` + the same probes. Emulated: HTTP, the in-process executor (jobs run synchronously), the dataset (CSV-typed `data_inline`), and the UI `/validate` call (recorded as `ui_validate`).
Data: 500 rows max (mostly 120), setup `fold=3`, `n_jobs=1`, one worker process at a time, no hangs (0 HANG).

Outcome rules: OK; HANDLED = typed user-facing error (`StepValidationError`, `TimeSeriesDataError`, `ConfigurationError`, `EnsembleRequestError`, `HTTPException` 422, ...); CRASH = any other exception (raw sklearn/pandas/numpy text); WRONG = trial "succeeded" with non-finite/empty metrics or NaN predictions.

## Totals (1529 combos)

| OK | HANDLED | CRASH | WRONG | HANG |
|---|---|---|---|---|
| 426 | 229 | 871 | 3 | 0 |

CRASH splits into 292 "predict with a missing numeric value" (one root cause, probe `predict:nan`) and 579 everything else (538 at trial time).
**Not one error has a machine-readable code.** The 229 HANDLED ones are 422 `detail` strings or `"Type: message"` trial errors, English only; none carries a `code`. Counting "has a code" strictly, 0 of 229 qualify.

Per group (OK / HANDLED / CRASH / WRONG): frames_cls 14/0/35/2, frames_reg 7/0/13/0, frames_feat 20/0/56/0, frames_unsup 8/0/26/0, frames_ts 17/7/13/0, steps_cls 257/47/223/0, steps_reg 0/5/150/0, step_pairs 9/12/45/0, step_params 39/4/57/0, algos_cls(+multi) 5/0/27/0, algos_reg(+int) 5/0/25/0, algos_clu/ano 1/0/39/0, algos_ts 23/0/0/0, tuning 9/50/51/1, ensembles 0/8/32/0, cvgroups 0/59/10/0, kitchen 12/0/15/0, ts_steps 0/37/54/0.
Caveat: `steps_cls` uses a tree (`dt`) which tolerates NaN; `steps_reg`/ensembles use linear models, which is why those groups are mostly predict-NaN crashes. Treat the per-group counts as coverage, not as rates.

## Failures grouped by root cause

Counts are combos. Fixtures are in `services/api/tests/bugbash/fixtures/` (file names below). Frame = innermost repo frame of the stored exception.

| # | Root cause | Combos | Frame | Example (fixture) | Class |
|---|---|---|---|---|---|
| 1 | A column the estimator cannot take (string/categorical, date string, text, bool, all-null) reaches an estimator or a numeric step untouched: no encoder, or a step applied to the wrong dtype. Messages: `could not convert string to float`, `unsupported operand -: str`, `Cannot use mean strategy with non-numeric data`, `'float' object has no attribute 'lower'`, `DateParseError`, `numpy boolean subtract`, `empty vocabulary`, `invalid literal for int()` | 358 | `core/experiment.py:_native_setup_supervised:638` / `_create_model_supervised_native:1763`, `core/unsupervised.py:create_model:130`, `steps/outliers.py:fit`, `steps/scaling.py:transform`, `steps/datetime_features.py:transform:29`, `steps/dimensionality.py:fit`, `steps/compiler.py:fit_transform:189`, `tasks/time_series.py:create_model:472` | `rc03` (raw cat, lr), `rc04` (tfidf on numeric), `rc24` (date_extraction on cat), `rc58` (winsorization on bool), `rc10` (impute mean on cat), `rc01`-like | missing validation + UI should prevent (+ engine: no auto-encode) |
| 2 | A numeric column with a missing value at predict time is not imputed: `Input X contains NaN` from the sklearn estimator in the saved pipeline. Every non-tree model, supervised and unsupervised, ensembles included | 292 | `sklearn Pipeline.predict` (saved artifact) | `rc01` | engine (the saved pipeline has no safety imputer) / UI should warn |
| 3 | Missing values in training features are not imputed and the estimator rejects them (LogisticRegression, LinearRegression, KMeans, `BaseCdsDtForecaster`); includes an all-null column | 80 | `core/experiment.py:_create_model_supervised_native:1763`, `core/unsupervised.py:create_model:130`, `tasks/time_series.py:create_model:472` | `rc07`, `rc05` (TS exogenous NaN) | missing validation + UI should prevent |
| 4 | Invalid or edge step params and step structure accepted silently, fail inside sklearn: pca `n_components` > features / 0 / "two" / NaN input, svd `n_components` > features, tfidf `max_features` 0/-5 and `TfidfVectorizer` on 2 columns, Box-Cox on negatives, bad `strategy`/`method`, winsorization `limits`<0, low-variance/threshold removing every column, rename collision / non-string name, drop of the target, change_dtype to datetime/int on NaN, duplicate step ids, step with no id, unknown step type (`KeyError`) | 40+ | `steps/compiler.py:fit_transform:189`, `steps/base.py:get_step:187`, `steps/compiler.py:simulate_schema:73`, `core/experiment.py:_native_setup_supervised:638`, `steps/structural.py:transform:81` | `rc16`, `rc63`, `rc65`, `rc72`, `rc73`, `rc25`, `rc74`, `rc77`, `rc78` | missing validation (`StepCard.validate_params` exists but is only used for a couple of steps) |
| 5 | Tiny n / class counts, not reported as such: class with 1 member under stratified split, `n_splits > members of a class`, constant target (`only one class`), no features (`at least one array`), TS `ets` `seasonal_periods must be larger than 1` for n 10..24, anomaly `sod`/`cof` n_neighbors > rows | 25 + 4 | `core/experiment.py:_native_setup_supervised:590`, `_cross_validate_supervised:1876`, `tasks/time_series.py:create_model:472` | `rc09`, `rc23`, `rc28` | missing validation (row-count/class-count preflight) |
| 6 | Bad target accepted by the gate: missing values in a classification/regression target, all-null target, string target in a forecast, regression on a classification target | 14 | `core/experiment.py:_native_setup_supervised:590`, `_native_setup_timeseries:1114` | `rc27`, `rc50`, `rc32` | missing validation |
| 7 | `inf` in a feature: trial succeeds, `predict` then fails with `Input contains infinity`, also for the one-hot/binary encoders on all-null or inf columns | 19 + 8 | `steps/encoding.py:transform:186`, `sklearn Pipeline.predict` | `rc08` | engine (fit-time check) + missing validation |
| 8 | Group-CV model cannot score its own training columns: when `fold_groups` is set the group column is dropped from the pipeline, and `predict` of a frame that still has it raises `feature names ... unseen at fit time`. Every group-CV model that gets past setup is affected (3 folds with 3 levels is also refused, see below) | 10 | saved `Pipeline.predict` | `rc17` | engine (the artifact should accept and drop the group column) |
| 9 | Clustering models `sc`, `hclust`, `dbscan`, `optics` give a pipeline with no `predict`; serving has no fallback (`fit_predict` only) | 4 | `serving.py` / saved `Pipeline` | `rc26` | engine / UI should hide "deploy" for these |
| 10 | `tune_model` with `mlp`: `Invalid parameter 'hidden_layer_size_0'` (search-space names not valid constructor args) | 2 | `core/supervised.py:_tune_model_supervised_native:740` | `rc84` | engine bug |
| 11 | Manual params outside a model's real range pass the gate: `dt max_depth=-4` -> `InvalidParameterError` at trial; `knn n_neighbors=5000` -> trial "succeeded" with **empty metrics** | 2 | `core/experiment.py:_create_model_supervised_native:1763` | `rc87` | missing validation (`_check_value`) |
| 12 | WRONG: trial succeeds with non-finite metrics `AUC`/`Kappa` (constant target, 40-row imbalanced split) | 2 | metrics table | `rc48`, `rc49` | engine/UI should flag |
| 13 | Anomaly `cluster` on a plain 2-column frame: `Could not form valid cluster separation` | 1 | `core/unsupervised.py:create_model:137` | `rc80` | engine (clean error) |
| 14 | Optional step missing: `sentence_embeddings` is only caught at trial time (clean `StepValidationError`, but 31 trials fail instead of one 422 at save) | 31 handled | `steps/compiler.py:simulate_schema` | n/a (HANDLED) | gate should call it at save |

### UI `/validate` vs reality
Of 538 trial-time crashes, 279 had been passed by the dtype-aware validator (`ui_validate == valid`): NaN features, tiny class counts, raw-string columns whose kind the UI calls "categorical" for a step that only checks its own columns, bad params, target problems. Conversely 89 OK combos were flagged invalid (e.g. `date_extraction` / `one_hot_encoding` on numeric, scalers on booleans): the dtype table in `applicable_dtypes` is stricter than what the engine accepts, so users are blocked from working specs. Both directions should be reviewed.

### What is handled well (229)
Group-CV misuse (59 cvgroups: bad strategy, group is target/in a step/missing/single group/fewer groups than folds), tuning bounds (n_iter, folds, 36000-combination grid refused, optuna not installed), ensemble requests (soft vote w/o proba, wrong meta-learner, wrong task), forecast horizon/rows, duplicate timestamps/ambiguous date column, TS steps scope. Weak spot: all of them are text-only. One clean-looking refusal is misleading: `groupkfold` with exactly 3 levels and `fold=3` says "needs at least 3 groups in the training set, but it has 2" (the holdout takes one group).

## Prioritised fix list

P0 (users hit these in ordinary specs)
1. Gate/validate must refuse a numeric step or estimator on a non-numeric column before the run (root causes 1, 3): extend `applicable_dtypes` enforcement to the run gate (`execute_pipeline_spec`) not just `/validate`, resolve `object` columns by sampling instead of skipping them, and report "column X is text; add an encoding step" as a 422 with a code. UI should auto-suggest/insert the encoder and mark unencoded columns. (missing validation + UI should prevent)
2. Saved pipelines must tolerate NaN at predict (root cause 2): add a safety `SimpleImputer` when the spec has none, or fail the *training* gate with "this model cannot predict with missing values; add an imputation step". (engine)
3. Group-CV artifacts must accept the group column at predict (root cause 8). (engine)
4. A typed error + code for every classified failure (see Codes below). (engine/API)

P1
5. Step param validation via `StepCard.validate_params` for every step (root cause 4): pca/svd `n_components` vs resolved feature count, tfidf/bow `max_features`, power `method`, imputation `strategy`, winsor `limits`, low-variance/threshold all-removed, rename collisions/non-str, change_dtype dtypes, unknown step type, missing/duplicate `id` as 422 at save (currently `KeyError` in the worker).
6. Preflight on data shape (root causes 5, 6, 7): minimum rows, smallest class vs folds, constant/NaN/all-null target, `inf` in features, string target in a forecast, ETS seasonality. UI: show the row/class counts next to the chosen fold/model.
7. `tune_model` for `mlp` (root cause 10) and manual-param range checks (root cause 11, incl. the empty-metrics case).

P2
8. Trial with non-finite/empty metrics must be `failed` or flagged `warning`, not `succeeded` (root causes 11, 12).
9. Clustering models without `predict` (root cause 9): hide deploy/batch for them or add `fit_predict` serving.
10. `sentence_embeddings` extra check at save (root cause 14); anomaly `cluster` clean error (13).
11. Relax `applicable_dtypes` where the engine accepts it (89 false blocks).

Codes: suggested namespace `STUDIO_STEP_DTYPE`, `STUDIO_STEP_PARAM`, `STUDIO_STEP_UNKNOWN`, `STUDIO_DATA_NAN`, `STUDIO_DATA_TINY`, `STUDIO_TARGET_INVALID`, `STUDIO_CV_GROUP`, `STUDIO_MODEL_PARAM`, `STUDIO_PREDICT_SCHEMA`.

## Environment findings
- `services/api/pycaret_server/demo.py` is ignored by `.gitignore` (`demo*.py`); it is not tracked on `feat/studio-v2` (05d8a866), so `pycaret_server.auth.deps` raises `ImportError: cannot import name 'demo'` and the API does not import. A fix commit exists (`fb8889cb`, "track pycaret_server/demo.py") but is not an ancestor of this branch. For the run I extracted the file from that commit into the worktree (untracked, ignored); it is not committed.
- The shared venv's editable install points at the main checkout; the harness puts the worktree's `packages/engine` and `services/api` first on `sys.path`.

## Limits of this run
- `fold=3` is set on the experiment's setup params, as the task asked; Studio specs normally send `{}` (engine default 10 folds), so fold-related refusals would be more frequent in production.
- Data goes through `data_inline`; production reads a CSV upload. Dtypes are CSV-typed, but the upload/profile/`authorize_upload` layer is not exercised.
- Explainability was stubbed except in 9 combos (it never failed there); finalize+predict ran on ~120 supervised combos; optuna is not installed, so Bayesian search only exercised the 422 refusal. No xgboost/lightgbm/catboost in this environment, so those models were not run (not in the catalogue here).
- Ensembles: only the lr/dt/knn/ridge/svm combinations with plain preprocessing completed; 27 of 32 ensemble crashes are the predict-NaN probe on a linear member, not the ensemble verbs.
