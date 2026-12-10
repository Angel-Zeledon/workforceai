# Integration 5: T27 (project roles & comments) into feat/studio-v2

- Base: `feat/studio-v2` @ `3da21ae8`. Merged: `feat/studio-v2-t27` @ `dbcc2d15`.
- Commits on `feat/studio-v2`:
  - `61a4edb1` is the merge (`--no-ff`).
  - `b5b9f22f` is `fix(db): re-chain T27 migration 9d47bdd659bf after 7c3e9a5d2b84`.
  - `358f36c2` is `test(api): ensembles e2e tests skip the auto-added baseline trial`.
  - `c51957b8` is the release note `docs(revamp): service accounts are read-only (T27)`.
- New tip: `c51957b8`. Nothing was pushed.

## Conflicts and resolutions

- There was one conflict, in `services/api/pycaret_server/api/runs.py` `promote_trial`.
  - The merge keeps T27's project-level `_trial_access(run_id, trial_id, user, db, "editor")`.
  - It also keeps T20's guard that a baseline trial cannot be promoted (400).
- Every other file auto-merged: `endpoints.ts`, `types.ts`, `TrialsCard.tsx`, `deployments.py`, `llm.py`, `trials.py`, `app.py`, `db/__init__.py` and `db/models.py`.

## Route access sweep

- `_run_access` and `_trial_access` now require `min_role`.
  - All callers in `runs.py`, `plots.py` and `ensembles.py` pass a role. That covers T31 ensembles: options need viewer, create needs editor.
  - LLM suggest-pipeline and decision use `require_spec_role(..., "editor")`, and explain/debug use `require_run_role`.
- T20's baseline changes in `runs.py` and `trials.py` (`is_baseline` serialisation, rank, download name, promote guard) are present on top of the T27 access helpers.
- T24's drift-alert and retraining routes (`drift_alerts.py`, `retraining.py`, `deployment_retrain` schedules) are deployment-scoped. They use workspace `_require_access` / `_require_admin`, and acknowledging an alert is denied to read-only roles.
  - This matches T27's documented design: deployments, schedules, registry and data sources stay workspace-scoped.
  - No change was needed.
- No old helper signatures remain.

## Alembic

- `9d47bdd659bf` had `down_revision = "a4e7c2b9d150"`, the same parent as T24's `e70c762be3f4`.
- It is re-pointed to `7c3e9a5d2b84` (T20), with the docstring "Revises:" line updated to match.
- `alembic heads` reports a single head: **`9d47bdd659bf`**.

## Tests (one file per process)

| File | Result |
|---|---|
| `test_project_roles.py` | 36 passed |
| `test_project_roles.py -k backfill` | 1 passed |
| `test_comments.py` | 23 passed |
| `test_ensembles_api.py` | 8 passed, after the fix in `358f36c2` (2 failed first) |
| `test_ensembles_validation.py` | 18 passed |
| `test_llm_pipeline_suggestion.py` | 26 passed |
| `test_baseline_trial.py` (full, incl. e2e) | 15 passed |
| `test_drift_alerts_retraining.py` | 33 passed |
| web `npx tsc --noEmit -p .` | clean |
| web vitest: CommentsPanel, Markdown, ProjectMembersSection, TrialsCard, RunResults, PipelineStudio, runDetail.helpers | 7 files, 65 passed |

- **Why the 2 ensembles tests failed:** this is a T20 x T31 interaction, not T27.
  - `test_blend_and_stack_end_to_end` and `test_regression_average_end_to_end_reuses_round` collected every trial id of a compare run.
  - Those ids now include T20's auto-added baseline. The tests saw 3 ids instead of 2, and ensemble creation was refused with 422 "Baseline reference models can't be part of an ensemble."
  - T27 only changed the role arguments in `ensembles.py`.
  - The fix is test-only: the tests now filter out `is_baseline` trials.

## docs/revamp

- T27's branch has no `docs/revamp` diff, so there was nothing to revert.
- The line "Service accounts are read-only…" was missing. It is now appended as a new `### Changed` subsection in the `## Session 2026-11-11 — Studio v2` block, which is an append only, per the ledger ruling.

## Concerns / parked

- The minors parked in the T27 re-review are still open:
  - TrialDetail Promote and Tune are still visible to project viewers (the API answers 403).
  - `useProjectAccess` retries inconsistently.
- The full API suite was not run (low memory). Only the targeted files above were run.
