# Task 31 — Ensembles from results: report

Branch `feat/studio-v2-t31` (worktree `.worktrees/sv2-t31`, base `28bf2800`).

Commits:
- `a2b9a554` feat(api): blend/stack ensembles as new trials of a finished run
- `515d42b6` feat(web): blend / stack selected models from the results leaderboard

## What changed

### API (`services/api`)
- **New `pycaret_server/runs/ensembles.py`**: all the ensemble logic, kept apart from `dispatch.py` / `orchestrator.py`.
  - Engine-free validation (`resolve_ensemble`, `trial_ineligibility`, `unsupported_reason`, `ensemble_options`). Soft-voting support comes in as an injected set (`soft_voting_model_ids(task)` reads `is_soft_voting_supported` from the engine's model containers, cached).
  - `member_setup_override`: search-run members must share one preprocessing variant (422 otherwise). The ensemble re-fits with that variant.
  - `create_ensemble_trial`: persists a queued `Trial` (kind `blended` / `stacked`, `model_id` `blend` / `stack`, `name` e.g. "Blend (3 models, soft voting)" / "Stack (2 models, meta: Logistic Regression)", `parent_trial_ids` = members, `params._ensemble` = kind / method / meta-learner / member ids + model ids) and a `Job(kind="ensemble")`. It is submitted to Redis (when that backend is set) or to the in-process executor.
  - `execute_ensemble_job`: queued, then running, then succeeded / failed. It re-fits the run's own snapshot (same dataset, setup params incl. `session_id`, PipelineSpec steps), so the train/holdout split and CV folds match the members'. It loads the members' pickles read-only and calls the engine's `blend_models` / `stack_models`. The artifact goes to a fresh key `runs/<run>/trials/ensemble-<trial_id>.pkl`, so nothing is overwritten. A failure sets only the trial to `failed`, with its error.
- **New `pycaret_server/api/ensembles.py`** (mounted in `app.py`):
  - `GET /api/v1/runs/{run_id}/ensembles/options`: `supported` / `reason`, `min_members` 2 / `max_members` 10, `blend_methods`, `meta_learners`, and per-trial `{eligible, reason, supports_proba}`.
  - `POST /api/v1/runs/{run_id}/ensembles`: body `{kind: "blend"|"stack", trial_ids, method?, meta_learner?}` (pydantic, `extra=forbid`). Returns 202 with the queued trial (same shape as `GET /runs/{id}/trials` items). Validation failures return 422 with a readable `detail`. Access: workspace membership (`_run_access` / `_require_access`), the same as the other run routes.
- `runs/orchestrator.py` (minimal): a generic `submit_job(job_id, fn)` method, and `wait_for` also waits on `ensemble` jobs (one `Job.kind.in_` change).
- `worker.py`: registers the `ensemble` handler, so Redis workers can run it.
- No Alembic migration was needed. No schema change: the existing `Trial.kind`, `parent_trial_ids` and `params` columns, and `Job.kind` as free text, cover it.

### Web (`apps/web`)
- `api/types.ts`: `EnsembleKind`, `EnsembleOptions`, `EnsembleCreate`. `api/endpoints.ts`: `runsApi.ensembleOptions`, `runsApi.createEnsemble`.
- New `components/ensembles/EnsembleActions.tsx`:
  - `EnsembleActionBar`: sticky bottom bar with "N models selected", Clear, Stack and Blend (lucide `X`, `Layers`, `Blend`).
  - `EnsembleDialog`: blend method via `SegmentedControl`, with soft disabled and the reason shown when a member lacks `predict_proba`; regression shows "Averaging". Stacking meta-learner via `Select`. Shows the member chips, and server errors via `errorMessage()` in `role="alert"`.
- New `components/ensembles/ensembles.helpers.ts`: soft-voting blocker, default method, payload builder.
- `pages/RunResults.tsx`:
  - The leaderboard's first cell now holds a keyboard-accessible `Checkbox` (`role=checkbox`, Space toggles) next to the existing error chevron, so the column indices are unchanged.
  - A disabled checkbox carries its reason as a title (failed, no artifact, baseline, nested ensemble, or 10 already selected).
  - A hint "Select 2 to 10 models…" appears when ensembles are supported. Clustering / anomaly / time-series runs show the server's reason instead of checkboxes.
  - The bar appears at 2 or more selected. After a start, the dialog closes, the selection clears and the trials query is invalidated. The queued trial then shows in the leaderboard and is polled like other trials (the existing `refetchInterval` while anything is queued or running).
  - All choices (methods, meta-learners, eligibility) come from the server, per the "engine-of-the-UI" rule.

## Decisions
- **Run status**: an ensemble is accepted only on a `succeeded` run. It never changes `Run.status` (`reconcile_run_status` is not called; it is a no-op for terminal runs anyway). If the ensemble fails, the run stays `succeeded` and the ensemble trial shows `failed` with its error.
- **Members**: 2–10 distinct trials of the same run, all `succeeded`, with a stored artifact, not baseline (`getattr(t, "is_baseline", False)`, safe before Task 20 merges), and not themselves ensembles (no nesting).
- **Blend methods**: classification `soft` / `hard`. When omitted it defaults to soft if every member supports it, else hard. Soft is rejected server-side (422) and re-checked on the real estimators in the job. Regression is `average` only.
- **Stack meta-learners** (engine registry ids, all sklearn): classification `lr` / `rf` / `dt` (all have `predict_proba`, so AUC still scores); regression `lr` / `ridge` / `rf`. The first is the default, matching the engine's own default.
- **`n_jobs = 1` for the ensemble fit**: with the experiment default, sklearn Voting / Stacking fanned out to a loky process pool, which failed to unpickle the cloudpickled members (`BrokenProcessPool`, seen on Windows) and multiplies memory. Parallelism doesn't affect the metrics.
- **Metrics comparability**: the ensemble's `metrics` are taken with exactly the same rule `execute_trial_job` uses for members (see concern 1), so the leaderboard compares like with like.
- **Ranking**: ensemble trials get no server `rank`. `GET /trials` lists them after the ranked members (with the existing `rank_override`). Sorting by any metric column places them correctly. I did not re-rank or touch `is_best`, so as not to duplicate or diverge from `reconcile_run_status` (Task 20 is changing ranking for baselines).
- The new routes live in their own router, not `api/runs.py`, to keep merges with other tasks small.

## Tests
- `uv run --package pycaret-server pytest services/api/tests/test_ensembles_validation.py services/api/tests/test_ensembles_api.py -q`: **18 passed** (~50 s).
  - 14 engine-free unit tests: defaults, soft/hard/average, meta-learner allow-list, member-count bounds, duplicates, ineligible members (failed / no artifact / other run / nested / baseline flag), unsupported tasks, unfinished run, options payload.
  - 4 API tests:
    - options plus the 422s: <2 members, soft with ridge, unknown meta-learner, bad kind, member from another run; also 404 for an unknown run and 401 with no auth.
    - unsupported task.
    - a failed ensemble leaves the run `succeeded`.
    - **real end-to-end**: iris compare with `lr` + `nb` (fold 2), then a soft blend and an `lr` stack. Both reach `succeeded` with the same metric keys as the members and `parent_trial_ids`. Member `stored_path` / `sha256` are unchanged and the run stays `succeeded` (~28 s alone).
- `uv run --package pycaret-server pytest services/api/tests/test_runs.py -q`: 6 passed (regression check for the `wait_for` change).
- `uv run ruff check` and `ruff format --check` on all touched Python files: clean.
- Web:
  - `npm run typecheck` clean.
  - `npx eslint --max-warnings 0` on the changed files: clean.
  - `npx vitest run src/pages/RunResults.test.tsx src/components/ensembles src/components/deploy --testTimeout=30000`: **35 passed** (4 new RunResults ensemble tests: selection + keyboard + bar, blend dialog soft-disabled + payload + refetch + clear, stack meta-learner payload + server error, unsupported note; 3 helper tests).
  - `npm run build` OK.
- I did not run the full server suite (per instructions).

## Release-notes text (for `docs/revamp/release_notes_pycaret4.md`, Studio v2 session)
- `ADDED` Blend and Stack from the results screen. Select 2–10 succeeded models of a run and combine them by soft / hard voting (classification), averaging (regression) or stacking with a chosen meta-learner. The ensemble trains as a new trial in the same run (queued, then running, then succeeded / failed). It uses the same data split, so its metrics are comparable, and it records its member trial ids. New routes: `GET /api/v1/runs/{id}/ensembles/options`, `POST /api/v1/runs/{id}/ensembles` (422 on invalid selections; workspace members only).
- `CHANGED` A failed ensemble never changes the run's status: the run stays succeeded and only the ensemble trial shows the error.
- `INTERNAL` New `Job(kind="ensemble")` with an in-process and Redis worker handler; `RunOrchestrator.submit_job`; `wait_for` also covers ensemble jobs.
- `TESTS` Engine-free validation tests, API 422 / failure-isolation tests, and a real iris blend + stack end-to-end test; web vitest for selection, action bar, dialog and payload.

## Concerns
1. **Pre-existing bug (not fixed; outside scope, and `orchestrator.py` is being edited by Task 20)**: `execute_trial_job` stores `_leaderboard_to_json(outcome.leaderboard)[0]` as the trial metrics. For `create_model` that is the **"Fold 0" row of the CV table, not the "Mean"** (verified on iris: stored Accuracy 0.9623 vs mean 0.9715). Every leaderboard metric is therefore a single-fold score. Ensembles deliberately use the same rule (`_comparable_metrics` in `runs/ensembles.py`) so they compare like with like. When this is fixed (prefer the `Mean` row), change both places. I recommend a follow-up.
2. The legacy routes `POST /runs/{id}/blend` and `/stack` in `api/runs.py` (used only by the old `TrialsCard` on `RunDetail`) look broken for v2 trials: `_resolve_source_trials` checks `t.created_by_action_id != run_id`, which is never true now, so they 404. They also only insert the trial after success. I left them untouched; they could be removed or pointed at the new service.
3. Ensemble trials are not ranked server-side (they sort after ranked trials until the user sorts by a metric), and the best-model card can't pick one when the run ranks by server rank. Deliberate; see Decisions.
4. Each ensemble re-runs `setup` / `fit` on the dataset (as every trial job does today), so a large dataset pays that cost again.
5. Concurrent edits: my changes to `orchestrator.py` are two small hunks (the `submit_job` method after `submit_trial_job`, and the `wait_for` job-kind filter). `dispatch.py` is untouched.

## Fix round 1

Commit: `ee1da061` fix(ensembles): reproduce members' scoring settings, retire legacy blend/stack routes (on `feat/studio-v2-t31`, FIX_BASE `515d42b6`).

| Finding | Status | How |
|---|---|---|
| I1 plan_params ignored | Addressed | `ensemble_cv_kwargs()` forwards the run's `fold` / `round` / `fit_kwargs` (the keys `blend_models` / `stack_models` accept; same top-level keys members get after dispatch strips compare-only knobs). `unreproducible_plan_params()` blocks runs scored with `cross_validation=False`, `probability_threshold` or `groups`: `unsupported_reason` returns "This run evaluated its models with X; ensembles can't reproduce it…" so options report `supported=false` and create returns 422. |
| M1 cross-run name leak | Addressed | Member lookup filtered by `Trial.run_id == run_id`; foreign ids read "not found in this run". |
| M2 options stale after create | Addressed | `EnsembleDialog` and the RunDetail Blend/Stack dialogs also invalidate `['runs', runId, 'ensemble-options']`. |
| M3 reason only in hover title | Addressed | `Checkbox` accepts `aria-describedby`; `PickBox` renders an `sr-only` reason and links it. |
| M4 legacy /blend, /stack 404 | Addressed | `BlendDialog` / `StackDialog` (RunDetail) now call `runsApi.createEnsemble` (`auto` lets the server choose; meta-learners come from `ensembleOptions`). Deleted `blend_run_trials`, `stack_run_trials`, `_resolve_source_trials`, `_build_action_spec_from_run`, `runBlend`, `runStack`. Orchestrator's generic `submit_trial_action` blend/stack branch left in place (still shared with tune/ensemble plumbing; fold into M5 cleanup). |
| M5 duplicated fit setup | Parked | After Task 20 merges, per review. |
| M6 task_type fallback | Addressed | `TaskType(payload.get("task") or payload.get("task_type"))`. |
| M7 swallowed lookup error | Addressed | `_log.warning(..., exc_info=True)`. |
| M8 orphaned queued trial | Addressed | Trial flushed, job added, one commit; `submit_job` failure logs and marks the trial `failed` with the reason. |
| M9 ranking of ensembles | Parked | Revisit with Task 20 ranking. |
| M10 hint / audit | Addressed | Hint shown only when eligible trials >= `min_members`. No explicit audit call needed: `AuditLogMiddleware` already records every POST under `/api/v1` (no compute route audits manually); a test asserts the row exists. |
| M11 test gaps | Addressed | Variant-mismatch 422, regression averaging end to end (diabetes, `round=2` forwarded), blend artifact download 200. |
| M12 viewers can launch | Parked | Same as `submit_run`; gate together if roles get enforced. |

Tests (one file at a time):
- `services/api/tests/test_ensembles_validation.py`: 18 passed (new: 3 reject cases parametrized, forward-kwargs).
- `services/api/tests/test_ensembles_api.py`: 8 passed (new: variant mismatch, regression e2e + round, CV-off reject via API, submit failure marks trial failed + audit row; e2e extended with download).
- `apps/web/src/components/TrialActionDialog.test.tsx` (new): 2 passed.
- `apps/web/src/pages/RunResults.test.tsx`: 19 passed (new: hint gating; accessible description; options refetch).
- `apps/web/src/components/ensembles`: 3 passed.
- `npm run typecheck`: clean. eslint on touched web files: clean. ruff check + format on touched Python: clean.
