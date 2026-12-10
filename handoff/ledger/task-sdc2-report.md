# Task sdc2: workspace-bound uploads and URL redaction (sdc follow-up)

- Worktree `.worktrees/sv2-sdc2`, branch `feat/studio-v2-sdc2`, base `1ae6387b`, then merged with `feat/studio-v2` (`9449bef3`).
- Not pushed or merged into studio-v2.
- Commits:
  - `61b2d7dc` fix(api): bind upload keys to their workspace and redact URL credentials (sdc2)
  - `d2f10a6d` Merge feat/studio-v2 into feat/studio-v2-sdc2; re-chain e3b9d4f7a2c6 after a3522c874369
- Migration: `e3b9d4f7a2c6` (read-only data migration), chained after `a3522c874369`. There is a single head.
- `runs/orchestrator.py` was not touched.
- Scope: the "before enabling signup" items in `task-sdc-review.md` (Important 1 and Minor 1). Minor 4 (the generic `load_csv` error) was also done.

## 1. Workspace-bound upload keys

- New keys have the form `data-sources/<workspace_id>/<uuid>.<ext>`.
  - `uploads.upload_key(workspace_id, file_id, suffix)` validates the workspace segment.
  - The three upload routes pass the workspace in.
- Authorization lives in `uploads.authorize_upload(uri, workspace_id, db=)`:
  - **Prefixed key:** the key's segment must equal the requesting row's workspace.
  - **Legacy flat key** (`data-sources/<uuid>.<ext>`): accepted only for the workspace of the earliest upload-kind row that names the object, that is, the row whose upload route created it. A forged row can only name an object that already exists, so the forgery is always the later row. Exact ties are refused.
  - **Bundled samples:** shared by design.
- `read_upload_bytes`, `open_upload` and `upload_stamp` now take a required keyword `workspace_id`.
- Callers updated:
  - profile, EDA plots and both LLM advisories;
  - the upload drivers. `resolve_datasource_read` stamps `_upload_workspace_id` from the row and overwrites any stored value. The key is server-only (stripped from caller configs), and a driver read without the stamp is refused;
  - refresh, analyses and the worker's refresh and batch jobs (through the drivers);
  - `dispatch_run` (authorizes the path the orchestrator will load);
  - follow-on tune and ensemble (`_spec_data_fields_from_run`);
  - `worker._handle_run`;
  - Pipeline Studio `_execute_frame` and drift `_training_reference`, through `load_csv(path, workspace_id=, db=)`.
- Delete and purge:
  - They only remove an upload that `authorize_upload` grants to the row's workspace.
  - `upload_is_shared` now counts only rows of the same workspace. A foreign forged row can neither delete the object nor keep it alive, so an owner's delete really removes it.
- Objects were **not moved**. A migration must not depend on object storage being reachable from the one-shot `migrate` container, and run snapshots keep the old keys. The legacy rule covers those rows instead.

## 2. Integrity check

- `datasources/upload_integrity.py` reports two things:
  - upload objects named by rows of more than one workspace, with the owner;
  - non-upload rows carrying `path`, `stored_path` or `uri`.
- The report contains only row and workspace ids, never locations.
- Two ways to run it:
  - CLI `pycaret-server check-uploads [--json]` exits 1 when there are findings.
  - Migration `e3b9d4f7a2c6` runs it once on upgrade and logs warnings. It changes nothing, and its downgrade is a no-op.

## 3. Tests

New file `services/api/tests/test_security_upload_workspace.py`, 16 tests.

- **Before the fix:** all 16 failed (16 failed in 146 s).
- **After the fix:** 16 passed.
- What it covers:
  - Forged rows naming a foreign upload are refused on every read path: profile, refresh, plots, the reader itself, dispatch, `_execute_frame`, `load_csv`, follow-on actions, the worker run handler, delete and purge. This holds for prefixed local keys, legacy flat keys and `s3://` keys.
  - The owner keeps reading and can delete.
  - A legacy key of the same workspace works, and a legacy key that no row names is refused.
  - The integrity report and the CLI.
  - The migration is the single head and runs on SQLite.
  - URL redaction.
- Updated fixtures:
  - `test_security_datasources.py`, `test_upload_object_store.py` and `test_datasource_driver_excel_parquet.py` now pass a workspace or a stamped driver config.

Runs, two files at a time with `PYCARET_TEST_TIMEOUT_FACTOR=3`:

| Files | Before the merge | After the merge |
|---|---|---|
| security_upload_workspace + security_datasources | 47 passed | 47 passed |
| upload_object_store + data_sources_uploads_api | 19 passed (after fixing 2 driver tests to stamp the workspace) | — |
| security_audit_secrets + upload_object_store | — | 42 passed |
| migration_text_revisions + data_sources_uploads_api | — | 10 passed |
| driver_excel_parquet + connections_new_kinds_api | 37 passed | 37 passed |
| datasource_integration + plots_endpoints | 11 passed, 20 skipped | — |
| account + session33_phase9_schedules | 22 passed | — |
| llm_advisories + quickstart_sample | 19 passed | — |
| pipeline_specs_api + storage | 23 passed | — |
| phase9_finish + security_file_handling | 26 passed | — |
| profile_signals_api + recommendations_api | 23 passed | — |
| session26 + llm | 30 passed | — |
| drift_alerts_retraining + migration_text_revisions | 40 passed, 1 failed | — |

- The one failure, `test_external_deployment_drift_alert_and_acknowledge`, passes when run alone. It is load-sensitive and touches no upload code.
- `ruff check` and `ruff format` are clean on the changed files. `test_drift_alert_idempotent_open.py` has pre-existing ruff errors and was not touched.

## 4. URL credential redaction

- New `datasources/redaction.redact_url` and `redact_urls_in_text`:
  - `user:pass@` becomes `user:********@`;
  - a bare `token@` is masked whole;
  - token-like query and fragment parameters are masked: `token`, `api_key`, `key`, `sig`, `X-Amz-Signature`, `access_token` and similar.
- `redact_config` now recurses into nested mappings and lists, and URL-redacts every string.
- Where it applies:
  - **API responses:** all Connection and DataSource serialisers.
  - **Logs:** the `safe_driver_error` and connection-test log lines.
  - **Job errors:** `worker._fail_job`.
  - **Audit entries:** `audit._scrub` redacts URLs, then applies sau's `scrub()`.

## Merge notes

- Conflicts:
  - `api/connections.py`: kept both the URL-redacted log and snet's `_SERVER_WRITTEN` passthrough.
  - `audit.py`: my URL redaction runs before sau's `scrub`.
  - Release notes: sau's lines come first, then mine.
- The migration was re-chained from `c4e7a2d9b1f3` to `a3522c874369`, and its docstring no longer mentions MinIO.

## Release notes

Four lines at the end of the Studio v2 "Security" list:
- 2 `FIXED`/`SECURITY`
- 1 `ADDED`/`SECURITY`
- 1 `TESTS`

## Open items

- **Orchestrator sink:** `runs/orchestrator.py` still calls `load_csv(spec.data_source_path)` without a workspace. It falls back to "any unambiguous owner". Every producer of that path (dispatch, follow-on actions, the worker run handler) now authorizes it. When orchestrator edits are allowed, pass the run's workspace.
- **Residual legacy edge:** an owner deletes an upload while a pre-fix forged row of another workspace survives, and the best-effort object delete fails. The forged row would then become the earliest namer of the leftover object. Running `pycaret-server check-uploads` before enabling signup and deleting any hit closes this.
- **Over-masking in responses:** `redact_config` now also masks nested keys matching the sensitive pattern (for example a pagination `token_path`). This is the same pattern as before, now applied at every depth. Keep it in mind for a future connection edit UI that round-trips `********`; this is reviewer Minor 2, still open.
- **Line endings:** several edited files are CRLF in the working copy. Git normalizes them to LF on commit, as the warnings say.
