# Task ORCHWS: workspace-bound data loads in the orchestrator and workers (sdc2 follow-up)

- Worktree `.worktrees/sv2-orchws`, branch `feat/studio-v2-orchws`, base `b25ffd84`.
- **Status: done.** Committed, and not pushed or merged.
- Commits:
  - `3a9dc3ad` fix(api): load user data only for the workspace that owns the work (orchws)
  - `d29a60dd` test(api): assert the exact refusal in the orchws batch, action and setup cases
- The separate before-fix run was skipped at the coordinator's request. See "Would fail without the fix" below.
- `ruff check` and `ruff format --check` are clean on all changed files.

## Load paths covered

| Path | Change |
|---|---|
| `uploads.authorize_upload` | The `workspace_id=None` "any unambiguous owner" mode is removed. Without a workspace, only the bundled samples are readable. |
| `plans.load_csv` | `workspace_id` is now a required keyword. |
| `orchestrator._load_raw_data` | Serves runs (`_execute`), trial jobs (`_fit_experiment_from_payload`), ensemble jobs and tune / ensemble actions (`_run_action`). It resolves the workspace from the DB through `_run_workspace_id(run_id)` (run, then experiment, then project) and never from the payload. If no workspace resolves, it raises a generic `ValueError`. |
| `execute_trial_job` | `_check_job_run`: the payload `run_id` must equal `Job.run_id`. `_check_trial_of_run`: `trial.run_id` must equal the run. On a mismatch it raises before touching any row. |
| `execute_ensemble_job` | Same two checks. Every member trial must also belong to the run. |
| `batch_predictions.execute_batch` | The deployment's workspace must equal `b.workspace_id`. `input_uri` must be `batch-predictions/<b.id>/input.<ext>`, either as `s3://` or under `artifact_dir`, checked by the new `is_batch_input_uri`. |
| `batch_predictions.handle_job` | The batch's `job_id` must equal `job.id`. |
| `worker._handle_batch_predict` (scheduled) | The input DataSource must be in the deployment's workspace. A mismatch gets the same "not found" message as a missing source. |
| `scheduler` drift_check / batch_predict / dataset_refresh | The schedule's own `target_id` now wins over its `spec`. Before, the spec, which the user writes, could override `deployment_id` or `workspace_id`. |
| `api/plots.load_run_frame` (new) | `_load_dataset_frame(..., workspace_id=)` refuses a snapshot `data_source_id` that belongs to another workspace. This closes a gap: the old loader read with the DataSource's own workspace, so a snapshot naming B's genuine data source was read. |
| Callers moved to `load_run_frame` | Two run-plot routes, `_input_schema_for_run` (which is also the batch column fallback), two CV / analysis routes in `api/runs.py`, and `exports/common._input_schema`. |
| Drift `_training_reference` | Already passed `dep.workspace_id` (sdc2). It is now covered by a test. |
| Retraining | Already safe: it goes through `dispatch_run`, which checks that the data source's workspace equals the project's. |

- Errors stay non-leaking:
  - `load_csv`: "the uploaded CSV could not be read; upload it again".
  - Orchestrator: "the dataset of this run could not be read; upload it again".
  - Batch: "the uploaded file could not be read; upload it again".

## Tests

New file `services/api/tests/test_security_orchestrator_workspace.py`, 15 tests.

Runs, at most 2 files at a time with `PYCARET_TEST_TIMEOUT_FACTOR=3`:

| Files | Result |
|---|---|
| security_orchestrator_workspace | 15 passed (before and after the assertions were tightened) |
| baseline_trial + ensembles_api | 23 passed |
| batch_predictions + drift_alerts_retraining | 51 passed, 2 failed (both unrelated, see below) |
| drift `test_external_deployment_drift_alert_and_acknowledge` alone | 1 passed |
| session33_phase9_schedules | 2 passed |
| security_upload_workspace + plots_endpoints | 27 passed |

The two failures are not caused by this change:
- `test_batch_predictions.py::test_parquet_and_excel_roundtrip_regressor` fails with `ImportError: Unable to find a usable engine; tried using: 'pyarrow', 'fastparquet'`. pyarrow is not installed in this worktree's venv, so the failure is environmental.
- `test_drift_alerts_retraining.py::test_external_deployment_drift_alert_and_acknowledge` passes when run alone. sdc2 already recorded it as load-sensitive, and it touches no data-load code.

### Would fail without the fix

This is reasoned from the code path. No run was made against base code.

**Fail on base code (13):**
- `upload_reads_without_a_workspace_are_refused`: `authorize_upload(path, None)` was True for a prefixed key, and `load_csv(path)` raised no `TypeError`.
- `run_spec_naming_a_foreign_upload_is_refused`: `load_csv` without a workspace read B's upload.
- `legacy_setup_run_naming_a_foreign_upload_fails`: B's frame was loaded, and setup then failed on the missing target. The error lacks "could not be read".
- `trial_job_naming_a_foreign_upload_fails_the_trial`: same as the setup run, so the "could not be read" assertion fails.
- `trial_job_whose_payload_names_another_runs_trial_is_refused`: there were no run checks, so no `ValueError` is raised and B's trial is marked running or failed.
- `ensemble_job_naming_a_foreign_upload_fails_the_trial`: same as the setup run.
- `ensemble_job_with_a_member_of_another_run_is_refused`: there was no member check, so the error is a `FileNotFoundError` that names the pickle path.
- `followon_action_naming_a_foreign_upload_fails`: no event says "could not be read".
- `batch_row_pointing_outside_its_own_input_is_refused`: B's upload, or another batch's input, was read. The job then failed on the missing model with a different message, so the exact-message assertion fails.
- `batch_input_check_accepts_its_own_key`: `is_batch_input_uri` did not exist.
- `batch_job_payload_for_another_batch_is_refused`: the other batch ran. The handler raised a `RuntimeError`, not a `ValueError`.
- `scheduled_batch_predict_with_a_foreign_data_source_is_refused`: fails in its second half, where the spec's `deployment_id` overrode the target. The first half already raised on base code, because the stub model is missing.
- `run_frame_loaders_refuse_another_workspaces_data_source`: B's data source was read with B's own workspace.

**Pass on base code (2), kept as regression guards:**
- `trial_job_with_its_own_upload_still_trains`;
- `drift_training_reference_refuses_a_foreign_upload` (sdc2 already passed `dep.workspace_id`).

## Release notes

- One `FIXED`, `SECURITY` line and one `TESTS` line, after the sdc2 lines in the Studio v2 Security list.

## Open items

- Install pyarrow in the worktree venv if the parquet batch test should run locally.
- `_run_action` still loads `source_stored_paths` pickles from an in-memory spec that the API builds. They are not stored, so they are left as is.
- `ensembles._load_pipeline` still reads a bare local path for legacy trials.
