# FINDINGS-B report (branch feat/studio-v2-findb)

Merged feat/studio-v2-pole first (clean). Commits (web only):
1. Leaderboard caption: resolveRanking now returns `engineMetric` (Accuracy / R2 / MASE / Silhouette for clustering; none for anomaly, which has no ranking) on server-ranked runs; RunResults shows "ranked by <metric>" (falls back to "ranked by engine" only if unknown task).
2. Blend/Stack contribution card: `ensembleMetricKey` (plan sort/optimize, else engine default, else first numeric); best base, Beat/Trails pill and delta are direction-aware via isLowerBetter; added "Lower/Higher is better" legend line under the chart (en+es).
3. Drift settings: one sentence about hysteresis, percent from `resolve_ratio` (fallback 0.8); saved ratio uses same value.
4. Batch predict: "Ignore extra columns" now ticked by default, always sends explicit `ignore_extra_columns` true/false (works before and after API change); `BatchJob.ignored_columns?` shown after success as chips with a sentence; nothing shown when the API omits it; help copy updated en+es; strict choice = untick.
5. Data profile target: no change needed.

Tests added: runResults.helpers (ranking caption, ensembleMetricKey), TrialDetail.i18n (lower-is-better ensemble), DriftAlertsPanel (ratio 60 % and default 80 %), BatchPredictPanel (default on, ignored list, strict send).

## Fix round 1
Merged feat/studio-v2 first. Commit 10349eac:
- M1: caption now follows the server's `_sort_key` order (first present of Accuracy, AUC, F1, R2, MAE, RMSE, MSE) built from the keys actually present; server ranks win over spec/plan sort (the server ignores them), so nothing is claimed that it did not use. No Silhouette/MASE claim; clustering/anomaly name nothing ("ranked by engine"). Client-side default (before ranks exist) unchanged.
- M2: caption tests rewritten with real metric keys (classification, regression, TS with/without R2, clustering, anomaly, plan sort not claimed).
- Minor: ensemble card passes metric cards (describeApi.metrics) to isLowerBetter; TrialDetail import moved into the import group.
Verified: runResults.helpers (16), TrialDetail.i18n (12) pass; eslint clean. Not verified: tsc rerun after this round. RunResults.test.tsx has 4 failures in "<RunLeaderboard> ensembles" (selection checkbox not found); the same file fails 6 tests on the feat/studio-v2 tip without my changes, so they predate this work (likely a merge or load issue), not investigated.
