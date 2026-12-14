# F1 Review: CV-mean metrics, fit-path refactor, dead blend/stack removal

Range d145113a..0ba768eb (branch feat/studio-v2-f1). Tests run: test_trial_metrics_cv_mean (3 passed), test_baseline_trial (15 passed), test_task30_optuna_tuning (10 passed, 1 skipped).

## Spec Compliance

1. CV mean: met. Engine tables (core/experiment.py ~1584, tasks/time_series.py ~438) use a string index `Fold 0..k-1`, `Mean`, `Std` (no "Fold" column), so `"Mean" in df.index` / `.loc["Mean"]` is the right read.
   - classification / regression create_model, blend/stack/ensemble (all go through create_model, `created.metrics`): Mean row. OK.
   - tuned (random/grid/optuna): `tuned_metrics` already read the Mean row; unchanged and still takes precedence.
   - clustering / anomaly: `metrics=None` (unsupervised.py:155) -> `{}`, same as old behaviour.
   - time series: Fold/Mean/Std index; empty DataFrame fallback -> `{}`. OK.
   - Regression test: realistic shape (Fold 0, Fold 1, Mean, Std index, fold 0 != Mean). Old code took `reset_index().to_dict("records")[0]` = fold 0 (Accuracy 0.5 vs 0.7), so it fails on old code for both trial and ensemble. Runs the real job functions with a fake experiment. Good.
2. Refactor: behaviour preserving (details below). Baseline, tuning branch (random/grid/optuna, run-time optuna check), artifact key `"baseline" if is_baseline else model_id`, status updates and error handling are byte-for-byte unchanged outside the helper call.
3. Dead branch removal: confirmed. Only `tune` and `ensemble` reach `_execute_action` (api/runs.py `tune_trial`, `ensemble_trial`; worker/ensembles use their own Job path). No `/blend` or `/stack` route exists in api/runs.py; web only has copy strings; the ensembles API (`kind: blend|stack`) goes through `runs/ensembles.py`, untouched.
4. Release notes: append-only, under the Studio v2 block, Fixed/Removed/Tests added. See Minor 1.
5. Concerns: see Minor 2-3.

## Strengths

- One fit path for trial and ensemble jobs; the ensemble now gets the snapshot task/target fallback (M6) and the pipeline-spec injection comes from one place, so member and ensemble metrics cannot drift.
- `_cv_mean_metrics` is defensive (None, empty, no-Mean, odd table) and never fails a trial; used by both job kinds so the leaderboard compares the same statistic.
- Layering `setup_params -> variant_override -> setup_override` preserves old merge order; ensembles' `n_jobs=1` still wins.
- Removed `_comparable_metrics` with no remaining references (grep clean).
- Tests exercise real job functions, cover the unsupervised / no-Mean shapes.

## Issues

### Critical
None.

### Important
None.

### Minor
1. `docs/revamp/release_notes_pycaret4.md:71` says the legacy `POST /runs/{id}/blend` and `/stack` routes are REMOVED, but they are not in this diff and do not exist at base d145113a (`git show d145113a:.../api/runs.py` has no such route; only a 400 message mentioned them). This change removes only the dead orchestrator branches, docstrings and the message wording. Fix: reword to "Dead `blend`/`stack` branches removed from `_execute_action`; the legacy routes had already been removed (v2 trials use `/ensembles`)", or drop the route claim. Not a blocker.
2. `orchestrator.py` `_cv_mean_metrics` falls back to `iloc[0]` when there is no Mean row. For a time-series table where `score_df.mean` raised TypeError (tasks/time_series.py:438-440, all-None columns), that silently stores fold 0 again. Edge case; consider returning `{}` when the index looks like folds (`"Fold ..."`) and has no Mean, keeping `iloc[0]` only for single-row hold-out tables. Optional.
3. Tuned trial whose `tune_result.metrics` lacks a Mean row (exception inside engine's CV, `metrics_df=None`) stores the UNTUNED model's CV mean (`tuned_metrics or _cv_mean_metrics(outcome.leaderboard)`). Pre-existing semantics (was fold 1 of the untuned model), but now looks authoritative. Optional: log a warning or flag it in params.
4. `RunSpec.plan` is no longer `"create"` for trial jobs (helper uses the default `"setup"`). Nothing reads it after the helper (only `task`, `model_id`, `plan_params` are used), so harmless; just noting the ordering/semantics change. Also `_spec` is returned but unused in `ensembles.py`.
5. Std is not stored (report concern): acceptable and Minor. Brief said "only if it doesn't break consumers"; adding a `metrics_std` column needs a migration and UI work, better as its own task. Not needed now.
6. Web copy "can't blend / stack without..." in `apps/web/src/components/TrialActionDialog.tsx:267` is accurate: the dialog still offers blend and stack via the ensembles API. No change needed (the "Tune / Ensemble" wording only applies to the removed orchestrator actions). Minor/none.
7. No new test covers the tuned path or `is_baseline` with the new helper in this file; existing test_baseline_trial and test_task30_optuna_tuning pass, which covers them adequately.

## Assessment

Approved.

## Must-fix list

None. Suggested (non-blocking): correct the release-note claim about the routes (Minor 1).
