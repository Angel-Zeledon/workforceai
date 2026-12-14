# Task 31 review: Blend / Stack ensembles from the results screen

Diff: `review-28bf2800..515d42b6.diff` (2,261 lines, read in three passes: web, API, tests). Worktree `.worktrees/sv2-t31`.

### Spec Compliance
- ✅ **Spec compliant.**
  - On the results screen the user selects 2–10 succeeded trials.
  - "Blend" offers soft or hard voting for classification and averaging for regression. "Stack" offers a meta-learner choice.
  - The ensemble runs as a new trial in the same run, through the engine's `blend_models` / `stack_models`.
  - The new trial appears in the leaderboard and is polled like other trials.
  - Tests exist on both sides.
- ⚠️ **Cannot verify from the diff:** visual fidelity (Studio v2 style, dark mode, the 375px layout).
  - The classes include `dark:` variants, `flex-wrap` on the bar, and the existing `Dialog` / `SegmentedControl` / `Select` / `Checkbox` primitives.
  - No screenshots were provided.

### Checks run
- `npx vitest run src/pages/RunResults.test.tsx src/components/ensembles --testTimeout=30000`: **21 passed**.
  - Output has no `act()` or other warnings, apart from the existing React Router future-flag notices.
- **Risk: double preprocessing when member Pipelines are passed to the engine.**
  - Checked `packages/engine/pycaret/core/supervised.py:749` (`_unwrap_estimator`).
  - Pipelines are reduced to the bare last step and deep-copied. String meta-learner ids resolve through the registry.
  - No double transform. Member artifacts are never mutated (deepcopy plus sklearn clone in CV).
- **Risk: the ensemble re-fits with a different split from its members.**
  - Checked `runs/dispatch.py:96-118` and `:304-314`. The trial Job's `setup_params` are the snapshot's `experiment.setup_params`.
  - `session_id` falls back to seed 0 (`core/experiment.py:566`), so the split and folds are deterministic and identical.
  - The search-variant override is re-applied through `member_setup_override`.
- **Risk: run status flips because of ensemble activity.**
  - `execute_ensemble_job` never calls `reconcile_run_status`, and that function returns early for terminal runs anyway.
  - `DBEventLogger` writes only events (`runs/logger_bridge.py`).
  - The run stays `succeeded`, which `test_failed_ensemble_leaves_the_run_succeeded` covers.
- **Risk: `submit_job` / the `wait_for` kind filter breaks normal runs.**
  - Normal runs have no `ensemble` jobs, so `Job.kind.in_(("trial","ensemble"))` behaves as before.
  - `execute_trial_job` doesn't update `Job.status` either, so not updating it here follows the existing convention.
  - No startup or stale-job sweep is keyed on `kind == "trial"`.
- **Risk: polling doesn't pick up the new trial.**
  - `RunResults.tsx:117` sets `refetchInterval` from the trial statuses, not the run status.
  - The queued or running ensemble keeps polling at 4 s until it finishes.
- **Deploy & export.**
  - `exports/common.py:129` (`build_export_context`) and `api/runs.py:1127` read `trial.stored_path` directly, so the ensemble pickle exports and deploys like any trial.
  - ONNX availability comes from an actual conversion attempt (`exports/onnx_export.py`), and refusals are reported per trial (`DownloadTab.tsx:59`). An ensemble is therefore flagged correctly whether or not skl2onnx can convert it.
- **Authorization.**
  - The new routes use `_run_access` → `_require_access` (workspace membership).
  - This matches `submit_run` and every other run route. No route in `api/runs.py` gates on role.

### Strengths
- **Separation of concerns.**
  - Engine-free validation is separate from persistence and execution, with the soft-voting lookup injected.
  - The routes live in their own router, so the merge footprint with Task 20 stays small.
- **Validation is thorough, and every case returns a 422 with a readable message:**
  - 2–10 distinct members, all from the same run
  - succeeded, with an artifact, not baseline, not nested
  - supported task, and a run that has finished
  - soft voting only when every member has probabilities (re-checked on the real estimators inside the job)
  - meta-learner from a per-task whitelist
  - consistent search variants
  - The pydantic body uses `extra=forbid`.
- **Artifact handling.**
  - The fresh, never-reused key `runs/<run>/trials/ensemble-<trial_id>.pkl` cannot overwrite any member or earlier ensemble.
  - The members' `stored_path` / `sha256` are asserted unchanged in the real iris end-to-end test.
- **The web side is well built.**
  - The server drives every choice.
  - Selection is kept by id, so it survives pagination and sorting.
  - The keyboard-accessible `Checkbox` keeps column indices stable.
  - The soft-disabled reason is shown as visible text.
  - `errorMessage()` output goes into `role="alert"`.
  - The dialog is re-keyed per opening.
  - The submit button is disabled while the request is pending, which prevents double-submits.
- The `n_jobs=1` decision is documented and justified (loky / cloudpickle `BrokenProcessPool`).

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)

**I1. The ensemble forwards only `fold` from `plan_params`, while members get every per-trial `plan_params` key.**
- **Location:** `services/api/pycaret_server/runs/ensembles.py:526-539`. Members are fitted at `runs/plans.py:57` with `exp.create_model(model_id, **params)`.
- **What's wrong:** a run's per-trial plan params can include `round`, `fit_kwargs`, `cross_validation`, `probability_threshold`, `groups`, and so on. The members' leaderboard metrics are computed under those settings, but the ensemble's are not, and nothing warns the user.
  - For example, with `cross_validation: False` the members show holdout scores, while the ensemble shows a CV fold.
  - With `groups` set, the members use group-aware folds and the ensemble does not.
- **Why it matters:** comparable metrics are the core promise of the feature ("same split, so its metrics are comparable"). `RunConfig` is the contract for the API, LLM and UI, so these keys are reachable even though the current Studio wizard does not send them.
- **Fix:**
  1. Build `cv_kwargs` from the same stripped per-trial `plan_params`, keeping the keys `blend_models` / `stack_models` accept (`fold`, `round`, `fit_kwargs`).
  2. In `resolve_ensemble` (or `member_setup_override`), return a 422 when the run's per-trial `plan_params` carry a key the verbs cannot reproduce (`cross_validation=False`, `probability_threshold`, `groups`). Use a message such as "this run evaluated models with X; ensembles can't reproduce it".
  3. Add one validation test for each.

#### Minor (Nice to Have)

**M1. Cross-workspace trial names can leak through the 422 message.**
- **Location:** `services/api/pycaret_server/api/ensembles.py:72`.
- **What's wrong:** the query fetches requested trial ids from any run or workspace. `resolve_ensemble` then puts `t.name` into the message ("<name>: This model belongs to a different run."), so a member of workspace A can probe trial ids and read model names from workspace B.
- **Why it matters:** the ids are UUIDs, so the risk is low.
- **Fix:** add `Trial.run_id == run_id` to the query and let foreign ids fall through to "was not found in this run".

**M2. The ensemble options are not refreshed after an ensemble is created.**
- **Location:** `apps/web/src/components/ensembles/EnsembleActions.tsx:103` and `apps/web/src/pages/RunResults.tsx:204`.
- **What's wrong:** only `['runs', runId, 'trials']` is invalidated. The options query stays stale, so the new Blend/Stack row is missing from `eligibility`. Its checkbox renders disabled with no title, and the "nested ensemble" reason is never shown.
- **Fix:** also invalidate `['runs', runId, 'ensemble-options']`, or give the new row a client-side fallback reason when a trial has no eligibility entry.

**M3. Disabled-checkbox reasons are only in a hover `title` on a wrapper `<span>`.**
- **Location:** `apps/web/src/pages/RunResults.tsx:95`.
- **What's wrong:** a disabled checkbox is not focusable, so keyboard and screen-reader users never get the reason.
- **Fix:** attach `aria-describedby` to a visually hidden reason, or keep the box focusable with `aria-disabled` and expose the reason through the existing `Tooltip` primitive if there is one.

**M4. Legacy `POST /runs/{id}/blend|stack` (report concern 2).**
- **Location:** `services/api/pycaret_server/api/runs.py:1291-1364`. The routes are still called from the web by `TrialActionDialog.tsx:382` (`runsApi.runBlend`) and `:483` (`runsApi.runStack`) on RunDetail.
- **What's wrong:** `_resolve_source_trials` checks `t.created_by_action_id != run_id`, so these routes always 404 for v2 trials. Two Blend/Stack entry points now exist, and one of them is broken. This predates the task.
- **Recommendation: redirect, then remove.**
  1. Point `TrialActionDialog`'s blend/stack submit at `runsApi.createEnsemble` (same payload shape: `trial_ids` plus `method` / `meta_learner`). Alternatively, hide those actions and link to `/runs/{id}/results`.
  2. Delete `blend_run_trials`, `stack_run_trials`, `_resolve_source_trials`, and `runBlend` / `runStack` from `endpoints.ts`. No server test references them.
- **Timing:** this can be a follow-up task after Task 20 merges. Don't keep two code paths with different semantics: the legacy routes insert the trial only after success and don't use the run's split.

**M5. The ensemble's fit setup duplicates `execute_trial_job`.**
- **Location:** `services/api/pycaret_server/runs/ensembles.py:497-522`. The code that builds `RunSpec`, loads data, injects the pipeline spec, then runs `_build_experiment` and `fit` is duplicated from `orchestrator.py:910-936`.
- **Why it matters:** comparability depends on these two staying identical, so any later change to the trial path (Task 20 is editing it now) silently diverges.
- **Fix:** after Task 20 merges, extract `_fit_experiment_from_payload(payload, setup_override) -> (exp, df)` into `orchestrator.py` and call it from both.

**M6. A missing `task` in the job payload fails the ensemble.**
- **Location:** `services/api/pycaret_server/runs/ensembles.py:500`.
- **What's wrong:** `TaskType(payload.get("task"))` has no `task_type` fallback, unlike `_task_of` and `exports/common.py:131`. A snapshot that only has `task_type` passes validation and then fails in the job.
- **Fix:** `TaskType(payload.get("task") or payload.get("task_type"))`.

**M7. An exception in the soft-voting lookup is swallowed silently.**
- **Location:** `services/api/pycaret_server/api/ensembles.py:45-50`.
- **What's wrong:** if the engine catalogue import fails, every classification member reads "no probabilities". Soft voting is then disabled for all members with a misleading reason, and nothing is logged.
- **Fix:** call `_log.warning(..., exc_info=True)` in the `except`.

**M8. A failure between the two commits can orphan a queued trial.**
- **Location:** `services/api/pycaret_server/runs/ensembles.py:348-378`.
- **What's wrong:** the Trial is committed before the Job is created. If the Job insert or the submit fails, the trial stays `queued` forever, and the page polls every 4 s indefinitely.
- **Fix:** add both rows in one transaction (flush the trial for its id, add the job, then commit once). Mark the trial `failed` if `submit_job` raises.

**M9. Ranking and the best-model card treat ensembles inconsistently.**
- **Location:** report concern 3, `RunResults.tsx:178-181`.
- **What's wrong:** ensembles have no server `rank`.
  - When the run ranks by server rank, an ensemble can never become "Best model" or the Deploy panel's default.
  - When a `primary` metric is configured, `pickBest` can pick one.
- **Fix:** acceptable for now. Revisit when Task 20's ranking changes land, and rank ensembles alongside members.

**M10. The hint and launch audit are incomplete.**
- **Location:** `RunResults.tsx:389`.
- **What's wrong:**
  - The hint "Select 2 to 10 models…" shows even when fewer than 2 trials are eligible.
  - Ensemble launches write no audit-log entry, even though `requested_by` is stored on the Job payload.
- **Fix:**
  - Gate the hint on `ens.trials.filter(t => t.eligible).length >= ens.min_members`, or show the reason instead.
  - Add an audit entry if other compute-launching routes write one.

**M11. Test coverage gaps.**
- **What's missing:**
  - an `member_setup_override` mismatch test (search variants)
  - an end-to-end test for regression averaging
  - a test that the ensemble trial's artifact exports (for example `GET …/trials/{id}/download` or a kit export of the blend)
- **Fix:** add these.

**M12. Viewers can start ensembles.**
- **What's wrong:** the routes allow any workspace member, including `viewer`, to launch compute. This matches `submit_run` and every other run route, so it is not a regression.
- **Fix:** if roles get enforced for run submission later, apply the same gate here.

### Assessment
**Spec verdict:** ✅ Spec compliant.
**Task quality:** Needs fixes.
**Reasoning:** The engine integration, validation, artifact immutability, run-status isolation and web UX are solid and verified. One Important gap remains: ensemble metrics are computed under different `plan_params` than members whenever a run sets keys other than `fold` (I1). That undermines the feature's comparability promise and needs a small forward-or-reject fix. The Minors can be follow-ups. M4 recommends redirecting the legacy blend/stack UI to the new service and then deleting the routes.
