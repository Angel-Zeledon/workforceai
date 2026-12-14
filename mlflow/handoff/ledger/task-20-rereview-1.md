# Task 20 — scoped re-review, fix round 1

Diff: review-8d2f36ac..c4ea26f0.diff (feat/studio-v2-t20, worktree sv2-t20, HEAD c4ea26f0). Read the whole diff in one pass (526 lines).
Scope: the two original findings, an independent sweep for row-0-as-best readers (API + web, on this branch and on feat/studio-v2 HEAD 64a3373a), and the reported e2e hang at exit.

### Spec Compliance
- ✅ Spec compliant for the scoped findings. Both original findings are fixed as the controller ruled.
- ⚠️ Cannot verify from diff: that the 14 tests in test_baseline_trial.py pass. I did not re-run them. The report says they passed in three invocations. The process hang is judged below.

### Verdict per original finding
1. **Artifact collision (user-selected `dummy` vs baseline): RESOLVED.**
   - orchestrator.py `execute_trial_job` (diff hunk @@ -874): `_save_trial_artifact(run_id, "baseline" if trial.is_baseline else trial.model_id, model)` writes the baseline to `trials/baseline.pkl`.
   - api/runs.py:629-630 `download_trial`: `file_stem = "baseline" if t.is_baseline else t.model_id`, so the download filename is `baseline.pkl`.
   - Test `test_explicit_dummy_and_baseline_have_distinct_artifacts` uses include=[dummy, lr]. It asserts two distinct stored paths, that each trial's file sha256 matches its own row (so neither file overwrote the other), the `/baseline.pkl` and `/dummy.pkl` suffixes, and both Content-Disposition filenames. These assertions test real behaviour.
2. **Baseline read as best by summaries / LLM / git exporter: RESOLVED.**
   - New runs/leaderboard.py has `is_baseline_row`, `best_leaderboard_row` and `split_baseline`. They are small, numpydoc-documented and handle non-list (legacy dict) leaderboards safely.
   - orchestrator.py:737 `_summarise_metrics` -> `best_leaderboard_row`. This reader is only reached on the legacy single-job path, but it is now safe.
   - llm/consultations/run_explanation.py and deployment_risk_review.py `build_prompt`: `leaderboard` holds only the ranked rows, with separate `best_model` and `baseline` entries. The SYSTEM text explains that the baseline never wins. Both callers in api/llm.py (t20 :417/:552, studio-v2 :437/:572) pass `run.leaderboard` straight in, so they are covered with no call-site change.
   - git/exporter.py:70 sets `best_model` via the helper, and :100 adds `is_baseline` to trial.yaml. git/service.py:180 still writes the full leaderboard.json, including the flagged baseline row. That is correct, because it is a reference row and not a best pick.
   - Ranks: orchestrator.py:1008-1018 matches trials by identity (`row_trials[id(row)]`) and skips the baseline. Deployments (api/deployments.py:214) and run promote use `is_best`, which the baseline never gets.

### Strengths
- One shared helper with a module docstring that tells future readers to use it, and unit tests for all four readers plus the helper's edge cases (baseline-only, None, legacy dict).
- Search trials now reuse `_COMPARE_ONLY_KEYS` (dispatch.py:495) instead of a duplicated literal tuple.
- `server_default=false()` now matches the migration.

### Independent sweep — row-0-as-best readers on this branch (sv2-t20)
API (`services/api/pycaret_server`, grep for `leaderboard[0]`, `rows[0]`, `iloc[0]`, `.leaderboard`, `metrics_summary`, `is_best`, `"best"`, `rank`):
- No unfixed reader remains. `plans.py:146 lb.iloc[0]` is the engine's search leaderboard, which has no baseline. `pipeline_specs.py:215 rows[0]` reads `experiment_id` and is unrelated. `api/runs.py:383` and `exports/common.py:96` are data-sample rows.
- `api/runs.py:248-256` `list_trials` orders by rank with nulls last and never fabricates a rank for the baseline.

Web (`apps/web/src`, same branch):
- **apps/web/src/pages/ModelCard.tsx:128** `KpiStrip`: `const top = arr && arr.length > 0 ? arr[0] : null;` treats `run.leaderboard[0]` as the model's KPIs. When the baseline sorts first (a strictly better Accuracy or R2, e.g. imbalanced or degenerate data), the model card headline shows the dummy model's metrics. This is a real row-0-as-best reader. It is web code, outside this API-only brief, and the same line exists unchanged on feat/studio-v2 (ModelCard.tsx:129). I therefore route it to merge-time glue as a mandatory item rather than blocking this API task. It is a one-line fix: `arr.find((r) => r && typeof r === 'object' && !(r as Record<string, unknown>).Baseline)`.
- TrialsCard.tsx:466, TrialDetail.tsx:296 and TrialCompare.tsx use `is_best`, so they are safe. TrialsCard.tsx:129 `items[0].metrics` only collects metric keys, which are the same for every row, so it is safe.
- Components/Leaderboard.tsx:40 takes its columns from `rows[0]`, and it has no consumers on this branch. It is not a best reader.

### Issues
#### Critical (Must Fix)
- None.
#### Important (Should Fix)
- None in the T20 diff. The ModelCard KPI reader above is carried as mandatory merge-time glue (item G1).
#### Minor (Nice to Have)
- services/api/tests/test_baseline_trial.py `test_clustering_compare_gets_no_baseline` returns early on 400/422, so it can pass while asserting nothing. Gating is otherwise proven only by `test_baseline_only_for_supervised_tasks`, which checks the `_BASELINE_PARAMS` keys, not the `kind == "compare"` / task gate at dispatch.py:290. Fix: assert the actual response code for clustering execute, or add a dispatch-level unit test.
- api/runs.py:256 `rank_override=idx + 1` for in-flight runs indexes over the list that includes the baseline. When the baseline sorts before a user trial on `created_at` (a same-commit timestamp tie), a user trial's provisional rank is off by one. This is cosmetic and applies only while the run is in flight.
- Web on this branch shows the baseline as an unlabelled `dummy` row with a blank rank, and it can be ticked for blend/stack in TrialsCard (no `is_baseline` in the TS types here). feat/studio-v2 already handles this (RunResults / ensembles), so no action is needed on this branch.

### E2E hang at interpreter exit (reported concern)
Focused check: I grepped the full task diff (1f4c8865..c4ea26f0, services/api) for Thread / Executor / daemon / Process / Pool / atexit / joblib / loky. The only match is `check_same_thread` in the test fixture. The task adds no thread, executor or process.
- The only in-package pool is the orchestrator's `ThreadPoolExecutor` (orchestrator.py:181, non-daemon workers). The fixture's `reset_orchestrator()` (orchestrator.py:1194-1200) calls `shutdown(wait=True, cancel_futures=True)` at teardown. webhooks.py:76 threads are `daemon=True`.
- The fixture is the same pattern as the pre-existing test_pipeline_specs_models.py and test_pipeline_specs_execute.py (inprocess backend + reset_orchestrator).
- **Verdict: not introduced by this task.** The most likely cause is pre-existing: PyCaret/joblib loky worker processes or another library's non-daemon thread surviving pytest on Windows. I did not reproduce it against the base, and the brief said not to run the e2e file. Suggestion for the controller: run test_pipeline_specs_models.py on the base once with `timeout` to confirm it hangs the same way. If it does, park it as a test-infra follow-up (e.g. a `conftest` session finaliser that calls `joblib.externals.loky.get_reusable_executor().shutdown(wait=True)`).

### Assessment
**Task quality:** Approved
**Reasoning:** Both original findings are fixed correctly and tested with real assertions. The sweep found no other API row-0-as-best reader on this branch. The only remaining reader is web code (ModelCard KPI strip), and it exists identically on feat/studio-v2, so it must be fixed at merge (G1).

Approved

Must-fix list (this branch): none.

## Merge-time glue (feat/studio-v2 HEAD 64a3373a readers / conflicts that must use the helper or keep T20's version)
- **G1 (mandatory)** apps/web/src/pages/ModelCard.tsx:129 `KpiStrip`: `arr[0]` must skip rows with `Baseline: true` (the TS equivalent of `best_leaderboard_row`). Add a vitest case with a baseline-first leaderboard.
- **G2** services/api/pycaret_server/runs/orchestrator.py:754 `_summarise_metrics` still uses `leaderboard[0]`. Take T20's `best_leaderboard_row` version.
- **G3** orchestrator.py:1155-1159 (finalise rank stamping) still matches by `t.model_id == row.get("Model")`. That would rank or crown the baseline and collide with a user-selected `dummy`. Take T20's identity matching (`row_trials`) plus the `"Baseline": True` row flag, and skip the baseline in the rank loop.
- **G4** orchestrator.py `execute_trial_job` artifact save on studio-v2 (the tuning-aware version near :1009): keep T20's `"baseline" if trial.is_baseline else trial.model_id` artifact key.
- **G5** services/api/pycaret_server/llm/consultations/run_explanation.py and deployment_risk_review.py: take T20's `split_baseline` / `best_leaderboard_row` prompt payload and SYSTEM text (callers api/llm.py:437/:572 need no change).
- **G6** services/api/pycaret_server/git/exporter.py:66/:95: add T20's `best_model` (helper) and `is_baseline`.
- **G7** services/api/pycaret_server/api/runs.py:254 `list_trials`: keep T20's `and not t.is_baseline` on `rank_override`. Studio-v2's version would fabricate a rank for the baseline, and RunResults' server-rank path reads `rank`. Also keep T20's `is_baseline` in `_trial_response_dict`, api/trials.py and `download_trial`. The studio-v2 web (RunResults.tsx:186, deployExport.helpers.ts:15, useRunProgress.ts:48) depends on that field.
- **G8** services/api/pycaret_server/runs/dispatch.py: studio-v2 strips `model_tuning` (dispatch.py:295) but T20's `_COMPARE_ONLY_KEYS` does not include it. Add `"model_tuning"` to `_COMPARE_ONLY_KEYS`, or it leaks into create_model kwargs. Keep T20's baseline branch (`own_params = _BASELINE_PARAMS[...]`, not `model_params.get("dummy")`) and the payload `is_baseline` key, because studio-v2's tuning guard reads `payload.get("is_baseline")` (orchestrator.py:964) and dispatch.py:321 reads `t.is_baseline`.
- **G9** Re-chain migration 7c3e9a5d2b84 onto the current head (already planned).
- Already baseline-aware on studio-v2, no glue needed: runs/ensembles.py:184 (`trial_ineligibility` rejects the baseline), retraining.py:572 (excludes the baseline), api/deployments.py:166 (`is_best`), notifications.py:240 `notify_run_finished` (no best-model content), PipelineAssistant (no leaderboard read), useRunProgress (overlay ETA excludes the baseline), RunResults "Best model" card (filters `is_baseline`), deploy export (filters `is_baseline`).
- Minor web polish: TrialDetail.tsx:1538 markdown export renders `#null` for the baseline's rank. Print "baseline" instead.
