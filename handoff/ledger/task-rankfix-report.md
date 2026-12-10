# RANKFIX report

Branch feat/studio-v2-rankfix (merged feat/studio-v2).

- New `runs/ranking.py`: metric = user's sort/optimize (if trials report it) else task default (Accuracy / R2 / MASE / Silhouette; anomaly none) else legacy order; direction from engine metadata (`higher_is_better`), plus optional plan_params `custom_metrics[{name,greater_is_better}]`; NaN/inf/missing last, stable.
- `reconcile_run_status` ranks with it; failed trials unranked; metric stored in `metrics_summary.ranked_by`; `RunResponse.ranked_by` (null for old runs, no migration).
- Best consumers (promote/is_best, git export, LLM) follow stamped ranks. Retraining comparison: configured metric, else run ranked_by, else task default (`pick_primary_metric(..., task)`); also used by retraining settings API and project run list.
- Web: `resolveRanking({rankedBy})`, `ranked_by` type, caption uses it; older servers keep legacy fallback.
- Tests: test_run_ranking.py (9), helpers tests; test_error_codes, test_drift_alerts_retraining, vitest helpers, tsc, ruff pass.
- Not verified: custom-metric directions have no server-side source today (only the optional plan_params key); full API suite and RunResults component tests not run; legacy in-process worker path (orchestrator ~506) does not set ranked_by.
