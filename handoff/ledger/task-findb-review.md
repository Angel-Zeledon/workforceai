# Review: feat/studio-v2-findb (vs feat/studio-v2)

Verdict: CHANGES

## Spec compliance
- Caption always names the engine metric: NOT met, wrong metric for time_series and clustering (see M1).
- Blend/stack card direction-aware: met (TrialDetail.tsx ~2446-2480, legend en/es).
- Drift hysteresis sentence: met.
- Batch ignore extra by default + ignored_columns: met.
- git merge-tree --write-tree feat/studio-v2 feat/studio-v2-findb: clean (tree 1e0ea7f9).
- i18n en/es parity: OK for all 6 keys (deploy x3, monitoring, runs x2), plurals _one/_other in both.

## Must fix
M1. apps/web/src/pages/runResults.helpers.ts:127-140 (engineDefaultMetric) + :165-168. The caption names the metric by task, not by what the server really ranks by.
Actual ranking: services/api/pycaret_server/runs/orchestrator.py:1530-1541 (_sort_key) takes the first present of Accuracy, AUC, F1, R2 (higher better), else MAE, RMSE, MSE (lower better), else 0.0 (stable sort = trial order, i.e. unranked). It ignores plan sort/optimize and the task.
- clustering: Silhouette is not in the list, so no metric is used (all keys 0.0, order = insertion). "ranked by Silhouette" is false.
- time_series: MASE is not in the list. The TS container defines R2 (engine containers/metrics/time_series.py:299), so if the trial has R2 the rank is by R2, otherwise MAE/RMSE. "MASE" is false in the likely case.
- anomaly: correctly none.
- classification Accuracy / regression R2: correct only when the row has that key (Accuracy for classification is first in the list; ok). If the key is absent the caption still prints the default name (helpers.ts:165-168 uses `def ?? defName`), which can be wrong (e.g. classification row without Accuracy ranks by AUC/F1).
Fix: derive the caption from the trial metrics using the same order as the server (first of Accuracy, AUC, F1, R2, else MAE, RMSE, MSE, else no metric -> "ranked by engine"/nothing), only naming a metric present in `keys`; drop Silhouette and MASE. Also the plan-metric branch (helpers.ts:162-163) is checked before server-rank, but server ranks ignore plan sort, so a run with plan sort=F1 is captioned "ranked by F1" while ranked by Accuracy. Either fix the caption order (server-rank first when ranks exist) or ask the API side to honor the metric; at minimum do not claim it.
M2. apps/web/src/pages/runResults.helpers.test.ts (new describe 'resolveRanking caption metric'): tests use keys ['Foo'] and assert MASE/Silhouette, locking in the assumption rather than the engine behavior. Rewrite alongside M1 (rows with real keys; clustering and TS without R2 expect no metric/ the server order).

## Important / checked OK
- (2) resolve_ratio: PUT drift-settings body model DriftSettingsUpdate (services/api/pycaret_server/api/drift_alerts.py:68) is a plain BaseModel, no extra=forbid, and already has resolve_ratio as a writable field (gt=0, le=1). GET already returns it (:182). sv2-finda (uncommitted) does not touch drift_alerts.py, only drift_monitor.py breach `psi >= thr`. So echoing settings.resolve_ratio back on save (DriftAlertsPanel.tsx:168) is accepted today and round-trips the stored value unchanged; the user cannot change it from the UI, and it cannot break hysteresis. If the API ever makes it read-only with extra=forbid, the UI sending it would 422; fallback 0.8 on an older API would persist 0.8 which equals the engine default, so harmless. Suggest (minor) to omit the field from the PUT instead if finda makes it read-only. Hint wording matches drift_monitor.py:527 (psi < ratio x threshold, resolve_after consecutive clean checks). Minor: hint does not say "reaches" breach now >= in finda; fine.
- (3) batch: explicit params {ignore_extra_columns: true|false} works with deployed API (bool=False) and finda (bool|None). Response field `ignored_columns` matches finda (api/batch_predictions.py:64). Shown only on DoneStep (succeeded); failed jobs keep the existing missing/extra columns error UI (extraColumns copy updated). Tests cover default on, ignored list, strict send, absent field. "Run again ignoring extra columns" still works (start sets true).
- (4) TrialDetail card: snapshot prop is passed from OverviewTab (TrialDetail.tsx:823), ensembleMetricKey uses trials list; delta uses abs so Beat/Trails correct for lower-better. isLowerBetter is called without metric cards (custom metrics fall to ASCENDING_METRICS set): minor.
- Minor: TrialDetail.tsx:28 new import sits above the file's JSDoc-adjacent imports block and before the lucide import; move into the import group.
- Not run: vitest (memory); diff read only.
