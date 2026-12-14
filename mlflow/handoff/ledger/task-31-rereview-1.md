# Task 31: re-review of fix round 1

Diff: `review-515d42b6..ee1da061.diff` (903 lines, read in full). Worktree `.worktrees/sv2-t31` at `ee1da061`, clean.

I ran no tests. Nothing in the code raised a doubt that the reported runs leave open, and the machine is low on memory.

### Spec Compliance
- ✅ **Still spec compliant.** The fix round removed no behaviour that the brief requires.
- ⚠️ **Cannot verify from the diff:** the visuals in light and dark mode and at 375px. This is unchanged from the first review.

### Verdict per original finding

| # | Verdict | Evidence |
|---|---|---|
| I1 | **Addressed** | See the I1 notes below. |
| M1 | **Addressed** | See the M1 note below. |
| M2 | **Addressed** | `EnsembleActions.tsx:103-107` and `TrialActionDialog.tsx:390,491` also invalidate `['runs', runId, 'ensemble-options']`. `RunResults.test.tsx` asserts that the options are refetched. |
| M3 | **Addressed** | `Checkbox.tsx` forwards `aria-describedby`. `RunResults.tsx:103-110` renders an `sr-only` reason, and the test asserts `toHaveAccessibleDescription`. |
| M4 | **Addressed** | See the M4 notes below. |
| M5 | Parked | Waits for Task 20 to merge. |
| M6 | **Addressed** | `runs/ensembles.py:543` adds the `task` / `task_type` fallback. |
| M7 | **Addressed** | `api/ensembles.py:51` now logs `_log.warning(..., exc_info=True)`. |
| M8 | **Addressed** | See the M8 notes below. |
| M9 | Parked | |
| M10 | **Addressed** | See the M10 notes below. |
| M11 | **Addressed** | See the M11 note below. |
| M12 | Parked | |

**I1 (plan_params ignored)**
- `runs/ensembles.py:148-158` (`ensemble_cv_kwargs`) forwards `fold`, `round` and `fit_kwargs`. Those are the only scoring kwargs that the engine's `blend_models` / `stack_models` accept. I checked the signatures at `packages/engine/pycaret/core/supervised.py:872-880,950-957`.
- `runs/ensembles.py:131-145,171-176` reject the run when it used `cross_validation=False`, `probability_threshold` or `groups`. Rejecting is the correct choice, because the verbs have no parameters to reproduce those settings.
- I checked that the forwarded set matches what members receive:
  - `dispatch.py:283-313` strips only dispatcher-only knobs, so members get the top-level `fold` / `round` / `fit_kwargs`.
  - For search runs, `dispatch.py:458-470` pops `compare_params` from the members as well, so the ensemble and its members agree there too.
- `job.payload["plan_params"]` is the run snapshot's unstripped `plan_params`, and the whitelist only reads three keys from it, so this is harmless.
- Tests: three parametrized rejection cases, a forwarding unit test, the CV-off case through the API (options report `supported=false`, create returns 422), and a regression end-to-end test that asserts `round=2` reaches the ensemble.

**M1 (cross-run name leak)**
- `api/ensembles.py:75-79` filters the lookup with `Trial.run_id == run_id`.
- The test asserts "not found in this run" and that the foreign trial's name does not appear in the message.

**M4 (legacy blend/stack routes)**
- The RunDetail `BlendDialog` and `StackDialog` (`TrialActionDialog.tsx:380-387,482-503`) now call `runsApi.createEnsemble`. `StackDialog` reads its meta-learners from `ensembleOptions`.
- The legacy routes, their helpers and `runBlend` / `runStack` are deleted.
- **Check for remaining callers:** I grepped the whole worktree (excluding node_modules) for `runBlend|runStack|blend_run_trials|stack_run_trials|_resolve_source_trials|_build_action_spec_from_run|/blend\b|/stack\b`. I also grepped `packages/sdk-python`, `packages/shared-schemas`, `services/worker` and every remaining `submit_trial_action` caller.
  - No code caller remains. The only hits are archival docs (`docs/revamp/phase-0-spec.md:114`, `PHASES.md`).
  - The one `BlendDialog` / `StackDialog` caller (`TrialsCard.tsx:237-262`) is updated. `task` there is still used (`TrialsCard.tsx:57-61`), so no lint regression is hidden.
  - `_spec_data_fields_from_run`, `_experiment_setup` and `_workspace_id_for_run` remain in use by `_build_action_spec_from_trial` (`runs.py:1167-1176`), so nothing was orphaned in `api/runs.py`.

**M8 (orphaned queued trial)**
- `runs/ensembles.py:385,411-413` flush the trial, add the job and commit once.
- `runs/ensembles.py:445-452` mark the trial `failed` if submission raises.
- A test covers this: the trial ends up `failed` and the Job row exists.

**M10 (hint and audit)**
- `RunResults.tsx:396` gates the hint on the number of eligible trials. When that count is below 2, the fallback branch renders nothing, because `reason` is null on supported runs.
- The audit entry comes from `AuditLogMiddleware`, and the test asserts one POST row.

**M11 (test gaps)**
- `test_ensembles_api.py` adds tests for the variant mismatch, regression averaging end to end, and the blend artifact download.

### New issues from the fix round

#### Critical
None.

#### Important
None.

#### Minor

**N1. The RunDetail `BlendDialog` still offers `auto`/`hard`/`soft` voting on regression runs.**
- **Location:** `apps/web/src/components/TrialActionDialog.tsx:403,423-440`.
- **What's wrong:**
  - The dialog hardcodes the methods. Its description talks about "majority class" and `predict_proba` even when the run is a regression.
  - On a regression run, `auto` works because it omits `method` and the server picks `average`.
  - `hard` / `soft` get a 422: "Blend method 'hard' is not valid for regression; use one of: average." (`runs/ensembles.py:272-275`). The dialog shows that message (`:442-444`).
- **Severity:** Minor, not Important. The default path is correct, the wrong choice is refused with a readable message, and nothing is persisted.
- **Why it still matters:** it breaks the engine-of-the-UI rule (`apps/web/CLAUDE.md`), and `StackDialog`, right below it, already reads `ensembleOptions`.
- **Fix:** build the segmented control from `ensembleOptions.blend_methods` (plus an `auto` choice), and make the description depend on the task. Alternatively, retire the RunDetail entry point and link to `/runs/{id}/results`.

**N2. The RunDetail Blend/Stack buttons stay enabled on runs the server reports as unsupported.**
- **Location:** `TrialsCard.tsx:197,206`.
- **What's wrong:**
  - The buttons are gated only on `run.status === 'succeeded'`. On a run scored with cross-validation off, a threshold or groups (and on clustering, anomaly and time-series runs), the user only learns this from a 422 after submitting.
  - The dialog's `SourcePicker` also lists trials that the server will reject (baseline, nested ensembles).
- **Fix:** read `ensembleOptions` in `TrialsCard`. Disable the buttons and show its `reason` when `supported` is false, and filter `selectableItems` by `eligible`. This could be folded into N1.

**N3. Dead orchestrator branch.**
- **Location:** `runs/orchestrator.py:473-478`.
- **What's wrong:** the `blend` / `stack` branches of `execute_trial_action` can no longer be reached. The only `submit_trial_action` callers left are tune and ensemble (`api/runs.py:1208,1244`).
- **Fix:** the report says so. Delete them in the M5 cleanup after Task 20.

**N4. Release-notes text does not mention the route removal.**
- **What's wrong:** the report's release-notes block (which the controller copies) has no entry saying that `POST /api/v1/runs/{id}/blend` and `/stack` were removed. This is a public API removal: the routes already returned 404 for v2 trials, but external clients could still be calling them.
- **Fix:** when writing the notes, the controller adds `REMOVED` **Legacy `POST /api/v1/runs/{id}/blend` and `/stack`** with the text "they 404'd for v2 trials; use `POST /api/v1/runs/{id}/ensembles`".

**N5. The submit-failure path leaves the Job row `queued`.**
- **Location:** `runs/ensembles.py:445-452`.
- **What's wrong:** only the Trial is marked `failed`.
- **Why it's harmless today:**
  - Jobs are not swept. The only `status == "queued"` claim is the Redis worker (`worker.py:526`), which is never reached when enqueue failed.
  - `execute_ensemble_job` skips trials that are not queued or running (`ensembles.py:529`), so a stray re-run cannot revive the trial.
- **Fix:** set `job.status = "failed"` in the same `except` for tidy bookkeeping.

### Strengths
- I1 is fixed the right way: it forwards what the engine verbs can reproduce, refuses what they can't with a user-facing reason, and computes that reason in one place that serves both the options payload and create.
- The legacy removal is complete and clean. No code caller is left in the web app, the API, the SDK or the worker, and the RunDetail entry point now shares the one validated, comparable code path.
- The trial and its job are written in a single transaction, and a failed submission can no longer leave a trial queued forever.

### Assessment
**Task quality:** Approved.
**Reasoning:** All non-parked findings are addressed and verified against the code: I1, M1–M4, M6–M8, M10 and M11. The fix round introduces no Critical or Important defects. N1–N5 are Minor and non-blocking.

**Must-fix list:** none. Recommended follow-ups:
- N1 and N2 (the RunDetail dialogs should read `ensembleOptions`), next time the RunDetail dialogs are touched.
- N3 with M5.
- N4 when the controller writes the release notes.

Approved
