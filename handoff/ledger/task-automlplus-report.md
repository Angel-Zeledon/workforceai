# task-automlplus report (WAVE13-AUTOMLPLUS) — STOPPED EARLY (controller wrap-up order)

Branch `feat/studio-v2-automlplus`, worktree `.worktrees/sv2-automlplus`, base int20 `dc771df7`.
Commits: `abc0466a` (engine), `02e3a89d` (server), `a3e9ccde` (web/locales). All WIP. Worktree clean.
Design note: `LEDGER/design-automlplus.md` (lists what already existed, verified in code, and the full plan).
No VPS runs; no tests executed. Static checks only: ast.parse of all 19 changed/new .py files OK,
json.load of every locale file OK. No new dependencies (SMOTE-style resampling written in-house).

## DONE (code written, untested)
- Engine `pycaret/core/resample.py`: `ResampledClassifier` (oversample / smote / undersample, ratio),
  resamples only the rows it is fitted on = training part of each CV fold (leakage-safe).
- Engine steps (sub-agent) `steps/autofe_plus.py`: `target_encoding_plus` (m_estimate / woe / per_class,
  out-of-fold), `lag_features` (lags + rolling mean/std by date, optional group, remembers history),
  `stability_selection` (bootstrap L1/tree, selection frequency). Tests `tests/test_steps_autofe_plus.py`.
  Names en/es in `model_report/names.py`, studio.json `ops`, hyperparams.json.
- Server package `pycaret_server/automl/`:
  - `modes.py`: quick / autopilot / comprehensive / manual, max_models, max_minutes, early stopping, validation (coded 422).
  - `search.py`: skip rules (budget, early stop), stage-1 sampling, stage-2 spawn (deterministic uuid5 ids, race-safe),
    screening-last ranking, search log builder.
  - `insights.py`: CV vs holdout, train time, latency, size, Pareto frontiers, recommendations
    (most_accurate / fast_accurate / deployment with reason codes), N-trial compare.
  - `blueprint.py`: fitted pipeline -> nodes/edges graph with params.
  - `imbalance.py`: class_weight (class_weight / auto_class_weights / scale_pos_weight) or ResampledClassifier wrap.
  - `latency.py`: prediction latency measured once after training.
  - `ts_backtest.py` (sub-agent): rolling-origin backtest, model or empirical intervals, panel hierarchy note.
- Wiring: `runs/dispatch.py` (`_resolve_automl`, automl/imbalance on snapshot, quota counts stage 2,
  "automl"/"imbalance" are dispatch-only keys), `runs/orchestrator.py` (skip check before a trial starts,
  sampling in `_fit_experiment_from_payload`, imbalance prepare, tuning skipped when resampling, `_automl` /
  `_imbalance` trial records, latency into `Trial.explain.latency`, stage-2 advance in `reconcile_run_status`,
  screening-last in `_ranked_leaderboard`), `api/model_selection.py` validates `automl` / `imbalance`.
- `exports/common.py`: ExportContext now carries `setup_params` and `steps` (for the training notebook).
- Route (sub-agent) `api/automl_forecast.py`: `POST /runs/{id}/trials/{tid}/forecast/backtest`; test file
  `tests/test_automl_forecast.py`; web `api/forecastLab.ts`, `components/automl/ForecastBacktestPanel.tsx` (+test),
  mounted in `TrialDetail.tsx` for time-series trials; strings in runs.json `forecastLab`, help/automl.json.
- i18n: new namespaces `automl` (empty `{}`) and `help/automl` registered in `i18n/resources.ts`.
- errors.json en+es: automl_setting_invalid, automl_mode_invalid, automl_no_candidates, imbalance_setting_invalid,
  imbalance_method_invalid, imbalance_classification_only, te_plus_needs_two_classes, te_plus_needs_classes,
  te_plus_needs_numeric_target, lag_column_missing, backtest_* (9 codes).

## NOT DONE
- **Router mounting**: `api/automl_forecast.router` is NOT mounted in `app.py`; "automl" tag NOT registered in `openapi.py`.
- **REST routes for my modules**: `GET /runs/{id}/automl/insights?metric=`, `/automl/log`, `/automl/compare`,
  `/runs/{id}/trials/{tid}/blueprint`, `POST /runs/{id}/trials/{tid}/challenger` (quick challenger deploy:
  call existing `promote_trial` then `add_challenger`) — none written yet (backend logic for insights/log/blueprint exists).
- **Training notebook (glass-box)**: `exports/training_notebook.py` not written; the `training_notebook` export
  format was reverted from `api/runs.py` (only the ExportContext fields remain).
- **AutoDoc** (DOCX/PDF/HTML + per-workspace template in `Workspace.config.autodoc`): not started.
- **UI**: no mode picker / budgets / imbalance picker in AlgorithmsStep, no insights panel, frontier chart,
  recommendation cards, search log, blueprint view, challenger dialog. `automl.json` namespace is empty.
- **SDK** (`client.automl.*`) and **MCP** read tools (get_automl_insights, get_model_blueprint, get_automl_search_log): not done.
- **Tests for my server modules** (modes, search incl. stage-2 race, insights, blueprint, imbalance, latency,
  resample engine test): not written. Only the two sub-agents' test files exist.
- Docs en+es, release-notes entry, ADR: not done.
- ONNX_SUPPORT entries for the 3 new steps (exporter already refuses unknown transformers cleanly).

## Risks to check first when tests run
- `Trial(id=...)` explicit id in `automl/search.advance` (UUIDMixin must accept it).
- `execute_plan(..., model_id=<estimator object>)` path when resampling (create_model accepts objects; step name becomes `ResampledClassifier`).
- `ResampledClassifier.__getattr__` forwarding with sklearn clone/pickle.
- Ranking change only applies to runs with `snapshot.automl.stages == 2`; other runs unchanged.
- Sub-agent notes: `lag_features.date_column` is optional (contract test compiles defaults); `per_class` changes column
  names at fit time (`added_columns` None); backtest future forecast unavailable when the frame has covariates.

## Decisions for the owner
- Autopilot constants fixed: 32 % screening sample (min 1,000 rows), top 4 retrained with 10-draw random search;
  Comprehensive tunes top 5 (optuna 25 if installed). Expose? Limit Comprehensive for evaluation accounts?
- No imbalanced-learn dependency: own resampler (MIT dep allowed, but avoids lockfile/ADR churn).
