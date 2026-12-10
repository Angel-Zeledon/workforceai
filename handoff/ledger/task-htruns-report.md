# HT-RUNS report (helptips + unhandled mistakes, area "runs")

Worktree `sv2-htruns`, branch `feat/studio-v2-htruns`.

## Part 1 - "(?)" tips
- `help/runs.json` (en+es): 26 entries (leaderboard, bestModel, trainingTime, modelSize, trialStatus, pickModels, blend,
  stack, metaLearner, compare, winner, delta, vsBest, tuning, plots, validation, fold, cohorts, sha256, modelCard, promote,
  promoted, registry, currentVersion, versions, approvals, runLog, runColumns).
- `help/terms.json` (en+es): 20 metric terms (accuracy, auc, recall, precision, f1, kappa, mcc, log_loss, mae, mse, rmse,
  r2, rmsle, mape, smape, mase, silhouette, calinski_harabasz, davies_bouldin, shap).
- New `components/MetricHelp.tsx`: maps an engine metric name ("Prec.", "Calinski-Harabasz", "TT (Sec)") to its term;
  unknown metrics get no "?". Used on leaderboard headers, best-model tiles, trial KPI strip, vs-best, compare table,
  CV fold and cohort headers, model card KPI tiles.
- Placed on: leaderboard card title + every metric/time/size/status header + best-model block + pick hint; compare
  (Delta, Winner, metric rows); trial detail (KPI tiles, vs best, delta, size, SHA-256, tuning title, fold, plots tab);
  run page (run log, promoted versions); model card title and not-promoted state; ensemble dialogs (blend method, meta-learner);
  project runs columns; registry (current version, versions); approvals.
- Not done: `shap`, `validation`, `cohorts`, `registry`, `compare` entries exist but are not wired (tabs are buttons, a "?"
  cannot nest in them; no free heading). Tabs left without tips for the same reason.
- Shared fix: `HelpTip.tsx` failed `tsc` as soon as the help files were non-empty (typed `TFunction` cast). Replaced
  by a plain `(key, options) => string` cast. Other areas will hit this too; identical change merges trivially.

## Part 2 - mistakes handled
1. Promote / register with a blank, whitespace-only, non-text or >128-char name: promote accepted "   " and a 200-char name
   (500 on Postgres, `String(128)`). Now `clean_model_name` (trim, coded `name_is_required` / new `model_name_too_long`
   with `max`), used by promote-trial and registry create; UI input has `maxLength=128` and a counter from 100 chars.
   Tests: `services/api/tests/test_model_names.py`.
2. Compare tab with the same model on both sides (URL `?a=x&b=x` or both pickers): showed an all-zero table; now a clear
   message. Test in `RunDetail.test.tsx`.

## Left over (not done)
- Archiving/demoting the registry version that is `current_version_id` leaves the model pointing at an archived version
  (`registry.set_version_status`); needs a product call (block vs. auto-clear).
- Promote dialog does not pre-check a name already used by another model (server finds-or-creates a new version, which is
  intended, but the dialog does not say "this adds version N+1").
- Cohort/CV tables with very many folds/columns not checked on phone width.
- No offline/500 retry audit for the trial predict tester, SHAP plot, tuning history.
- Approval self-review rule not audited.

## Not verified
- Visual check of "?" placement at 375px and dark mode (no browser run).
- Full suites: runs are single files under heavy memory pressure; combined multi-file runs cascade-fail from timeouts.
- `eslint` on touched files and `tsc -b` after the last edits (see final message).
