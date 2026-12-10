# Review: package sdc (P-DC), branch feat/studio-v2-sdc (base 38ee22fa)

Read-only review of `review-sdc.diff` and the worktree `.worktrees/sv2-sdc`.
`services/api/tests/test_security_datasources.py`: 31 passed (472 s). I did not re-run it against the base commit, so "fails without the fix" rests on the implementer's report (29 of 31) plus reading the assertions.

## Findings check

### DC-1 (arbitrary file read): fixed. Every client-influenced path is now gated.
Sink: `datasources/uploads.py` `_checked_uri` runs inside `read_upload_bytes` and `open_upload`, and `upload_stamp` returns None for a refused location. `check_upload_location` accepts only:
- a direct child of the resolved `artifact_dir/data-sources/` (`..` and symlinks resolve first);
- an `s3://.../data-sources/<name>` key with no extra `/`;
- a `.csv` under the bundled samples tree.

Entry points checked by grepping every `read_*`, `get_bytes`, `read_bytes`, `load_csv` and `open_upload` call:
- **Connections:** `create_connection` refuses the upload kinds and strips `path`, `stored_path`, `uri`, `connection_id` and `source`. Tables, preview, test and from-connection go through `_get_connection`, which refuses upload-kind rows. `_target_config` strips again.
- **register_connector:** `_registrable_kinds` excludes upload kinds, and the config is stripped. Other `DataSource(...)` writers are the upload routes, from-sample and from-connection, all server-controlled.
- **EDA plots:** `_load_dataset_frame` reads only when `ds.kind in UPLOAD_KINDS`, and still goes through the checked reader.
- **Dataset profile:** `csv_upload` uses the checked reader. Other kinds use `resolve_datasource_read` (the config comes from the Connection).
- **Runs, drift and pipeline specs:** `dispatch.py` requires `kind == "csv_upload"` and the same workspace. `load_csv` calls `read_upload_bytes({"path": ...})`, so it is checked. `pipeline_specs.py:663` and `drift_monitor.py:419` also go through `load_csv`.
- **Batch prediction input:** `input_uri` is minted by the server (`batch-predictions/<uuid>/input.ext`), so a client cannot set it.
- **Unchanged and out of scope:** `plots.py:150-175` (`stored_path` is the run's artifact), `serving.py` and `runs/ensembles.py` (artifact URIs, not data sources).

### Open item (cross-tenant read through a forged row)
The implementer is right that the check is a location filter, not an ownership check. A pre-fix `csv_upload` row can still name `data-sources/<other-tenant-uuid>.csv`, and every reader accepts it. See Issues, Important 1, for exploitability and the recommended fix.

### DC-2: fixed.
- Every `db.get(Secret|Connection|GitRepository)` is scoped:
  - `check_secret_binding` (create connection, git create and patch): same workspace, and admin or creator;
  - `decrypt_workspace_secret` (`_resolve_secret`, `list_connection_tables`);
  - `git/service.py:138`;
  - `resolve_datasource_read`: the endpoint is taken from the Connection at read time, the secret needs the same workspace and the same kind, and only `table`, `query`, `schema` and `dataset` come from the DataSource.
- All callers are migrated (profile, refresh, analyses, worker x2). No remaining use of `resolve_datasource_secret`.
- No connection PATCH route exists, so the host cannot change under a bound secret.
- Remaining `db.get(Secret, ...)` at `connections.py:359` is the delete route; I did not read it in full. `connections.py:607` is the connection delete route. Worth a glance for workspace scoping.

### DC-5: fixed.
- `delete_upload` removes only `data-sources/<uuid>.<ext>`, with a local-file check and an `s3://` check, and never a sample.
- Routes and `purge.py` skip objects another row names (`upload_is_shared`).
- `purge.py` collects only upload kinds and only names that match.

### DC-6: fixed.
- `redact_config` is applied to the connection, data source and from-connection responses.
- `sample_rows` are gated on `SQL_RUN_ROLES` in the list and refresh responses.
- Gaps are in Minor items 1 and 2.

### DC-7: fixed.
Generic messages are returned and the detail is logged (`uploads.py`, `dataset_profile`).

### DC-8: fixed.
- HTTP: a streamed `_send_capped` with a 64 MB cap summed across pages, plus a `Content-Length` pre-check.
- SQL drivers: table-mode `read_full` goes through the guarded, row-capped path.
- Quota: `_dataset_bytes` counts snapshot bytes.

### Tests
- Cover DC-1, DC-2, DC-5, DC-6, DC-7 and DC-8, with positive controls (uploads, samples and registered sources still work).
- The 5 modified fixtures are legitimate: they move uploads under `data-sources/` as the new rule requires.
- There is no test for the cross-tenant case (a forged row naming a valid foreign upload that is still readable). That is the open item, and a pinned test would document it.

## Issues

### Critical
None.

### Important
1. **Residual cross-tenant read through a pre-fix forged row.** `uploads.py:~190-212` (`check_upload_location`) and `api/data_sources.py` `dataset_profile`.
   - **Fresh production install:** low practical risk.
     - Public signup is off and there is one admin, so there is no second tenant to read from.
     - Pre-fix rows could only be forged by that sole user, against their own data.
     - Upload names are random UUID4s, which an attacker cannot guess. They are only visible to the owning workspace (run snapshots, `snapshot_uri`, data-source config).
   - **Becomes real:** the moment a second workspace exists (signup enabled, or an invite) AND a forged row survives in the DB.
   - **Recommended fix.** It should land before multi-tenant is enabled, not as a blocker for this package:
     1. Key format: `data-sources/<workspace_id>/<uuid>.<ext>`. Change `upload_key(file_id, suffix)` to take `workspace_id`, and update the three upload routes (`data_sources.py` ~174-177 and the callers).
     2. Validation: give `check_upload_location` a required `workspace_id` argument and require the key or path segment to equal the row's workspace. Thread it through `read_upload_bytes`, `open_upload`, `upload_stamp`, `upload_object_name`, `delete_upload`, `load_csv` (it takes the run's workspace) and the plots, profile and drivers callers. Keep the flat `data-sources/<uuid>.<ext>` form as a legacy fallback that is accepted only if no other workspace has a row naming it, which is what `upload_is_shared` already computes.
     3. One-off data check, runnable now, pre-fix rows only: list upload-kind rows whose path name is named by rows of more than one `workspace_id`, plus any non-upload-kind row whose config has `path`, `stored_path` or `uri`. On a one-admin install that should return nothing. Delete any hit. Optionally add an Alembic data migration that does the same and renames existing files into the workspace prefix.
     4. Add a test: workspace A forges a row naming B's valid upload, and the read is refused.
   - **Cheaper interim fix without a key change:** in `_checked_uri`, take `db` and the row's `workspace_id` and refuse a name that another workspace's row owns. The ownership notion is weak (the first row wins), so the prefix approach is preferred.

### Minor
1. `datasources/redaction.py:~40-52`: the `url` key is not redacted. A common HTTP config is `https://host/x?api_key=...` or `https://user:pw@host`. Mask userinfo and credential-like query parameters in `url`, and also in a `dsn` or `connection_string` key if one exists. Nested dicts such as `auth: {password}` are not recursed. Top-level `*token*` keys also mask harmless values (for example a pagination `next_page_token` field name), which is cosmetic.
2. Masking applies to all roles, including admins who need to edit headers. The report notes that no UI reads them, so this is fine, but an edit flow that round-trips `********` could overwrite the real header. Check this when the connection edit UI arrives.
3. `uploads.py` `upload_is_shared` scans every upload-kind row on each delete or purge, which is O(N) and could be slow at scale. Fine for now. It also keeps the object when a forged row exists even if the owner deletes theirs, so it is orphaned (storage leak, not a security issue).
4. `runs/plans.py` `load_csv` still echoes `path` and the exception text in its `ValueError` (the report notes this). Since `load_csv` errors can reach the run `error` field, make the text generic and log the detail.
5. `connections.py:359` and `:607` (secret delete and connection delete): confirm they scope by workspace (not shown in the diff; looks like they did before).
6. No write-role gating on secret and connection creation (viewers can create). This is the AZ-1 package's job, as agreed. `check_secret_binding` still limits non-admins to their own secrets.

## Assessment

**Approved**, with the following non-blocking follow-ups.

Must-fix before merge: none.

Must-fix before enabling signup or a second workspace in production:
1. Workspace-prefixed upload keys plus validation (Important 1), a pre-flight SQL check for shared or non-upload path names (can be run now), and a test for the cross-tenant case.
2. Redact credential-bearing `url` values (Minor 1).
