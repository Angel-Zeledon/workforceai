# Task F1 report: CV-mean leaderboard metrics, plus T31 cleanup

**Status:** DONE_WITH_CONCERNS (one concern: a test that already fails because of the environment, unrelated to this task; see below)
**Branch / worktree:** `feat/studio-v2-f1` in `.worktrees/sv2-f1`, base `d145113a`

## Commits

| SHA | Summary |
|---|---|
| `b261e288` | fix(api): trial and ensemble metrics are the CV mean, not fold 0 |
| `d9248146` | refactor(api): one fit path for trial and ensemble jobs (T31 M5) |
| `fae20c71` | refactor(api): drop the dead blend/stack trial actions (T31 N3) |
| `0ba768eb` | docs(revamp): release notes for CV-mean metrics and the blend/stack route removal (T31 N4) |

## What changed

### 1. Metrics are the CV mean

- **New helper.** `orchestrator._cv_mean_metrics(metrics_df)`:
  - returns the `Mean` row;
  - falls back to the first row when a table has no `Mean` row;
  - returns `{}` when there is no table (clustering and anomaly `CreateResult.metrics` is `None`);
  - drops `Model` and `index`, as before.
- **Callers.**
  - `execute_trial_job`: `metrics_dict = tuned_metrics or _cv_mean_metrics(outcome.leaderboard)`.
  - `ensembles.execute_ensemble_job`: uses the same helper. `_comparable_metrics` is deleted.
- **Shapes checked.**
  - The engine supervised CV table and the time-series CV table both have index `Fold 0..k-1, Mean, Std`.
  - Tuned metrics already read `Mean`. That block is untouched.
  - `_execute_action` (tune and ensemble follow-ons) already read `Mean`.
  - The legacy `_execute` path only runs setup or compare. A compare leaderboard is already one row per model.
- **Std is not stored.** No `Trial` column holds it, and putting it inside `metrics` would break numeric consumers such as `_sort_key` and the UI metric columns. The fold table, including Std, is still in the `MODEL_CREATED` event payload.

### 2. Shared fit helper

`_fit_experiment_from_payload(payload, run, *, setup_override=None) -> (exp, spec)` lives in `orchestrator.py` and does:

1. builds the `RunSpec`;
2. layers setup params: `setup_params`, then `variant_override`, then `setup_override`;
3. loads the data;
4. injects the pipeline spec;
5. calls `_build_experiment`, attaches `DBEventLogger` and runs `fit`.

It returns `spec` rather than `df` because the trial job needs `spec.task`, `spec.plan_params` and `spec.model_id`, and neither caller uses `df` after the fit. The ensemble passes `setup_override={"n_jobs": 1}`.

Side effects:
- The ensemble now has the same snapshot fallbacks for task and target as the trial job.
- The trial job's `TaskType(...)` parsing now runs inside its `try`, so a bad payload marks the trial failed instead of leaving it `running`.

These are unchanged:
- T20 baseline handling: `is_baseline` and the `"baseline"` artifact key.
- T17/T30 tuning, including the optuna run-time check, which still runs before data load.
- Explainability ordering.

T29 merge note: the edits to `execute_trial_job` are confined to replacing the RunSpec/fit block with one call and replacing the metrics extraction with one line.

### 3. Dead branches

- Deleted the `blend` and `stack` branches in `_execute_action`. A grep confirms that the only `submit_trial_action` callers are tune and ensemble (`api/runs.py`).
- Updated the docstrings and the "data source no longer exists" message in `api/runs.py` to say "tune or ensemble".
- Not changed: `apps/web/src/components/TrialActionDialog.tsx:267` still says "can't blend / stack". It is front-end copy and out of scope.

### 4. Release notes

New `### Fixed` and `### Removed` subsections in the `Session 2026-11-11 — Studio v2` block, and one `TESTS` line appended. The `FIXED` entry says that stored trials keep their old fold-1 metrics because there is no migration.

## Tests

New file: `services/api/tests/test_trial_metrics_cv_mean.py`.
- It runs the real `execute_trial_job` and `execute_ensemble_job` against a fake experiment. The fake's fold table has fold 0 = 0.5/0.4 and Mean = 0.7/0.6.
- It also unit-tests the helper on these shapes: no table, an empty table, and a table with no `Mean` row.
- **Verified against the old code:** both job tests fail with `{'Accuracy': 0.5, 'F1': 0.4} != {'Accuracy': 0.7, 'F1': 0.6}`.

Each file was run on its own with `uv run --package pycaret-server pytest <file> -q -p no:cacheprovider`:

| File | Result |
|---|---|
| `test_trial_metrics_cv_mean.py` | 3 passed |
| `test_ensembles_api.py` | 8 passed |
| `test_ensembles_validation.py` | 18 passed |
| `test_baseline_trial.py` | 15 passed |
| `test_task30_optuna_tuning.py` | 10 passed, 1 skipped |
| `test_pipeline_specs_execute.py` | 3 passed |
| `test_pipeline_specs_models.py` | 40 passed, 1 failed |

The one failure in `test_pipeline_specs_models.py` is `test_tuning_not_available_for_other_tasks`. It fails with `ModuleNotFoundError: sktime`:
- `validate_model_selection("time_series", ...)` imports the time-series catalogue, and `sktime` is not installed in this worktree's venv.
- That code path was not touched here, so the failure comes from the environment.

Ruff check and format both pass on all touched Python files.

## Concerns

- Trials stored before this fix keep their fold-1 metrics. A run that mixes old trials with new ensembles compares different statistics until the compare is re-run. This is documented in the release notes.
- The `sktime` test failure above comes from the environment, not this change.
