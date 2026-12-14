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

## Session 2026-12-09 (Mac)

Worktree `.worktrees/sv2-automlplus`, branch `feat/studio-v2-automlplus`, base `a3e9ccde`; 6 new commits (ce7bcfe1f ... ec5ad02cb). Static checks only (ast.parse with warnings as errors, json.load, control bytes, conflict markers: 46 changed files, 0 problems). No tests run (no node_modules, full campaign is later).

### Built
- Routes `pycaret_server/api/automl.py` (tag `automl`, registered with description in `openapi.py`, mounted in `app.py`): `GET /automl/limits?experiment_id|workspace_id`, `GET /runs/{id}/automl/insights?metric=`, `/automl/log`, `/automl/compare?trial_ids=` (2-6), `GET /runs/{id}/trials/{tid}/blueprint`, `POST /runs/{id}/trials/{tid}/challenger` (promotes through the existing `promote_trial` if the trial is not promoted, then the existing `add_challenger`; same schema/limit/approval rules).
- Forecast backtest router `api/automl_forecast.py` is now mounted (it was not). The "backtest" on int21 is a different feature (tag `backtests`, champion check on new data, `/backtests/...`); no overlap, nothing duplicated. Its tag on this branch is `automl`.
- Server settings (configurable, owner question open): `automl_autopilot_sample` 0.32, `automl_autopilot_top` 4, `automl_comprehensive_top` 5, `automl_min_sample_rows` 1000 (`MLFLOW_AUTOML_*` / `PYCARET_AUTOML_*`). `modes.py` reads them at call time; a sample of 1.0 means all rows.
- Evaluation caps in `PlanLimits`: `max_automl_models` (30), `max_automl_minutes` (30) in the `evaluation` and `free` default plans (exposed in billing `PlanLimitsRead`). All modes are allowed; `runs/dispatch.automl_caps` + `modes.apply_caps` cut the budgets (also when none was asked for) and record `capped_by_account` in the run snapshot / search log. Licensed installs (billing off) have no cap.
- Coded errors en+es: `automl_compare_count`, `challenger_deployment_required`, `blueprint_trial_not_ready`, `blueprint_unavailable` (existing ones reused for the rest).
- SDK `client.automl.{limits,insights,log,compare,blueprint,challenger}`; MCP read tools `get_automl_insights`, `get_model_blueprint`, `get_automl_search_log` (+ README, scope map).
- UI (en+es, namespace `automl`, 13 HelpTips all <= 320 chars, no `_many` keys): `AutoMLSettings` (mode picker, budgets with cap notice, early stop, rare-class method) in AlgorithmsStep (`workspaceId` prop from PipelineStudio; review stage shows "<mode> mode"; `trainBlocker` lifts "no algorithm" when a mode is chosen; `selectionFromEntries` keeps `automl`/`imbalance`); `LeaderboardInsights` (recommendations, table with CV vs holdout / time / latency / size / notes, frontier chart, metric picker) mounted at the bottom of RunResults; `SearchLogPanel`; `ModelCompare` dialog (2-6 picks); `BlueprintView` + `ChallengerDialog` via `TrialTools` on the trial overview. `HelpId` type now includes `automl.*`.
- Vitest: `automl.helpers.test.ts`, `AutoMLSettings.test.tsx`, `LeaderboardInsights.test.tsx`, `BlueprintAndChallenger.test.tsx`. Pytest: `tests/test_automl_routes.py` (limits, caps, settings via env, insights/log/compare/blueprint, challenger promote+add, OpenAPI tag), SDK test.
- Docs en+es: `guides/runs/automl-modes`, nav entry, configuration reference row (es stamped with `i18n.mjs stamp`).

### Not done
- AutoDoc (DOCX/PDF/HTML + workspace template) and the glass-box training notebook export: not started (out of this task's list).
- ONNX_SUPPORT entries for the 3 new engine steps; ADR in DECISIONS (docs/revamp is archive, not touched).
- Blueprint is drawn as layered buttons, not a pan/zoom canvas.
- Early-stopping `min_delta` is not editable in the UI (0).

### Risks to check first when tests run
- Existing AlgorithmsStep tests now render `AutoMLSettings`; it uses plain state (no QueryClient) and calls `automlApi.limits` unmocked (error swallowed). Check tests that count `combobox`/`option` roles for classification (the rare-class select adds one) and the `Switch` role.
- `trial_challenger` calls route functions `promote_trial` / `add_challenger` directly with the same `db` session.
- `HelpId` import of `help/automl.json` in `HelpTip.tsx`; typed `t()` keys (dynamic keys go through a loose `tt`).
- All risks listed in the earlier section (explicit `Trial(id=...)`, `ResampledClassifier` clone/pickle) still stand.

### New deps / env vars / migrations
- New deps: none. New env vars: `MLFLOW_AUTOML_AUTOPILOT_SAMPLE`, `MLFLOW_AUTOML_AUTOPILOT_TOP`, `MLFLOW_AUTOML_COMPREHENSIVE_TOP`, `MLFLOW_AUTOML_MIN_SAMPLE_ROWS` (PYCARET_ alias). Migrations: none (limits live in plan JSON, run block in snapshot).

### Seams for other branches
- `PlanLimits` gained 2 fields (merge with other branches adding fields: keep all). `app.py` router list and `openapi.py` tag list (one added line each). `DEFAULT_PLAN_LIMITS["evaluation"]` has 2 new keys.

### Decisions for the owner
- Cap values 30 models / 30 minutes for evaluation accounts: adjust in `DEFAULT_PLAN_LIMITS` (or `PYCARET_PLAN_LIMITS`).
- Autopilot 32 % / top 4 / Comprehensive top 5 are now settings with those defaults; confirm the defaults.
- Spanish term for challenger follows the existing docs: "retador".

## Session 2026-12-09 (Mac), part 2: AutoDoc, training notebook, ONNX, owner decisions

Same branch `feat/studio-v2-automlplus` (worktree `.worktrees/sv2-automlplus`), commits `f11e9f341` and `fbc89313f` plus a docs commit. No history rewriting this time. All checks (ast.parse with warnings as errors, json.load, control bytes, conflict markers) ran inside Docker (`mymlflow-pytest:99b92c2e76c3`, `node:22` for the i18n stamp and locale edits). Nothing was run on the host except git and file editing. No tests were run (owner: one campaign at the end).

### AutoDoc
- Extends the existing report code instead of duplicating it: `model_report.facts.gather` supplies the facts, `model_report.text` supplies the task, validation and risk sentences, `pdfdoc.Document` writes the PDF (new `max_pages` parameter, default unchanged at 6; AutoDoc uses 40), `blueprint.describe` supplies the blueprint.
- New `pycaret_server/autodoc/` (`template.py`, `content.py`, `render.py`) and router `api/autodoc.py` (OpenAPI tag `automl`):
  - `GET /runs/{id}/trials/{tid}/autodoc?format=html|pdf|docx&lang=en|es` (viewer; same rate-limit bucket as the model report; bounded by `model_report_timeout_seconds`; 4 MB cap).
  - `GET|PUT /workspaces/{id}/autodoc-template` (read: member; write: workspace admin). Stored in `Workspace.config["autodoc"]`: title, header text, footer text, ordered sections on/off (overview, data, features, blueprint, validation, limitations), PNG logo (base64, 150 KB cap).
- Format decisions: HTML and PDF as asked. DOCX is written with the standard library only (`zipfile` + WordprocessingML). `python-docx` is NOT in `uv.lock`, so no dependency was added; the DOCX carries text, tables and header but not the logo or the bar charts (bars become label/value tables). No new dependencies in this part.
- Background job: not needed. Generation is a few seconds and bounded by the existing timeout, so it is synchronous; stated in the docs.
- Coded errors (en+es): `autodoc_template_invalid`, `autodoc_section_unknown`, `autodoc_logo_invalid`, `autodoc_logo_too_large`.
- UI: `AutodocButtons` on the model page (HTML / PDF / Word + training notebook), `AutodocTemplateCard` in Workspace settings > General; HelpTips `automl.autodoc`, `automl.autodocTemplate` (<= 320 chars); en+es. Vitest `Autodoc.test.tsx`.
- SDK: `client.automl.autodoc`, `training_notebook`, `autodoc_template`, `set_autodoc_template`. MCP read tool `get_model_documentation` (HTML, 200 KB cap). Docs en+es in `automl-modes.mdx`.
- Tests: `services/api/tests/test_autodoc.py` (template rules, content en/es, HTML/PDF/DOCX, routes and access, template use, notebook, ONNX reasons), SDK test.

### Glass-box training notebook
New export format `training_notebook` (`exports/training_notebook.py`, wired in `api/runs.py`: formats tuple, media type, filename `*_training.ipynb`, dependency error -> 422). Reuses the existing nbformat guard. Reproduces the recipe with the engine API (`XExperiment(target, **setup).fit(df)`, `create_model(model_id, **params)`), narrates the saved blueprint, leaves out internal `_` keys, no mlflow import.

### ONNX for the three new engine steps
Marked non-exportable with a reason, following the existing pattern: `ONNX_SUPPORT` in `pycaret/steps/autofe.py` now holds `target_encoding_plus`, `lag_features`, `stability_selection` (so `onnx_blocker` answers), and `onnx_graph` shows a readable name and a specific reason in the existing coded error `onnx_step_unsupported` instead of the generic "no ONNX equivalent". Engine test added.

### Owner decisions applied
- Evaluation caps: `max_automl_models` 30, `max_automl_minutes` 60 per run (also on `free`), plus daily `max_automl_runs_per_day` 5 and `max_automl_minutes_per_day` 120 in `PlanLimits`. Counted per user and UTC day in the existing `UserDailyUsage` ledger (`claim_automl_day`, claimed at dispatch next to `admit_run`, for modes other than manual; the minutes claimed are the run's budget after the per-run cap). Coded 429 errors `automl_daily_runs_reached`, `automl_daily_minutes_reached` (en+es, with Retry-After until 00:00 UTC). Shown on the Usage page as "AutoML runs today" / "AutoML minutes today" (period `day`, new `perDay` string). Tests in `test_automl_daily.py`.
- Autopilot defaults kept (32% sample, top 4, Comprehensive top 5). New settings `automl_full_data_below_rows` (10,000; `PYCARET_`/`MLFLOW_AUTOML_FULL_DATA_BELOW_ROWS`): below it nothing is sampled. Classification sampling is always stratified on the target, keeps at least `automl_min_rows_per_class` (50) rows per class, and keeps smaller classes whole. A trial record reports `sample: null` when all rows were used. Tests for both.
- Docs en+es updated (caps, sampling rules, configuration reference rows; es stamped).

### Open points
- Not run: pytest, vitest, tsc (no campaign yet). The Usage page type `UsageItem.key` gained two literals; a typecheck should confirm exhaustive records.
- Per-user (not per-workspace) daily counters, as for runs per day; say if the owner wants them per workspace.

### Update: daily AutoML caps count per workspace (coordinator decision)
The 5 runs and 120 minutes per day are now shared by the whole workspace, so inviting members never multiplies them. `claim_automl_day` / `automl_used_today(db, workspace_id)` in `billing/account_limits.py` keep the same `UserDailyUsage` ledger, held by the workspace owner with bucket names `ar:<workspace tag>` and `am:<workspace tag>` (no schema change). Error texts (en+es), Usage page labels ("whole workspace"), docs en+es and tests (`test_daily_budget_is_shared_by_the_whole_workspace`) updated. AutoDoc stays synchronous. Still not run: pytest, vitest, tsc.

## Branch tests (Docker) 2026-12-09
- automlplus-sdk1 (sdk-python + mcp-server tests): 136 passed.
- automlplus-eng2 (test_steps_autofe_plus + test_autofe): 80 passed.
- automlplus-py1 (api automl/autodoc/error_codes/public_api): 1191 passed, 6 failed, all in test_error_codes.py; fixed in commit "make error codes scannable" (modes.py `_bad` renamed `_invalid`; te_plus_* errors inlined as StepValidationError with literal codes).
- Branch runs cancelled (py2 re-verify, web ci1); covered by campaign c1. No pre-existing failures identified.
